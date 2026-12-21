"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    BeautifulSoup,
    Config,
    DDLException,
    _json,
    _re,
    _to_thread,
)

async def shrinkme(url: str) -> str:
    """
    shrinkme.click / shrinkme.io shortener bypass — pure HTTP, no browser.

    The trick (analogous to vplink's gt_uc_ cookie):
      1. Visit shrinkme.click/<alias> first — this seeds a `ref<alias>` cookie
         that mrproblogger uses to verify the visitor came from a real shrinkme session
      2. GET https://en.mrproblogger.com/<alias> with the seeded cookies
         + Referer: https://themezon.net/ → form#go-link is served even from datacenter IPs
      3. Wait ~11s (server-side cryptographic timer in ad_form_data)
      4. POST /links/go → JSON {"status": "success", "url": "<destination>"}

    No Turnstile, no browser, no external API required.
    """
    _MRPRO = "https://en.mrproblogger.com"
    _UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
    )

    alias = url.rstrip("/").split("/")[-1]
    if not alias:
        raise DDLException("shrinkme: could not extract alias from URL")

    # Normalise to shrinkme.click domain
    shrinkme_url = f"https://shrinkme.click/{alias}"
    mrpro_url = f"{_MRPRO}/{alias}"

    def _run_sync() -> str:
        import time as _time
        from curl_cffi.requests import Session as _CurlSess

        proxy = Config.next_proxy()
        sess = _CurlSess(impersonate="chrome136",
                         proxies={"https": proxy, "http": proxy}
                         if proxy else None)

        # Step 1: seed ref<alias> cookie by visiting shrinkme.click.
        # If blocked (datacenter IP), set cookies directly on mrproblogger domain —
        # mrproblogger only checks for the presence of ref<alias>, not its value.
        seeded = False
        try:
            sess.get(shrinkme_url, headers={"User-Agent": _UA},
                     allow_redirects=True, timeout=15)
            seeded = any(c.name == f"ref{alias}" for c in sess.cookies.jar)
        except Exception:
            pass

        if not seeded:
            # Shrinkme.click blocked — inject cookies directly on mrproblogger
            # Use http.cookiejar for cross-version compatibility
            try:
                from http.cookiejar import Cookie as _Cookie
                _ck = _Cookie(
                    version=0, name=f"ref{alias}", value="bypass",
                    port=None, port_specified=False,
                    domain="en.mrproblogger.com", domain_specified=True,
                    domain_initial_dot=False,
                    path="/", path_specified=True, secure=False,
                    expires=None, discard=True,
                    comment=None, comment_url=None, rest={},
                )
                _ck2 = _Cookie(
                    version=0, name="app_visitor", value="Q2FrZQ==.bypass",
                    port=None, port_specified=False,
                    domain="en.mrproblogger.com", domain_specified=True,
                    domain_initial_dot=False,
                    path="/", path_specified=True, secure=False,
                    expires=None, discard=True,
                    comment=None, comment_url=None, rest={},
                )
                sess.cookies.jar.set_cookie(_ck)
                sess.cookies.jar.set_cookie(_ck2)
            except Exception:
                try:
                    sess.cookies.set(f"ref{alias}", "bypass",
                                     domain="en.mrproblogger.com")
                    sess.cookies.set("app_visitor", "Q2FrZQ==.bypass",
                                     domain="en.mrproblogger.com")
                except Exception:
                    pass

        # Step 2: hit mrproblogger with seeded session
        page = sess.get(
            mrpro_url,
            headers={"User-Agent": _UA, "Referer": "https://themezon.net/"},
            allow_redirects=False,  # capture raw response for diagnosis
            timeout=30,
        )

        # Log redirect chain for debugging
        status = page.status_code
        location = page.headers.get("location", "")
        sent_cookies = ""
        try:
            sent_cookies = page.request.headers.get("cookie", "") or page.request.headers.get("Cookie", "")
        except Exception:
            pass

        if status in (301, 302, 303, 307, 308):
            raise DDLException(
                f"shrinkme: mrproblogger redirected ({status}) -> {location[:60]} "
                f"[sent_cookies={'yes' if sent_cookies else 'no'}:{sent_cookies[:40]}]"
            )

        # Follow manually if needed
        if status != 200:
            raise DDLException(f"shrinkme: mrproblogger returned {status}")

        # Re-fetch with redirects for the actual page
        page = sess.get(
            mrpro_url,
            headers={"User-Agent": _UA, "Referer": "https://themezon.net/"},
            allow_redirects=True,
            timeout=30,
        )

        if page.status_code == 404:
            raise DDLException(f"shrinkme: alias '{alias}' not found")

        if "mrproblogger" not in str(page.url):
            raise DDLException(
                f"shrinkme: mrproblogger redirected to {str(page.url)[:60]}"
            )

        html = page.text
        soup = BeautifulSoup(html, "html.parser")

        # Check for Cloudflare challenge
        if "Just a moment" in html or "cf-browser-verification" in html:
            raise DDLException("shrinkme: mrproblogger blocked by Cloudflare")

        form = soup.select_one("form#go-link")
        if not form:
            # Log what the page actually contains to help debug
            title = soup.title.text.strip()[:50] if soup.title else "no title"
            raise DDLException(f"shrinkme: go-link form not found (title='{title}')")

        hidden = {
            inp.get("name"): inp.get("value", "")
            for inp in form.find_all("input")
            if inp.get("name")
        }
        action = form.get("action") or "/links/go"
        if not action.startswith("http"):
            action = f"{_MRPRO}{action}"

        # Step 3: wait for server-side timer (minimum 11s)
        counter_m = _re.search(r'counter_value["\s:=]+(\d+)', html)
        counter = int(counter_m.group(1)) if counter_m else 12
        _time.sleep(max(11, counter - 1))

        # Step 4: submit
        r2 = sess.post(
            action,
            data=hidden,
            headers={
                "User-Agent": _UA,
                "Referer": str(page.url),
                "Origin": _MRPRO,
                "X-Requested-With": "XMLHttpRequest",
                "Accept": "application/json, text/javascript, */*; q=0.01",
            },
            timeout=30,
        )

        try:
            data = _json.loads(r2.content)
        except Exception:
            raise DDLException("shrinkme: invalid JSON response")

        dest = data.get("url")
        if not dest:
            raise DDLException(f"shrinkme: {data.get('message', 'no URL in response')}")

        return dest

    try:
        return await _to_thread(_run_sync)
    except DDLException:
        raise
    except Exception as e:
        raise DDLException(f"shrinkme: {type(e).__name__} — {e}") from e
