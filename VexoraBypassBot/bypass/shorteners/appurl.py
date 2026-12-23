"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    BeautifulSoup,
    DDLException,
    NetworkError,
    cf,
)

async def appurl(url: str) -> str:
    """Uses cfscrape — appurl sites have Cloudflare protection."""
    try:
        resp = await cf.get(url, allow_redirects=False)
    except NetworkError as e:
        raise DDLException(f"appurl: {type(e).__name__}") from e
    soup = BeautifulSoup(resp.text, "html.parser")
    items = soup.select('meta[property="og:url"]')
    if not items:
        raise DDLException("appurl: og:url meta tag not found")
    return items[0]["content"]
