"""
Generic shortener API pattern decoders — no HTTP request needed.

Two URL patterns used by many Indian shorteners that embed the destination
directly in the URL parameters:

Pattern 1 — Full Page API:
  https://<domain>/full?api=<key>&url=<base64_encoded_destination>&type=1
  → base64 decode the url= parameter

Pattern 2 — Quick Link API:
  https://<domain>/st?api=<key>&url=<encoded_destination>
  → URL-decode the url= parameter

These cover dozens of sites that share the same AdLinkFly fork with API mode.
"""
from __future__ import annotations

import base64
import re
from urllib.parse import unquote

from .._ddl_runtime import DDLException


def decode_fpage_api(url: str) -> str | None:
    """
    Decode a /full?api=...&url=<base64> shortener URL.
    Returns the destination URL or None if pattern doesn't match.
    """
    m = re.match(
        r"https?://[\w.\-]+/full\?api=([^&]+)&url=([^&]+)(?:&type=(\d+))?",
        url,
        re.IGNORECASE,
    )
    if not m:
        return None
    try:
        return base64.b64decode(m.group(2)).decode("utf-8")
    except Exception:
        return None


def decode_quick_api(url: str) -> str | None:
    """
    Decode a /st?api=...&url=<encoded> shortener URL.
    Returns the destination URL or None if pattern doesn't match.
    """
    m = re.match(
        r"https?://[\w.\-]+/st\?api=([^&]+)&url=([^&\s]+)",
        url,
        re.IGNORECASE,
    )
    if not m:
        return None
    return unquote(m.group(2))


async def shortner_api(url: str) -> str:
    """
    Bypass shortener API URLs that embed the destination in the URL parameters.
    Tries both /full?api= and /st?api= patterns.
    """
    result = decode_fpage_api(url) or decode_quick_api(url)
    if result and result.startswith("http"):
        return result
    raise DDLException(
        f"shortner_api: URL does not match known API patterns: {url[:100]}"
    )
