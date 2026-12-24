"""
PDisk — pdisk.pro / pdisk.in video hosting bypass.

The page embeds the direct video URL in an HTML comment:
  <!-- https://cdn.pdisk.pro/... -->

Falls back to parsing a <video><source src="..."> tag.
"""
from __future__ import annotations
import re

from .._ddl_runtime import DDLException, NetworkError, _SHORT_TIMEOUT, http


async def pdisk(url: str) -> str:
    """Extract direct video URL from pdisk.pro page."""
    _UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
    )
    try:
        resp = await http.get(url, headers={"User-Agent": _UA}, timeout=_SHORT_TIMEOUT)
    except NetworkError as e:
        raise DDLException(f"pdisk: {type(e).__name__}") from e

    html = resp.text or ""

    # Strategy 1: direct URL in HTML comment  <!-- https://... -->
    m = re.search(r"<!--\s*(https?://[^\s>]+)\s*-->", html)
    if m:
        return m.group(1)

    # Strategy 2: <video><source src="...">
    m2 = re.search(r'<source[^>]+src=["\']([^"\']+)["\']', html, re.IGNORECASE)
    if m2:
        return m2.group(1)

    # Strategy 3: <video src="...">
    m3 = re.search(r'<video[^>]+src=["\']([^"\']+)["\']', html, re.IGNORECASE)
    if m3:
        return m3.group(1)

    raise DDLException("pdisk: could not extract video URL from page")
