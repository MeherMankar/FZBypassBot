"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    DDLException,
    NetworkError,
    _SHORT_TIMEOUT,
    http,
)

async def buzzheavier(url: str) -> str:
    """Resolve a Buzzheavier file page through its redirect endpoint."""
    download_url = url.rstrip("/") + "/download"
    try:
        resp = await http.get(
            download_url,
            follow_redirects=False,
            timeout=_SHORT_TIMEOUT,
        )
    except NetworkError as e:
        raise DDLException(f"Buzzheavier: {type(e).__name__}") from e

    destination = (
        resp.headers.get("Hx-Redirect")
        or resp.headers.get("hx-redirect")
        or resp.headers.get("Location")
        or resp.headers.get("location")
    )
    if not destination:
        raise DDLException("Buzzheavier: no download redirect found")
    return destination
