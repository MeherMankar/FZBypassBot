"""
Site search — find a movie/series page URL on supported index sites by title.

Each site_search_<name>() function accepts a normalised title + year and
returns a list of candidate movie page URLs from that site's WordPress search.

The combined search() coroutine queries all configured sites concurrently
and returns the first successful hits.
"""
from __future__ import annotations

import asyncio
import re
from urllib.parse import quote_plus, urlparse
from typing import NamedTuple

from FZBypass.core.networking import cf
from FZBypass.core.exceptions import DDLException


class SearchHit(NamedTuple):
    url: str          # movie page URL on the index site
    title: str        # title as shown on the site
    site: str         # site label e.g. "hdhub4u"
    year: str         # year string from site, may be empty


# ── Helpers ────────────────────────────────────────────────────────────────────

def _normalise(text: str) -> str:
    """Lowercase, strip punctuation, collapse spaces."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text.lower())).strip()


def _title_matches(query: str, candidate: str, year: str, want_year: str) -> bool:
    """Return True if the site result is a plausible match for the query."""
    q = _normalise(query)
    c = _normalise(candidate)
    # Must share significant word overlap
    q_words = set(w for w in q.split() if len(w) > 2)
    c_words = set(w for w in c.split() if len(w) > 2)
    if not q_words:
        return False
    overlap = len(q_words & c_words) / len(q_words)
    if overlap < 0.6:
        return False
    # Year match (if provided)
    if want_year and year and want_year not in year:
        return False
    return True


async def _wp_search(
    base_url: str,
    query: str,
    site_label: str,
    year: str = "",
    timeout: int = 12,
) -> list[SearchHit]:
    """
    Generic WordPress ?s= search scraper.
    Works for hdhub4u, vegamoviez, filmyfly, hdwebmovies, extraflix and similar WP sites.
    """
    from bs4 import BeautifulSoup

    search_url = f"{base_url.rstrip('/')}/?s={quote_plus(query)}"
    try:
        resp = await cf.get(search_url, timeout=timeout)
    except Exception:
        return []
    if resp.status_code != 200:
        return []

    soup = BeautifulSoup(resp.text, "html.parser")
    host = urlparse(base_url).hostname or ""
    hits: list[SearchHit] = []
    seen: set[str] = set()

    # WordPress search results appear in <article> or <h2 class="entry-title">
    for article in soup.select("article, .post, .item"):
        a = article.select_one("h2 a, h3 a, .entry-title a, .post-title a, a[rel='bookmark']")
        if not a:
            continue
        href = a.get("href", "").strip()
        if not href.startswith("http"):
            continue
        if urlparse(href).hostname != host:
            continue
        title_text = a.get_text(" ", strip=True)
        # Try to find year from post meta or title
        year_match = re.search(r"\b(19|20)\d{2}\b", title_text)
        hit_year = year_match.group(0) if year_match else ""
        if href not in seen and _title_matches(query, title_text, hit_year, year):
            seen.add(href)
            hits.append(SearchHit(url=href, title=title_text, site=site_label, year=hit_year))

    return hits[:5]


# ── Per-site search functions ──────────────────────────────────────────────────

async def search_hdhub4u(title: str, year: str = "") -> list[SearchHit]:
    # hdhub4u rotates domains; try the most common ones
    for base in ("https://new18.hdhub4u.cl", "https://hdhub4u.cfd", "https://hdhub4u.miami"):
        hits = await _wp_search(base, title, "hdhub4u", year)
        if hits:
            return hits
    return []


async def search_vegamoviez(title: str, year: str = "") -> list[SearchHit]:
    for base in ("https://vegamoviez.cv", "https://vegamoviez.bar"):
        hits = await _wp_search(base, title, "vegamoviez", year)
        if hits:
            return hits
    return []


async def search_extraflix(title: str, year: str = "") -> list[SearchHit]:
    for base in ("https://extraflix.mobi", "https://extraflix.bar"):
        hits = await _wp_search(base, title, "extraflix", year)
        if hits:
            return hits
    return []


async def search_filmyfly(title: str, year: str = "") -> list[SearchHit]:
    for base in ("https://filmyfly.army", "https://filmyfly.io", "https://filmyfly.com"):
        hits = await _wp_search(base, title, "filmyfly", year)
        if hits:
            return hits
    return []


async def search_hdwebmovies(title: str, year: str = "") -> list[SearchHit]:
    hits = await _wp_search("https://hdwebmovies.live", title, "hdwebmovies", year)
    return hits


async def search_fourkhdhub(title: str, year: str = "") -> list[SearchHit]:
    hits = await _wp_search("https://4khdhub.one", title, "4khdhub", year)
    return hits


# ── Combined search ────────────────────────────────────────────────────────────

#: Sites tried in priority order. First successful hits are used.
_SEARCH_SITES = [
    search_hdhub4u,
    search_vegamoviez,
    search_fourkhdhub,
    search_filmyfly,
    search_extraflix,
    search_hdwebmovies,
]


async def search_all_sites(
    title: str,
    year: str = "",
    max_hits: int = 3,
    timeout: float = 20.0,
) -> list[SearchHit]:
    """
    Query all configured sites concurrently and return up to max_hits results.
    Returns as soon as any site produces a hit; waits at most timeout seconds total.
    """
    tasks = [asyncio.create_task(fn(title, year)) for fn in _SEARCH_SITES]
    combined: list[SearchHit] = []
    seen_urls: set[str] = set()

    try:
        done, pending = await asyncio.wait(tasks, timeout=timeout, return_when=asyncio.ALL_COMPLETED)
    except Exception:
        done, pending = set(), set(tasks)
    finally:
        for t in tasks:
            if not t.done():
                t.cancel()

    for task in done:
        try:
            hits = task.result()
            for hit in hits:
                if hit.url not in seen_urls:
                    seen_urls.add(hit.url)
                    combined.append(hit)
        except Exception:
            pass

    return combined[:max_hits]
