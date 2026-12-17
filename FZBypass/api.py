"""
FZBypassBot — HTTP API server.

Exposes the bot's bypass engine as a JSON REST API so external bots and
scripts can resolve links without going through Telegram.

Endpoints
---------
GET  /              — health check; returns 200 "OK" (keeps Render/Koyeb alive)
GET  /status        — JSON uptime + proxy pool stats
POST /bypass        — resolve a single URL
POST /bypass/batch  — resolve multiple URLs concurrently

Authentication
--------------
Every POST request must include the API key either as:
  - Header:  X-API-Key: <key>
  - Body:    {"api_key": "<key>", "url": "..."}

If API_KEY is not set in config/env the API is disabled (all POSTs → 403).

Request / Response
------------------
POST /bypass
  Request:  {"url": "https://vplink.in/abc"}         (+ api_key if not in header)
  Response: {"ok": true,  "result": "https://t.me/..."}
            {"ok": false, "error": "reason"}

POST /bypass/batch
  Request:  {"urls": ["https://...", "https://..."]}
  Response: {"ok": true, "results": [
                {"url": "...", "ok": true,  "result": "..."},
                {"url": "...", "ok": false, "error": "..."}
             ]}

Status codes
------------
200  success
400  bad request (missing / invalid fields)
401  invalid or missing API key
403  API disabled (API_KEY not configured)
405  method not allowed
500  internal bypass error
"""
from __future__ import annotations

import json
import time
import asyncio
import concurrent.futures
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from FZBypass import Config, LOGGER, BOT_START


# ── Helpers ────────────────────────────────────────────────────────────────────

def _json_response(handler: BaseHTTPRequestHandler, status: int, body: dict) -> None:
    data = json.dumps(body, ensure_ascii=False).encode()
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


def _read_body(handler: BaseHTTPRequestHandler) -> dict | None:
    length = int(handler.headers.get("Content-Length", 0))
    if length == 0:
        return {}
    try:
        raw = handler.rfile.read(length)
        return json.loads(raw)
    except Exception:
        return None


def _check_key(handler: BaseHTTPRequestHandler, body: dict) -> bool:
    """Return True if the request carries a valid, non-expired API key."""
    from FZBypass.core.api_keys import validate_key
    provided = (
        handler.headers.get("X-API-Key")
        or handler.headers.get("x-api-key")
        or body.get("api_key", "")
    )
    return validate_key(provided)


def _run_bypass(loop: asyncio.AbstractEventLoop, url: str) -> Any:
    """
    Run direct_link_checker() on the bot's event loop from a sync context.
    Returns the result or raises DDLException on failure.
    """
    from FZBypass.bypass.checker import direct_link_checker
    future = asyncio.run_coroutine_threadsafe(direct_link_checker(url), loop)
    return future.result(timeout=120)


def _serialise(result: Any) -> str:
    """Convert direct_link_checker() output to a plain string for the API."""
    if isinstance(result, list):
        # List of URLs (e.g. terabox multi-file) — join with newlines
        return "\n".join(str(r) for r in result)
    return str(result)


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
            self.wfile.write(b"FZBypassBot API - OK")
            return

        if path == "/status":
            from FZBypass.core.api_keys import list_keys as _lk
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
        from FZBypass.core.api_keys import list_keys as _lk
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
                _json_response(self, 200, {"ok": True, "result": _serialise(result)})
            except Exception as e:
                _json_response(self, 500, {"ok": False, "error": str(e)})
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

            from FZBypass.bypass.checker import direct_link_checker
            from asyncio import gather

            async def _batch(url_list):
                tasks = [direct_link_checker(u) for u in url_list]
                return await gather(*tasks, return_exceptions=True)

            future = asyncio.run_coroutine_threadsafe(_batch(urls), loop)
            try:
                outcomes = future.result(timeout=120)
            except Exception as e:
                _json_response(self, 500, {"ok": False, "error": str(e)})
                return

            results = []
            for url, outcome in zip(urls, outcomes):
                if isinstance(outcome, Exception):
                    results.append({"url": url, "ok": False, "error": str(outcome)})
                else:
                    results.append({"url": url, "ok": True, "result": _serialise(outcome)})

            _json_response(self, 200, {"ok": True, "results": results})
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
        LOGGER.info(f"FZBypassBot API listening on port {port}")
        ThreadingHTTPServer(("0.0.0.0", port), ApiHandler).serve_forever()
    except OSError as e:
        LOGGER.warning(f"API server could not bind to port {port}: {e}")
