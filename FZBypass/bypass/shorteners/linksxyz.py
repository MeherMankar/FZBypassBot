"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    BeautifulSoup,
    DDLException,
    NetworkError,
    _SHORT_TIMEOUT,
    http,
)

async def linksxyz(url: str) -> str:
    """Uses httpx — plain redirect page."""
    try:
        resp = await http.get(url, timeout=_SHORT_TIMEOUT)
    except NetworkError as e:
        raise DDLException(f"linksxyz: {type(e).__name__}") from e
    soup = BeautifulSoup(resp.text, "html.parser")
    inps = soup.select('div[id="redirect-info"] > a')
    if not inps:
        raise DDLException("linksxyz: no redirect link found")
    return inps[0]["href"]
