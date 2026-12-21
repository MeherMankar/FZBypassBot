"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    BeautifulSoup,
    DDLException,
    NetworkError,
    _SHORT_TIMEOUT,
    http,
)

async def thinfi(url: str) -> str:
    """Uses httpx — plain HTML redirect page."""
    try:
        resp = await http.get(url, timeout=_SHORT_TIMEOUT)
        resp.raise_for_status()
    except NetworkError as e:
        raise DDLException(f"thinfi: {type(e).__name__}") from e
    soup = BeautifulSoup(resp.content, "html.parser")
    try:
        return soup.p.a.get("href")
    except (AttributeError, TypeError):
        raise DDLException("thinfi: link element not found")
