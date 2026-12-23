"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._scrape_runtime import (
    BeautifulSoup,
    DDLException,
    NetworkError,
    _SHORT_TIMEOUT,
    cf,
    http,
    urlparse,
)

async def kayoanime(url: str) -> str:
    """Uses cfscrape — kayoanime has Cloudflare protection."""
    try:
        resp = await cf.get(url)
    except NetworkError as e:
        raise DDLException(f"Kayoanime: {type(e).__name__}") from e

    soup = BeautifulSoup(resp.text, "html.parser")
    gdlinks = soup.select('a[href*="drive.google.com"], a[href*="tinyurl"]')
    prsd = f"<b>{soup.title.string if soup.title else 'Unknown'}</b>"
    gd_txt = "GDrive"

    for n, gd in enumerate(gdlinks, start=1):
        link = gd["href"]
        if "tinyurl" in link:
            try:
                r = await http.get(link, follow_redirects=True, timeout=_SHORT_TIMEOUT)
                link = r.url
                domain = urlparse(link).hostname or ""
                gd_txt = (
                    "Mega" if "mega" in domain
                    else "G Group" if "groups" in domain
                    else "Direct Link"
                )
            except NetworkError:
                pass
        prsd += f"\n\n{n}. <i><b>{gd.string}</b></i>\n┗ <b>Links :</b> <a href='{link}'><b>{gd_txt}</b></a>"

    return prsd
