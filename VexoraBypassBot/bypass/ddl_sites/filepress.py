"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._dlinks_runtime import (
    DDLException,
    NetworkError,
    _LONG_TIMEOUT,
    _SHORT_TIMEOUT,
    _json,
    _re,
    cf,
    http,
    urlparse,
)

async def filepress(url: str) -> str:
    """
    FilePress bypass — httpx for all HTTP calls.
    cfscrape is used only for the initial redirect-follow to get the
    canonical URL (FilePress sites sometimes have CF protection on the
    landing page), then httpx takes over for the API calls.
    """
    # Step 1: resolve the landing URL via cfscrape (handles CF on some instances)
    try:
        r0 = await cf.get(url)
        url = r0.url
    except NetworkError as e:
        raise DDLException(f"FilePress: {type(e).__name__}") from e

    raw = urlparse(url)
    file_id = raw.path.split("/")[-1]
    base = f"{raw.scheme}://{raw.hostname}"

    # Step 2: POST to telegram download API using httpx
    try:
        resp = await http.post(
            f"{base}/api/file/telegram/downlaod/",
            json={"id": file_id},
            headers={"Referer": base, "Content-Type": "application/json"},
            timeout=_LONG_TIMEOUT,
        )
        resp.raise_for_status()
        tg_id = _json.loads(resp.content)
    except (NetworkError, _json.JSONDecodeError) as e:
        raise DDLException(f"FilePress: API call failed — {type(e).__name__}") from e

    tg_url = tg_id.get("data", "") if tg_id.get("data") else ""
    if not tg_url:
        raise DDLException(
            tg_id.get("statusText", "FilePress: no download link returned")
        )

    # Step 3: resolve bot name from JS bundle to build a t.me link
    tg_link = tg_url  # fallback
    try:
        token = tg_url.split("start=")[-1] if "start=" in tg_url else ""
        if token:
            idx_resp = await http.get(base, headers={"Referer": base}, timeout=_SHORT_TIMEOUT)
            js_m = _re.search(r'src="(/assets/index-[^"]+\.js)"', idx_resp.text)
            if js_m:
                js_resp = await http.get(
                    f"{base}{js_m.group(1)}", headers={"Referer": base}, timeout=_SHORT_TIMEOUT
                )
                bot_m = _re.search(r"filepress_[a-zA-Z0-9]+_bot", js_resp.text)
                if bot_m:
                    tg_link = f"https://t.me/{bot_m.group()}/?start={token}"
    except Exception:
        pass  # fallback to tgfiles URL

    return (
        f"┏<b>FilePress:</b> <a href=\"{url}\">Source</a>\n"
        f"┗<b>Telegram:</b> <a href=\"{tg_link}\">Click Here</a>"
    )
