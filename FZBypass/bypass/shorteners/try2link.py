"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    DDLException,
)

async def try2link(url: str) -> str:
    """
    try2link.com — now a pure-JS SPA (React), not bypassable via HTTP.
    Raises DDLException with a clear message.
    """
    raise DDLException(
        "try2link: domain is dead — try2link.com is now a parked 'for sale' page"
    )
