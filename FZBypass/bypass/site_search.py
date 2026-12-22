"""
Site search — find movie/series page URLs on supported index sites by title.

CONFIRMED search URL formats (tested live):
  hdhub4u    : https://new18.hdhub4u.cl/search.html?q=<query>
  vegamoviez : https://vegamoviez.im/search.html?q=<query>&page=1
  extraflix  : https://e15.extraflix.mobi/search.html?s=<query>&post_type=post

Uses cf client (wreq Chrome136) to bypass Cloudflare on these pages.
Parses search result HTML for same-domain movie page links.
"""
from __future__ import annotations

import asyncio
import re
from urllib.parse import quote_plus, urlparse
from typing import NamedTuple

from FZBypass.core.networking import cf
from FZBypass.core.networking.exceptions import NetworkError


class SearchHit(NamedTuple):
    url: str
    title: str
    site: str
    year: str


# ── Helpers ────────────────────────────────────────────────────────────────────

def _slugify(text: str) -> str:
    text = text.lower().strip()
    text = text.replace(":", "").replace("'", "").replace("'", "")
    text = re.sub(r"[^\w\s-]", " ", text)
    text = re.sub(r"\s+", "-", text.strip())
    return re.sub(r"-+", "-", text).strip("-")


def _candidate_slugs(title: str, year: str) -> list[str]:
    base = _slugify(title)
    slugs = []
    if year:
        slugs.append(f"{base}-{year}")
    slugs.append(base)
    for prefix in ("the-", "a-", "an-"):
        if base.startswith(prefix):
            shorter = base[len(prefix):]
            if year:
                slugs.append(f"{shorter}-{year}")
            slugs.append(shorter)
    return slugs


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text.lower())).strip()


def _title_matches(query: str, candidate: str, want_year: str = "") -> bool:
    q_words = {w for w in _normalise(query).split() if len(w) > 2}
    c_words = {w for w in _normalise(candidate).split() if len(w) > 2}
    if not q_words:
        return False
    overlap = len(q_words & c_words) / len(q_words)
    if overlap < 0.5:
        return False
    if want_year:
        hit_year = re.search(r"\b(19|20)\d{2}\b", candidate)
        if hit_year and hit_year.group() != want_year:
            return False
    return True


def _extract_year(text: str) -> str:
    m = re.search(r"\b(19|20)\d{2}\b", text)
    return m.group(0) if m else ""


def _extract_links(html: str, host: str, query: str, year: str) -> list[SearchHit]:
    """Extract matching movie post links from a search result page HTML."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    hits: list[SearchHit] = []
    seen: set[str] = set()

    # Try structured selectors first
    selectors = [
        "article h2 a", "article h3 a",
        ".entry-title a", ".post-title a",
        ".movie-title a", "h2.title a",
        "h2 a[href]", "h3 a[href]",
        "a[rel='bookmark']",
        ".result-item a", ".search-item a",
    ]
    for sel in selectors:
        for a in soup.select(sel):
            href = a.get("href", "").strip()
            if not href.startswith("http"):
                continue
            parsed = urlparse(href)
            if parsed.hostname != host:
                continue
            path = parsed.path
            if any(p in path for p in ("/category/", "/tag/", "/page/", "/wp-", "/feed", "/author/", "/search")):
                continue
            text = a.get_text(" ", strip=True)
            if len(text) < 5 or len(text) > 300:
                continue
            if href not in seen and _title_matches(query, text, year):
                seen.add(href)
                hits.append(SearchHit(url=href, title=text, site="", year=_extract_year(text)))

    # Fallback: scan all same-host links
    if not hits:
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if not href.startswith("http"):
                continue
            parsed = urlparse(href)
            if parsed.hostname != host:
                continue
            path = parsed.path.rstrip("/")
            if not path or len(path) < 5:
                continue
            if any(p in path for p in ("/category/", "/tag/", "/page/", "/wp-", "/feed", "/author/", "/search")):
                continue
            text = a.get_text(" ", strip=True)
            if len(text) < 8 or len(text) > 300:
                continue
            if href not in seen and _title_matches(query, text, year):
                seen.add(href)
                hits.append(SearchHit(url=href, title=text, site="", year=_extract_year(text)))

    return hits[:5]


async def _fetch_search(url: str, host: str, query: str, year: str, site_label: str, timeout: int = 20) -> list[SearchHit]:
    """Fetch a search URL via cf and extract hits."""
    try:
        resp = await cf.get(url, timeout=timeout)
    except NetworkError:
        return []
    except Exception:
        return []
    if resp.status_code not in (200, 203):
        return []
    hits = _extract_links(resp.text or "", host, query, year)
    return [SearchHit(url=h.url, title=h.title, site=site_label, year=h.year) for h in hits]


# ── Per-site search ────────────────────────────────────────────────────────────

async def search_hdhub4u(title: str, year: str = "") -> list[SearchHit]:
    """
    hdhub4u uses /search.html?q=<query>
    Confirmed: https://new18.hdhub4u.cl/search.html?q=lord+of+the+rings
    """
    q = quote_plus(title)
    domains = [
        ("new18.hdhub4u.cl", f"https://new18.hdhub4u.cl/search.html?q={q}"),
        ("hdhub4u.eat",      f"https://hdhub4u.eat/search.html?q={q}"),
        ("hdhub4u.cfd",      f"https://hdhub4u.cfd/search.html?q={q}"),
        ("hdhub4u.show",     f"https://hdhub4u.show/search.html?q={q}"),
    ]
    for host, url in domains:
        hits = await _fetch_search(url, host, title, year, "hdhub4u")
        if hits:
            return hits
    return []


async def search_vegamoviez(title: str, year: str = "") -> list[SearchHit]:
    """
    vegamoviez uses /search.html?q=<query>&page=1
    Confirmed: https://vegamoviez.im/search.html?q=lord%20of%20the%20rings&page=1
    """
    q = quote_plus(title)
    domains = [
        ("vegamoviez.im",  f"https://vegamoviez.im/search.html?q={q}&page=1"),
        ("vegamoviez.cv",  f"https://vegamoviez.cv/search.html?q={q}&page=1"),
        ("vegamoviez.bar", f"https://vegamoviez.bar/search.html?q={q}&page=1"),
    ]
    for host, url in domains:
        hits = await _fetch_search(url, host, title, year, "vegamoviez")
        if hits:
            return hits
    return []


async def search_extraflix(title: str, year: str = "") -> list[SearchHit]:
    """
    extraflix uses /search.html?s=<query>&post_type=post
    Confirmed: https://e15.extraflix.mobi/search.html?s=lord+of+the+rings&post_type=post
    Note: uses a subdomain e<N>.extraflix.mobi — try several
    """
    q = quote_plus(title)
    path = f"/search.html?s={q}&post_type=post"
    # Try multiple known subdomains
    for sub in ("e15", "e14", "e13", "www", ""):
        host = f"{sub + '.' if sub else ''}extraflix.mobi"
        url = f"https://{host}{path}"
        hits = await _fetch_search(url, host, title, year, "extraflix")
        if hits:
            return hits
    # Also try extraflix.in
    hits = await _fetch_search(f"https://extraflix.in{path}", "extraflix.in", title, year, "extraflix")
    if hits:
        return hits
    return []


async def search_filmyfly(title: str, year: str = "") -> list[SearchHit]:
    q = quote_plus(title)
    domains = [
        ("filmyfly.immo", f"https://filmyfly.immo/?s={q}"),
        ("filmyfly.army", f"https://filmyfly.army/?s={q}"),
        ("filmyfly.io",   f"https://filmyfly.io/?s={q}"),
    ]
    for host, url in domains:
        hits = await _fetch_search(url, host, title, year, "filmyfly")
        if hits:
            return hits
    return []


async def search_hdwebmovies(title: str, year: str = "") -> list[SearchHit]:
    q = quote_plus(title)
    for domain in ("hdwebmovies.live", "hdwebmovies.cx"):
        hits = await _fetch_search(f"https://{domain}/?s={q}", domain, title, year, "hdwebmovies")
        if hits:
            return hits
    return []


async def search_fourkhdhub(title: str, year: str = "") -> list[SearchHit]:
    q = quote_plus(title)
    for domain in ("4khdhub.one", "4khdhub.live"):
        hits = await _fetch_search(f"https://{domain}/?s={q}", domain, title, year, "4khdhub")
        if hits:
            return hits
    return []


async def search_bollyflix(title: str, year: str = "") -> list[SearchHit]:
    q = quote_plus(title)
    for domain in ("bollyflix.gd", "bollyflix.in", "bollyflix.com"):
        hits = await _fetch_search(f"https://{domain}/?s={q}", domain, title, year, "bollyflix")
        if hits:
            return hits
    return []


# ── Slug probing fallback ─────────────────────────────────────────────────────

async def _probe_slug(base_url: str, slug: str, site_label: str, title: str, year: str) -> SearchHit | None:
    """HEAD-probe a candidate slug URL and return a hit if the page exists."""
    url = f"{base_url.rstrip('/')}/{slug}/"
    try:
        resp = await cf.get(url, timeout=12)
    except Exception:
        return None
    if resp.status_code != 200:
        return None
    text = resp.text or ""
    if any(x in text.lower() for x in ("page not found", "404 not found", "nothing found")):
        return None
    page_title = re.search(r"<title[^>]*>([^<]+)", text)
    display = (page_title.group(1).split("|")[0].split("–")[0].strip() if page_title else title)
    return SearchHit(url=url, title=display, site=site_label, year=year or _extract_year(display))


async def search_by_slug(title: str, year: str = "") -> list[SearchHit]:
    """Fallback: construct WordPress-style slugs and probe primary domains."""
    slugs = _candidate_slugs(title, year)
    domains = [
        ("hdhub4u",    "https://hdhub4u.eat"),
        ("hdhub4u",    "https://new18.hdhub4u.cl"),
        ("vegamoviez", "https://vegamoviez.im"),
        ("filmyfly",   "https://filmyfly.immo"),
    ]
    tasks = [
        _probe_slug(base, slug, label, title, year)
        for label, base in domains
        for slug in slugs[:3]
    ]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    hits = [r for r in results if isinstance(r, SearchHit)]
    seen: set[str] = set()
    deduped = []
    for h in hits:
        if h.url not in seen:
            seen.add(h.url)
            deduped.append(h)
    return deduped[:3]


# ── Combined search ────────────────────────────────────────────────────────────

_SEARCH_SITES = [
    search_hdhub4u,
    search_vegamoviez,
    search_extraflix,
    search_filmyfly,
    search_fourkhdhub,
    search_hdwebmovies,
    search_bollyflix,
]


async def search_all_sites(
    title: str,
    year: str = "",
    max_hits: int = 3,
    timeout: float = 40.0,
) -> list[SearchHit]:
    """
    Query all sites concurrently using cf (Chrome136 wreq).
    Falls back to slug probing if no search results found.
    """
    tasks = [asyncio.create_task(fn(title, year)) for fn in _SEARCH_SITES]

    try:
        done, _ = await asyncio.wait(tasks, timeout=timeout, return_when=asyncio.ALL_COMPLETED)
    except Exception:
        done = set()
    finally:
        for t in tasks:
            if not t.done():
                t.cancel()

    combined: list[SearchHit] = []
    seen_urls: set[str] = set()

    for task in done:
        try:
            for hit in task.result():
                if hit.url not in seen_urls:
                    seen_urls.add(hit.url)
                    combined.append(hit)
        except Exception:
            pass

    # Fallback to slug probing if search pages returned nothing
    if not combined:
        slug_hits = await search_by_slug(title, year)
        for hit in slug_hits:
            if hit.url not in seen_urls:
                seen_urls.add(hit.url)
                combined.append(hit)

    return combined[:max_hits]
