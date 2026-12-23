"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    DDLException,
    NetworkError,
    _SHORT_TIMEOUT,
    _json,
    cf,
    http,
    quote,
)

async def shrdsk(url: str) -> str:
    """
    Uses cfscrape for the initial redirect, then httpx for the API call.
    """
    try:
        r = await cf.get(url)
        short_id = r.url.split("/")[-1]
    except NetworkError as e:
        raise DDLException(f"Shrdsk: {type(e).__name__}") from e

    api = f"https://us-central1-affiliate2apk.cloudfunctions.net/get_data?shortid={short_id}"
    try:
        resp = await http.get(api, timeout=_SHORT_TIMEOUT)
        resp.raise_for_status()
    except NetworkError as e:
        raise DDLException(f"Shrdsk: {type(e).__name__}") from e

    data = _json.loads(resp.content)
    if data.get("type", "").lower() == "upload" and "video_url" in data:
        return quote(data["video_url"], safe=":/")
    raise DDLException("Shrdsk: No Direct Link Found")
