"""
Site search — find movie/series page URLs on supported index sites by title.

STRATEGY
--------
Most movie sites use predictable WordPress slug patterns:
  /the-lord-of-the-rings-the-fellowship-of-the-ring-2001/

We construct candidate slugs from the title+year, probe each site's known
domains with a HEAD request (via cf client for Cloudflare bypass), and
return the first URL that responds with 200.

This avoids scraping JS-rendered search result pages entirely.

Fallback: if slug probing fails, try the site's search page and parse any
same-domain links with matching title.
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


# ── Slug helpers ───────────────────────────────────────────────────────────────

def _slugify(text: str) -> str:
    """Convert title to a WordPress URL slug."""
    text = text.lower().strip()
    # Expand common special chars
    text = text.replace(":", "").replace("'", "").replace("'", "")
    text = re.sub(r"[^\w\s-]", " ", text)
    text = re.sub(r"\s+", "-", text.strip())
    text = re.sub(r"-+", "-", text)
    return text.strip("-")


def _candidate_slugs(title: str, year: str) -> list[str]:
    """Generate plausible URL slug variants for a movie title."""
    base = _slugify(title)
    slugs = []
    if year:
        slugs.append(f"{base}-{year}")
    slugs.append(base)
    # Drop leading "the-" / "a-" variant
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


# ── Probe a URL slug ──────────────────────────────────────────────────────────

async def _probe_slug(base_url: str, slug: str, site_label: str, title: str, year: str) -> SearchHit | None:
    """HEAD-probe a candidate URL and return a SearchHit if it exists."""
    url = f"{base_url.rstrip('/')}/{slug}/"
    try:
        resp = await cf.get(url, timeout=12)
    except NetworkError:
        return None
    except Exception:
        return None
    if resp.status_code == 200:
        # Confirm it's a real page by checking title in HTML
        page_title = ""
        m = re.search(r"<title[^>]*>([^<]+)", resp.text or "")
        if m:
            page_title = m.group(1)
        # Reject if it's a 404 masquerading as 200 (many WP sites do this)
        if any(x in resp.text.lower() for x in ("page not found", "404", "nothing found")):
            return None
        display_title = page_title.split("|")[0].split("–")[0].split("-")[0].strip() or title
        return SearchHit(url=url, title=display_title, site=site_label, year=year or _extract_year(page_title))
    return None


async def _search_by_slug(
    site_label: str,
    base_domains: list[str],
    title: str,
    year: str = "",
) -> list[SearchHit]:
    """Try slug-based URL probing across all known domains for a site."""
    slugs = _candidate_slugs(title, year)
    for base in base_domains:
        tasks = [_probe_slug(base, slug, site_label, title, year) for slug in slugs]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        hits = [r for r in results if isinstance(r, SearchHit)]
        if hits:
            return hits[:3]
    return []


# ── Fallback: search page scraping ───────────────────────────────────────────

async def _search_via_page(
    site_label: str,
    search_url: str,
    host: str,
    title: str,
    year: str = "",
    timeout: int = 15,
) -> list[SearchHit]:
    """
    Fetch a search page via cf client and extract matching post links.
    Only reliable for sites that server-render their search results.
    """
    from bs4 import BeautifulSoup
    try:
        resp = await cf.get(search_url, timeout=timeout)
    except Exception:
        return []
    if resp.status_code not in (200, 203):
        return []

    soup = BeautifulSoup(resp.text, "html.parser")
    hits: list[SearchHit] = []
    seen: set[str] = set()

    selectors = [
        "article h2 a", "article h3 a", ".entry-title a", ".post-title a",
        "h2 a[href]", "h3 a[href]", "a[rel='bookmark']", ".movie-title a",
    ]
    for sel in selectors:
        for a in soup.select(sel):
            href = a.get("href", "").strip()
            if not href.startswith("http"):
                continue
            if urlparse(href).hostname != host:
                continue
            path = urlparse(href).path
            if any(p in path for p in ("/category/", "/tag/", "/page/", "/wp-", "/feed", "/author/")):
                continue
            text = a.get_text(" ", strip=True)
            if len(text) < 5 or len(text) > 200:
                continue
            if href not in seen and _title_matches(title, text, year):
                seen.add(href)
                hits.append(SearchHit(url=href, title=text, site=site_label, year=_extract_year(text)))

    return hits[:5]


# ── Per-site search ────────────────────────────────────────────────────────────

async def search_hdhub4u(title: str, year: str = "") -> list[SearchHit]:
    """hdhub4u — slug probing first, then search page."""
    domains = [
        "https://hdhub4u.eat",
        "https://new18.hdhub4u.cl",
        "https://hdhub4u.cfd",
        "https://hdhub4u.show",
    ]
    hits = await _search_by_slug("hdhub4u", domains, title, year)
    if hits:
        return hits
    # Fallback: hdhub4u uses /?q= for search (not /?s=)
    for base in domains[:2]:
        q = quote_plus(title)
        hits = await _search_via_page("hdhub4u", f"{base}/?q={q}", base.split("://")[1], title, year)
        if hits:
            return hits
    return []


async def search_vegamoviez(title: str, year: str = "") -> list[SearchHit]:
    """vegamoviez — uses /search.html?q= (server-rendered)."""
    domains = ["vegamoviez.im", "vegamoviez.cv", "vegamoviez.bar"]
    slug_hits = await _search_by_slug("vegamoviez", [f"https://{d}" for d in domains], title, year)
    if slug_hits:
        return slug_hits
    for domain in domains:
        q = quote_plus(title)
        hits = await _search_via_page(
            "vegamoviez",
            f"https://{domain}/search.html?q={q}",
            domain, title, year
        )
        if hits:
            return hits
    return []


async def search_filmyfly(title: str, year: str = "") -> list[SearchHit]:
    domains = ["filmyfly.immo", "filmyfly.army", "filmyfly.io"]
    slug_hits = await _search_by_slug("filmyfly", [f"https://{d}" for d in domains], title, year)
    if slug_hits:
        return slug_hits
    for domain in domains:
        q = quote_plus(title)
        hits = await _search_via_page("filmyfly", f"https://{domain}/?s={q}", domain, title, year)
        if hits:
            return hits
    return []


async def search_hdwebmovies(title: str, year: str = "") -> list[SearchHit]:
    domains = ["hdwebmovies.live", "hdwebmovies.cx"]
    slug_hits = await _search_by_slug("hdwebmovies", [f"https://{d}" for d in domains], title, year)
    if slug_hits:
        return slug_hits
    for domain in domains:
        q = quote_plus(title)
        hits = await _search_via_page("hdwebmovies", f"https://{domain}/?s={q}", domain, title, year)
        if hits:
            return hits
    return []


async def search_fourkhdhub(title: str, year: str = "") -> list[SearchHit]:
    domains = ["4khdhub.one", "4khdhub.live"]
    return await _search_by_slug("4khdhub", [f"https://{d}" for d in domains], title, year)


async def search_bollyflix(title: str, year: str = "") -> list[SearchHit]:
    domains = ["bollyflix.gd", "bollyflix.in", "bollyflix.com"]
    slug_hits = await _search_by_slug("bollyflix", [f"https://{d}" for d in domains], title, year)
    if slug_hits:
        return slug_hits
    for domain in domains:
        q = quote_plus(title)
        hits = await _search_via_page("bollyflix", f"https://{domain}/?s={q}", domain, title, year)
        if hits:
            return hits
    return []


# ── Combined search ────────────────────────────────────────────────────────────

_SEARCH_SITES = [
    search_hdhub4u,
    search_vegamoviez,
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
