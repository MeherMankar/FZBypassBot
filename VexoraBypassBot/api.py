"""
VexoraBypassBot — HTTP API server.

Exposes the bot's bypass engine as a JSON REST API so external bots and
scripts can resolve links without going through Telegram.

Endpoints
---------
GET  /              — health check; returns 200 "OK"
GET  /status        — JSON uptime + proxy pool stats
POST /bypass        — resolve a single URL to its direct DDL/stream link
POST /bypass/batch  — resolve multiple URLs concurrently (max 20)
POST /search        — search index sites by movie/series title, return page URLs
POST /search-and-bypass — search + resolve DDL links in one call

Authentication
--------------
Every POST request must include an API key either as:
  - Header:  X-API-Key: <key>
  - Body:    {"api_key": "<key>", ...}

Keys are managed via the /apikey bot command.

Request / Response
------------------
POST /bypass
  Request:  {"url": "https://hdhub4u.cfd/movie-name/"}
  Response: {"ok": true,  "result": "https://cdn.example.com/file.mp4"}
            {"ok": false, "error": "reason"}

POST /bypass/batch
  Request:  {"urls": ["https://...", "https://..."]}
  Response: {"ok": true, "results": [
                {"url": "...", "ok": true,  "result": "..."},
                {"url": "...", "ok": false, "error": "..."}
             ]}

POST /search
  Request:  {"title": "Avengers Doomsday", "year": "2026", "type": "movie"}
  Response: {"ok": true, "hits": [
                {"url": "https://hdhub4u.cfd/avengers-doomsday-2026/",
                 "title": "Avengers: Doomsday (2026)", "site": "hdhub4u", "year": "2026"}
             ]}

POST /search-and-bypass
  Request:  {"title": "Avengers Doomsday", "year": "2026"}
  Response: {"ok": true, "results": [
                {"site": "hdhub4u", "page_url": "...", "title": "...", "year": "...",
                 "ok": true, "links": ["https://cdn.example.com/file.mp4", ...], "raw": "<html>..."}
             ]}

Status codes
------------
200  success
400  bad request (missing / invalid fields)
401  invalid or missing API key
403  API disabled (no keys configured)
404  no search results found
429  resolver queue is full; retry the request
405  method not allowed
503  API request capacity is full; retry after the supplied delay
500  internal bypass/search error
"""
from __future__ import annotations

import json
import time
import asyncio
import concurrent.futures
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import BoundedSemaphore
from typing import Any

from VexoraBypassBot import Config, LOGGER, BOT_START


# ── Helpers ────────────────────────────────────────────────────────────────────

def _json_response(
    handler: BaseHTTPRequestHandler,
    status: int,
    body: dict,
    headers: dict[str, str] | None = None,
) -> None:
    data = json.dumps(body, ensure_ascii=False).encode()
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(data)))
    for name, value in (headers or {}).items():
        handler.send_header(name, value)
    handler.end_headers()
    handler.wfile.write(data)


def _read_body(handler: BaseHTTPRequestHandler) -> dict | None:
    length = int(handler.headers.get("Content-Length", 0))
    if length == 0:
        return {}
    if length > 1024 * 1024:
        return None
    try:
        raw = handler.rfile.read(length)
        return json.loads(raw)
    except Exception:
        return None


def _check_key(handler: BaseHTTPRequestHandler, body: dict) -> bool:
    """Return True if the request carries a valid, non-expired API key."""
    from VexoraBypassBot.core.api_keys import validate_key
    provided = (
        handler.headers.get("X-API-Key")
        or handler.headers.get("x-api-key")
        or body.get("api_key", "")
    )
    return validate_key(provided)


def _run_bypass(loop: asyncio.AbstractEventLoop, url: str) -> Any:
    """
    Run one bounded resolver job on the bot's event loop from a sync context.
    """
    from VexoraBypassBot.core.resolver_queue import resolve_link
    future = asyncio.run_coroutine_threadsafe(resolve_link(url), loop)
    return future.result(timeout=120)


def _serialise(result: Any) -> str:
    """Convert direct_link_checker() output to a plain string for the API."""
    if isinstance(result, list):
        # List of URLs (e.g. terabox multi-file) — join with newlines
        return "\n".join(str(r) for r in result)
    return str(result)


def _resolver_error(exc: Exception) -> dict:
    """Create a machine-readable resolver error while keeping backward-compatible text."""
    from VexoraBypassBot.core.resolver_queue import ResolverQueueFull
    from VexoraBypassBot.core.exceptions import DDLException, ResolverStepError

    if isinstance(exc, ResolverQueueFull):
        return {
            "code": "resolver_busy",
            "message": str(exc),
            "retryable": True,
        }
    if isinstance(exc, ResolverStepError):
        return {
            "code": "resolver_step_failed",
            "message": str(exc),
            "retryable": True,
            "resolver": exc.resolver,
            "step": exc.step,
            "detail": exc.detail,
        }
    if isinstance(exc, DDLException):
        return {
            "code": "resolver_failed",
            "message": str(exc),
            "retryable": True,
        }
    return {
        "code": "internal_error",
        "message": str(exc),
        "retryable": False,
    }


def _extract_labelled_links(raw_html: str) -> list[dict]:
    """
    Extract DDL hub links from scraper HTML output along with their per-link labels.

    Scraper HTML looks like:
        <b>Movie.Title.1080p.Hindi.WEB-DL</b>
        <a href="https://nexdrive.beer/abc">Download</a>

    Returns a list of {"url": "...", "label": "..."} dicts.
    The label is the text of the nearest preceding <b> tag that looks like a
    filename or quality descriptor (not a movie title heading).
    Falls back to returning {"url": "...", "label": ""} when no label is found.
    """
    import re as _re

    # Match pairs of <b>label</b> ... <a href="url">
    # The <b> tag immediately before an <a href> is the per-link label
    pattern = _re.compile(
        r'<b>([^<]{3,200})</b>[^<]*(?:<[^/][^>]*>[^<]*</[^>]+>[^<]*)*'
        r'<a\s+href="(https?://[^"]+)"',
        _re.DOTALL | _re.IGNORECASE,
    )

    results: list[dict] = []
    seen_urls: set[str] = set()

    for m in pattern.finditer(raw_html):
        label_raw = m.group(1).strip()
        url = m.group(2).strip()
        if url in seen_urls:
            continue
        # Skip labels that look like movie title headings (contain emoji or start with 🎬)
        if "\U0001f3ac" in label_raw or label_raw.startswith("<"):
            label = ""
        else:
            # Clean HTML entities and tags from label
            label = _re.sub(r"<[^>]+>", "", label_raw).replace("&amp;", "&").strip()
        seen_urls.add(url)
        results.append({"url": url, "label": label})

    # Fallback: if pattern didn't match anything, just extract plain hrefs
    if not results:
        for url in _re.findall(r'href="(https?://[^"]+)"', raw_html):
            if url not in seen_urls:
                seen_urls.add(url)
                results.append({"url": url, "label": ""})

    return results


def _resolve_links(intermediate_urls: list[str], loop: asyncio.AbstractEventLoop) -> list[str]:
    """
    Resolve intermediate URLs, including nested scraper output, to final HTTP URLs.

    Scrapers may return HTML containing another set of resolver URLs (for example
    m4ulinks -> hubcloud -> CDN). This helper follows that chain recursively with
    depth and link limits, while preserving de-duplication and cycle protection.
    """
    import re as _re
    from VexoraBypassBot.core.resolver_queue import resolve_link

    if not intermediate_urls:
        return []

    async def _resolve_one(url: str, depth: int = 0, seen: set[str] | None = None) -> list[str]:
        if depth >= 4:
            return []
        seen = set(seen or ())
        if url in seen:
            return []
        seen.add(url)

        try:
            outcome = await resolve_link(url)
        except Exception:
            return []

        if isinstance(outcome, list):
            found: list[str] = []
            for item in outcome:
                if isinstance(item, str):
                    item = item.strip()
                    if item.startswith(("http://", "https://")):
                        found.extend(await _resolve_one(item, depth + 1, seen))
                    elif item.startswith("<"):
                        found.extend(await _resolve_html(item, depth + 1, seen))
            return list(dict.fromkeys(found))

        if isinstance(outcome, str):
            text = outcome.strip()
            if text.startswith(("http://", "https://")):
                return [text]
            if text.startswith("<") or _re.search(r'href="https?://', text):
                return await _resolve_html(text, depth + 1, seen)

        return []

    async def _resolve_html(html: str, depth: int, seen: set[str]) -> list[str]:
        hrefs = list(dict.fromkeys(_re.findall(r'href="(https?://[^"]+)"', html)))
        if not hrefs:
            hrefs = list(dict.fromkeys(_re.findall(r"https?://[^\s\"<>]+", html)))
        hrefs = hrefs[:20]
        if not hrefs:
            return []

        from asyncio import gather
        outcomes = await gather(
            *[_resolve_one(href, depth, seen.copy()) for href in hrefs],
            return_exceptions=True,
        )
        found: list[str] = []
        for outcome in outcomes:
            if isinstance(outcome, list):
                found.extend(outcome)
        return list(dict.fromkeys(found))

    async def _resolve_all(urls: list[str]) -> list[str]:
        from asyncio import gather
        outcomes = await gather(
            *[_resolve_one(url) for url in urls],
            return_exceptions=True,
        )
        found: list[str] = []
        for outcome in outcomes:
            if isinstance(outcome, list):
                found.extend(outcome)
        return list(dict.fromkeys(found))

    future = asyncio.run_coroutine_threadsafe(_resolve_all(intermediate_urls[:20]), loop)
    try:
        outcomes = future.result(timeout=90)
    except Exception:
        return []
    return outcomes


def _resolve_labelled_links(
    labelled: list[dict],
    loop: asyncio.AbstractEventLoop,
) -> list[dict]:
    """
    For each {"url": intermediate_url, "label": label}, resolve the URL to its
    final CDN link via direct_link_checker(). If resolution fails or the URL is
    already a direct CDN link (not an intermediate hub), keep it as-is.
    Returns a new list of {"url": final_url, "label": label} dicts.
    """
    import re as _re

    # Domains that are already final CDN / direct file hosts — no resolution needed
    _DIRECT_CDN_PATTERNS = (
        "googleusercontent.com",
        "googlevideo.com",
        "storage.googleapis.com",
        "drive.google.com",
        "pixeldrain.com",
        "mediafire.com",
        "buzzheavier.com",
    )

    def _is_already_direct(url: str) -> bool:
        try:
            from urllib.parse import urlparse as _up
            host = _up(url).hostname or ""
            return any(pat in host for pat in _DIRECT_CDN_PATTERNS)
        except Exception:
            return False

    result: list[dict] = []
    seen_urls: set[str] = set()
    to_resolve: list[dict] = []

    for item in labelled:
        url = item["url"]
        if _is_already_direct(url):
            if url not in seen_urls:
                seen_urls.add(url)
                result.append({"url": url, "label": item["label"]})
        else:
            to_resolve.append(item)

    if not to_resolve:
        return result

    for item in to_resolve:
        resolved_urls = _resolve_links([item["url"]], loop)
        if resolved_urls:
            for resolved_url in resolved_urls:
                if resolved_url not in seen_urls:
                    seen_urls.add(resolved_url)
                    result.append({"url": resolved_url, "label": item["label"]})

    return result


def _format_resolved_links(raw_html: str, links: list[dict]) -> str:
    """Keep the scraper title and render only recursively resolved links."""
    import re as _re
    from html import escape as _escape

    marker = _re.search(r"<b\b[^>]*>\s*download\s+links?\s*</b>", raw_html, _re.IGNORECASE)
    first_anchor = _re.search(r"<a\b", raw_html, _re.IGNORECASE)
    end = marker.start() if marker else first_anchor.start() if first_anchor else 0
    header = raw_html[:end].strip()
    output = [header] if header else []
    if not links:
        output.append("<i>No direct download links could be resolved.</i>")
        return "\n\n".join(output)
    output.append("<b>Resolved Direct Links</b>")
    for item in links:
        label = str(item.get("label") or "Direct download").strip()
        url = str(item.get("url") or "")
        output.append(
            f'<b>{_escape(label)}</b>\n'
            f'<a href="{_escape(url, quote=True)}">Download</a>'
        )
    return "\n\n".join(output)


def _resolve_scraper_output(raw_html: str, loop: asyncio.AbstractEventLoop) -> str:
    """Replace scraper-page anchors with recursively resolved direct links."""
    if not re.search(r"<a\b[^>]*\bhref=", raw_html, re.IGNORECASE):
        return raw_html
    labelled = _extract_labelled_links(raw_html)
    resolved = _resolve_labelled_links(labelled, loop) if labelled else []
    return _format_resolved_links(raw_html, resolved)


class BoundedThreadingHTTPServer(ThreadingHTTPServer):
    """Keep API request threads bounded and return 503 when all are occupied."""

    _request_slots = BoundedSemaphore(32)

    def process_request(self, request, client_address) -> None:
        if not self._request_slots.acquire(blocking=False):
            try:
                request.sendall(
                    b"HTTP/1.1 503 Service Unavailable\r\n"
                    b"Connection: close\r\n"
                    b"Content-Length: 0\r\n"
                    b"Retry-After: 5\r\n\r\n"
                )
            except OSError:
                pass
            finally:
                self.shutdown_request(request)
            return

        try:
            super().process_request(request, client_address)
        except BaseException:
            self._request_slots.release()
            raise

    def process_request_thread(self, request, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._request_slots.release()


# ── Request handler ────────────────────────────────────────────────────────────

class ApiHandler(BaseHTTPRequestHandler):

    # Injected by serve_api() — the bot's running event loop
    _loop: asyncio.AbstractEventLoop | None = None

    def log_message(self, *args):
        pass  # silence access log noise

    # ── GET ───────────────────────────────────────────────────────────────────

    def do_GET(self):
        path = self.path.split("?")[0].rstrip("/") or "/"

        if path in ("/", "/health"):
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"VexoraBypassBot API - OK")
            return

        if path == "/status":
            from VexoraBypassBot.core.api_keys import list_keys as _lk
            import time as _time
            all_keys = _lk()
            active = sum(1 for k in all_keys if k["status"] == "active")
            uptime = _time.time() - BOT_START
            stats: dict = {
                "ok": True,
                "uptime_seconds": round(uptime),
                "api_keys": {"total": len(all_keys), "active": active},
            }
            if Config.WEBSHARE_MANAGER.has_keys():
                ws = Config.WEBSHARE_MANAGER.stats()
                stats["proxy_pool"] = {
                    "total_keys":    ws["total_keys"],
                    "total_proxies": ws["total_proxies"],
                }
            _json_response(self, 200, stats)
            return

        self.send_response(404)
        self.end_headers()

    # ── POST ──────────────────────────────────────────────────────────────────

    def do_POST(self):
        path = self.path.split("?")[0].rstrip("/")

        # API disabled guard — no longer needed; keys are managed via /apikey command
        # Keep a cheap check: if no keys exist at all, return 403
        from VexoraBypassBot.core.api_keys import list_keys as _lk
        if not _lk():
            _json_response(self, 403, {
                "ok": False,
                "error": "No API keys configured — use /apikey new in the bot to create one",
            })
            return

        body = _read_body(self)
        if body is None:
            _json_response(self, 400, {"ok": False, "error": "Invalid JSON body"})
            return

        # Auth
        if not _check_key(self, body):
            _json_response(self, 401, {"ok": False, "error": "Invalid or missing API key"})
            return

        loop = ApiHandler._loop
        if loop is None or not loop.is_running():
            _json_response(self, 500, {"ok": False, "error": "Bot event loop not ready"})
            return

        # ── POST /bypass ─────────────────────────────────────────────────────
        if path == "/bypass":
            url = body.get("url", "").strip()
            if not url:
                _json_response(self, 400, {"ok": False, "error": "Missing 'url' field"})
                return
            try:
                result = _run_bypass(loop, url)
                serialised = _serialise(result)
                serialised = _resolve_scraper_output(serialised, loop)
                _json_response(self, 200, {"ok": True, "result": serialised})
            except Exception as e:
                from VexoraBypassBot.core.resolver_queue import ResolverQueueFull
                if isinstance(e, ResolverQueueFull):
                    detail = _resolver_error(e)
                    _json_response(
                        self,
                        429,
                        {"ok": False, "error": str(e), "error_detail": detail},
                        headers={"Retry-After": "5"},
                    )
                    return
                detail = _resolver_error(e)
                _json_response(self, 500, {
                    "ok": False,
                    "error": str(e),
                    "error_detail": detail,
                })
            return

        # ── POST /bypass/batch ────────────────────────────────────────────────
        if path == "/bypass/batch":
            urls = body.get("urls", [])
            if not isinstance(urls, list) or not urls:
                _json_response(self, 400, {"ok": False, "error": "Missing or empty 'urls' list"})
                return
            if len(urls) > 20:
                _json_response(self, 400, {"ok": False, "error": "Max 20 URLs per batch request"})
                return

            from VexoraBypassBot.core.resolver_queue import (
                ResolverQueueFull,
                resolve_link,
            )
            from asyncio import gather

            async def _batch(url_list):
                tasks = [resolve_link(u) for u in url_list]
                return await gather(*tasks, return_exceptions=True)

            future = asyncio.run_coroutine_threadsafe(_batch(urls), loop)
            try:
                outcomes = future.result(timeout=120)
            except Exception as e:
                detail = _resolver_error(e)
                _json_response(self, 500, {
                    "ok": False,
                    "error": str(e),
                    "error_detail": detail,
                })
                return

            results = []
            for url, outcome in zip(urls, outcomes):
                if isinstance(outcome, Exception):
                    detail = _resolver_error(outcome)
                    results.append({
                        "url": url,
                        "ok": False,
                        "error": str(outcome),
                        "error_detail": detail,
                    })
                else:
                    results.append({"url": url, "ok": True, "result": _serialise(outcome)})

            all_rejected = outcomes and all(
                isinstance(outcome, ResolverQueueFull) for outcome in outcomes
            )
            _json_response(
                self,
                429 if all_rejected else 200,
                {"ok": True, "results": results},
                headers={"Retry-After": "5"} if all_rejected else None,
            )
            return

        # ── POST /bypass-title ────────────────────────────────────────────────
        # Construct and bypass a movie page URL directly from title+year.
        # Faster than /search-and-bypass when you know the title exactly.
        # Request:  {"title": "Lord of the Rings", "year": "2001"}
        # Response: {"ok": true, "results": [...]}  (same shape as /search-and-bypass)
        if path == "/bypass-title":
            title = body.get("title", "").strip()
            if not title:
                _json_response(self, 400, {"ok": False, "error": "Missing 'title' field"})
                return
            year = str(body.get("year", "")).strip()

            from VexoraBypassBot.bypass.site_search import search_all_sites, _slugify, _candidate_slugs
            from VexoraBypassBot.core.resolver_queue import (
                ResolverQueueFull,
                resolve_link,
            )

            # Build candidate URLs across all primary domains
            slugs = _candidate_slugs(title, year)
            primary_domains = [
                "https://new18.hdhub4u.cl",
                "https://hdhub4u.cfd",
                "https://vegamoviez.im",
                "https://filmyfly.ml",
            ]
            candidate_urls = [
                f"{base.rstrip('/')}/{slug}/"
                for base in primary_domains
                for slug in slugs[:2]  # top 2 slugs per domain
            ]

            async def _try_all(urls):
                from asyncio import gather
                return await gather(
                    *[resolve_link(u) for u in urls],
                    return_exceptions=True,
                )

            future = asyncio.run_coroutine_threadsafe(_try_all(candidate_urls), loop)
            try:
                outcomes = future.result(timeout=90)
            except Exception as e:
                detail = _resolver_error(e)
                _json_response(self, 500, {
                    "ok": False,
                    "error": str(e),
                    "error_detail": detail,
                })
                return

            results = []
            for url, outcome in zip(candidate_urls, outcomes):
                if isinstance(outcome, Exception):
                    continue  # skip failures silently
                raw = _serialise(outcome)
                labelled = _extract_labelled_links(raw)
                resolved = _resolve_labelled_links(labelled, loop) if labelled else []
                if resolved:
                    site = url.split("/")[2].split(".")[0]
                    results.append({
                        "site": site, "page_url": url, "title": title,
                        "clean_title": _clean_site_title(title),
                        "year": year,
                        "ok": True,
                        "links": [item["url"] for item in resolved],
                        "link_labels": resolved,
                        "raw": raw,
                    })

            if not results:
                if outcomes and all(
                    isinstance(outcome, ResolverQueueFull) for outcome in outcomes
                ):
                    _json_response(
                        self,
                        429,
                        {"ok": False, "error": "Resolver is busy; please retry shortly."},
                        headers={"Retry-After": "5"},
                    )
                    return
                _json_response(self, 404, {"ok": False, "error": "No sources found for this title"})
                return

            _json_response(self, 200, {"ok": True, "results": results})
            return

        # ── POST /search ──────────────────────────────────────────────────────
        # Find movie/series page URLs on index sites by title.
        # Request:  {"title": "Avengers", "year": "2024", "type": "movie"}
        # Response: {"ok": true, "hits": [{"url": "...", "title": "...", "site": "...", "year": "..."}]}
        if path == "/search":
            title = body.get("title", "").strip()
            if not title:
                _json_response(self, 400, {"ok": False, "error": "Missing 'title' field"})
                return
            year = str(body.get("year", "")).strip()
            try:
                max_hits = max(1, min(int(body.get("max_hits", 5)), 10))
            except (TypeError, ValueError):
                _json_response(self, 400, {"ok": False, "error": "Invalid 'max_hits' field"})
                return

            from VexoraBypassBot.bypass.site_search import search_all_sites

            future = asyncio.run_coroutine_threadsafe(
                search_all_sites(title, year, max_hits=max_hits),
                loop,
            )
            try:
                hits = future.result(timeout=45)
            except Exception as e:
                detail = _resolver_error(e)
                _json_response(self, 500, {
                    "ok": False,
                    "error": str(e),
                    "error_detail": detail,
                })
                return

            _json_response(self, 200, {
                "ok": True,
                "hits": [{"url": h.url, "title": h.title, "clean_title": h.clean_title, "site": h.site, "year": h.year} for h in hits],
            })
            return

        # ── POST /search-and-bypass ───────────────────────────────────────────
        # Find movie pages AND resolve all download links in one call.
        # Request:  {"title": "Avengers", "year": "2024", "max_hits": 10}
        # Response: {"ok": true, "results": [{"site": "...", "page_url": "...", "links": ["...", "..."]}]}
        if path == "/search-and-bypass":
            title = body.get("title", "").strip()
            if not title:
                _json_response(self, 400, {"ok": False, "error": "Missing 'title' field"})
                return
            year = str(body.get("year", "")).strip()
            try:
                max_hits = max(1, min(int(body.get("max_hits", 20)), 30))
            except (TypeError, ValueError):
                _json_response(self, 400, {"ok": False, "error": "Invalid 'max_hits' field"})
                return

            from VexoraBypassBot.bypass.site_search import search_all_sites
            from VexoraBypassBot.core.resolver_queue import (
                ResolverQueueFull,
                resolve_link,
            )

            # Step 1: search all sites — same as the Telegram /search command
            search_future = asyncio.run_coroutine_threadsafe(
                search_all_sites(title, year, max_hits=max_hits),
                loop,
            )
            try:
                hits = search_future.result(timeout=50)
            except Exception as e:
                detail = _resolver_error(e)
                _json_response(self, 500, {
                    "ok": False,
                    "error": f"Search failed: {e}",
                    "error_detail": detail,
                })
                return

            if not hits:
                _json_response(self, 404, {"ok": False, "error": "No results found on any site"})
                return

            # Step 2: bypass each hit page concurrently to get DDL links
            async def _bypass_hit(page_url: str):
                return await resolve_link(page_url)

            async def _bypass_all(page_urls):
                from asyncio import gather
                return await gather(*[_bypass_hit(u) for u in page_urls], return_exceptions=True)

            bypass_future = asyncio.run_coroutine_threadsafe(
                _bypass_all([h.url for h in hits]),
                loop,
            )
            try:
                bypass_results = bypass_future.result(timeout=180)
            except Exception as e:
                detail = _resolver_error(e)
                _json_response(self, 500, {
                    "ok": False,
                    "error": f"Bypass failed: {e}",
                    "error_detail": detail,
                })
                return

            # Step 3: return labelled intermediate hub URLs for client-side resolution
            output = []
            for hit, bypass_result in zip(hits, bypass_results):
                if isinstance(bypass_result, Exception):
                    detail = _resolver_error(bypass_result)
                    output.append({
                        "site": hit.site,
                        "page_url": hit.url,
                        "title": hit.title,
                        "year": hit.year,
                        "ok": False,
                        "error": str(bypass_result),
                        "error_detail": detail,
                        "links": [],
                    })
                else:
                    raw = _serialise(bypass_result)
                    labelled = _extract_labelled_links(raw)
                    # Resolve nexdrive/hubcloud hrefs → final CDN URLs; keep googleusercontent as-is
                    resolved = _resolve_labelled_links(labelled, loop) if labelled else []
                    output.append({
                        "site": hit.site,
                        "page_url": hit.url,
                        "title": hit.title,
                        "clean_title": hit.clean_title,
                        "year": hit.year,
                        "ok": len(resolved) > 0,
                        "links": [item["url"] for item in resolved],
                        "link_labels": resolved,
                        "raw": raw,
                    })

            all_rejected = bypass_results and all(
                isinstance(result, ResolverQueueFull) for result in bypass_results
            )
            _json_response(
                self,
                429 if all_rejected else 200,
                {"ok": True, "results": output},
                headers={"Retry-After": "5"} if all_rejected else None,
            )
            return

        self.send_response(404)
        self.end_headers()

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()


# ── Server entrypoint ──────────────────────────────────────────────────────────

def serve_api(loop: asyncio.AbstractEventLoop, port: int = 8080) -> None:
    """
    Start the API server in the calling thread.
    Pass the bot's running event loop so bypass coroutines can be scheduled.
    """
    ApiHandler._loop = loop
    try:
        LOGGER.info(f"VexoraBypassBot API listening on port {port}")
        BoundedThreadingHTTPServer(("0.0.0.0", port), ApiHandler).serve_forever()
    except OSError as e:
        LOGGER.warning(f"API server could not bind to port {port}: {e}")
