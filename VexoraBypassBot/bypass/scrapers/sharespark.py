"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._scrape_runtime import (
    BeautifulSoup,
    DDLException,
    NavigableString,
    NetworkError,
    Tag,
    cf,
    match,
    sub,
)

async def sharespark(url: str) -> str:
    """
    Scrapes ShareSpark article pages for GDToT download links.
    Uses cfscrape — ShareSpark uses Cloudflare.
    Raises DDLException instead of returning None when no links are found.
    """
    try:
        res = await cf.get("?action=printpage;".join(url.split("?")))
    except NetworkError as e:
        raise DDLException(f"ShareSpark: {type(e).__name__}") from e

    soup = BeautifulSoup(res.text, "html.parser")
    gd_txt = ""

    for br in soup.findAll("br"):
        next_s = br.nextSibling
        if not (next_s and isinstance(next_s, NavigableString)):
            continue
        next2_s = next_s.nextSibling
        if not (next2_s and isinstance(next2_s, Tag) and next2_s.name == "br"):
            continue
        if not str(next_s).strip():
            continue
        if match(r"^(480p|720p|1080p)(.+)? Links:\Z", next_s):
            gd_txt += f'<b>{next_s.replace("Links:", "GDToT Links :")}</b>\n\n'
        for s in next_s.split():
            ns = sub(r"\(|\)", "", s)
            if match(r"https?://.+\.gdtot\.\S+", ns):
                try:
                    page_r = await cf.get(ns)
                    page_soup = BeautifulSoup(page_r.text, "html.parser")
                    items = page_soup.select('meta[property^="og:description"]')
                    if items:
                        parse_data = (
                            items[0]["content"]
                            .replace("Download ", "")
                            .rsplit("-", maxsplit=1)
                        )
                        gd_txt += (
                            f"┎ <b>Name :</b> {parse_data[0]}\n"
                            f"┠ <b>Size :</b> {parse_data[-1]}\n"
                            f"┃\n"
                            f"┖ <b>GDTot :</b> {ns}\n\n"
                        )
                except (NetworkError, Exception):
                    gd_txt += f"┖ <b>GDTot :</b> {ns}\n\n"
            elif match(r"https?://pastetot\.\S+", ns):
                nxt = sub(r"\(|\)|(https?://pastetot\.\S+)", "", next_s)
                gd_txt += f"\n<b>{nxt}</b>\n┖ {ns}\n"

        # Hard limit to prevent Telegram message overflow
        if len(gd_txt) > 4000:
            break

    if not gd_txt:
        raise DDLException("ShareSpark: no GDToT links found on page")
    return gd_txt
