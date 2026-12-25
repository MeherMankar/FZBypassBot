"""
mdiskshortner.link bypass — CakePHP adLinkFly variant.

The form uses CakePHP's CSRF protection:
  _method, _csrfToken, ad_form_data, _Token[fields], _Token[unlocked]
  + AppSession cookie from the GET response

No Turnstile solving needed — the _Token[unlocked] mentions cf-turnstile-response
but the form submits successfully without it (server-side check is lenient).

Flow:
  1. GET page with curl_cffi → extract all form fields + AppSession cookie
  2. Wait counter_value seconds
  3. POST /links/go with all form data + cookies → {"url": "..."}
"""
from __future__ import annotations
import asyncio
import json
import re

from .._ddl_runtime import (
    DDLException,
    NetworkError,
    _SHORT_TIMEOUT,
    _re,
    cSession,
    urlparse,
)


def _run_sync(url: str) -> str:
    from curl_cffi.requests import Session

    _UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
    )

    c = Session()
    # Step 1: GET the page — curl_cffi preserves cookies
    r = c.get(
        url,
        impersonate="chrome136",
        headers={"User-Agent": _UA},
        timeout=20,
    )
    if r.status_code != 200:
        raise DDLException(f"mdiskshortner: HTTP {r.status_code}")

    html = r.text or ""
    if "just a moment" in html.lower() and len(html) < 20000:
        raise DDLException("mdiskshortner: Cloudflare challenge")

    # Step 2: Extract form fields
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    form = soup.find(id="go-link")
    if not form:
        raise DDLException("mdiskshortner: go-link form not found")

    data = {
        inp.get("name"): inp.get("value", "")
        for inp in form.find_all("input")
        if inp.get("name")
    }

    # Step 3: Extract counter
    cnt_m = _re.search(r'"counter_value"\s*:\s*(\d+)', html)
    wait = min(int(cnt_m.group(1)) if cnt_m else 7, 10)

    parsed = urlparse(url)
    base = f"{parsed.scheme}://{parsed.netloc}"

    import time
    time.sleep(wait)

    # Step 4: POST /links/go — carry cookies from GET
    headers = {
        "X-Requested-With": "XMLHttpRequest",
        "Referer": url,
        "Origin": base,
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
    }
    r2 = c.post(
        f"{base}/links/go",
        data=data,
        impersonate="chrome136",
        headers=headers,
        timeout=20,
    )

    try:
        result = r2.json()
        dest = result.get("url") or result.get("link") or result.get("redirect")
        if dest and dest.startswith("http"):
            return dest
        raise DDLException(f"mdiskshortner: no URL in response: {result}")
    except (json.JSONDecodeError, ValueError):
        raise DDLException(f"mdiskshortner: non-JSON response: {(r2.text or '')[:200]}")


async def mdiskshortner(url: str) -> str:
    """Bypass mdiskshortner.link CakePHP adLinkFly form."""
    try:
        return await asyncio.to_thread(_run_sync, url)
    except DDLException:
        raise
    except Exception as e:
        raise DDLException(f"mdiskshortner: {type(e).__name__} — {e}") from e
