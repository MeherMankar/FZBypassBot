"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    DDLException,
    NetworkError,
    _SHORT_TIMEOUT,
    _json,
    _re,
    cSession,
    http,
)

async def aylink(url: str) -> str:
    """
    aylink.co / ay.live shortener bypass.

    Token flow (from KaramelliS/shortlink-bypass):
      1. GET aylink.co/<slug>  → extract _a, _t, _d tokens + csrf + visitor_token
      2. POST /get/tk          → session key (th)
      3. POST /links/go2 with fake browser signal → destination URL
      4. Follow bildirim.online intermediate if present

    Uses curl_cffi for Chrome TLS fingerprint (aylink uses Cloudflare).
    """
    import time as _time

    _DOMAIN = "https://aylink.co"
    _UA = (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )

    # ay.live redirects to aylink.co — resolve slug first
    slug = url.rstrip("/").split("/")[-1]

    try:
        with cSession(impersonate="chrome120") as sess:
            # Step 1: landing page
            page = sess.get(
                f"{_DOMAIN}/{slug}",
                headers={"User-Agent": _UA},
                timeout=30,
            )
            html = page.text

        # Extract tokens
        _a = _re.search(r"_a\s*=\s*'([^']+)'", html)
        _t = _re.search(r"_t\s*=\s*'([^']+)'", html)
        _d = _re.search(r"_d\s*=\s*'([^']+)'", html)
        csrf = _re.search(r'csrf"\s*value="([^"]+)"', html)
        tok = _re.search(r"\['token'\]\s*=\s*'([^']+)'", html)

        if not all([_a, _t, _d, csrf, tok]):
            raise DDLException("aylink: tokens not found on page")

        _a_val = _a.group(1)
        _t_val = _t.group(1)
        _d_val = _d.group(1)
        csrf_val = csrf.group(1)
        tok_val = tok.group(1)
        ref = f"{_DOMAIN}/{slug}"

        # Step 2: get session key
        with cSession(impersonate="chrome120") as sess:
            tk_resp = sess.post(
                f"{_DOMAIN}/get/tk",
                data={"_a": _a_val, "_t": _t_val, "_d": _d_val},
                headers={
                    "User-Agent": _UA,
                    "Referer": ref,
                    "X-Requested-With": "XMLHttpRequest",
                    "Accept": "application/json, text/javascript, */*; q=0.01",
                    "Origin": _DOMAIN,
                },
                timeout=20,
            )
            tk_data = _json.loads(tk_resp.content)
            tk_val = tk_data.get("th")
            if not tk_val:
                raise DDLException("aylink: failed to get session key")

            # Step 3: go2 with fake browser signal
            signal = _json.dumps({
                "t": int(_time.time()), "d": 5,
                "m": {"move": 5, "click": 1, "scroll": 1, "key": 0, "touch": 0, "focus": 1},
                "f": {"webdriver": False, "headless": False, "noPlugins": False, "mobile": False},
            })
            go2_resp = sess.post(
                f"{_DOMAIN}/links/go2",
                data={
                    "alias": slug, "csrf": csrf_val,
                    "tkn": tk_val, "visitor_token": tok_val,
                    "signal": signal,
                },
                headers={
                    "User-Agent": _UA,
                    "Referer": ref,
                    "X-Requested-With": "XMLHttpRequest",
                    "Accept": "application/json, text/javascript, */*; q=0.01",
                    "Origin": _DOMAIN,
                },
                timeout=20,
            )
            go2_data = _json.loads(go2_resp.content)
            dest = go2_data.get("url", "")

        if not dest:
            raise DDLException("aylink: no destination URL in response")

        # Follow bildirim.online intermediate if present
        if "bildirim.online" in dest:
            try:
                r2 = await http.get(dest, headers={"User-Agent": _UA, "Referer": ref},
                                    timeout=_SHORT_TIMEOUT)
                m = _re.search(r"url\s*=\s*'([^']+)'", r2.text)
                if m:
                    dest = m.group(1)
            except NetworkError:
                pass

        return dest

    except DDLException:
        raise
    except Exception as e:
        raise DDLException(f"aylink: {type(e).__name__} — {e}") from e
