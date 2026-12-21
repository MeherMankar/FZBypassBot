"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._scrape_runtime import (
    BeautifulSoup,
    DDLException,
    NetworkError,
    cf,
    urlparse,
)

async def hdwebmovies(url: str) -> str:
    """
    Scrape HDWebMovies pages for TMBCloud quality and episode links.

    Movie pages expose ``download`` URLs, while series pages also expose
    ``drivepacks.php`` URLs whose pages contain individual episode downloads.
    """
    try:
        response = await cf.get(url)
    except NetworkError as e:
        raise DDLException(f"HDWebMovies: {type(e).__name__}") from e

    soup = BeautifulSoup(response.text, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else "HDWebMovies"
    content = soup.select_one("article") or soup.select_one("main") or soup
    quality_links: dict[str, list[str]] = {}
    pack_pages: list[str] = []
    seen: set[str] = set()

    for anchor in content.find_all("a", href=True):
        href = anchor["href"].strip()
        if not href.startswith(("http://", "https://")):
            continue
        host = (urlparse(href).hostname or "").lower().removeprefix("www.")
        if not (host == "tmbcloud.dev" or host == "tmbcloud.lol"):
            continue
        label = anchor.get_text(" ", strip=True) or "Download"
        if "drivepacks.php" in href:
            if href not in pack_pages:
                pack_pages.append(href)
        elif "/download/" in href and href not in seen:
            seen.add(href)
            quality_links.setdefault(label, []).append(href)

    for pack_page in pack_pages:
        try:
            pack_response = await cf.get(pack_page)
        except NetworkError as e:
            raise DDLException(
                f"HDWebMovies: drive pack unavailable ({type(e).__name__})"
            ) from e
        pack_soup = BeautifulSoup(pack_response.text, "html.parser")
        for anchor in pack_soup.find_all("a", href=True):
            href = anchor["href"].strip()
            if "/download/" not in href or href in seen:
                continue
            host = (urlparse(href).hostname or "").lower().removeprefix("www.")
            if host not in {"tmbcloud.dev", "tmbcloud.lol"}:
                continue
            seen.add(href)
            label = anchor.get_text(" ", strip=True) or "Episode"
            quality_links.setdefault("Drive Pack", []).append(href)

    if not quality_links:
        raise DDLException("HDWebMovies: no TMBCloud download links found")

    lines = [f"<b>🎬 {title}</b>"]
    for label, links in quality_links.items():
        lines.extend(["", f"<b>{label}</b>"])
        lines.extend(f'<a href="{link}">Download</a>' for link in links)
    return "\n".join(lines)
