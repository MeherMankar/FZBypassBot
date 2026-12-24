"""
Local Cloudflare Turnstile solver — uses cfsolve-python (PyO3 Rust bindings).

Package:  pip install cfsolve-python
Wheels:   Linux x86_64 only (manylinux_2_28, CPython 3.10–3.13)
GitHub:   https://github.com/chris124567/cfsolve

cfsolve-python performs a full native reverse-engineered HTTP solve:
  proof-of-work + fingerprint bundle — no browser, no external API.

Usage
------
    from VexoraBypassBot.core.networking.turnstile_solver import solve_turnstile_local

    token = await solve_turnstile_local(
        sitekey="0x4AAAAAAAxxxxxxx",
        page_url="https://new3.drivehub.dad/file/8578030",
        proxy="http://user:pass@host:port",  # optional
    )

Availability
------------
cfsolve-python has no Windows wheel. On Windows (dev machine) this module
raises DDLException immediately so callers fall back to Peak.fo.
On Linux (Render/Docker) it works natively — no extra setup required.
"""
from __future__ import annotations

import asyncio
from typing import Optional

from VexoraBypassBot.core.exceptions import DDLException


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
    if not _cfsolve_available():
        raise DDLException(
            "cfsolve-python is not installed or has no wheel for this platform. "
            "Install it on Linux with: pip install cfsolve-python"
        )

    try:
        from cfsolve import Browser, Profile, Options, Turnstile, PageSource, Widget
    except ImportError as e:
        raise DDLException(f"cfsolve import failed: {e}") from e

    async def _solve() -> str:
        # Use Safari iOS profile — more successful than Chrome on most sites
        try:
            browser = Browser.impersonate(Profile.SAFARI_26_IOS)
        except Exception:
            browser = Browser.impersonate(Profile.CHROME_149_LINUX)

        opts = Options()
        if proxy:
            opts = Options(proxy=proxy)

        # Use blank-page mode with explicit sitekey — fastest path
        try:
            from cfsolve import Turnstile, PageSource, Widget
            turnstile = Turnstile(
                url=page_url,
                page=PageSource.Blank,
                widget=Widget(sitekey=sitekey),
            )
            token = await browser.solve_turnstile(turnstile, opts)
        except Exception:
            # Fallback: let cfsolve navigate to the page and find the sitekey itself
            outcome = await browser.solve(page_url, opts)
            token = getattr(outcome, "token", None) or getattr(outcome, "clearance", None)

        if not token:
            raise DDLException("cfsolve-python: solve returned empty token")
        return token

    try:
        return await asyncio.wait_for(_solve(), timeout=timeout)
    except asyncio.TimeoutError as e:
        raise DDLException(
            f"cfsolve-python: timed out after {timeout}s solving {page_url}"
        ) from e
    except DDLException:
        raise
    except Exception as e:
        raise DDLException(f"cfsolve-python: {type(e).__name__} — {e}") from e
