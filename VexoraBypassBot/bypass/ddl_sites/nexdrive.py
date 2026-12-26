"""
Nexdrive DDL site resolver — handles all nexdrive.* TLD variants.

Two page types are supported:

1. Standard file page (nexdrive.fit / nexdrive.beer /file/ID or /slug/)
   Contains a single fastdl.* embed → resolves to Google CDN URL.

2. WordPress post page (nexdrive.beer /genxfm.../postID/)
   Contains multiple download buttons: fastdl embed + vcloud + filebee + vegadrive.
   Returns all links as HTML output (scraper mode).

Supported domains (via _has_host_label "nexdrive"):
  nexdrive.fit  — fastdl.zip
  nexdrive.beer — fastdl.beer (also hosts WordPress posts)
  nexdrive.*    — any future TLD

Flow for standard file page
----------------------------
1. GET nexdrive.<tld>/<slug>/
   → Find: href="https://fastdl.<tld>/embed?download=<ID>"
              OR href="https://fastdl.<tld>/embed.php?download=<ID>"
2. GET fastdl.<tld>/embed[.php]?download=<ID>
   → Find: var reurl = "https://fastdl.<tld>/dl.php?link=<encoded-URL>"
3. URL-decode the link= param → return direct Google CDN URL.
"""
from __future__ import annotations

from .._ddl_runtime import (
    DDLException,
    NetworkError,
    _SHORT_TIMEOUT,
    _re,
    http,
)

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
)

# Supported download hosts found on WordPress-style nexdrive pages
_DOWNLOAD_HOSTS = (
    "vcloud", "vegadrive", "filebee", "filepress", "hubcloud",
    "gdflix", "nexdrive", "drivehub", "buzzheavier", "vikingfile",
    "pixeldrain", "gofile", "mediafire", "streamtape",
)


def _is_download_host(url: str) -> bool:
    try:
        from urllib.parse import urlparse as _up
        host = (_up(url).hostname or "").lower()
        return any(h in host for h in _DOWNLOAD_HOSTS)
    except Exception:
        return False


async def _resolve_fastdl(embed_url: str, referer: str) -> str | None:
    """Follow a fastdl embed URL and extract the final Google CDN link."""
    from urllib.parse import unquote as _unquote
    try:
        r2 = await http.get(
            embed_url,
            headers={"User-Agent": _UA, "Referer": referer},
            timeout=_SHORT_TIMEOUT,
        )
        r2.raise_for_status()
        m_reurl = _re.search(r"var\s+reurl\s*=\s*[\"']([^\"']+)[\"']", r2.text)
        if not m_reurl:
            return None
        reurl = m_reurl.group(1)
        m_link = _re.search(r'[?&]link=([^&\s"\'<>]+)', reurl)
        if m_link:
            return _unquote(m_link.group(1))
        if reurl.startswith("http"):
            return reurl
    except Exception:
        pass
    return None


async def nexdrive(url: str) -> str:
    """
    Resolve a nexdrive.* page.

    - For standard file pages: returns a single Google CDN URL string.
    - For WordPress post pages: returns HTML with all available download links.
    """
    try:
        r1 = await http.get(url, headers={"User-Agent": _UA}, timeout=_SHORT_TIMEOUT)
        r1.raise_for_status()
    except NetworkError as e:
        raise DDLException(f"nexdrive: {type(e).__name__}") from e

    html = r1.text or ""

    # Find all fastdl embed URLs (both /embed?download= and /embed.php?download=)
    fastdl_embeds = list(dict.fromkeys(_re.findall(
        r'https://fastdl\.[a-z]+/embed(?:\.php)?\?download=[A-Za-z0-9_-]+',
        html,
    )))

    # Find all other download links on the page
    other_links = []
    seen_hrefs: set[str] = set()
    for m in _re.finditer(r'href="(https?://[^"]+)"', html):
        href = m.group(1)
        if href in seen_hrefs:
            continue
        if _is_download_host(href) and "nexdrive" not in href.lower():
            seen_hrefs.add(href)
            other_links.append(href)

    # ── Case 1: Standard single-file page (no other download links) ──────
    if len(fastdl_embeds) == 1 and not other_links:
        cdn_url = await _resolve_fastdl(fastdl_embeds[0], url)
        if cdn_url:
            return cdn_url
        raise DDLException("nexdrive: could not resolve fastdl embed to CDN URL")

    # ── Case 2: WordPress post page with multiple links (scraper mode) ────
    # Collect all links: resolved fastdl + direct download hosts
    import asyncio
    resolved_fastdl: list[str] = []
    if fastdl_embeds:
        results = await asyncio.gather(*[_resolve_fastdl(e, url) for e in fastdl_embeds])
        resolved_fastdl = [r for r in results if r]

    all_links = resolved_fastdl + other_links

    if not all_links:
        raise DDLException("nexdrive: no download links found on page")

    # Extract page title for output
    title_m = _re.search(r'<title>([^<]+)</title>', html, _re.IGNORECASE)
    filename = (
        title_m.group(1).replace(" &#8211; Nexdrive.Beer", "").replace(" – Nexdrive.Beer", "").strip()
        if title_m
        else "Nexdrive File"
    )

    # Format as HTML output (scraper style like vegamoviez)
    out = [f"<b>🎬 {filename[:120]}</b>", "", "<b>Download Links</b>"]
    for link in all_links:
        host = (_re.search(r'https?://([^/]+)', link) or _re.match(r'', '')).group(1) if _re.search(r'https?://([^/]+)', link) else "Download"
        label = host.split(".")[0].title()
        out.append(f'\n<a href="{link}">{label}</a>')

    return "\n".join(out)
