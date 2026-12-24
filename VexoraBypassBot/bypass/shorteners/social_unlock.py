"""
Social Unlock / Sub2Unlock network bypass.

Domains: sub2unlock.com, sub2get.com, mboost.me, unlocknow.net, etc.

Extracts destination from Base64 atob() calls or script variables in the page.
"""
from __future__ import annotations
import base64
import re

from bs4 import BeautifulSoup
from .._ddl_runtime import DDLException, NetworkError, _SHORT_TIMEOUT, http

_SOCIAL_UNLOCK_DOMAINS = {
    "sub2unlock.com", "sub2unlock.net", "sub2unlock.io",
    "sub1s.com", "sub2get.com", "subtolink.com", "subfinal.com",
    "unlocknow.net", "social-unlock.com", "mboost.me",
}


async def social_unlock(url: str) -> str:
    """Bypass sub2unlock / mboost.me social-unlock pages."""
    _UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
    )
    try:
        resp = await http.get(url, headers={"User-Agent": _UA}, timeout=_SHORT_TIMEOUT)
    except NetworkError as e:
        raise DDLException(f"social_unlock: {type(e).__name__}") from e

    if resp.status_code == 404:
        raise DDLException("social_unlock: link not found (404)")

    html = resp.text or ""

    # 1. Base64 atob() calls
    for b64 in re.findall(r'atob\s*\(\s*["\']([A-Za-z0-9+/=]+)["\']\s*\)', html):
        try:
            decoded = base64.b64decode(b64).decode("utf-8", errors="ignore")
            if decoded.startswith("http"):
                return decoded
        except Exception:
            continue

    # 2. Common JS variable names
    patterns = [
        r'["\']?(?:target_url|unlocked_url|targetUrl|destination|final_url)["\']?\s*[:=]\s*["\']'
        r'(https?://[^"\']+)["\']',
        r'var\s+(?:link|url|target|destination)\s*=\s*["\'](https?://[^"\']+)["\']',
        r'window\.location\s*=\s*["\'](https?://[^"\']+)["\']',
    ]
    for pat in patterns:
        m = re.search(pat, html, re.IGNORECASE)
        if m and not any(d in m.group(1) for d in _SOCIAL_UNLOCK_DOMAINS):
            return m.group(1)

    # 3. HTML data attributes
    soup = BeautifulSoup(html, "html.parser")
    for attr in ("data-target", "data-url", "data-link", "data-href"):
        for tag in soup.find_all(attrs={attr: True}):
            val = tag[attr]
            if val.startswith("http"):
                return val
            try:
                dec = base64.b64decode(val).decode("utf-8")
                if dec.startswith("http"):
                    return dec
            except Exception:
                pass

    raise DDLException("social_unlock: could not extract destination URL")
