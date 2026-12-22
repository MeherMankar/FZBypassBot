"""
Site search — find movie/series page URLs on supported index sites by title.

Uses FZBypassBot's existing cf client (curl_cffi Chrome impersonation) to
bypass Cloudflare protection that blocks plain HTTP clients.

Each search function probes multiple known domains for the site (they rotate
frequently) and uses the site's native search format.

search_all_sites() queries all sites concurrently and returns up to max_hits
deduplicated results.
"""
from __future__ import annotations

import asyncio
import re
from urllib.parse import quote_plus, urlparse
from typing import NamedTuple

from FZBypass.core.networking import cf


class SearchHit(NamedTuple):
    url: str          # movie page URL on the index site
    title: str        # title as shown on the site
    site: str         # site label e.g. "hdhub4u"
    year: str         # year string extracted from title, may be empty


# ── Helpers ────────────────────────────────────────────────────────────────────

def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text.lower())).strip()


def _title_matches(query: str, candidate: str, want_year: str) -> bool:
    """60%+ word overlap between query and candidate title."""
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


async def _search_site(
    site_label: str,
    base_url: str,
    search_path: str,     # e.g. "/?s={q}" or "/search.html?q={q}"
    query: str,
    year: str = "",
    link_selector_patterns: list[str] | None = None,
    timeout: int = 15,
) -> list[SearchHit]:
    """
    Generic search using cf client. Parses search results with BeautifulSoup.
    link_selector_patterns: CSS selector strings to try for post links.
    """
    from bs4 import BeautifulSoup

    q_encoded = quote_plus(query)
    url = f"{base_url.rstrip('/')}{search_path.replace('{q}', q_encoded)}"

    try:
        resp = await cf.get(url, timeout=timeout)
    except Exception:
        return []

    if resp.status_code not in (200, 203):
        return []

    soup = BeautifulSoup(resp.text, "html.parser")
    host = urlparse(base_url).hostname or ""
    hits: list[SearchHit] = []
    seen: set[str] = set()

    # Selectors to try — most WordPress/custom sites use one of these patterns
    selectors = link_selector_patterns or [
        "article h2 a", "article h3 a",
        ".entry-title a", ".post-title a",
        "h2.title a", "h3.title a",
        ".movie-title a", ".film-name a",
        ".post h2 a", ".post h3 a",
        "a[rel='bookmark']",
        ".result-item a",
    ]

    for sel in selectors:
        for a in soup.select(sel):
            href = a.get("href", "").strip()
            if not href.startswith("http"):
                continue
            if urlparse(href).hostname != host:
                continue
            title_text = a.get_text(" ", strip=True)
            if len(title_text) < 5:
                continue
            # Skip obvious nav/tag links
            path = urlparse(href).path
            if any(p in path for p in ("/category/", "/tag/", "/page/", "/wp-", "/feed", "/author/")):
                continue
            if href not in seen and _title_matches(query, title_text, year):
                seen.add(href)
                hits.append(SearchHit(
                    url=href,
                    title=title_text,
                    site=site_label,
                    year=_extract_year(title_text),
                ))

    # Fallback: scan all same-domain links if no structured hits found
    if not hits:
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if not href.startswith("http"):
                continue
            if urlparse(href).hostname != host:
                continue
            path = urlparse(href).path.rstrip("/")
            if not path or len(path) < 5:
                continue
            if any(p in path for p in ("/category/", "/tag/", "/page/", "/wp-", "/feed", "/author/", "/search")):
                continue
            title_text = a.get_text(" ", strip=True)
            if len(title_text) < 8 or len(title_text) > 200:
                continue
            if href not in seen and _title_matches(query, title_text, year):
                seen.add(href)
                hits.append(SearchHit(
                    url=href,
                    title=title_text,
                    site=site_label,
                    year=_extract_year(title_text),
                ))

    return hits[:5]


# ── Per-site search with correct domains and URL formats ──────────────────────

async def search_hdhub4u(title: str, year: str = "") -> list[SearchHit]:
    """hdhub4u uses /search.html?q= (confirmed from site screenshot)."""
    for base in (
        "https://new18.hdhub4u.cl",
        "https://hdhub4u.cfd",
        "https://hdhub4u.show",
        "https://hdhub4u.skin",
        "https://hdhub4u.pink",
    ):
        hits = await _search_site("hdhub4u", base, "/search.html?q={q}", title, year)
        if hits:
            return hits
        # Also try WordPress ?s= in case the domain uses it
        hits = await _search_site("hdhub4u", base, "/?s={q}", title, year)
        if hits:
            return hits
    return []


async def search_vegamoviez(title: str, year: str = "") -> list[SearchHit]:
    """vegamoviez uses /search.html?q="""
    for base in ("https://vegamoviez.im", "https://vegamoviez.cv", "https://vegamoviez.bar"):
        hits = await _search_site("vegamoviez", base, "/search.html?q={q}", title, year)
        if hits:
            return hits
        hits = await _search_site("vegamoviez", base, "/?s={q}", title, year)
        if hits:
            return hits
    return []


async def search_extraflix(title: str, year: str = "") -> list[SearchHit]:
    for base in ("https://extraflix.in", "https://extraflix.mobi", "https://extraflix.bar"):
        hits = await _search_site("extraflix", base, "/?s={q}", title, year)
        if hits:
            return hits
    return []


async def search_filmyfly(title: str, year: str = "") -> list[SearchHit]:
    for base in ("https://filmyfly.immo", "https://filmyfly.army", "https://filmyfly.io"):
        hits = await _search_site("filmyfly", base, "/?s={q}", title, year)
        if hits:
            return hits
    return []


async def search_hdwebmovies(title: str, year: str = "") -> list[SearchHit]:
    for base in ("https://hdwebmovies.live", "https://hdwebmovies.cx"):
        hits = await _search_site("hdwebmovies", base, "/?s={q}", title, year)
        if hits:
            return hits
    return []


async def search_fourkhdhub(title: str, year: str = "") -> list[SearchHit]:
    for base in ("https://4khdhub.one", "https://4khdhub.live"):
        hits = await _search_site("4khdhub", base, "/?s={q}", title, year)
        if hits:
            return hits
    return []


async def search_bollyflix(title: str, year: str = "") -> list[SearchHit]:
    for base in ("https://bollyflix.gd", "https://bollyflix.in"):
        hits = await _search_site("bollyflix", base, "/?s={q}", title, year)
        if hits:
            return hits
    return []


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
    timeout: float = 25.0,
) -> list[SearchHit]:
    """
    Query all sites concurrently using cf (Chrome impersonation).
    Returns up to max_hits deduplicated results.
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

    return combined[:max_hits]
