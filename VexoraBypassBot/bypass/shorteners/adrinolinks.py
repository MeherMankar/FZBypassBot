"""
Adrinolinks bypass — adrinolinks.in / adrinolinks.com

Flow (confirmed Dec 2026):
  1. adrinolinks.in/<code> → redirects to adrinolinks.com/<code>
  2. adrinolinks.com/<code> → JS shows "Opening Link in Chrome" page,
     redirects to: https://adrino.carrnissan.com/safe.php?link=<code>
  3. carrnissan.com page → JS location.href redirect to final AdLinkFly URL
  4. Final AdLinkFly URL → standard go-link form → destination

We follow the chain using curl_cffi Chrome impersonation and extract the
final go-link form URL from carrnissan's page JS.
"""
from __future__ import annotations
import re

from .._ddl_runtime import (
    DDLException,
    NetworkError,
    _SHORT_TIMEOUT,
    _re,
    http,
)


async def adrinolinks(url: str) -> str:
    """Bypass adrinolinks.in / adrinolinks.com."""
    from .._dlinks_runtime import _DESKTOP_UA

    # Step 1: Fetch the adrinolinks.com page to get carrnissan URL
    try:
        r1 = await http.get(
            url,
            headers={"User-Agent": _DESKTOP_UA, "Referer": "https://wikitraveltips.com/"},
            timeout=_SHORT_TIMEOUT,
        )
    except NetworkError as e:
        raise DDLException(f"adrinolinks: {type(e).__name__}") from e

    html1 = r1.text or ""
    final_url1 = str(getattr(r1, "url", url))

    # Find the carrnissan.com URL in the page JS
    carrnissan_m = _re.search(
        r'(https://adrino\.carrnissan\.com/safe\.php\?link=[A-Za-z0-9_-]+)',
        html1,
    )
    # Also check for intent URL pattern: intent://adrino.carrnissan.com/safe.php?link=CODE#Intent
    if not carrnissan_m:
        intent_m = _re.search(
            r'intent://adrino\.carrnissan\.com/(safe\.php\?link=[A-Za-z0-9_-]+)',
            html1,
        )
        if intent_m:
            carrnissan_url = f"https://adrino.carrnissan.com/{intent_m.group(1)}"
        else:
            raise DDLException("adrinolinks: could not find carrnissan.com URL in page")
    else:
        carrnissan_url = carrnissan_m.group(1)

    # Step 2: Fetch carrnissan.com to get the final AdLinkFly redirect URL
    try:
        r2 = await http.get(
            carrnissan_url,
            headers={"User-Agent": _DESKTOP_UA, "Referer": final_url1},
            timeout=_SHORT_TIMEOUT,
        )
    except NetworkError as e:
        raise DDLException(f"adrinolinks: carrnissan fetch failed — {type(e).__name__}") from e

    html2 = r2.text or ""

    # Extract JS redirect target: location.href = "https://..."
    for pat in (
        r"""window\.location(?:\.href)?\s*=\s*["']([^"']{15,})["']""",
        r"""location\.replace\s*\(\s*["']([^"']{15,})["']\s*\)""",
        r'href="(https?://[^"]+links/go[^"]*)"',
        r'href="(https?://(?!adrino)[^"]{15,})"',
    ):
        m = _re.search(pat, html2, _re.IGNORECASE)
        if m:
            dest = m.group(1).strip()
            if dest.startswith("http") and "carrnissan" not in dest:
                # Step 3: If this is an AdLinkFly page, follow to it
                # Otherwise return directly
                if any(x in dest for x in ["/links/go", "adrinolinks"]):
                    continue
                # It's an intermediate AdLinkFly URL — use transcript
                from .._ddl_runtime import transcript
                parsed_dest = __import__("urllib.parse", fromlist=["urlparse"]).urlparse(dest)
                adfly_domain = f"{parsed_dest.scheme}://{parsed_dest.netloc}"
                return await transcript(dest, adfly_domain, carrnissan_url, 5)

    raise DDLException(
        f"adrinolinks: could not extract final redirect from carrnissan page "
        f"(html length={len(html2)})"
    )
