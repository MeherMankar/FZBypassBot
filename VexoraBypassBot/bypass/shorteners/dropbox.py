"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

async def dropbox(url: str) -> str:
    """Pure string transformation — no network call."""
    return (
        url.replace("www.", "")
        .replace("dropbox.com", "dl.dropboxusercontent.com")
        .replace("?dl=0", "")
    )
