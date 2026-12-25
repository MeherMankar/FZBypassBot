"""
ddl.dudux.lol scraper — DUDU DDL index site.

URL patterns:
  https://ddl.dudux.lol/id/<slug>   — individual file page
  https://ddl.dudux.lol/           — browse/homepage

Flow (confirmed Dec 2026)
--------------------------
The site is Next.js App Router. Each file page embeds the internal CUID
(e.g. cmxwx1mq200o7x8l0dcqtri8d) in the HTML via self.__next_f.push() RSC payload.

We extract the CUID then call:
  POST /api/downloads  {"fileId": "<cuid>", "mirror": "<type>"}

Supported mirrors: "r2" (Cloudflare R2), "photos" (Google CDN)
Both return a signed direct download URL.
"""
from __future__ import annotations
import asyncio
import re

from .._ddl_runtime import (
    DDLException,
    NetworkError,
    _SHORT_TIMEOUT,
    _re,
    http,
)

# Mirror types — photos (Google CDN) works reliably; r2 may be misconfigured on dudux's end
_MIRRORS = ["photos", "r2"]


async def dudux(url: str) -> str:
    """
    Scrape ddl.dudux.lol /id/<slug> page and return direct download links.

    Extracts the internal CUID from the RSC payload embedded in the HTML,
    then calls POST /api/downloads for each available mirror.
    """
    _UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
    )
    _HEADERS = {"User-Agent": _UA}

    # ── Step 1: Fetch the /id/<slug> page ────────────────────────────────
    try:
        resp = await http.get(url, headers=_HEADERS, timeout=_SHORT_TIMEOUT)
    except NetworkError as e:
        raise DDLException(f"dudux: {type(e).__name__}") from e

    if resp.status_code != 200:
        raise DDLException(f"dudux: HTTP {resp.status_code}")

    html = resp.text or ""

    # ── Step 2: Extract CUID from RSC payload ────────────────────────────
    # The CUID appears as a repeated pattern like: c[a-z0-9]{24}
    cuid_m = _re.search(r'\b(c[a-z0-9]{24})\b', html)
    if not cuid_m:
        raise DDLException(f"dudux: could not extract fileId (CUID) from page {url}")

    file_id = cuid_m.group(1)

    # Also extract the filename from RSC payload or title
    title_m = _re.search(r'<title>([^<]+)</title>', html, _re.IGNORECASE)
    filename = (
        title_m.group(1).replace(" - DUDU", "").replace(" - ddl.dudux.lol", "").strip()
        if title_m
        else "DUDU File"
    )

    # ── Step 3: POST /api/downloads for each mirror ───────────────────────
    base = "https://ddl.dudux.lol"

    async def _fetch_mirror(mirror: str) -> str | None:
        try:
            r = await http.post(
                f"{base}/api/downloads",
                json={"fileId": file_id, "mirror": mirror},
                headers={
                    **_HEADERS,
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "Referer": url,
                    "Origin": base,
                },
                timeout=_SHORT_TIMEOUT,
            )
            if r.status_code == 200:
                text = r.text or ""
                url_m = _re.search(r'"url"\s*:\s*"([^"]+)"', text)
                if url_m:
                    link = url_m.group(1).replace("\\/", "/")
                    if link.startswith("http"):
                        return link
        except Exception:
            pass
        return None

    results = await asyncio.gather(*[_fetch_mirror(m) for m in _MIRRORS])
    links = [(m, u) for m, u in zip(_MIRRORS, results) if u]

    if not links:
        raise DDLException(f"dudux: no download links returned for fileId={file_id}")

    # ── Step 4: Format output ─────────────────────────────────────────────
    out = [f"<b>🎬 {filename[:120]}</b>", "", "<b>Download Links</b>"]
    label_map = {
        "photos": "Google CDN",
        "r2": "R2 Cloud",
    }
    for mirror, link_url in links:
        label = label_map.get(mirror, mirror.title())
        out.append(f'\n<b>{label}</b>\n<a href="{link_url}">Download</a>')

    return "\n".join(out)
