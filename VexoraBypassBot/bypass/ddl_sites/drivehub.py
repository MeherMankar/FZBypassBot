"""
DriveHub resolver — handles drivehub.dad, drivehub.ws and all subdomain variants.

Flow (confirmed Dec 2026)
--------------------------
1. Fetch the file page using curl_cffi Chrome136 impersonation to bypass CF.
2. Extract Turnstile sitekey and pageToken from the real page HTML.
3. Solve Turnstile locally via cfsolve (no paid API, no browser).
   Falls back to Peak.fo if CFSOLVE_BIN is not configured.
4. POST the solved token to /ajax.php?ajax=verify-captcha to get secure_token.
5. POST resolve_mirror with each target (instant → r2 → gdrive → hubcloud …)
   until a URL is returned.
"""
from __future__ import annotations

import asyncio

from .._ddl_runtime import (
    Config,
    DDLException,
    Session,
    _MOBILE_UA,
    _re,
    _to_thread,
    cSession,
    urlparse,
)


_CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
)


async def drivehub(url: str) -> str:
    """Solve DriveHub's Turnstile gate and resolve its secure mirror link."""
    proxy = Config.next_proxy()

    # ── Step 1: fetch the page via curl_cffi (bypasses CF bot-check) ─────────
    def _fetch_page() -> tuple[str, str, dict]:
        """Returns (html, final_url, cookies). Uses Chrome136 TLS fingerprint."""
        c = cSession()
        r = c.get(url, impersonate="chrome136", timeout=30, allow_redirects=True)
        if r.status_code != 200:
            raise DDLException(f"DriveHub: page fetch returned HTTP {r.status_code}")
        return r.text, str(r.url), dict(r.cookies)

    try:
        html, final_url, page_cookies = await asyncio.to_thread(_fetch_page)
    except DDLException:
        raise
    except Exception as e:
        err_msg = str(e)
        if "ConnectionReset" in err_msg or "ECONNRESET" in err_msg or "10054" in err_msg:
            raise DDLException("DriveHub: link appears to be expired or the server is down") from e
        raise DDLException(f"DriveHub: page fetch failed — {type(e).__name__}") from e

    if "just a moment" in html.lower() and len(html) < 20_000:
        raise DDLException("DriveHub: Cloudflare challenge not bypassed by curl_cffi")

    # ── Step 2: extract Turnstile parameters ──────────────────────────────────
    sitekey: str | None = None
    for pattern in (
        r'data-sitekey=["\']([^"\']+)["\']',
        r'sitekey["\']?\s*[:=]\s*["\']([^"\']{20,})["\']',
        r'"siteKey"\s*:\s*"([^"]+)"',
        r'turnstile\.render\s*\([^,]*,\s*\{[^}]*["\']?sitekey["\']?\s*:\s*["\']([^"\']+)["\']',
    ):
        m = _re.search(pattern, html, _re.IGNORECASE)
        if m:
            sitekey = m.group(1)
            break

    page_token: str | None = None
    for pattern in (
        r"(?:const|var|let)\s+pageToken\s*=\s*['\"]([^'\"]{6,})['\"]",
        r"(?:const|var|let)\s+pt\s*=\s*['\"]([^'\"]{6,})['\"]",
        r'"pageToken"\s*:\s*"([^"]+)"',
        r"pageToken\s*[:=]\s*['\"]([^'\"]{6,})['\"]",
        r'data-page-token=["\']([^"\']+)["\']',
        r'data-pt=["\']([^"\']+)["\']',
        r"'pt'\s*:\s*'([^']{6,})'",
        r'name=["\']pt["\'][^>]*value=["\']([^"\']+)["\']',
        r'value=["\']([^"\']{6,})["\'][^>]*name=["\']pt["\']',
    ):
        m = _re.search(pattern, html, _re.IGNORECASE)
        if m:
            page_token = m.group(1)
            break

    if not sitekey:
        snippet = html[:600].replace("\n", " ")
        # Check if captcha is disabled on this file (site calls onTurnstileSuccess('') automatically)
        captcha_off = bool(_re.search(
            r"onTurnstileSuccess\s*\(\s*['\"]['\"]",  # onTurnstileSuccess('')
            html, _re.IGNORECASE,
        ))
        if captcha_off:
            from VexoraBypassBot import LOGGER
            LOGGER.info(f"[drivehub] captcha disabled for {final_url} — using empty token")
            # Fall through with empty token
            token_to_use = ""
        else:
            raise DDLException(
                f"DriveHub: Turnstile parameters not found "
                f"(sitekey=✗, pageToken={'✓' if page_token else '✗'}) — "
                f"page snippet: {snippet[:200]}"
            )
    else:
        token_to_use = None  # will be filled by Turnstile solve below

    if token_to_use is None:  # sitekey was found — need to solve Turnstile
        if not page_token:
            snippet = html[:600].replace("\n", " ")
            raise DDLException(
                f"DriveHub: pageToken not found (sitekey=✓) — "
                f"page snippet: {snippet[:200]}"
            )

        # ── Steps 3–5: solve Turnstile locally + verify + resolve mirror ─────────
        # Try local cfsolve first; fall back to Peak.fo if not configured.
        try:
            from VexoraBypassBot.core.networking.turnstile_solver import solve_turnstile_local
            token_to_use = await solve_turnstile_local(
                sitekey=sitekey,
                page_url=final_url,
                proxy=proxy,
                timeout=60.0,
            )
        except DDLException as local_err:
            # cfsolve not configured or failed — try Peak.fo as fallback
            if not Config.PEAK_API_KEY:
                raise DDLException(
                    f"DriveHub: local Turnstile solver failed ({local_err}) and "
                    "PEAK_API_KEY is not configured as fallback. "
                    "Either set CFSOLVE_BIN or set PEAK_API_KEY."
                ) from local_err
            # Peak.fo fallback (synchronous, run in thread)
            def _peak_solve() -> str:
                session = Session()
                if proxy:
                    session.proxies.update({"http": proxy, "https": proxy})
                session.headers.update({"User-Agent": _MOBILE_UA})
                peak = session.post(
                    "https://api.peak.fo/solve",
                    headers={"X-API-Key": Config.PEAK_API_KEY},
                    json={"task_type": "turnstiletask", "url": final_url, "sitekey": sitekey, "proxy": proxy},
                    timeout=90,
                )
                peak.raise_for_status()
                peak_data = peak.json()
                t = (peak_data.get("data") or {}).get("token")
                if not peak_data.get("success") or not t:
                    if peak_data.get("error_code") == "challenge_flagged" and proxy:
                        Config.ban_proxy(proxy)
                    raise DDLException(f"DriveHub: Peak fallback failed — {peak_data.get('error', peak_data)}")
                return t
            token_to_use = await _to_thread(_peak_solve)

    def _run_sync(ts_token: str) -> str:
        session = Session()
        # For captcha-off (empty token), the PHPSESSID is bound to the IP that fetched
        # the page (Render's own IP). Don't apply a proxy or the session IP changes.
        # For Turnstile-solved tokens, use the same proxy the token was solved with.
        use_proxy = proxy and ts_token != ""
        if use_proxy:
            session.proxies.update({"http": proxy, "https": proxy})
        # Must match the UA curl_cffi used to fetch the page (UA mismatch check)
        session.headers.update({"User-Agent": _CHROME_UA})
        # Carry the PHPSESSID cookie from the page fetch — required for verify-captcha
        if page_cookies:
            session.cookies.update(page_cookies)
        try:
            parsed = urlparse(final_url)
            base = f"{parsed.scheme}://{parsed.netloc}"
            file_id = parsed.path.rstrip("/").split("/")[-1]

            # Verify captcha token
            verify = session.post(
                f"{base}/ajax.php?ajax=verify-captcha",
                json={"token": ts_token, "id": file_id, "pt": page_token},
                headers={"Content-Type": "application/json"},
                timeout=30,
            )
            verify.raise_for_status()
            verified = verify.json()
            if not verified.get("success") or not verified.get("secure_token"):
                raise DDLException(
                    f"DriveHub: captcha verification failed — "
                    f"{verified.get('error') or verified.get('message') or verified}"
                )

            secure_token = verified["secure_token"]
            targets = _re.findall(r'data-target="([^"]+)"', verified.get("html", ""))

            # Resolve mirror — try targets in priority order
            for target in ["instant", "r2", "gdrive", "hubcloud", *targets]:
                response = session.post(
                    final_url,
                    data={
                        "ajax_secure_action": "resolve_mirror",
                        "secure_token": secure_token,
                        "target": target,
                    },
                    headers={"X-Requested-With": "XMLHttpRequest"},
                    timeout=30,
                )
                if response.ok:
                    try:
                        resolved = response.json()
                    except Exception:
                        continue
                    if resolved.get("url"):
                        return resolved["url"]

            raise DDLException("DriveHub: no secure mirror URL returned")
        except DDLException:
            raise
        except Exception as e:
            raise DDLException(f"DriveHub: {type(e).__name__}") from e

    return await _to_thread(_run_sync, token_to_use)
