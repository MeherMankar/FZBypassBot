"""
TMBCloud — tmbcloud.lol download page bypass.

URL pattern:  https://tmbcloud.lol/download/<code>
              https://tmbcloud.lol/links/<hash>

Flow (confirmed Dec 2026)
--------------------------
1. GET /download/<code> → redirects to /links/<hash>
2. Page has a Cloudflare Turnstile widget gating the download mirrors
3. POST /step2.php  { slug: <hash>, "cf-turnstile-response": <token> }
   → { "success": true, "verified": true } or error
4. POST /gen-link.php  { slug: <hash>, type: "hwmcloud"|"gdrive"|"telegram" }
   → { "url": "https://..." }  for each mirror type
5. Return all found links as HTML output

Turnstile solving: uses cfsolve-python (Linux) or Peak.fo fallback.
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

# Mirror types to try in order of preference
_MIRROR_TYPES = ["hwmcloud", "gdrive", "telegram", "r2", "mega"]


async def tmbcloud(url: str) -> str:
    """Bypass tmbcloud.lol Turnstile gate and collect all download mirrors."""
    from VexoraBypassBot import Config, LOGGER

    _UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
    )

    # ── Step 1: GET the page, follow redirect to /links/<hash> ───────────
    try:
        r1 = await http.get(url, headers={"User-Agent": _UA}, timeout=_SHORT_TIMEOUT)
    except NetworkError as e:
        raise DDLException(f"tmbcloud: page fetch failed — {type(e).__name__}") from e

    html = r1.text or ""
    final_url = str(getattr(r1, "url", url))

    # Extract slug from /links/<hash>
    slug_m = _re.search(r"/links/([a-f0-9]{8,})", final_url)
    if not slug_m:
        # May still be in /download/<code> form — try extracting from HTML
        slug_m = _re.search(r"/links/([a-f0-9]{8,})", html)
    if not slug_m:
        raise DDLException(f"tmbcloud: could not extract page slug from {final_url}")

    slug = slug_m.group(1)
    LOGGER.info(f"[tmbcloud] slug={slug} url={final_url}")

    # ── Step 2: Extract Turnstile sitekey and solve ───────────────────────
    sitekey: str | None = None
    for pat in (
        r'data-sitekey=["\']([^"\']+)["\']',
        r'sitekey["\']?\s*[:=]\s*["\']([^"\']{20,})["\']',
    ):
        m = _re.search(pat, html, _re.IGNORECASE)
        if m:
            sitekey = m.group(1)
            break

    ts_token: str | None = None
    if sitekey:
        proxy = Config.next_proxy()
        LOGGER.info(f"[tmbcloud] solving Turnstile sitekey={sitekey[:20]}…")
        try:
            from VexoraBypassBot.core.networking.turnstile_solver import solve_turnstile_local
            ts_token = await solve_turnstile_local(
                sitekey=sitekey,
                page_url=final_url,
                proxy=proxy,
                timeout=60.0,
            )
            LOGGER.info(f"[tmbcloud] Turnstile solved: {ts_token[:20]}…")
        except DDLException as local_err:
            LOGGER.warning(f"[tmbcloud] local Turnstile solver failed: {local_err}")
            # Peak.fo fallback
            if Config.PEAK_API_KEY:
                try:
                    import requests as _req
                    peak = _req.post(
                        "https://api.peak.fo/solve",
                        headers={"X-API-Key": Config.PEAK_API_KEY},
                        json={"task_type": "TurnstileTaskProxyLess", "url": final_url, "sitekey": sitekey},
                        timeout=90,
                    )
                    peak_data = peak.json()
                    if peak_data.get("success"):
                        ts_token = (peak_data.get("data") or {}).get("token")
                        LOGGER.info(f"[tmbcloud] Peak Turnstile solved")
                except Exception as peak_err:
                    LOGGER.warning(f"[tmbcloud] Peak fallback failed: {peak_err}")

    # ── Step 3: POST /step2.php to verify Turnstile ───────────────────────
    base = "https://tmbcloud.lol"
    step2_data: dict = {"slug": slug}
    if ts_token:
        step2_data["cf-turnstile-response"] = ts_token

    try:
        r2 = await http.post(
            f"{base}/step2.php",
            json=step2_data,
            headers={
                "User-Agent": _UA,
                "Referer": final_url,
                "X-Requested-With": "XMLHttpRequest",
                "Content-Type": "application/json",
            },
            timeout=_SHORT_TIMEOUT,
        )
    except NetworkError as e:
        raise DDLException(f"tmbcloud: step2 failed — {type(e).__name__}") from e

    step2_text = r2.text or ""
    LOGGER.info(f"[tmbcloud] step2 response: {step2_text[:100]}")

    # Check if step2 succeeded
    if '"success"' not in step2_text and r2.status_code not in (200, 204):
        raise DDLException(f"tmbcloud: step2 rejected — {step2_text[:150]}")

    # ── Step 4: POST /gen-link.php for each mirror type ───────────────────
    links: list[tuple[str, str]] = []  # (type, url)

    async def _get_mirror(mirror_type: str) -> None:
        try:
            r3 = await http.post(
                f"{base}/gen-link.php",
                json={"slug": slug, "type": mirror_type},
                headers={
                    "User-Agent": _UA,
                    "Referer": final_url,
                    "X-Requested-With": "XMLHttpRequest",
                    "Content-Type": "application/json",
                },
                timeout=_SHORT_TIMEOUT,
            )
            if r3.status_code == 200:
                text = r3.text or ""
                url_m = _re.search(r'"url"\s*:\s*"([^"]+)"', text)
                if url_m:
                    link_url = url_m.group(1).replace("\\/", "/")
                    if link_url.startswith("http"):
                        links.append((mirror_type, link_url))
                        LOGGER.info(f"[tmbcloud] mirror {mirror_type}: {link_url[:60]}")
        except Exception as e:
            LOGGER.debug(f"[tmbcloud] mirror {mirror_type} failed: {e}")

    await asyncio.gather(*[_get_mirror(t) for t in _MIRROR_TYPES])

    if not links:
        raise DDLException(
            "tmbcloud: no download mirrors returned from gen-link.php "
            f"(step2 response: {step2_text[:100]})"
        )

    # ── Step 5: Format as HTML output (same style as other scrapers) ──────
    # Extract filename from page title or meta
    title_m = _re.search(r'<title>([^<]+)</title>', html, _re.IGNORECASE)
    filename = title_m.group(1).replace(" - TMBCloud", "").strip() if title_m else "TMBCloud File"

    out = [f"<b>🎬 {filename}</b>", "", "<b>Download Links</b>"]
    for mirror_type, link_url in links:
        label = mirror_type.replace("hwmcloud", "HWMCloud").replace("gdrive", "Google Drive").replace("telegram", "Telegram")
        out.append(f'\n<b>{label}</b>\n<a href="{link_url}">Download</a>')

    return "\n".join(out)
