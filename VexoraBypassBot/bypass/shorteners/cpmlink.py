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

async def cpmlink(url: str) -> str:
    """
    cpmlink.co / cpmlink.pro / cpm.link shortener bypass.

    Same token flow as aylink — /get/tk → /links/go2.
    Adapted from KaramelliS/shortlink-bypass.
    """
    import time as _time

    _DOMAIN = "https://cpmlink.pro"
    _UA = (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )

    # Resolve to cpmlink.pro if cpm.link or cpmlink.co
    slug = url.rstrip("/").split("/")[-1]

    try:
        with cSession(impersonate="chrome120") as sess:
            page = sess.get(
                f"{_DOMAIN}/{slug}",
                headers={"User-Agent": _UA},
                timeout=30,
            )
            html = page.text

        _a = _re.search(r"_a\s*=\s*'([^']+)'", html)
        _t = _re.search(r"_t\s*=\s*'([^']+)'", html)
        _d = _re.search(r"_d\s*=\s*'([^']+)'", html)
        csrf = _re.search(r'csrf"\s*value="([^"]+)"', html)
        vtoken = _re.search(r"app\['token'\]\s*=\s*'([^']+)'", html)
        alias = _re.search(r"app\['alias'\]\s*=\s*'([^']+)'", html)

        if not all([_a, _t, _d, csrf, vtoken]):
            raise DDLException("cpmlink: tokens not found on page")

        _a_val = _a.group(1)
        _t_val = _t.group(1)
        _d_val = _d.group(1)
        csrf_val = csrf.group(1)
        vtoken_val = vtoken.group(1)
        slug = alias.group(1) if alias else slug
        ref = f"{_DOMAIN}/{slug}"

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
                raise DDLException("cpmlink: failed to get session key")

            signal = _json.dumps({
                "t": int(_time.time()), "d": 5,
                "m": {"move": 5, "click": 1, "scroll": 1, "key": 0, "touch": 0, "focus": 1},
                "f": {"webdriver": False, "headless": False, "noPlugins": False, "mobile": False},
            })
            go2_resp = sess.post(
                f"{_DOMAIN}/links/go2",
                data={
                    "alias": slug, "csrf": csrf_val,
                    "tkn": tk_val, "visitor_token": vtoken_val,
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
            dest = _json.loads(go2_resp.content).get("url", "")

        if not dest:
            raise DDLException("cpmlink: no destination URL in response")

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
        raise DDLException(f"cpmlink: {type(e).__name__} — {e}") from e
