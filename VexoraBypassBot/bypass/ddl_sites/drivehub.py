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
        r = c.get(url, impersonate="chrome136", timeout=30, allow_redirects=True, verify=False)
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

    # ── Steps 4–5: verify token + resolve mirror (curl_cffi — same session) ──
    # Use curl_cffi for all subsequent requests so IP, UA, and TLS fingerprint
    # exactly match the page fetch that created the PHPSESSID session.
    async def _verify_and_resolve(ts_token: str) -> str:
        from curl_cffi.requests import AsyncSession as _AsyncSession
        import json as _json

        parsed = urlparse(final_url)
        base = f"{parsed.scheme}://{parsed.netloc}"
        file_id = parsed.path.rstrip("/").split("/")[-1]

        # For captcha-off (empty token), no proxy — session is bound to Render's IP
        # For Turnstile-solved tokens, use the proxy the token was solved with
        proxy_kwargs = {}
        if proxy and ts_token != "":
            proxy_kwargs = {"proxies": {"http": proxy, "https": proxy}}

        async with _AsyncSession() as sess:
            # Inject cookies from page fetch
            for k, v in (page_cookies or {}).items():
                sess.cookies.set(k, v, domain=parsed.netloc)

            # Verify captcha token
            verify_resp = await sess.post(
                f"{base}/ajax.php?ajax=verify-captcha",
                json={"token": ts_token, "id": file_id, "pt": page_token},
                impersonate="chrome136",
                headers={"Referer": final_url},
                timeout=30,
                verify=False,
                **proxy_kwargs,
            )
            verify_resp.raise_for_status()
            verified = verify_resp.json()
            if not verified.get("success") or not verified.get("secure_token"):
                raise DDLException(
                    f"DriveHub: captcha verification failed — "
                    f"{verified.get('error') or verified.get('message') or verified}"
                )

            secure_token = verified["secure_token"]
            # Use only the targets the server actually provided — in order
            page_targets = _re.findall(r'data-target=["\']([^"\']+)["\']', verified.get("html", ""))
            # Also try "r2" first even if not in the list (sometimes omitted)
            all_targets = list(dict.fromkeys(["r2"] + page_targets))

            # Collect ALL available mirror links — don't stop at the first one
            collected_links: list[str] = []
            for target in all_targets:
                try:
                    mirror_resp = await sess.post(
                        final_url,
                        data={
                            "ajax_secure_action": "resolve_mirror",
                            "secure_token": secure_token,
                            "target": target,
                        },
                        impersonate="chrome136",
                        headers={
                            "X-Requested-With": "XMLHttpRequest",
                            "Referer": final_url,
                        },
                        timeout=20,
                        verify=False,
                        **proxy_kwargs,
                    )
                    if mirror_resp.status_code == 200:
                        resolved = mirror_resp.json()
                        link = resolved.get("url") or resolved.get("link")
                        if link:
                            collected_links.append(link)
                except Exception:
                    continue

            if not collected_links:
                raise DDLException("DriveHub: no secure mirror URL returned")

            # Format all links as a Telegram HTML message (same style as other scrapers)
            file_name_m = _re.search(
                r'<title[^>]*>[^|]*\|\s*([^<]+)</title>', html, _re.IGNORECASE
            )
            file_name = file_name_m.group(1).strip() if file_name_m else "DriveHub File"

            lines = [f"<b>🎬 {file_name}</b>", "", "<b>Download Links</b>"]
            for link in collected_links:
                lines.append(f'\n<a href="{link}">Download</a>')
            return "\n".join(lines)

    return await _verify_and_resolve(token_to_use)
