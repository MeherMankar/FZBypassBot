"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._scrape_runtime import (
    BeautifulSoup,
    DDLException,
    NetworkError,
    cf,
)

async def skymovieshd(url: str) -> str:
    """Uses cfscrape — skymovieshd has Cloudflare protection."""
    try:
        r = await cf.get(url, allow_redirects=False)
    except NetworkError as e:
        raise DDLException(f"SkyMoviesHD: {type(e).__name__}") from e

    soup = BeautifulSoup(r.text, "html.parser")
    t = soup.select('div[class^="Robiul"]')
    if not t:
        raise DDLException("SkyMoviesHD: title element not found")
    gd_txt = f"<i>{t[-1].text.replace('Download ', '')}</i>"
    _cache: list[str] = []

    for link in soup.select('a[href*="howblogs.xyz"]'):
        if link["href"] in _cache:
            continue
        _cache.append(link["href"])
        gd_txt += f"\n\n<b>{link.text} :</b> \n"
        try:
            nsoup_r = await cf.get(link["href"], allow_redirects=False)
            nsoup = BeautifulSoup(nsoup_r.text, "html.parser")
            atag = nsoup.select('div[class="cotent-box"] > a[href]')
            for no, a in enumerate(atag, start=1):
                gd_txt += f"{no}. {a['href']}\n"
        except NetworkError:
            gd_txt += "<i>Error fetching links</i>\n"

    return gd_txt
