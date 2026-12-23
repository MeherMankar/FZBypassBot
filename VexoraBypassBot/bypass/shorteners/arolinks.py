"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    BeautifulSoup,
    DDLException,
    _json,
    _to_thread,
)

async def arolinks(url: str) -> str:
    """
    arolinks.com — pure-HTTP bypass via techmint/onlinewish chain + referer trick.

    Confirmed flow (Oct 2026, discovered via CDP spy):
      1. GET arolinks.com/<code>  → set refXXX + gt_uc_ + AppSession cookies
      2. GET techmint.in/studyeducations/?universtityeducations=  → article 1
      3. GET article 1
      4. GET techmint.in/readmore/  → next landing URL
      5. GET techmint.in/studyeducations/?educationsscholorships=&pgtr=10&st=2  → article 2
      6. GET article 2
      7. GET onlinewish.in/studyblogs/educationsunivrsties/?univrsityinsurances=  → ow article
      8. GET ow article
      9. GET onlinewish.in/readmore/  â† establishes onlinewish.in session
      10. GET arolinks.com/<code> with Referer: https://onlinewish.in/
          → server returns go-link form or gt-link anchor (no timer!)
      11. Return gt-link href or POST /links/go
    """
    import re as _re2
    import time as _time

    _UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
    )
    code = url.rstrip("/").split("/")[-1]

    def _run_sync() -> str:
        import requests as _req

        # Use plain requests for the chain (no CF challenges on techmint/onlinewish)
        s = _req.Session()
        s.headers.update({"User-Agent": _UA})

        def _js_redirect(text: str) -> str | None:
            match = _re2.search(
                r"""(?:window|document)\.location(?:\.href)?\s*=\s*
                ["']((?:https?:)?(?:\\?/\\?/|//)[^"']+)["']""",
                text,
                _re2.IGNORECASE | _re2.VERBOSE,
            )
            if not match:
                return None
            return match.group(1).replace("\\/", "/")

        # Step 1: GET arolinks → set refXXX + gt_uc_ cookies
        r1 = s.get(url, timeout=15)
        if r1.status_code != 200:
            raise DDLException(f"arolinks: HTTP {r1.status_code}")

        m = _re2.search(r'href=["\x27](https://techmint\.in[^"\']+)["\x27]', r1.text)
        partner = m.group(1).replace("&amp;", "&") if m else None
        if not partner:
            raise DDLException("arolinks: techmint URL not found in page")

        # Step 2: techmint landing 1 → article 1
        r2 = s.get(partner, headers={"Referer": url}, timeout=30)
        if r2.status_code >= 500:
            raise DDLException(f"arolinks: techmint down (HTTP {r2.status_code})")
        art1 = _js_redirect(r2.text)
        if not art1:
            raise DDLException("arolinks: techmint landing 1 JS redirect not found")
        s.get(art1, headers={"Referer": partner}, timeout=15)

        # Step 3: techmint readmore → second landing
        r_rm = s.get("https://techmint.in/readmore/", headers={"Referer": art1}, timeout=15)
        tl2 = _js_redirect(r_rm.text) or \
              f"https://techmint.in/studyeducations/?educationsscholorships={code}&pgtr=10&st=2"

        # Step 4: techmint landing 2 → article 2
        r3 = s.get(tl2, headers={"Referer": art1}, timeout=15)
        art2 = _js_redirect(r3.text) or art1
        s.get(art2, headers={"Referer": tl2}, timeout=15)

        # Step 5: onlinewish landing → article
        ow1 = f"https://onlinewish.in/studyblogs/educationsunivrsties/?univrsityinsurances={code}"
        r4 = s.get(ow1, headers={"Referer": art2}, timeout=15)
        ow_art = _js_redirect(r4.text)
        if ow_art:
            s.get(ow_art, headers={"Referer": ow1}, timeout=15)

        # Step 6: onlinewish readmore — establishes onlinewish.in domain session
        s.get("https://onlinewish.in/readmore/",
              headers={"Referer": ow_art or ow1}, timeout=15)

        # Step 7: hit arolinks with onlinewish.in referer via cloudscraper.
        # cloudscraper attempts to execute Cloudflare's JS challenge (via Node.js
        # or its built-in interpreter) which gets past the CF bot score gate that
        # blocks plain HTTP clients and curl_cffi on this final page.
        import cloudscraper as _cs
        sess = _cs.create_scraper(
            browser={"browser": "chrome", "platform": "windows", "mobile": False}
        )
        # Transfer arolinks cookies from the requests session
        for cookie in s.cookies:
            if "arolinks" in (cookie.domain or ""):
                sess.cookies.set(cookie.name, cookie.value, domain=cookie.domain)
        # Also set by name for cookies without domain info
        for name in ("refNqtedK", f"ref{code}", "gt_uc_", "AppSession"):
            val = s.cookies.get(name)
            if val:
                sess.cookies.set(name, val, domain="arolinks.com")

        rf = sess.get(url, headers={"Referer": "https://onlinewish.in/",
                                    "User-Agent": _UA}, timeout=30)
        if rf.status_code != 200:
            raise DDLException(f"arolinks: final page HTTP {rf.status_code}")

        soup_f = BeautifulSoup(rf.text, "html.parser")

        # Fast path: gt-link anchor already has destination
        gt_link = soup_f.find("a", id="gt-link",
                              href=lambda h: h and h.startswith("http"))
        if gt_link:
            return gt_link["href"]

        # Standard go-link form
        golink = soup_f.select_one("form#go-link")
        if not golink:
            raise DDLException(
                f"arolinks: go-link form not found on final page — "
                "onlinewish.in session may not have been established"
            )
        hidden = {
            inp.get("name"): inp.get("value", "")
            for inp in golink.find_all("input")
            if inp.get("name")
        }
        action = golink.get("action") or "/links/go"
        if not action.startswith("http"):
            action = f"https://arolinks.com{action}"

        counter_m = _re2.search(r'"counter_value"\s*:\s*(\d+)', rf.text)
        counter = int(counter_m.group(1)) if counter_m else 0
        if counter > 0:
            _time.sleep(counter + 1)

        r_go = sess.post(
            action, data=hidden,
            headers={"Referer": str(rf.url), "X-Requested-With": "XMLHttpRequest"},
            timeout=20,
        )
        try:
            result = _json.loads(r_go.content)
        except Exception:
            raise DDLException(f"arolinks: non-JSON response — {r_go.text[:200]}")
        dest = result.get("url")
        if not dest:
            raise DDLException(f"arolinks: {result.get('message', 'no URL in response')}")
        return dest

    try:
        return await _to_thread(_run_sync)
    except DDLException:
        raise
    except Exception as exc:
        raise DDLException(f"arolinks: {type(exc).__name__} — {exc}") from exc
