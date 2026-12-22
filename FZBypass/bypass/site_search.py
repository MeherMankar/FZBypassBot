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


_STOPWORDS = {
    "the", "a", "an", "of", "in", "on", "at", "to", "for", "and", "or",
    "is", "it", "its", "with", "by", "from", "as", "be", "was", "are",
}


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text.lower())).strip()


def _title_matches(query: str, candidate: str, want_year: str = "") -> bool:
    q_words = {w for w in _normalise(query).split() if len(w) > 2 and w not in _STOPWORDS}
    c_words = {w for w in _normalise(candidate).split() if len(w) > 2 and w not in _STOPWORDS}
    if not q_words:
        return False
    overlap = len(q_words & c_words) / len(q_words)
    if overlap < 0.6:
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
    from FZBypass import LOGGER
    try:
        resp = await cf.get(url, timeout=timeout)
    except NetworkError as e:
        LOGGER.warning(f"[site_search] {site_label} network error: {e}")
        return []
    except Exception as e:
        LOGGER.warning(f"[site_search] {site_label} error: {e}")
        return []

    LOGGER.info(f"[site_search] {site_label} {url} → HTTP {resp.status_code} ({len(resp.text or '')} chars)")

    if resp.status_code not in (200, 203):
        return []

    text = resp.text or ""

    # Detect Cloudflare challenge page — real content won't have these
    if len(text) < 2000 and ("just a moment" in text.lower() or "enable javascript" in text.lower()):
        LOGGER.warning(f"[site_search] {site_label} got Cloudflare challenge page ({len(text)} chars)")
        return []

    hits = _extract_links(text, host, query, year)
    LOGGER.info(f"[site_search] {site_label} extracted {len(hits)} hit(s)")
    return [SearchHit(url=h.url, title=h.title, site=site_label, year=h.year) for h in hits]



# ── Per-site search with CONFIRMED search URL formats ─────────────────────────

def _wp_api_hits(posts: list, query: str, year: str, site: str) -> list[SearchHit]:
    """
    Extract SearchHit objects from a WP REST API response.
    Handles both full responses and _fields-filtered responses where title may be missing.
    Falls back to deriving title from the post URL slug.
    """
    hits = []
    for post in posts:
        post_url = post.get("link", "")
        if not post_url:
            continue
        # Title may be nested {"rendered": "..."} or absent when _fields filtered it out
        raw_t = post.get("title", {})
        if isinstance(raw_t, dict):
            post_title = re.sub(r"<[^>]+>", "", raw_t.get("rendered", "")).strip()
        else:
            post_title = re.sub(r"<[^>]+>", "", str(raw_t)).strip()
        # Fallback: derive readable title from URL slug
        if not post_title:
            slug = post_url.rstrip("/").split("/")[-1]
            post_title = slug.replace("-", " ").title()
        # Match on title OR on the URL slug (catches cases where title is unavailable)
        if _title_matches(query, post_title, year) or _title_matches(query, post_url, year):
            hits.append(SearchHit(
                url=post_url,
                title=post_title,
                site=site,
                year=_extract_year(post_title),
            ))
    return hits


async def search_hdhub4u(title: str, year: str = "") -> list[SearchHit]:
    """hdhub4u via WP REST API — search param non-functional, scan pages client-side."""
    import json as _j
    for host in ("new18.hdhub4u.cl", "hdhub4u.cfd", "hdhub4u.show", "hdhub4u.skin"):
        hits: list[SearchHit] = []
        for page in range(1, 6):
            try:
                resp = await cf.get(
                    f"https://{host}/wp-json/wp/v2/posts?per_page=100&page={page}&orderby=date&order=desc",
                    timeout=20,
                )
                if resp.status_code in (400, 404):
                    break
                if resp.status_code != 200:
                    break
                posts = _j.loads(resp.text)
                if not posts:
                    break
                page_hits = _wp_api_hits(posts, title, year, "hdhub4u")
                hits.extend(h for h in page_hits if h.url not in {x.url for x in hits})
                if len(hits) >= 10:
                    break
            except Exception:
                break
        if hits:
            return hits[:10]
    return []


async def search_vegamoviez(title: str, year: str = "") -> list[SearchHit]:
    """
    VegaMovieZ — WP REST API search param is non-functional on this site.
    Scan multiple pages of recent posts and filter client-side by slug.
    Falls back to HTML search page as well.
    """
    import json as _j
    for domain in ("vegamoviez.im", "vegamoviez.cv", "vegamoviez.bar"):
        hits: list[SearchHit] = []
        # Scan up to 5 pages (500 posts) filtering by slug client-side
        for page in range(1, 6):
            try:
                resp = await cf.get(
                    f"https://{domain}/wp-json/wp/v2/posts?per_page=100&page={page}&orderby=date&order=desc",
                    timeout=20,
                )
                if resp.status_code == 400:
                    break  # no more pages
                if resp.status_code != 200:
                    break
                posts = _j.loads(resp.text)
                if not posts:
                    break
                page_hits = _wp_api_hits(posts, title, year, "vegamoviez")
                hits.extend(h for h in page_hits if h.url not in {x.url for x in hits})
                if len(hits) >= 10:
                    break
            except Exception:
                break
        if hits:
            return hits[:10]
        # Fallback: HTML search page
        q = quote_plus(title)
        html_hits = await _fetch_search(
            f"https://{domain}/search.html?q={q}&page=1", domain, title, year, "vegamoviez"
        )
        if html_hits:
            return html_hits
    return []


async def search_extraflix(title: str, year: str = "") -> list[SearchHit]:
    q = quote_plus(title)
    path = f"/search.html?s={q}&post_type=post"
    for sub in ("e15", "e14", "e13", "e12", "www", ""):
        host = f"{sub + '.' if sub else ''}extraflix.mobi"
        hits = await _fetch_search(f"https://{host}{path}", host, title, year, "extraflix")
        if hits:
            return hits
    return []


async def search_filmyfly(title: str, year: str = "") -> list[SearchHit]:
    """FilmyFly via WP REST API — search.html renders via JS."""
    import json as _j
    q = quote_plus(title)
    for domain in ("filmyfly.ml", "filmyfly.net", "filmyfly.ws", "filmyfly.lol"):
        try:
            resp = await cf.get(
                f"https://{domain}/wp-json/wp/v2/posts?search={q}&per_page=10",
                timeout=20,
            )
            if resp.status_code == 200:
                hits = _wp_api_hits(_j.loads(resp.text), title, year, "filmyfly")
                if hits:
                    return hits[:10]
        except Exception:
            pass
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
    slugs = _candidate_slugs(title, year)
    domains = [
        ("hdhub4u",    "https://new18.hdhub4u.cl"),
        ("vegamoviez", "https://vegamoviez.im"),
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
    max_hits: int = 10,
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

    if not combined:
        slug_hits = await search_by_slug(title, year)
        for hit in slug_hits:
            if hit.url not in seen_urls:
                seen_urls.add(hit.url)
                combined.append(hit)

    return combined[:max_hits]