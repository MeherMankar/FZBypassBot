"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    BeautifulSoup,
    DDLException,
    _json,
    _re,
    _to_thread,
)

async def itilink(url: str) -> str:
    """
    mvurl.site / liteurl.in — itiexamshala/earnlinks-backend shortener bypass.

    These domains redirect through a chain ending at
    itiexamshala.com/geio.php?grey=<code>. The grey code is the earnlinks.in
    alias, so the bypass is:

      1. Follow redirects manually until geio.php URL is seen, extract grey=
      2. GET earnlinks.in/<grey> with Referer: itiexamshala.com
         → go-link form served directly (same trick as earnlinks bypass)
      3. Wait server-side counter → POST /links/go → destination

    Redirect chain example:
      mvurl.site/<alias>
        → urls.tuktukgamer.in/<alias>
        → url.tuktukgamer.in/<alias>
        → redirect.tuktukgamer.in
        → itiexamshala.com/geio.php?grey=<code>
    """
    _UA_D = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
    )
    _UA_M = (
        "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
    )
    _REFERER = "https://itiexamshala.com/"

    def _run_sync() -> str:
        import time as _time
        from curl_cffi.requests import Session as _CurlSess

        # ── Step 1: Follow redirects to find grey code ────────────────────────
        sess = _CurlSess(impersonate="chrome136")
        grey_code = None
        current_url = url

        for _ in range(8):
            r = sess.get(
                current_url,
                headers={"User-Agent": _UA_D},
                allow_redirects=False,
                timeout=10,
            )
            loc = r.headers.get("location", "")
            if not loc:
                break

            # Check if this redirect or its target contains geio.php?grey=
            for candidate in (loc, current_url):
                m = _re.search(r'geio\.php\?grey=([^&\s#]+)', candidate)
                if m:
                    grey_code = m.group(1)
                    break

            if grey_code:
                break

            if not loc.startswith("http"):
                break
            current_url = loc

        if not grey_code:
            raise DDLException(
                f"itilink: could not extract grey code from redirect chain "
                f"(last URL: {current_url[:80]})"
            )

        # ── Step 2: Hit earnlinks.in/<grey> with itiexamshala referer ─────────
        sess2 = _CurlSess(impersonate="chrome120")
        earnlinks_url = f"https://earnlinks.in/{grey_code}"
        page = sess2.get(
            earnlinks_url,
            headers={"User-Agent": _UA_M, "Referer": _REFERER},
            allow_redirects=True,
            timeout=20,
        )

        if page.status_code != 200 or "earnlinks.in" not in str(page.url):
            raise DDLException(
                f"itilink: earnlinks returned {page.status_code} for grey={grey_code}"
            )

        html = page.text
        soup = BeautifulSoup(html, "html.parser")
        form = soup.find(id="go-link")
        if not form:
            raise DDLException(
                f"itilink: go-link form not found for grey={grey_code}"
            )

        hidden = {
            inp.get("name"): inp.get("value", "")
            for inp in form.find_all("input")
            if inp.get("name")
        }
        action = form.get("action") or "/links/go"
        if not action.startswith("http"):
            action = f"https://earnlinks.in{action}"

        counter_m = _re.search(r'counter_value["\s:=]+(\d+)', html)
        counter = int(counter_m.group(1)) if counter_m else 8
        if counter > 0:
            _time.sleep(counter + 1)

        r2 = sess2.post(
            action,
            data=hidden,
            headers={
                "User-Agent": _UA_M,
                "Referer": str(page.url),
                "X-Requested-With": "XMLHttpRequest",
                "Accept": "application/json, */*",
            },
            timeout=20,
        )

        try:
            data = _json.loads(r2.content)
        except Exception:
            raise DDLException("itilink: invalid JSON response from /links/go")

        dest = data.get("url")
        if not dest:
            raise DDLException(f"itilink: {data.get('message', 'no URL in response')}")

        return dest

    try:
        return await _to_thread(_run_sync)
    except DDLException:
        raise
    except Exception as e:
        raise DDLException(f"itilink: {type(e).__name__} — {e}") from e
