"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._scrape_runtime import (
    BeautifulSoup,
    DDLException,
    NetworkError,
    cf,
    sub,
)

async def tamilmv(url: str) -> str:
    """Uses cfscrape — tamilmv has Cloudflare protection."""
    try:
        resp = await cf.get(url)
    except NetworkError as e:
        raise DDLException(f"TamilMV: {type(e).__name__}") from e

    soup = BeautifulSoup(resp.text, "html.parser")
    mag = soup.select('a[href^="magnet:?xt=urn:btih:"]')
    tor = soup.select('a[data-fileext="torrent"]')
    title_str = soup.title.string if soup.title else "Unknown"
    parse_data = f"<b><u>{title_str}</u></b>"

    for no, (t, m) in enumerate(zip(tor, mag), start=1):
        filename = sub(r"www\S+|\- |\.torrent", "", t.string or "")
        parse_data += (
            f"\n\n{no}. <code>{filename}</code>\n"
            f"┖ <b>Links :</b> "
            f"<a href=\"https://t.me/share/url?url={m['href'].split('&')[0]}\"><b>Magnet </b>🧲</a>"
            f"  | <a href=\"{t['href']}\"><b>Torrent 🌐</b></a>"
        )
    return parse_data
