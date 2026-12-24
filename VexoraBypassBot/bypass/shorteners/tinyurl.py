"""
TinyURL resolver — tinyurl.com/<code>

Flow (confirmed Dec 2026)
--------------------------
TinyURL redirects to a preview page (307) but exposes the final destination
in the custom `x-tinyurl-target` response header on the initial redirect.

GET https://tinyurl.com/<code>
  → 307 to https://tinyurl.com/preview/download/<code>
  → Headers include:
      x-tinyurl-target: https://<cdn-url>
      x-tinyurl-redirect-type: preview | direct

We read `x-tinyurl-target` directly — no browser needed.
If the header is absent (private/expired links), we fall back to
following the redirect chain.
"""
from __future__ import annotations

from .._ddl_runtime import (
    DDLException,
    NetworkError,
    _SHORT_TIMEOUT,
    http,
    urlparse,
)


async def tinyurl(url: str) -> str:
    """
    Resolve a TinyURL short link to its final destination URL.

    Reads the `x-tinyurl-target` response header from the initial 307
    redirect — no page rendering or JS execution required.
    """
    # Normalise: accept both https://tinyurl.com/<code> and bare codes
    parsed = urlparse(url)
    if not parsed.hostname:
        url = f"https://tinyurl.com/{url.strip('/')}"

    _UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
    )

    try:
        # Fetch without following redirects so we can read the 307 headers
        resp = await http.get(
            url,
            headers={"User-Agent": _UA},
            timeout=_SHORT_TIMEOUT,
            follow_redirects=False,
        )
    except NetworkError as e:
        raise DDLException(f"TinyURL: {type(e).__name__}") from e

    # Strategy 1: read x-tinyurl-target header (fastest, most reliable)
    target = resp.headers.get("x-tinyurl-target") or resp.headers.get("X-TinyURL-Target")
    if target and target.startswith("http"):
        return target.strip()

    # Strategy 2: follow Location header chain
    location = resp.headers.get("location") or resp.headers.get("Location")
    if location and location.startswith("http") and "tinyurl.com" not in location:
        return location.strip()

    if not location:
        raise DDLException(f"TinyURL: no redirect location in HTTP {resp.status_code} response")

    # Strategy 3: follow redirect to preview page and extract from final URL
    # (some TinyURL links redirect directly without a preview)
    try:
        resp2 = await http.get(
            location,
            headers={"User-Agent": _UA},
            timeout=_SHORT_TIMEOUT,
            follow_redirects=True,
        )
    except NetworkError as e:
        raise DDLException(f"TinyURL: redirect follow failed — {type(e).__name__}") from e

    # Check if we landed on a non-tinyurl domain (direct redirect)
    final_url = str(resp2.url) if hasattr(resp2, "url") else location
    if final_url and "tinyurl.com" not in final_url:
        return final_url.strip()

    raise DDLException(
        "TinyURL: could not resolve destination URL — "
        "link may be private, expired, or requires preview page interaction"
    )
