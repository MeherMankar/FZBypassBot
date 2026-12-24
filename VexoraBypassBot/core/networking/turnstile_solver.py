"""
Local Cloudflare Turnstile solver — uses cfsolve-python (PyO3 Rust bindings).

Package:  pip install cfsolve-python
Wheels:   Linux x86_64 only (manylinux_2_28, CPython 3.10–3.13)
GitHub:   https://github.com/chris124567/cfsolve

cfsolve-python performs a full native reverse-engineered HTTP solve:
  proof-of-work + fingerprint bundle — no browser, no external API.

API (confirmed v0.1.5)
-----------------------
    browser = Browser.impersonate("safari-26-ios")  # or "chrome-149-linux"
    token   = await browser.solve_turnstile(
                  url,                    # page URL containing the widget
                  widget=Widget(sitekey), # explicit sitekey (blank-page mode)
                  options=Options(proxy)  # optional proxy
              )
    # token is a string like "0.ABC123..."

Availability
------------
cfsolve-python has no Windows wheel — only Linux x86_64 (manylinux_2_28).
On Windows (dev machine) this module raises DDLException immediately so
callers fall back to Peak.fo.  On Linux (Render/Docker/WSL) it works
natively with no extra setup.
"""
from __future__ import annotations

import asyncio
import time
from typing import Optional

from VexoraBypassBot.core.exceptions import DDLException

_TAG = "[turnstile_solver]"


def _cfsolve_available() -> bool:
    try:
        import cfsolve  # noqa: F401
        return True
    except ImportError:
        return False


async def solve_turnstile_local(
    sitekey: str,
    page_url: str,
    proxy: Optional[str] = None,
    timeout: float = 60.0,
) -> str:
    """
    Solve a Cloudflare Turnstile widget locally using cfsolve-python.

    Args:
        sitekey:  The widget's data-sitekey value (e.g. "0x4AAAAAAAxxxxxxx")
        page_url: The URL of the page containing the widget
        proxy:    Optional proxy URL ("http://user:pass@host:port")
        timeout:  Max seconds to wait (default 60s)

    Returns:
        A valid Turnstile token string (cf-turnstile-response)

    Raises:
        DDLException on failure or if cfsolve-python is not available
    """
    from VexoraBypassBot import LOGGER

    if not _cfsolve_available():
        LOGGER.debug(
            f"{_TAG} cfsolve-python not available on this platform "
            "(Linux x86_64 only) — caller should fall back to Peak.fo"
        )
        raise DDLException(
            "cfsolve-python is not installed or has no wheel for this platform "
            "(Linux x86_64 only). Install with: pip install cfsolve-python"
        )

    from cfsolve import Browser, Options, Widget

    proxy_display = proxy.split("@")[-1] if proxy else "none"
    LOGGER.info(
        f"{_TAG} starting local solve — "
        f"sitekey={sitekey[:24]}… url={page_url} proxy={proxy_display}"
    )

    start = time.monotonic()

    async def _solve() -> str:
        # Safari iOS profile passes more Turnstile checks than Chrome on most DDL sites
        LOGGER.debug(f"{_TAG} using Browser profile=safari-26-ios")
        browser = Browser.impersonate("safari-26-ios")
        opts = Options(proxy=proxy) if proxy else Options()

        # Blank-page mode: inject widget with known sitekey — fastest and most reliable
        widget = Widget(sitekey=sitekey)
        LOGGER.debug(f"{_TAG} calling solve_turnstile (blank-page mode, sitekey={sitekey[:24]}…)")
        result = await browser.solve_turnstile(page_url, widget=widget, options=opts)

        # result is either a str token directly or an Outcome object
        if isinstance(result, str):
            token = result
        else:
            token = getattr(result, "token", None) or getattr(result, "clearance", None)

        if not token:
            raise DDLException(
                f"cfsolve-python: solve_turnstile returned empty result: {result!r}"
            )
        return token

    try:
        token = await asyncio.wait_for(_solve(), timeout=timeout)
        elapsed = time.monotonic() - start
        LOGGER.info(
            f"{_TAG} solved in {elapsed:.1f}s — "
            f"token={token[:20]}… ({len(token)} chars)"
        )
        return token

    except asyncio.TimeoutError as e:
        elapsed = time.monotonic() - start
        LOGGER.warning(
            f"{_TAG} timed out after {elapsed:.1f}s "
            f"(limit {timeout}s) for {page_url}"
        )
        raise DDLException(
            f"cfsolve-python: timed out after {timeout}s solving {page_url}"
        ) from e

    except DDLException:
        raise

    except Exception as e:
        elapsed = time.monotonic() - start
        LOGGER.warning(
            f"{_TAG} failed after {elapsed:.1f}s — "
            f"{type(e).__name__}: {e}"
        )
        raise DDLException(f"cfsolve-python: {type(e).__name__} — {e}") from e
