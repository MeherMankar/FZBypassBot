"""
try2link.com bypass.

The page serves a heavily obfuscated JS that calls:
  atob('<base64_url>')
to get the destination. We extract and decode the base64 string directly.

Also handles the standard AdLinkFly /links/go flow for pages that still
use the old go-link form.
"""
from __future__ import annotations
import base64
import re

from .._ddl_runtime import (
    BeautifulSoup,
    DDLException,
    NetworkError,
    _SHORT_TIMEOUT,
    _re,
    asleep,
    http,
)


async def try2link(url: str) -> str:
    """Bypass try2link.com via base64 atob() decode or go-link form."""
    _UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
    )
    try:
        resp = await http.get(
            url,
            headers={"User-Agent": _UA, "Referer": "https://hightrip.net/"},
            timeout=_SHORT_TIMEOUT,
        )
    except NetworkError as e:
        raise DDLException(f"try2link: {type(e).__name__}") from e

    html = resp.text or ""

    # Strategy 1: atob() base64 decode — new obfuscated JS format
    # Pattern: var _0x1a2b='aHR0cHM6...' followed by atob usage
    for m in _re.finditer(r"['\"]([A-Za-z0-9+/]{30,}={0,2})['\"]", html):
        b64 = m.group(1)
        try:
            decoded = base64.b64decode(b64).decode("utf-8", errors="strict")
            if decoded.startswith("http") and " " not in decoded and len(decoded) > 10:
                return decoded.strip()
        except Exception:
            continue

    # Strategy 2: standard go-link form (old try2link)
    soup = BeautifulSoup(html, "html.parser")
    form = soup.find(id="go-link")
    if form:
        inputs = form.find_all("input")
        data = {inp.get("name"): inp.get("value", "") for inp in inputs if inp.get("name")}

        counter_m = _re.search(r'"counter_value"\s*:\s*(\d+)', html)
        wait = min(int(counter_m.group(1)) if counter_m else 7, 10)
        await asleep(wait)

        r2 = await http.post(
            "https://try2link.com/links/go",
            data=data,
            headers={
                "X-Requested-With": "XMLHttpRequest",
                "Referer": url,
                "User-Agent": _UA,
            },
            timeout=_SHORT_TIMEOUT,
        )
        try:
            result = r2.json() if hasattr(r2, "json") else __import__("json").loads(r2.text)
            if result.get("url"):
                return result["url"]
        except Exception:
            pass

    raise DDLException(f"try2link: could not extract destination URL from page")
