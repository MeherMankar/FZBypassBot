"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    BeautifulSoup,
    Config,
    DDLException,
    _json,
    _re,
    _to_thread,
    cSession,
)

async def gplinks(url: str) -> str:
    """
    gplinks.co / gplinks.in — adLinkFly go-link form bypass.

    Uses curl_cffi Chrome impersonation to pass Cloudflare TLS checks.

    ── Flow (updated for GPlinks Flow / GPF plugin) ──────────────────────

    gplinks.co now routes through an intermediary WordPress article page
    (e.g. fakepe.com) using the GPlinks Flow (GPF) plugin, which gates
    the link behind a multi-step ad-viewing countdown.

    1. GET /alias               → subscription gate (gate-btn-skip link)
    2. GET /alias?skip_sub=1   → redirects to intermediary article page
       → Page embeds gpfConfig with rest endpoint + nonce + step count
    3. POST wp-json/gpf/v1/advance (repeat per step, each waits ~30s)
       → {status: "complete", url: "gplinks.co/alias?pid=...&vid=..."}
    4. GET gplinks.co/alias?pid=...&vid=...
       → page with hidden #go-link form (_method + _csrfToken)
    5. POST /links/go  → JSON {url: destination}

    Falls back to old direct go-link form approach for non-GPF pages.
    """
    import time as _time
    import json as _json
    from urllib.parse import urljoin as _urljoin

    _UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
    )

    def _post_go_link(sess, page_url: str, html: str, proxy: str | None = None) -> str:
        """Submit the #go-link form from the final gplinks page and parse the response."""
        soup = BeautifulSoup(html, "html.parser")
        form = soup.select_one("form#go-link")
        if form is None:
            for candidate in soup.find_all("form"):
                if "/links/go" in (candidate.get("action") or ""):
                    form = candidate
                    break
        if form is None:
            raise DDLException("gplinks: go-link form not found on final page")

        form_data = {
            inp.get("name"): inp.get("value", "")
            for inp in form.find_all("input")
            if inp.get("name")
        }
        action = _urljoin(page_url, form.get("action") or "/links/go")
        if not action.startswith("http"):
            action = "https://gplinks.co" + action

        counter_m = _re.search(r'"counter_value"\s*:\s*(\d+)', html)
        counter = int(counter_m.group(1)) if counter_m else 0
        if counter > 0:
            _time.sleep(counter + 1)

        r2 = sess.post(
            action,
            data=form_data,
            headers={
                "Referer": page_url,
                "X-Requested-With": "XMLHttpRequest",
                "Accept": "application/json, text/javascript, */*; q=0.01",
                "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                "Origin": "/".join(page_url.split("/")[:3]),
            },
            allow_redirects=False,
            timeout=20,
        )
        loc = r2.headers.get("Location")
        if loc:
            return _urljoin(str(r2.url), loc)
        try:
            obj = _json.loads(r2.text)
        except Exception:
            raise DDLException(f"gplinks: unexpected go-link response — {r2.text[:200]}")

        dest = obj.get("url") or obj.get("destination") or obj.get("link")
        if isinstance(dest, str) and dest.startswith("http"):
            return dest

        message = str(obj.get("message", ""))
        captcha_markers = ("captcha", "recaptcha", "turnstile")
        if any(marker in message.lower() for marker in captcha_markers):
            raise DDLException("gplinks: CAPTCHA verification required")
        raise DDLException(f"gplinks: {message or 'link resolution failed'}")

    def _run_sync() -> str:
        proxy = Config.next_proxy()
        sess = cSession(
            impersonate="chrome136",
            proxies={"http": proxy, "https": proxy} if proxy else None,
        )
        sess.headers.update({
            "User-Agent": _UA,
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.9",
            "Accept-Language": "en-US,en;q=0.9",
        })

        # Step 1: visit alias page to seed session cookies
        r0 = sess.get(url, allow_redirects=True, timeout=20)
        if r0.status_code >= 400:
            raise DDLException(f"gplinks: HTTP {r0.status_code}")

        html0 = r0.text
        soup0 = BeautifulSoup(html0, "html.parser")

        title = soup0.title.get_text(" ", strip=True).lower() if soup0.title else ""
        # Hard paywall: protected link with no skip available
        if any(m in title for m in ("protected link", "confirm subscription", "gplinks premium")):
            raise DDLException("gplinks: protected/subscription page — cannot bypass")

        # Check for gate-btn-skip link (subscription gate with GPF behind it)
        skip_link = soup0.select_one("a.gate-btn-skip")
        skip_href = skip_link.get("href") if skip_link else None

        # Only raise paywall error if there's no free skip available
        if not skip_href and ("subscription/initiate" in html0 or "PLAN_ID" in html0):
            raise DDLException("gplinks: link is behind a paid subscription — cannot bypass")

        if not skip_href:
            # No gate — try direct go-link form (non-GPF path)
            form = soup0.select_one("form#go-link")
            if form is None:
                for candidate in soup0.find_all("form"):
                    if "/links/go" in (candidate.get("action") or ""):
                        form = candidate
                        break
            if form:
                return _post_go_link(sess, str(r0.url), html0, proxy)
            loc = r0.headers.get("Location")
            if loc:
                return _urljoin(str(r0.url), loc)
            raise DDLException("gplinks: go-link form not found on page")

        # Step 2: GET skip_sub=1 → lands on GPF intermediary article page
        skip_url = skip_href if skip_href.startswith("http") else _urljoin(str(r0.url), skip_href)
        r1 = sess.get(
            skip_url,
            headers={"Referer": str(r0.url)},
            allow_redirects=True,
            timeout=20,
        )
        current_url = str(r1.url)
        html = r1.text

        m_cfg = _re.search(r"var gpfConfig = ({.*?});", html)
        if not m_cfg:
            # No GPF — try direct go-link
            soup1 = BeautifulSoup(html, "html.parser")
            form = soup1.select_one("form#go-link")
            if form:
                return _post_go_link(sess, current_url, html, proxy)
            raise DDLException("gplinks: gpfConfig not found and no go-link form")

        # Step 3: GPF advance loop
        for _step in range(8):
            m_cfg = _re.search(r"var gpfConfig = ({.*?});", html)
            if not m_cfg:
                soup_n = BeautifulSoup(html, "html.parser")
                form = soup_n.select_one("form#go-link")
                if form:
                    return _post_go_link(sess, current_url, html, proxy)
                raise DDLException("gplinks: GPF config disappeared without go-link form")

            try:
                cfg = _json.loads(m_cfg.group(1))
            except Exception:
                raise DDLException("gplinks: could not parse gpfConfig JSON")

            rest = cfg.get("rest")
            nonce = cfg.get("nonce")
            if not rest or not nonce:
                raise DDLException("gplinks: gpfConfig missing rest/nonce")

            origin = "/".join(current_url.split("/")[:3])
            adv_url = rest + "advance"
            adv_headers = {
                "User-Agent": _UA,
                "Referer": current_url,
                "Content-Type": "application/json",
                "X-WP-Nonce": nonce,
                "Origin": origin,
            }

            r_adv = sess.post(adv_url, headers=adv_headers, json={"imps": 1}, timeout=20)
            try:
                data = _json.loads(r_adv.text)
            except Exception:
                raise DDLException(f"gplinks: advance non-JSON — {r_adv.text[:100]}")

            if data.get("status") in ("wait", "retry"):
                wait_sec = int(
                    data.get("seconds")
                    or cfg.get("timing", {}).get("display_seconds")
                    or 30
                )
                _time.sleep(wait_sec + 1)
                r_adv = sess.post(adv_url, headers=adv_headers, json={"imps": 1}, timeout=20)
                try:
                    data = _json.loads(r_adv.text)
                except Exception:
                    raise DDLException(f"gplinks: advance retry non-JSON — {r_adv.text[:100]}")

            status = data.get("status")
            next_url = data.get("url")

            if status == "complete" and next_url:
                r_final = sess.get(
                    next_url,
                    headers={"User-Agent": _UA, "Referer": current_url},
                    allow_redirects=True,
                    timeout=20,
                )
                if "error_code=ip_changed" in str(r_final.url):
                    raise DDLException(
                        "gplinks: ip_changed error — proxy IP changed mid-session"
                    )
                return _post_go_link(sess, str(r_final.url), r_final.text, proxy)

            if status == "next" and next_url:
                r_next = sess.get(
                    next_url,
                    headers={"User-Agent": _UA, "Referer": current_url},
                    allow_redirects=True,
                    timeout=20,
                )
                current_url = str(r_next.url)
                html = r_next.text
                continue

            raise DDLException(
                f"gplinks: unexpected advance status '{status}' — {data.get('message', '')}"
            )

        raise DDLException("gplinks: exceeded maximum GPF step count")

    try:
        return await _to_thread(_run_sync)
    except DDLException:
        raise
    except Exception as e:
        raise DDLException(f"gplinks: {type(e).__name__} — {e}") from e
