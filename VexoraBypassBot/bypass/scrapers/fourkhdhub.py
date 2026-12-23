"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._scrape_runtime import (
    BeautifulSoup,
    DDLException,
    gather,
    sub,
)

async def fourkhdhub(url: str) -> str:
    """
    Scrape download links from 4khdhub.one movie/series pages.

    Page structure:
      div.download-groups
        section.download-group  (one per quality group, e.g. "2160p / 4K BluRay")
          div.download-group-title  → group heading
          div.download-item         (one per file variant)
            span.download-title-text  → variant title
            div.file-title            → filename
            a.btn href=greenmotors.club → HubCloud / HubDrive link

    Uses curl_cffi Chrome impersonation — 4khdhub has Cloudflare protection
    that cfscrape cannot solve.
    """
    from asyncio import to_thread as _to_thread
    from curl_cffi.requests import Session as _CS

    def _fetch():
        with _CS(impersonate="chrome120") as s:
            r = s.get(url, headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Accept": "text/html,application/xhtml+xml,*/*;q=0.9",
                "Accept-Language": "en-US,en;q=0.5",
            }, timeout=20)
            return r.text, r.status_code

    try:
        text, status = await _to_thread(_fetch)
    except Exception as e:
        raise DDLException(f"4KHDHub: {type(e).__name__}") from e

    if status != 200:
        raise DDLException(f"4KHDHub: HTTP {status}")

    soup = BeautifulSoup(text, "html.parser")
    post_title = soup.title.string.strip() if soup.title else "Unknown"
    post_title = post_title.replace(" - 4K-HDHub", "").replace(" - 4KHDHub", "").strip()

    out = f"<b>🎬 {post_title}</b>\n"

    def _extract_item(item) -> tuple[str, str, str, list[str]] | None:
        """Extract (variant, fname, size, [hrefs]) from a div.download-item."""
        title_el = item.select_one("span.download-title-text")
        if title_el:
            variant = title_el.get_text(strip=True)
        else:
            flex_el = item.select_one("div.flex-1")
            if flex_el:
                for badge in flex_el.find_all("span", class_="badge"):
                    badge.decompose()
                for code in flex_el.find_all("code"):
                    code.decompose()
                variant = flex_el.get_text(strip=True)
            else:
                variant = ""

        fname_el = item.select_one("div.file-title")
        fname = fname_el.get_text(strip=True) if fname_el else ""

        size_el = item.select_one("span.badge[style*='ea580c']")
        size = size_el.get_text(strip=True) if size_el else ""

        hrefs = []
        for a in item.select("a.btn[href], a[href*='greenmotors'], a[href*='hubcloud'], a[href*='hubdrive']"):
            href = a.get("href", "")
            if href.startswith("http"):
                hrefs.append(href)

        if not hrefs:
            return None
        return variant, fname, size, hrefs

    # ── Collect all items ─────────────────────────────────────────────────────
    raw_items: list[tuple[str, str, str, list[str]]] = []

    groups = soup.select("section.download-group")
    if groups:
        for group in groups:
            title_el = group.select_one("div.download-group-title")
            group_label = sub(r"\s*\d+\s*options?", "",
                              title_el.get_text(" ", strip=True) if title_el else "").strip()
            for item in group.select("div.download-item"):
                parsed = _extract_item(item)
                if parsed:
                    raw_items.append((group_label,) + parsed)  # type: ignore[arg-type]
    else:
        items = soup.select("div.download-item")
        if not items:
            raise DDLException("4KHDHub: no download items found on page")
        for item in items:
            parsed = _extract_item(item)
            if parsed:
                raw_items.append(("",) + parsed)  # type: ignore[arg-type]

    if not raw_items:
        raise DDLException("4KHDHub: no download links found on page")

    # ── Resolve all greenmotors URLs concurrently ────────────────────────────
    from VexoraBypassBot.bypass.ddl import greenmotors as _greenmotors

    async def _resolve(href: str) -> str:
        if "greenmotors.club" in href:
            try:
                return await _greenmotors(href)
            except Exception:
                return href  # fall back to raw URL on failure
        return href

    # Collect all unique hrefs to resolve
    all_hrefs: list[str] = []
    for row in raw_items:
        all_hrefs.extend(row[4])  # hrefs is index 4: (group, variant, fname, size, hrefs)

    resolved = await gather(*[_resolve(h) for h in all_hrefs])

    # Map original href → resolved URL
    href_map: dict[str, str] = {}
    i = 0
    for row in raw_items:
        for href in row[4]:
            href_map[href] = resolved[i]
            i += 1

    # ── Build output ──────────────────────────────────────────────────────────
    out = f"<b>🎬 {post_title}</b>\n"
    last_group = None

    for group_label, variant, fname, size, hrefs in raw_items:
        if group_label and group_label != last_group:
            out += f"\n<b>📦 {group_label}</b>\n"
            last_group = group_label
        elif not group_label and last_group is None:
            out += "\n<b>📦 Download Links</b>\n"
            last_group = ""

        links = []
        for href in hrefs:
            final = href_map.get(href, href)
            # Label from the link text or domain
            if "hubcloud" in final.lower():
                label = "HubCloud"
            elif "hubdrive" in final.lower():
                label = "HubDrive"
            elif "gdflix" in final.lower():
                label = "GDFlix"
            else:
                label = final.split("/")[2] if "//" in final else "Link"
            links.append(f'<a href="{final}">{label}</a>')

        line = f"  ┠ <code>{variant}</code>" if variant else "  ┠"
        if size:
            line += f" <b>[{size}]</b>"
        if fname:
            line += f"\n  ┠ <i>{fname}</i>"
        line += "\n  ┗ " + " | ".join(links)
        out += line + "\n"

    return out
