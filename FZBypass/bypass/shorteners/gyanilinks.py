"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    BeautifulSoup,
    DDLException,
    NetworkError,
    _MOBILE_UA,
    _SHORT_TIMEOUT,
    _json,
    asleep,
    http,
)

async def gyanilinks(url: str) -> str:
    """Uses httpx — standard countdown shortener (bloggingaro backend)."""
    code = url.split("/")[-1]
    ua = _MOBILE_UA
    DOMAIN = "https://go.bloggingaro.com"
    hdrs1 = {"Referer": "https://tech.hipsonyc.com/", "User-Agent": ua}
    hdrs2 = {"Referer": "https://hipsonyc.com/", "User-Agent": ua}
    try:
        r1 = await http.get(f"{DOMAIN}/{code}", headers=hdrs1, timeout=_SHORT_TIMEOUT)
        cookies = dict(r1.headers.get("set-cookie", "").split("=", 1))  # minimal parse
        # Re-use the httpx client but pass cookies extracted from r1
        # We need the actual cookie jar — use httpx cookie parsing
        import httpx as _httpx
        jar: dict[str, str] = {}
        for ch in r1.headers.get_list("set-cookie") if hasattr(r1.headers, "get_list") else []:
            kv = ch.split(";")[0].strip()
            if "=" in kv:
                k, v = kv.split("=", 1)
                jar[k.strip()] = v.strip()

        r2 = await http.get(
            f"{DOMAIN}/{code}",
            headers=hdrs2,
            cookies=jar,
            timeout=_SHORT_TIMEOUT,
        )
        html = r2.text
    except NetworkError as e:
        raise DDLException(f"gyanilinks: {type(e).__name__}") from e

    soup = BeautifulSoup(html, "html.parser")
    data = {inp.get("name"): inp.get("value") for inp in soup.find_all("input")}
    await asleep(5)
    try:
        resp = await http.post(
            f"{DOMAIN}/links/go",
            data=data,
            headers={
                "X-Requested-With": "XMLHttpRequest",
                "User-Agent": ua,
                "Referer": f"{DOMAIN}/{code}",
            },
            cookies=jar,
            timeout=_SHORT_TIMEOUT,
        )
    except NetworkError as e:
        raise DDLException(f"gyanilinks: POST failed — {e}") from e

    ct = resp.headers.get("content-type", "")
    if "application/json" in ct:
        result = _json.loads(resp.content)
        if "url" in result:
            return result["url"]
    raise DDLException("gyanilinks: no URL in response")
