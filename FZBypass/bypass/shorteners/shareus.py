"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    DDLException,
    NetworkError,
    _MOBILE_UA,
    _SHORT_TIMEOUT,
    _json,
    http,
)

async def shareus(url: str) -> str:
    """Uses httpx — JSON API, no Cloudflare."""
    DOMAIN = "https://api.shrslink.xyz"
    code = url.split("/")[-1]
    ua = _MOBILE_UA
    try:
        r1 = await http.get(
            f"{DOMAIN}/v?shortid={code}&initial=true&referrer=",
            headers={"User-Agent": ua, "Origin": "https://shareus.io"},
            timeout=_SHORT_TIMEOUT,
        )
        r1.raise_for_status()
        sid = _json.loads(r1.content).get("sid")
    except (NetworkError, KeyError, _json.JSONDecodeError) as e:
        raise DDLException(f"shareus: {type(e).__name__}") from e
    if not sid:
        raise DDLException("shareus: ID Error")
    try:
        r2 = await http.get(
            f"{DOMAIN}/get_link?sid={sid}",
            headers={"User-Agent": ua, "Origin": "https://shareus.io"},
            timeout=_SHORT_TIMEOUT,
        )
        r2.raise_for_status()
        return _json.loads(r2.content)["link_info"]["destination"]
    except (NetworkError, KeyError, _json.JSONDecodeError) as e:
        raise DDLException(f"shareus: Link Extraction Failed — {e}") from e
