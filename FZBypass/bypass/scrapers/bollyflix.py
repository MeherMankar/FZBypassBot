"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._scrape_runtime import (
    BeautifulSoup,
    DDLException,
    NetworkError,
    cf,
    urlparse,
)

async def bollyflix(url: str) -> str:
    """
    Scrape Bollyflix movie/series pages for supported DDL mirror links.

    Bollyflix pages are WordPress-style index pages. Download buttons may be
    grouped below quality headings and commonly point to GDFlix, HubCloud,
    HubDrive, DriveHub, or related mirror hosts.
    """
    try:
        response = await cf.get(url)
    except NetworkError as e:
        raise DDLException(f"Bollyflix: {type(e).__name__}") from e

    soup = BeautifulSoup(response.text, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else "Bollyflix"
    content = (
        soup.select_one("article")
        or soup.select_one("div.entry-content")
        or soup.select_one("main")
        or soup
    )
    mirror_hosts = (
        "gdflix", "hubcloud", "hubdrive", "drivehub", "drivescript",
        "gdtot", "filepress", "appdrive", "katdrive", "drivefire",
        "filebee", "pressbee", "hdstream4u", "hubstream",
    )
    sections: dict[str, list[str]] = {}
    heading = "Download Links"
    seen: set[str] = set()

    for element in content.find_all(["h2", "h3", "h4", "strong", "a"]):
        if element.name in {"h2", "h3", "h4"}:
            heading = element.get_text(" ", strip=True) or heading
            continue
        if element.name == "strong":
            text = element.get_text(" ", strip=True)
            if any(
                token in text.upper()
                for token in ("480P", "720P", "1080P", "2160P", "4K", "DOWNLOAD")
            ):
                heading = text
            continue

        href = element.get("href", "").strip()
        if not href.startswith(("http://", "https://")) or href in seen:
            continue
        host = (urlparse(href).hostname or "").lower().removeprefix("www.")
        if any(
            host == mirror
            or host.startswith(f"{mirror}.")
            or host.endswith(f".{mirror}")
            or f".{mirror}." in host
            for mirror in mirror_hosts
        ):
            seen.add(href)
            label = element.get_text(" ", strip=True) or "Download"
            sections.setdefault(heading, []).append(f'<a href="{href}">{label}</a>')

    if not sections:
        raise DDLException("Bollyflix: no supported download links found")

    lines = [f"<b>🎬 {title}</b>"]
    for section, links in sections.items():
        lines.extend(["", f"<b>{section}</b>", " | ".join(links)])
    return "\n".join(lines)
