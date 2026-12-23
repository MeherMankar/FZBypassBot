"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._dlinks_runtime import (
    BeautifulSoup,
    Config,
    DDLException,
    NetworkError,
    asyncio,
    cf,
    create_task,
    gather,
    get_dl,
    urlparse,
)

from ..ddl_sites.sharer_scraper import sharer_scraper

async def appflix(url: str) -> str:
    """Uses cfscrape for page fetches (Cloudflare on landing pages)."""

    async def appflix_single(file_url: str) -> str:
        try:
            r0 = await cf.get(file_url)
            file_url = r0.url
            r1 = await cf.get(file_url, allow_redirects=False)
        except NetworkError as e:
            raise DDLException(f"appflix: {type(e).__name__}") from e

        soup = BeautifulSoup(r1.text, "html.parser")
        ss = soup.select("li[class^='list-group-item']")
        if len(ss) < 3:
            raise DDLException("appflix: unexpected page structure (< 3 list items)")
        dbotv2 = (
            dbot[0]["href"]
            if "gdflix" in file_url and (dbot := soup.select("a[href*='drivebot.lol']"))
            else None
        )
        try:
            d_link = await sharer_scraper(file_url)
        except Exception as e:
            if not dbotv2:
                raise DDLException(str(e)) from e
            d_link = str(e)

        parse_txt = (
            f"┏<b>Name:</b> <code>{ss[0].string.split(':')[1]}</code>\n"
            f"┠<b>Size:</b> <code>{ss[2].string.split(':')[1]}</code>\n"
            f"┠<b>Source:</b> <code>{file_url}</code>"
        )
        if dbotv2:
            parse_txt += f"\n┠<b>DriveBot V2:</b> <a href='{dbotv2}'>Click Here</a>"
        if d_link and Config.DIRECT_INDEX:
            temp_link = await asyncio.to_thread(get_dl, d_link)
            parse_txt += f"\n┠<b>Temp Index:</b> <a href='{temp_link}'>Click Here</a>"
        parse_txt += f"\n┗<b>GDrive:</b> <a href='{d_link}'>Click Here</a>"
        return parse_txt

    if "/pack/" in url:
        try:
            r0 = await cf.get(url)
            url = r0.url
            r1 = await cf.get(url)
        except NetworkError as e:
            raise DDLException(f"appflix pack: {type(e).__name__}") from e

        soup = BeautifulSoup(r1.text, "html.parser")
        p_url = urlparse(url)
        body = ""
        atasks = [
            create_task(
                appflix_single(f"{p_url.scheme}://{p_url.hostname}" + a["href"])
            )
            for a in soup.select("a[href^='/file/']")
        ]
        completed_tasks = await gather(*atasks, return_exceptions=True)
        for bp_link in completed_tasks:
            body += "\n\n" + (str(bp_link) if isinstance(bp_link, Exception) else bp_link)
        title = soup.title.string if soup.title else "Pack"
        return f"┏<b>Name:</b> <code>{title}</code>\n┗<b>Source:</b> <code>{url}</code>{body}"

    return await appflix_single(url)
