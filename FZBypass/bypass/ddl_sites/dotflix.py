"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    DDLException,
    _json,
    _re,
    _to_thread,
)

async def dotflix(url: str) -> str:
    """
    dotflix.store / dtflix.ink share-page bypass — pure HTTP, no browser.

    The page is a Next.js App Router app that embeds all file data in
    self.__next_f.push([1,"..."]) script calls in the initial HTML.
    The JSON string contains initialCloudflareData (Cloudflare R2 URL)
    and initialShareData (vikingfileLink, pixeldrainLink, filename, size).

    Flow:
      1. GET dotflix.store/share/<code>
      2. Extract all push([1,"..."]) payloads, unescape, concatenate
      3. Parse the JSON blob → extract every non-null download URL
      4. Return formatted message with file info + download links
    """
    def _run_sync() -> str:
        import httpx as _httpx

        r = _httpx.get(
            url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/125.0.0.0 Safari/537.36"
                ),
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.5",
            },
            follow_redirects=True,
            timeout=20.0,
        )
        if r.status_code != 200:
            raise DDLException(f"dotflix: HTTP {r.status_code}")
        html = r.text

        # Collect all self.__next_f.push([1,"..."]) payloads
        rsc_payloads = _re.findall(
            r'self\.__next_f\.push\(\[1,"(.+?)"\]\)', html, _re.S
        )
        if not rsc_payloads:
            raise DDLException("dotflix: RSC payload not found in page")

        # Unescape each payload (they are JSON string values) and join
        full_rsc = ""
        for raw in rsc_payloads:
            full_rsc += raw.replace('\\"', '"').replace('\\\\', '\\').replace('\\n', '\n').replace('\\/', '/') + "\n"

        # ── Extract initialShareData ──────────────────────────────────────────
        sd_m = _re.search(r'"initialShareData"\s*:\s*(\{[^{}]+\})', full_rsc)
        share_data: dict = {}
        if sd_m:
            try:
                share_data = _json.loads(sd_m.group(1))
            except Exception:
                pass

        # ── Extract initialCloudflareData ────────────────────────────────────
        cf_m = _re.search(r'"initialCloudflareData"\s*:\s*(\{[^{}]+\})', full_rsc)
        cf_data: dict = {}
        if cf_m:
            try:
                cf_data = _json.loads(cf_m.group(1))
            except Exception:
                pass

        if not share_data and not cf_data:
            raise DDLException("dotflix: could not parse file data from RSC payload")

        filename = share_data.get("filename") or "Unknown"
        size = share_data.get("formattedFileSize") or "Unknown"

        # ── Collect all available download links ─────────────────────────────
        links: list[tuple[str, str]] = []

        cf_url = cf_data.get("cloudflareFileUrl")
        cf_locked = cf_data.get("isCloudflareLocked", True)
        if cf_url and not cf_locked:
            links.append(("Cloudflare CDN", cf_url))

        pd_url = share_data.get("pixeldrainLink")
        if pd_url:
            links.append(("Pixeldrain", pd_url))

        vf_url = share_data.get("vikingfileLink")
        if vf_url:
            links.append(("VikingFile", vf_url))

        dp_url = share_data.get("dotplayLink")
        if dp_url:
            links.append(("DotPlay", dp_url))

        if not links:
            raise DDLException("dotflix: no download links found in share data")

        lines = [
            f"▸ <b>Title</b> (<a href=\"{url}\">{url}</a>) ➙ <code>{filename}</code>",
            "",
            f"▸ <b>Size</b> ➙ <code>{size}</code>",
            "",
            "▸ <b>Download Links</b> ➙",
            "",
        ]
        for label, link in links:
            lines.append(f"    • <a href=\"{link}\">{label}</a>")
        return "\n".join(lines)

    try:
        return await _to_thread(_run_sync)
    except DDLException:
        raise
    except Exception as e:
        raise DDLException(f"dotflix: {type(e).__name__} — {e}") from e
