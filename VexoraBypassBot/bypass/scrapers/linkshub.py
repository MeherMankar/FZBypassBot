"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._scrape_runtime import (
    BeautifulSoup,
    DDLException,
    NetworkError,
    cf,
    urlparse,
)

async def linkshub(url: str) -> str:
    """Extract DriveHub mirrors from a Linkshub view page."""
    try:
        response = await cf.get(url)
    except NetworkError as e:
        raise DDLException(f"Linkshub: {type(e).__name__}") from e

    soup = BeautifulSoup(response.text, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else "Linkshub"
    links: list[str] = []
    for anchor in soup.find_all("a", href=True):
        href = anchor["href"].strip()
        host = (urlparse(href).hostname or "").lower().removeprefix("www.")
        if (
            host.endswith("drivehub.dad") or host == "hubdrive.pics"
        ) and href not in links:
            links.append(href)

    if not links:
        raise DDLException("Linkshub: no DriveHub mirrors found")

    lines = [f"<b>🎬 {title}</b>", "", "<b>Download Links</b>"]
    for href in links:
        lines.append(f"\n<a href=\"{href}\">Download</a>")
    return "\n".join(lines)
