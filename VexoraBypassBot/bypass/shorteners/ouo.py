"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    BeautifulSoup,
    Config,
    DDLException,
    cSession,
    recaptchaV3,
    urlparse,
)

async def ouo(url: str) -> str:
    """
    Uses curl_cffi — ouo.press requires Chrome TLS fingerprint; neither
    httpx nor cfscrape replicates it.  Uses chrome136 impersonation + proxy
    to bypass Cloudflare's datacenter IP block on Render/cloud hosts.
    """
    from re import compile as _compile
    tempurl = url.replace("ouo.io", "ouo.press")
    p = urlparse(tempurl)
    oid = tempurl.split("/")[-1]

    proxy = Config.next_proxy()
    proxies = {"https": proxy, "http": proxy} if proxy else None

    client = cSession(
        headers={
            "authority": "ouo.press",
            "accept": "text/html,application/xhtml+xml,*/*;q=0.8",
            "accept-language": "en-GB,en-US;q=0.9,en;q=0.8",
            "cache-control": "max-age=0",
            "referer": "http://www.google.com/ig/adde?moduleurl=",
            "upgrade-insecure-requests": "1",
        },
        proxies=proxies,
    )
    res = client.get(tempurl, impersonate="chrome136", timeout=30)
    next_url = f"{p.scheme}://{p.hostname}/go/{oid}"

    for _ in range(2):
        if res.headers.get("Location"):
            break
        bs4 = BeautifulSoup(res.content, "lxml")
        if not bs4.form:
            raise DDLException(
                f"ouo: page blocked (no form) — status {res.status_code}. "
                "ouo.press is Cloudflare-protected; ensure PROXY_URL is set."
            )
        inputs = bs4.form.findAll("input", {"name": _compile(r"token$")})
        data = {inp.get("name"): inp.get("value") for inp in inputs}
        data["x-token"] = await recaptchaV3()
        res = client.post(
            next_url,
            data=data,
            headers={"content-type": "application/x-www-form-urlencoded"},
            allow_redirects=False,
            impersonate="chrome136",
            timeout=30,
        )
        next_url = f"{p.scheme}://{p.hostname}/xreallcygo/{oid}"

    location = res.headers.get("Location")
    if not location:
        raise DDLException("ouo: no redirect Location header in response")
    return location
