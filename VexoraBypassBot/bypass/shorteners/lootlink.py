"""
LootLink / LootLinks / LootDest network bypass.

Domains: loot-link.com, lootlinks.com, lootdest.com, linksloot.com, etc.

Extracts destination from Base64 atob() calls or target_url script variables.
"""
from __future__ import annotations
import base64
import re

from .._ddl_runtime import DDLException, NetworkError, _SHORT_TIMEOUT, http

_LOOTLINK_DOMAINS = {
    "loot-link.com", "loot-links.com", "lootlinks.com", "lootlink.com",
    "lootdest.com", "links-loot.com", "linksloot.com",
    "loot-link.co", "loot-links.co", "lootlinks.co", "lootlink.co",
    "lootdest.co", "links-loot.co", "linksloot.co",
}


async def lootlink(url: str) -> str:
    """Bypass loot-link.com / lootlinks.com network."""
    _UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
    )
    try:
        resp = await http.get(url, headers={"User-Agent": _UA}, timeout=_SHORT_TIMEOUT)
    except NetworkError as e:
        raise DDLException(f"lootlink: {type(e).__name__}") from e

    if resp.status_code == 404:
        raise DDLException("lootlink: link not found (404)")

    html = resp.text or ""

    # 1. Base64 atob() calls
    for b64 in re.findall(r'atob\s*\(\s*["\']([A-Za-z0-9+/=]+)["\']\s*\)', html):
        try:
            decoded = base64.b64decode(b64).decode("utf-8", errors="ignore")
            if decoded.startswith("http") and not any(d in decoded for d in _LOOTLINK_DOMAINS):
                return decoded
        except Exception:
            continue

    # 2. target/destination variables
    m = re.search(
        r'["\']?(?:target_url|unlocked_url|target|destination)["\']?\s*[:=]\s*'
        r'["\'](https?://[^"\']+)["\']',
        html, re.IGNORECASE,
    )
    if m and not any(d in m.group(1) for d in _LOOTLINK_DOMAINS):
        return m.group(1)

    raise DDLException("lootlink: could not extract destination URL (may require task completion)")
