"""
try2link.com bypass.

Current format (Dec 2026): Heavy JS obfuscation with base64-encoded destination.
The page contains a variable like:
  var _0x1a2b = 'aHR0cHM6Ly9...';
  ... atob(_0x1a2b) ...
Where the base64 value decodes to the destination URL.

Uses curl_cffi Chrome136 impersonation to fetch the page (wreq/httpx
get a different response that may not contain the base64 string).
"""
from __future__ import annotations
import asyncio
import base64
import re as _re_mod

from .._ddl_runtime import DDLException


def _run_sync(url: str) -> str:
    from curl_cffi.requests import Session

    _UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
    )

    c = Session()
    r = c.get(
        url,
        impersonate="chrome136",
        headers={"User-Agent": _UA, "Referer": "https://hightrip.net/"},
        timeout=20,
    )
    html = r.text or ""

    if r.status_code != 200:
        raise DDLException(f"try2link: HTTP {r.status_code}")

    # Find all quoted strings that look like base64 (≥ 30 chars)
    # and try to decode them as UTF-8 URLs
    for m in _re_mod.finditer(r"['\"]([A-Za-z0-9+/]{30,}={0,2})['\"]", html):
        b64 = m.group(1)
        try:
            decoded = base64.b64decode(b64).decode("utf-8", errors="strict")
            if decoded.startswith("http") and " " not in decoded and len(decoded) > 15:
                return decoded.strip()
        except Exception:
            continue

    # Fallback: standard go-link form
    from bs4 import BeautifulSoup
    import json, time
    soup = BeautifulSoup(html, "html.parser")
    form = soup.find(id="go-link")
    if form:
        inputs = {
            inp.get("name"): inp.get("value", "")
            for inp in form.find_all("input")
            if inp.get("name")
        }
        cnt_m = _re_mod.search(r'"counter_value"\s*:\s*(\d+)', html)
        time.sleep(min(int(cnt_m.group(1)) if cnt_m else 7, 10))

        r2 = c.post(
            "https://try2link.com/links/go",
            data=inputs,
            impersonate="chrome136",
            headers={
                "X-Requested-With": "XMLHttpRequest",
                "Referer": url,
            },
            timeout=20,
        )
        try:
            result = r2.json()
            if result.get("url"):
                return result["url"]
        except Exception:
            pass

    raise DDLException("try2link: could not extract destination URL from page")


async def try2link(url: str) -> str:
    """Bypass try2link.com via curl_cffi + base64 atob extraction."""
    try:
        return await asyncio.to_thread(_run_sync, url)
    except DDLException:
        raise
    except Exception as e:
        raise DDLException(f"try2link: {type(e).__name__} — {e}") from e
