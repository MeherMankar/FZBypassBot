"""Scrape Movies4u posts while preserving the quality/language link groups."""
from __future__ import annotations

from html import escape
from re import search
from urllib.parse import urljoin

from .._scrape_runtime import (
    BeautifulSoup,
    DDLException,
    NetworkError,
    cf,
    urlparse,
)


async def movies4u(url: str) -> str:
    try:
        response = await cf.get(url)
    except NetworkError as e:
        raise DDLException(f"Movies4u: {type(e).__name__}") from e

    if response.status_code != 200:
        raise DDLException(f"Movies4u: page returned HTTP {response.status_code}")

    soup = BeautifulSoup(response.text, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else "Movies4u"
    content = (
        soup.select_one(".entry-content")
        or soup.select_one("article")
        or soup.select_one("main")
        or soup
    )

    groups: dict[str, list[str]] = {}
    current_group = ""
    in_download_section = False
    seen: set[str] = set()
    page_host = (urlparse(url).hostname or "").lower()

    for element in content.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "a"]):
        if element.name != "a":
            heading = element.get_text(" ", strip=True)
            if not in_download_section:
                if search(r"\bdownload\s+links?\b", heading, flags=2):
                    in_download_section = True
                continue
            if heading and not search(r"\bdownload\s+links?\b", heading, flags=2):
                current_group = heading
            continue

        if not in_download_section or not current_group:
            continue

        label = element.get_text(" ", strip=True)
        if not label:
            label = str(element.get("aria-label") or element.get("title") or "")
        if not label:
            image_labels = []
            for image in element.find_all("img", alt=True):
                image_alt = image.get("alt")
                if isinstance(image_alt, str):
                    image_labels.append(image_alt)
            label = " ".join(image_labels)
        if not label or not search(r"\b(download|batch|zip)\b", label, flags=2):
            continue

        href_value = element.get("href")
        if not isinstance(href_value, str):
            continue
        href = href_value.strip()
        if not href:
            continue
        href = urljoin(url, href)
        parsed = urlparse(href)
        host = (parsed.hostname or "").lower()
        if parsed.scheme.lower() not in {"http", "https"} or not host:
            continue
        if host == page_host or "movies4u" in host.split(".") or href in seen:
            continue

        seen.add(href)
        groups.setdefault(current_group, []).append(
            f'<a href="{escape(href, quote=True)}">{escape(label)}</a>'
        )

    if not groups:
        raise DDLException("Movies4u: no quality/language download links found")

    lines = [f"<b>🎬 {escape(title)}</b>"]
    for group, links in groups.items():
        lines.extend(["", f"<b>{escape(group)}</b>"])
        lines.extend(links)
    return "\n".join(lines)
