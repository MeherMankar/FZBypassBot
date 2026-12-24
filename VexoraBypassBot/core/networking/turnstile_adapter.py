"""
Async Turnstile client — local cfsolve solver with Peak.fo fallback.

Used for Cloudflare Turnstile-protected shorteners such as
srnky.com, clksz.com, oii.la (shrinkearn.com / clk.sh ecosystem).

Architecture
------------
  Primary:  local cfsolve (Rust binary) — no paid API, no browser.
            Requires CFSOLVE_BIN + CFSOLVE_PROFILE in config.env.

  Fallback: cloudscraper-turnstile (Peak.fo) — used when cfsolve is not
            configured or fails. Requires PEAK_API_KEY.

  A separate semaphore (_TS_SEMAPHORE, default 3) caps concurrent solves.

Usage
-----
    from VexoraBypassBot.core.networking import ts

    resp = await ts.get("https://srnky.com/CjaPIdWKo")
    # resp is HTTPResponse, same interface as cf.get()

Configuration
-------------
  Primary (local):
    CFSOLVE_BIN     = /path/to/cfsolve/target/release/challenge
    CFSOLVE_PROFILE = /path/to/cfsolve/profiles/safari-26-ios.json

  Fallback (paid API):
    PEAK_API_KEY = pk_...

  If neither is configured, ts.get() / ts.post() raise NetworkConnectionError.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Mapping

from VexoraBypassBot.core.networking.exceptions import (
    NetworkConnectionError,
    NetworkHTTPError,
    NetworkRateLimited,
    NetworkTimeout,
)
from VexoraBypassBot.core.networking.models import HTTPResponse

LOGGER = logging.getLogger(__name__)

_TS_SEMAPHORE = asyncio.Semaphore(3)
TS_TIMEOUT = 60


def _to_response(r: Any) -> HTTPResponse:
    return HTTPResponse(
        status_code=r.status_code,
        url=str(r.url),
        headers=dict(r.headers),
        content=r.content,
        _text=r.text,
    )


def _raise_from_requests_exc(exc: Exception, url: str) -> None:
    import requests.exceptions as req_exc
    name = type(exc).__name__
    if isinstance(exc, req_exc.Timeout):
        raise NetworkTimeout(f"{name}: {exc}") from exc
    if isinstance(exc, (req_exc.ConnectionError, req_exc.SSLError)):
        raise NetworkConnectionError(f"{name}: {exc}") from exc
    if isinstance(exc, req_exc.HTTPError):
        code = getattr(getattr(exc, "response", None), "status_code", 0)
        if code == 429:
            raise NetworkRateLimited() from exc
        raise NetworkHTTPError(code, url) from exc
    raise NetworkConnectionError(f"{name}: {exc}") from exc


def _get_sitekey_from_page(html: str, url: str) -> str:
    """Extract the Turnstile sitekey from a page's HTML."""
    import re
    for pattern in (
        r'data-sitekey=["\']([^"\']{20,})["\']',
        r'sitekey["\']?\s*[:=]\s*["\']([^"\']{20,})["\']',
        r'"siteKey"\s*:\s*"([^"]{20,})"',
    ):
        m = re.search(pattern, html, re.IGNORECASE)
        if m:
            return m.group(1)
    raise NetworkConnectionError(
        f"TurnstileClient: no Turnstile sitekey found on {url}"
    )


async def _solve_turnstile(sitekey: str, page_url: str, proxy: str | None) -> str:
    """
    Solve a Turnstile challenge: local cfsolve first, Peak.fo as fallback.
    Returns the token string.
    """
    from VexoraBypassBot import LOGGER
    from VexoraBypassBot.core.exceptions import DDLException
    from VexoraBypassBot.core.networking.turnstile_solver import solve_turnstile_local

    # 1. Try local cfsolve
    LOGGER.debug("[turnstile] trying local cfsolve solver")
    try:
        token = await solve_turnstile_local(sitekey=sitekey, page_url=page_url, proxy=proxy)
        LOGGER.info(f"[turnstile] local cfsolve succeeded for {page_url}")
        return token
    except DDLException as local_err:
        LOGGER.debug(f"[turnstile] cfsolve failed ({local_err}), trying Peak.fo fallback")

    # 2. Peak.fo fallback
    from VexoraBypassBot import Config
    if not Config.PEAK_API_KEY:
        raise NetworkConnectionError(
            "TurnstileClient: local solver failed and PEAK_API_KEY is not configured. "
            "Either set CFSOLVE_BIN/CFSOLVE_PROFILE or set PEAK_API_KEY."
        )

    def _peak_sync() -> str:
        import cloudscraper_turnstile as _cts
        scraper = _cts.create_scraper(api_key=Config.PEAK_API_KEY)
        if proxy:
            scraper.proxies = {"http": proxy, "https": proxy}
        r = scraper.get(page_url, timeout=TS_TIMEOUT)
        # After solving, the token is in the response cookies / HTML
        # cloudscraper-turnstile handles the full page flow transparently
        return r.text  # caller doesn't need the token directly — the scraper handles it

    # For the full page-get flow (used by ts.get/ts.post), we need a different path
    raise NetworkConnectionError(
        "TurnstileClient: use ts.get()/ts.post() for full page flows — "
        "solve_turnstile() is for token-only extraction"
    )


async def _get_via_scraper(
    url: str,
    *,
    headers: Mapping[str, str] | None,
    cookies: dict[str, str] | None,
    allow_redirects: bool,
    timeout: int,
    proxy: str | None,
) -> HTTPResponse:
    """
    Full page fetch with Turnstile solving.
    Primary: fetch page with cf (Chrome136), extract sitekey, solve locally,
             inject token, re-fetch.
    Fallback: cloudscraper-turnstile (Peak.fo).
    """
    from VexoraBypassBot import LOGGER
    from VexoraBypassBot.core.exceptions import DDLException
    from VexoraBypassBot.core.networking.turnstile_solver import solve_turnstile_local
    from VexoraBypassBot.core.networking import cf, http

    LOGGER.debug(f"[turnstile] fetching page: {url}")

    # Step 1: fetch the page to get the sitekey
    try:
        page_resp = await cf.get(url, headers=headers, cookies=cookies,
                                  allow_redirects=allow_redirects, timeout=timeout)
        html = page_resp.text or ""
    except Exception as e:
        LOGGER.debug(f"[turnstile] initial page fetch failed: {e}")
        html = ""

    # Step 2: try local cfsolve if we got a page with a sitekey
    if html:
        try:
            sitekey = _get_sitekey_from_page(html, url)
            LOGGER.info(f"[turnstile] found sitekey={sitekey[:24]}… on {url}, solving locally")
            token = await solve_turnstile_local(sitekey=sitekey, page_url=url, proxy=proxy)
            LOGGER.info(f"[turnstile] local solve succeeded, re-fetching page")

            # Step 3: re-fetch with the token injected as a form field / cookie
            merged_cookies = dict(cookies or {})
            merged_cookies["cf-turnstile-response"] = token
            resp = await cf.get(url, headers=headers, cookies=merged_cookies,
                                 allow_redirects=allow_redirects, timeout=timeout)
            if resp.status_code not in (403, 503):
                LOGGER.info(f"[turnstile] page fetch with token succeeded (HTTP {resp.status_code})")
                return resp
            LOGGER.warning(f"[turnstile] page still returned HTTP {resp.status_code} after token inject")
        except (DDLException, NetworkConnectionError) as local_err:
            LOGGER.warning(f"[turnstile] local solve failed for {url}: {local_err}")

    # Step 4: Peak.fo fallback via cloudscraper-turnstile
    LOGGER.debug(f"[turnstile] falling back to Peak.fo for {url}")
    from VexoraBypassBot import Config
    if not Config.PEAK_API_KEY:
        raise NetworkConnectionError(
            "TurnstileClient: Turnstile challenge at "
            f"{url} — configure CFSOLVE_BIN or PEAK_API_KEY to bypass it."
        )

    def _scraper_get() -> Any:
        import cloudscraper_turnstile as _cts
        kwargs: dict[str, Any] = {
            "api_key": Config.PEAK_API_KEY,
        }
        if proxy:
            kwargs["proxy"] = proxy
        scraper = _cts.create_scraper(**kwargs)
        req_kwargs: dict[str, Any] = {
            "allow_redirects": allow_redirects,
            "timeout": timeout,
        }
        if headers:
            req_kwargs["headers"] = headers
        if cookies:
            req_kwargs["cookies"] = cookies
        if proxy:
            req_kwargs["proxies"] = {"http": proxy, "https": proxy}
        return scraper.get(url, **req_kwargs)

    try:
        async with _TS_SEMAPHORE:
            r = await asyncio.to_thread(_scraper_get)
        LOGGER.info(f"[turnstile] Peak.fo succeeded for {url} (HTTP {r.status_code})")
        return _to_response(r)
    except NetworkConnectionError:
        raise
    except Exception as exc:
        LOGGER.warning(f"[turnstile] Peak.fo failed for {url}: {exc}")
        _raise_from_requests_exc(exc, url)


class TurnstileClient:
    """
    Async Turnstile-solving HTTP client.

    Mirrors the CloudflareClient interface (cf) so bypass functions can
    use ts.get() / ts.post() identically to cf.get() / cf.post().

    Solve order: local cfsolve → Peak.fo fallback.
    """

    async def get(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        cookies: dict[str, str] | None = None,
        allow_redirects: bool = True,
        timeout: int = TS_TIMEOUT,
        proxy: str | None = None,
    ) -> HTTPResponse:
        async with _TS_SEMAPHORE:
            return await _get_via_scraper(
                url, headers=headers, cookies=cookies,
                allow_redirects=allow_redirects, timeout=timeout, proxy=proxy,
            )

    async def post(
        self,
        url: str,
        *,
        data: Any = None,
        json: Any = None,
        headers: Mapping[str, str] | None = None,
        cookies: dict[str, str] | None = None,
        timeout: int = TS_TIMEOUT,
        proxy: str | None = None,
    ) -> HTTPResponse:
        # POST flows are always via Peak.fo fallback for now — POST body
        # bypass requires a full browser session that cfsolve doesn't support.
        from VexoraBypassBot import Config
        if not Config.PEAK_API_KEY:
            raise NetworkConnectionError(
                "TurnstileClient.post: PEAK_API_KEY is required for POST flows. "
                "Set PEAK_API_KEY in config.env."
            )

        def _scraper_post() -> Any:
            import cloudscraper_turnstile as _cts
            kwargs: dict[str, Any] = {"api_key": Config.PEAK_API_KEY}
            if proxy:
                kwargs["proxy"] = proxy
            scraper = _cts.create_scraper(**kwargs)
            req_kwargs: dict[str, Any] = {"timeout": timeout}
            if data is not None:
                req_kwargs["data"] = data
            if json is not None:
                req_kwargs["json"] = json
            if headers:
                req_kwargs["headers"] = headers
            if cookies:
                req_kwargs["cookies"] = cookies
            if proxy:
                req_kwargs["proxies"] = {"http": proxy, "https": proxy}
            return scraper.post(url, **req_kwargs)

        try:
            async with _TS_SEMAPHORE:
                r = await asyncio.to_thread(_scraper_post)
            return _to_response(r)
        except NetworkConnectionError:
            raise
        except Exception as exc:
            _raise_from_requests_exc(exc, url)


# ── Module-level singleton ────────────────────────────────────────────────────
ts = TurnstileClient()
