"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._dlinks_runtime import (
    BeautifulSoup,
    Config,
    DDLException,
    NetworkError,
    asyncio,
    cf,
    findall,
    get_dl,
    urlparse,
)

async def gdtot(url: str) -> str:
    """
    Uses cfscrape — GDToT pages have Cloudflare JS challenges.
    All calls are routed through cf adapter (asyncio.to_thread).
    """
    try:
        r0 = await cf.get(url)
        url = r0.url
        p_url = urlparse(url)
        res = await cf.post(
            f"{p_url.scheme}://{p_url.hostname}/ddl",
            data={"dl": url.split("/")[-1]},
        )
    except NetworkError as e:
        raise DDLException(f"GDToT: {type(e).__name__}") from e

    if (
        drive_link := findall(r"myDl\('(.*?)'\)", res.text)
    ) and "drive.google.com" in drive_link[0]:
        d_link = drive_link[0]
    elif Config.GDTOT_CRYPT:
        try:
            await cf.get(url, cookies={"crypt": Config.GDTOT_CRYPT})
            p_url = urlparse(url)
            js_script = await cf.post(
                f"{p_url.scheme}://{p_url.hostname}/dld",
                data={"dwnld": url.split("/")[-1]},
            )
        except NetworkError as e:
            raise DDLException(f"GDToT: {type(e).__name__}") from e
        g_id = findall("gd=(.*?)&", js_script.text)
        try:
            from base64 import b64decode
            decoded_id = b64decode(str(g_id[0])).decode("utf-8")
        except Exception:
            raise DDLException(
                "GDToT: Try in your browser — file not found or user limit exceeded!"
            )
        d_link = f"https://drive.google.com/open?id={decoded_id}"
    else:
        raise DDLException(
            "GDToT: Drive Link not found. GDTOT_CRYPT not provided!"
        )

    try:
        page_r = await cf.get(url)
    except NetworkError as e:
        raise DDLException(f"GDToT: {type(e).__name__}") from e

    soup = BeautifulSoup(page_r.text, "html.parser")
    items = soup.select('meta[property^="og:description"]')
    if not items:
        raise DDLException("GDToT: og:description meta not found")
    parse_data = items[0]["content"].replace("Download ", "").rsplit("-", maxsplit=1)
    parse_txt = (
        f"┏<b>Name:</b> <code>{parse_data[0]}</code>\n"
        f"┠<b>Size:</b> <code>{parse_data[-1]}</code>\n"
        f"┠<b>GDToT:</b> <a href=\"{url}\">Click Here</a>\n"
    )
    if Config.DIRECT_INDEX:
        temp_link = await asyncio.to_thread(get_dl, d_link)
        parse_txt += f"┠<b>Temp Index:</b> <a href='{temp_link}'>Click Here</a>\n"
    parse_txt += f"┗<b>GDrive:</b> <a href='{d_link}'>Click Here</a>"
    return parse_txt
