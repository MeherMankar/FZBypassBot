"""
FilesDL resolver — handles filesdl.in, filesdl.top and all rotating subdomains.

URL pattern:  https://new1.filesdl.in/drive/<id>
              https://new3.filesdl.top/drive/<id>

The site is behind Cloudflare and returns 403 to plain HTTP clients.
Uses curl_cffi Chrome136 impersonation to bypass CF, then follows the
redirect chain (filesdl rotates numbered subdomains and TLDs).

Flow (confirmed Dec 2026)
--------------------------
1. GET filesdl.*/<path> via curl_cffi (follows redirects across TLDs/subdomains)
2. Extract the best link from the landing page:
   a) <meta http-equiv="refresh"> redirect to a CDN or intermediate hub
   b) JS window.location / location.href redirect
   c) JS var url = "..." / var link = "..."
   d) <a href="..."> CDN or intermediate hub links
   e) <iframe src="..."> or fastdl embed links
3. If the extracted link is a final CDN URL — return it directly.
4. If it's an intermediate hub (nexdrive, drivehub, hubcloud…) — return it
   so checker.py resolves it in the next bypass step.
"""
from __future__ import annotations

import asyncio

from .._ddl_runtime import (
    DDLException,
    _re,
    cSession,
    urlparse,
    urljoin,
)

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
)

# Final CDN / direct-download hosts — return immediately
_CDN_HOSTS = (
    "googleusercontent.com",
    "googlevideo.com",
    "storage.googleapis.com",
    "drive.google.com",
    "pixeldrain.com",
    "buzzheavier.com",
    "vikingfile.com",
    "streamtape.com",
    "mediafire.com",
)

# Intermediate DDL hubs — return for further resolution via checker.py
_INTERMEDIATE_LABELS = (
    "nexdrive", "drivehub", "hubcloud", "gdflix",
    "gcloud", "gdshare", "filebee", "filepress",
    "hubdrive", "katdrive", "drivefire", "appdrive",
    "fastdl",
)


def _is_cdn(url: str) -> bool:
    try:
        h = (urlparse(url).hostname or "").lower()
        return any(cdn in h for cdn in _CDN_HOSTS)
    except Exception:
        return False


def _is_intermediate(url: str) -> bool:
    try:
        h = (urlparse(url).hostname or "").lower()
        labels = h.split(".")
        return any(label in labels for label in _INTERMEDIATE_LABELS)
    except Exception:
        return False


def _extract_best_link(html: str, base_url: str) -> str | None:
    """
    Try multiple extraction strategies on the page HTML.
    Returns the best URL found (CDN > intermediate > None).
    """
    from bs4 import BeautifulSoup

    # Strategy 1: <meta http-equiv="refresh" content="0; url=...">
    m = _re.search(
        r'<meta[^>]+http-equiv=["\']refresh["\'][^>]+content=["\'][^"\']*url=([^"\'>\s]+)',
        html, _re.IGNORECASE,
    )
    if m:
        u = urljoin(base_url, m.group(1).strip())
        if _is_cdn(u) or _is_intermediate(u):
            return u

    # Strategy 2: JS redirect — window.location, location.href, location.replace
    for m in _re.finditer(
        r"""(?:window\.location(?:\.href)?\s*=|location\.replace\s*\()\s*["']([^"']+)["']""",
        html,
    ):
        u = urljoin(base_url, m.group(1).strip())
        if _is_cdn(u) or _is_intermediate(u):
            return u

    # Strategy 3: JS variable — var url / link / downloadUrl / fileUrl
    for m in _re.finditer(
        r"""(?:const|var|let)\s+(?:url|link|downloadUrl|fileUrl|src)\s*=\s*["']([^"']{10,})["']""",
        html, _re.IGNORECASE,
    ):
        u = urljoin(base_url, m.group(1).strip())
        if _is_cdn(u):
            return u

    soup = BeautifulSoup(html, "html.parser")
    candidates: list[str] = []

    # Strategy 4: <a href> download links
    for a in soup.find_all("a", href=True):
        href = str(a.get("href", "")).strip()
        if not href or href.startswith("#") or href.startswith("javascript"):
            continue
        if not href.startswith("http"):
            href = urljoin(base_url, href)
        if _is_cdn(href):
            return href
        if _is_intermediate(href):
            candidates.append(href)

    # Strategy 5: <iframe> / <embed> src
    for tag in soup.find_all(["iframe", "embed", "frame"], src=True):
        src = str(tag.get("src", "")).strip()
        if not src.startswith("http"):
            src = urljoin(base_url, src)
        if _is_cdn(src):
            return src
        if _is_intermediate(src):
            candidates.append(src)

    # Strategy 6: href= in script content (escaped)
    for m in _re.finditer(r'href=\\?"(https?://[^\\"]+)\\?"', html):
        u = m.group(1)
        if _is_cdn(u):
            return u
        if _is_intermediate(u):
            candidates.append(u)

    return candidates[0] if candidates else None


def _fetch_via_cffi(url: str) -> tuple[str, str]:
    """
    Fetch the page using curl_cffi Chrome136 (bypasses Cloudflare).
    Returns (html, final_url) after following redirects.
    Raises DDLException on non-200 status.
    """
    c = cSession()
    r = c.get(url, impersonate="chrome136", timeout=30, allow_redirects=True)
    if r.status_code == 403:
        raise DDLException("filesdl: HTTP 403 — Cloudflare blocked even with Chrome impersonation")
    if r.status_code != 200:
        raise DDLException(f"filesdl: HTTP {r.status_code}")
    return r.text, str(r.url)


async def filesdl(url: str) -> str:
    """
    Resolve a FilesDL drive page to a direct CDN download URL or the
    next intermediate hub link in the chain.
    """
    try:
        html, final_url = await asyncio.to_thread(_fetch_via_cffi, url)
    except DDLException:
        raise
    except Exception as e:
        raise DDLException(f"filesdl: fetch failed — {type(e).__name__}") from e

    if "just a moment" in html.lower() and len(html) < 20_000:
        raise DDLException("filesdl: Cloudflare challenge not bypassed")

    # Is the final URL itself already a CDN link?
    if _is_cdn(final_url):
        return final_url

    link = _extract_best_link(html, final_url)
    if link:
        return link

    raise DDLException(
        f"filesdl: no downloadable link found on page — {final_url}"
    )
