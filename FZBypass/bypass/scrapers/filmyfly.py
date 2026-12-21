"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._scrape_runtime import (
    BeautifulSoup,
    DDLException,
    NetworkError,
    cf,
    urlparse,
)

async def filmyfly(url: str) -> str:
    """
    Scrape FilmyFly/FilmyFiy pages through their Linkmake download pages.

    FilmyFly-family posts expose one Linkmake URL. Linkmake then lists the
    quality/size-labelled filesdl.in mirrors for the title.
    """
    try:
        response = await cf.get(url)
    except NetworkError as e:
        raise DDLException(f"FilmyFly: {type(e).__name__}") from e

    soup = BeautifulSoup(response.text, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else "FilmyFly"
    linkmake_url = next(
        (
            anchor["href"].strip()
            for anchor in soup.find_all("a", href=True)
            if (urlparse(anchor["href"]).hostname or "").lower().removeprefix("www.")
            == "linkmake.in"
            and "/view/" in anchor["href"]
        ),
        None,
    )
    if not linkmake_url:
        raise DDLException("FilmyFly: Linkmake download page not found")

    try:
        linkmake_response = await cf.get(linkmake_url)
    except NetworkError as e:
        raise DDLException(f"FilmyFly: Linkmake unavailable ({type(e).__name__})") from e

    linkmake_soup = BeautifulSoup(linkmake_response.text, "html.parser")
    links: list[tuple[str, str]] = []
    seen: set[str] = set()
    for anchor in linkmake_soup.find_all("a", href=True):
        href = anchor["href"].strip()
        host = (urlparse(href).hostname or "").lower().removeprefix("www.")
        if (
            host == "filesdl.in"
            or host.endswith(".filesdl.in")
        ) and href not in seen:
            seen.add(href)
            label = anchor.get_text(" ", strip=True) or "Download"
            links.append((label, href))

    if not links:
        raise DDLException("FilmyFly: no filesdl download links found")

    lines = [f"<b>🎬 {title}</b>", "", "<b>Download Links</b>"]
    lines.extend(f'<a href="{href}">{label}</a>' for label, href in links)
    return "\n".join(lines)
