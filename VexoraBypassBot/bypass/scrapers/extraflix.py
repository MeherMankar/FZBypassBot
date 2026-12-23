"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._scrape_runtime import (
    BeautifulSoup,
    DDLException,
    NetworkError,
    cf,
    urlparse,
)

async def extraflix(url: str) -> str:
    """
    Scrape ExtraFlix movie pages and their Linkshub mirror pages.

    ExtraFlix posts expose quality-specific ``links.linkshub.fun/view/...``
    buttons. Each Linkshub page then lists one or more DriveHub mirrors.
    """
    try:
        response = await cf.get(url)
    except NetworkError as e:
        raise DDLException(f"ExtraFlix: {type(e).__name__}") from e

    soup = BeautifulSoup(response.text, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else "ExtraFlix"
    mirror_pages: list[str] = []
    seen_pages: set[str] = set()

    for anchor in soup.find_all("a", href=True):
        href = anchor["href"].strip()
        host = (urlparse(href).hostname or "").lower().removeprefix("www.")
        if host == "links.linkshub.fun" and "/view/" in href and href not in seen_pages:
            seen_pages.add(href)
            mirror_pages.append(href)

    if not mirror_pages:
        raise DDLException("ExtraFlix: no Linkshub download pages found")

    links: list[tuple[str, str]] = []
    seen_links: set[str] = set()
    for mirror_page in mirror_pages:
        try:
            mirror_response = await cf.get(mirror_page)
        except NetworkError as e:
            raise DDLException(
                f"ExtraFlix: mirror page unavailable ({type(e).__name__})"
            ) from e

        mirror_soup = BeautifulSoup(mirror_response.text, "html.parser")
        filename = (
            mirror_soup.title.get_text(" ", strip=True)
            if mirror_soup.title
            else "Download"
        )
        for anchor in mirror_soup.find_all("a", href=True):
            href = anchor["href"].strip()
            host = (urlparse(href).hostname or "").lower().removeprefix("www.")
            if (
                host.endswith("drivehub.dad")
                or host == "hubdrive.pics"
            ) and href not in seen_links:
                seen_links.add(href)
                links.append((filename, href))

    if not links:
        raise DDLException("ExtraFlix: no DriveHub mirrors found")

    lines = [f"<b>🎬 {title}</b>", "", "<b>Download Links</b>"]
    for filename, href in links:
        lines.append(f"\n<b>{filename}</b>\n<a href=\"{href}\">Download</a>")
    return "\n".join(lines)
