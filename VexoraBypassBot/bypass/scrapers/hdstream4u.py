"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._scrape_runtime import (
    BeautifulSoup,
    DDLException,
    NetworkError,
    cf,
)

async def hdstream4u(url: str) -> str:
    """Extract the download URL exposed by an HDStream4u file page."""
    try:
        resp = await cf.get(url)
    except NetworkError as e:
        raise DDLException(f"HDStream4u: {type(e).__name__}") from e

    soup = BeautifulSoup(resp.text, "html.parser")
    download_field = soup.select_one("#tab_down_link textarea")
    download_url = download_field.get_text(strip=True) if download_field else ""
    if not download_url.startswith(("http://", "https://")):
        raise DDLException("HDStream4u: download link not found on page")

    try:
        download_resp = await cf.get(download_url)
    except NetworkError as e:
        raise DDLException(f"HDStream4u: download page unavailable ({type(e).__name__})") from e
    if "downloads disabled for this file" in download_resp.text.lower():
        raise DDLException("HDStream4u: downloads are disabled for this file")

    return download_url
