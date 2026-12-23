"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    DDLException,
    NetworkError,
    cf,
)

async def shorter(url: str) -> str:
    """
    Uses cfscrape — generic redirect follower; target sites vary wildly
    and often need browser-like headers that cfscrape provides.
    """
    try:
        resp = await cf.get(url, allow_redirects=False)
    except NetworkError as e:
        raise DDLException(f"shorter: {type(e).__name__}") from e
    location = resp.headers.get("Location") or resp.headers.get("location")
    if not location:
        raise DDLException("shorter: no Location header in response")
    return location
