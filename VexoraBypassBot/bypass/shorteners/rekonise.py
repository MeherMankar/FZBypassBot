"""
Rekonise — rekonise.com / rkns.link social-unlock bypass.

Uses their public REST API: GET /api/social-unlocks/<slug> → { url: "..." }
No JS execution required.
"""
from __future__ import annotations
import re
from urllib.parse import urlparse

from .._ddl_runtime import DDLException, NetworkError, _SHORT_TIMEOUT, http


async def rekonise(url: str) -> str:
    """Bypass rekonise.com and rkns.link via public REST API."""
    parsed = urlparse(url)
    slug = parsed.path.strip("/").split("/")[0]
    if not slug:
        raise DDLException("rekonise: could not extract slug from URL")

    api_url = f"https://api.rekonise.com/social-unlocks/{slug}"
    _UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
    )
    try:
        resp = await http.get(api_url, headers={"User-Agent": _UA}, timeout=_SHORT_TIMEOUT)
    except NetworkError as e:
        raise DDLException(f"rekonise: {type(e).__name__}") from e

    if resp.status_code == 404:
        raise DDLException("rekonise: link not found (404)")

    try:
        data = resp.json() if hasattr(resp, "json") else __import__("json").loads(resp.text or "{}")
        target = data.get("url") or data.get("destination") or data.get("link")
        if target and target.startswith("http"):
            return target
    except Exception as e:
        raise DDLException(f"rekonise: failed to parse API response — {e}") from e

    raise DDLException("rekonise: API did not return a valid destination URL")
