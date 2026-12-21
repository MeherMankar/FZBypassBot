"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    BeautifulSoup,
    Config,
    DDLException,
    _json,
    _to_thread,
)

async def exeygo(url: str) -> str:
    """
    exeygo.com — CakePHP adLinkFly bypass via Turnstile + 2-step form.

    Flow:
      1. GET exeygo.com/<alias>
         → CakePHP before-captcha form with _csrfToken + f_n=sle + Turnstile
      2. Solve Turnstile via Peak API
      3. POST /alias with _csrfToken + f_n + cf-turnstile-response
         → Returns shortener page with go-link form + ad_form_data
      4. Wait counter_value seconds
      5. POST /links/go → JSON with destination URL

    Requires: PEAK_API_KEY
    """
    import re as _re2
    import time as _time
    import requests as _req

    _UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
    )

    if not Config.PEAK_API_KEY:
        raise DDLException(
            "exeygo: PEAK_API_KEY is required. Set it in config.env."
        )

    def _run_sync() -> str:
        from urllib.parse import urlparse as _up

        sess = _req.Session()
        sess.headers.update({"User-Agent": _UA})

        # Step 1: GET page — get CSRF token and Turnstile sitekey
        r1 = sess.get(url, timeout=20)
        if r1.status_code != 200:
            raise DDLException(f"exeygo: HTTP {r1.status_code}")

        soup1 = BeautifulSoup(r1.text, "html.parser")
        form = soup1.find("form", {"id": "before-captcha"}) or \
               soup1.find("form")
        if not form:
            raise DDLException("exeygo: before-captcha form not found")

        inputs = {
            i.get("name"): i.get("value", "")
            for i in form.find_all("input")
            if i.get("name")
        }
        action = form.get("action", "")
        parsed = _up(url)
        base = f"{parsed.scheme}://{parsed.netloc}"
        if not action.startswith("http"):
            action = f"{base}{action}"

        sitekey_m = _re2.search(r'(0x4[A-Za-z0-9]{20,})', r1.text)
        sitekey = sitekey_m.group(1) if sitekey_m else "0x4AAAAAACPCPhXQQr5wP1VW"

        # Step 2: Solve Turnstile via Peak
        proxy = Config.next_proxy()
        peak_payload = {
            "task_type": "turnstiletask",
            "url": url,
            "sitekey": sitekey,
        }
        if proxy:
            peak_payload["proxy"] = proxy

        peak_r = _req.post(
            "https://api.peak.fo/solve",
            headers={"X-API-Key": Config.PEAK_API_KEY},
            json=peak_payload,
            timeout=120,
        )
        peak_data = peak_r.json()
        if not peak_data.get("success"):
            raise DDLException(
                f"exeygo: Turnstile solve failed — {peak_data.get('error', peak_data)}"
            )
        ts_token = peak_data["data"]["token"]

        # Step 3: POST with Turnstile response → get go-link page
        inputs["cf-turnstile-response"] = ts_token
        r2 = sess.post(
            action,
            data=inputs,
            headers={"Referer": url, "Origin": base},
            timeout=30,
        )
        if r2.status_code != 200:
            raise DDLException(f"exeygo: captcha POST failed — {r2.status_code}")

        soup2 = BeautifulSoup(r2.text, "html.parser")
        golink = soup2.select_one("form#go-link")
        if not golink:
            # Check for direct gt-link anchor
            gt = soup2.find("a", id="gt-link", href=lambda h: h and h.startswith("http"))
            if gt:
                return gt["href"]
            raise DDLException("exeygo: go-link form not found after Turnstile solve")

        hidden = {
            i.get("name"): i.get("value", "")
            for i in golink.find_all("input")
            if i.get("name")
        }
        go_action = golink.get("action", "/links/go")
        if not go_action.startswith("http"):
            go_action = f"{base}{go_action}"

        # Step 4: Wait counter
        counter_m = _re2.search(r'"counter_value"\s*:\s*(\d+)', r2.text)
        counter = int(counter_m.group(1)) if counter_m else 5
        if counter > 0:
            _time.sleep(counter + 1)

        # Step 5: POST /links/go
        r3 = sess.post(
            go_action,
            data=hidden,
            headers={
                "Referer": str(r2.url),
                "X-Requested-With": "XMLHttpRequest",
                "Accept": "application/json, */*",
            },
            timeout=20,
        )
        try:
            result = _json.loads(r3.content)
        except Exception:
            raise DDLException(f"exeygo: non-JSON response — {r3.text[:200]}")

        dest = result.get("url")
        if not dest:
            raise DDLException(f"exeygo: {result.get('message', 'no URL in response')}")
        return dest

    try:
        return await _to_thread(_run_sync)
    except DDLException:
        raise
    except Exception as e:
        raise DDLException(f"exeygo: {type(e).__name__} — {e}") from e
