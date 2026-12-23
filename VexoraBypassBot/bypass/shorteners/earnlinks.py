"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    BeautifulSoup,
    DDLException,
    _json,
    _re,
    _to_thread,
)

async def earnlinks(url: str) -> str:
    """
    earnlinks.in shortener bypass — pure HTTP, no browser.

    Referer: https://itiexamshala.com/ makes the server
    serve the go-link form directly, bypassing the ad/timer gate entirely.
    An 8s server-side timer is still enforced (Bad Request if submitted earlier).

    Flow:
      1. GET earnlinks.in/<code> with Referer: https://itiexamshala.com/
         → server returns go-link form directly (no redirect to ad site)
      2. Wait 8s (minimum server-side timer)
      3. POST /links/go → JSON {"status": "success", "url": "<destination>"}
    """
    _UA = (
        "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
    )
    _REFERER = "https://itiexamshala.com/"

    def _run_sync() -> str:
        import time as _time
        from curl_cffi.requests import Session as _CurlSess

        sess = _CurlSess(impersonate="chrome120")
        page = sess.get(
            url,
            headers={"User-Agent": _UA, "Referer": _REFERER},
            allow_redirects=True,
            timeout=20,
        )

        if page.status_code != 200:
            raise DDLException(f"earnlinks: unexpected response {page.status_code}")

        # If redirected away from earnlinks.in, the itiexamshala referer trick
        # didn't work for this code — it uses a partner chain we can't bypass
        if "earnlinks.in" not in str(page.url):
            raise DDLException(
                f"earnlinks: code redirects to partner site "
                f"({str(page.url).split('/')[2]}) — not bypassable via HTTP"
            )

        html = page.text
        soup = BeautifulSoup(html, "html.parser")
        form = soup.find(id="go-link")
        if not form:
            raise DDLException("earnlinks: go-link form not found — Referer trick may have changed")

        hidden = {
            inp.get("name"): inp.get("value", "")
            for inp in form.find_all("input")
            if inp.get("name")
        }
        action = form.get("action") or "/links/go"
        if not action.startswith("http"):
            action = f"https://earnlinks.in{action}"

        # Respect server-side counter; skip wait if counter_value is 0
        counter_m = _re.search(r'counter_value["\s:=]+(\d+)', html)
        counter = int(counter_m.group(1)) if counter_m else 8
        if counter > 0:
            _time.sleep(counter + 1)

        r2 = sess.post(
            action,
            data=hidden,
            headers={
                "User-Agent": _UA,
                "Referer": str(page.url),
                "X-Requested-With": "XMLHttpRequest",
                "Accept": "application/json, */*",
            },
            timeout=20,
        )

        try:
            data = _json.loads(r2.content)
        except Exception:
            raise DDLException("earnlinks: invalid JSON response")

        dest = data.get("url")
        if not dest:
            raise DDLException(f"earnlinks: {data.get('message', 'no URL in response')}")

        return dest

    try:
        return await _to_thread(_run_sync)
    except DDLException:
        raise
    except Exception as e:
        raise DDLException(f"earnlinks: {type(e).__name__} — {e}") from e
