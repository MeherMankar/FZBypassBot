"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._dlinks_runtime import (
    Config,
    DDLException,
    DOTALL,
    NetworkError,
    _json,
    asyncio,
    cf,
    etree,
    findall,
    get_dl,
)

async def sharerpw(url: str, force: bool = False) -> str:
    """Uses cfscrape — sharer.pw has Cloudflare protection."""
    if not Config.XSRF_TOKEN and not Config.LARAVEL_SESSION:
        raise DDLException("XSRF_TOKEN or LARAVEL_SESSION not Provided!")

    cookies = {
        "XSRF-TOKEN": Config.XSRF_TOKEN,
        "laravel_session": Config.LARAVEL_SESSION,
    }
    try:
        resp = await cf.get(url, cookies=cookies, fresh=True)
    except NetworkError as e:
        raise DDLException(f"sharerpw: {type(e).__name__}") from e

    parse_txt_items = findall(r">(.*?)<\/td>", resp.text)
    try:
        ddl_btn = etree.HTML(resp.content).xpath("//button[@id='btndirect']")
        token = findall(r"_token\s=\s'(.*?)'", resp.text, DOTALL)[0]
    except (IndexError, TypeError):
        raise DDLException("sharerpw: could not extract CSRF token from page")

    data: dict = {"_token": token}
    if not force:
        data["nl"] = 1
    hdrs = {
        "content-type": "application/x-www-form-urlencoded; charset=UTF-8",
        "x-requested-with": "XMLHttpRequest",
    }
    try:
        res_r = await cf.post(url + "/dl", data=data, headers=hdrs, cookies=cookies, fresh=True)
        res = _json.loads(res_r.content)
    except (NetworkError, _json.JSONDecodeError) as e:
        raise DDLException(f"sharerpw: POST failed — {e}") from e

    # Build header from parse_txt_items safely
    def _safe(idx: int) -> str:
        return parse_txt_items[idx] if len(parse_txt_items) > idx else "N/A"

    parse_data = (
        f"┏<b>Name:</b> <code>{_safe(2)}</code>\n"
        f"┠<b>Size:</b> <code>{_safe(8)}</code>\n"
        f"┠<b>Added On:</b> <code>{_safe(11)}</code>\n"
    )
    if res.get("status") == 0:
        if Config.DIRECT_INDEX:
            temp_link = await asyncio.to_thread(get_dl, res["url"])
            parse_data += f"\n┠<b>Temp Index:</b> <a href='{temp_link}'>Click Here</a>"
        return parse_data + f"\n┗<b>GDrive:</b> <a href='{res['url']}'>Click Here</a>"
    if res.get("status") == 2:
        msg = res.get("message", "").replace("<br/>", "\n")
        return parse_data + f"\n┗<b>Error:</b> {msg}"
    if ddl_btn and not force:
        return await sharerpw(url, force=True)
    raise DDLException(f"sharerpw: unexpected status {res.get('status')}")
