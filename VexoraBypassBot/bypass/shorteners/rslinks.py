"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    DDLException,
    NetworkError,
    _SHORT_TIMEOUT,
    http,
)

async def rslinks(url: str) -> str:
    """Uses httpx with allow_redirects=False to read Location header."""
    try:
        resp = await http.get(
            url,
            follow_redirects=False,
            timeout=_SHORT_TIMEOUT,
        )
    except NetworkError as e:
        raise DDLException(f"rslinks: {type(e).__name__}") from e
    location = resp.headers.get("location", "")
    if not location:
        raise DDLException("rslinks: no Location header in response")
    code = location.split("ms9")[-1]
    return f"http://techyproio.blogspot.com/p/short.html?{code}=="
