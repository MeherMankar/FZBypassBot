"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._scrape_runtime import (
    BeautifulSoup,
    DDLException,
    NetworkError,
    cf,
    urlparse,
)

async def katlinks(url: str) -> str:
    """Scrape KatLinks WordPress posts for their download mirrors."""
    try:
        response = await cf.get(url)
    except NetworkError as e:
        raise DDLException(f"KatLinks: {type(e).__name__}") from e

    soup = BeautifulSoup(response.text, "html.parser")
    article = soup.select_one("article") or soup
    title = (
        article.select_one(".entry-title").get_text(" ", strip=True)
        if article.select_one(".entry-title")
        else "KatLinks"
    )
    allowed_hosts = (
        "send.now",
        "gdflix",
        "filebee",
        "gkyfilehost",
        "filepress",
        "hubcloud",
        "hubdrive",
        "drivehub",
    )
    links: list[tuple[str, str]] = []
    seen: set[str] = set()
    for anchor in article.find_all("a", href=True):
        href = anchor["href"].strip()
        host = (urlparse(href).hostname or "").lower().removeprefix("www.")
        if (
            any(label in host for label in allowed_hosts)
            and href not in seen
        ):
            seen.add(href)
            label = anchor.get_text(" ", strip=True) or host
            links.append((label, href))

    if not links:
        raise DDLException("KatLinks: no download mirrors found")

    lines = [f"<b>🎬 {title}</b>", "", "<b>Download Links</b>"]
    for label, href in links:
        lines.append(f"\n<b>{label}</b>\n<a href=\"{href}\">Download</a>")
    return "\n".join(lines)
