"""
Site search — find movie/series page URLs on supported index sites by title.

CONFIRMED search APIs/URLs (tested live):
  vegamoviez : https://vegamoviez.im/ts-search.php?q=<query>&page=1 (Typesense JSON)
  extraflix  : https://e15.extraflix.mobi/api/search.php?q=<query>&page=1 (Typesense JSON)
  filmyfly   : https://webfind.filmyflydla.space/search?q=<query>&page=1&per_page=20 (JSON)
  movies4u   : https://movies4u.garden/?s=<query> (WordPress search form)
  hdhub4u    : https://new18.hdhub4u.cl/wp-json/wp/v2/posts?
  hdwebmovies: https://hdwebmovies.live/?s=<query>
  4khdhub    : https://4khdhub.one/?s=<query>
  bollyflix  : https://bollyflix.gd/?s=<query>

Uses cf client (wreq Chrome136) to bypass Cloudflare on these pages.
Parses search result HTML for same-domain movie page links.
"""
from __future__ import annotations

import asyncio
import json
import re
from urllib.parse import quote, quote_plus, urljoin, urlparse
from typing import NamedTuple

from VexoraBypassBot.core.networking import cf
from VexoraBypassBot.core.networking.exceptions import NetworkError


class SearchHit(NamedTuple):
    url: str
    title: str
    site: str
    year: str
    clean_title: str = ""   # title stripped of quality/language tags for TMDB lookup


# ── Title cleaning ─────────────────────────────────────────────────────────────

# Strip everything from the first quality/release-type tag onwards.
_QUALITY_SUFFIX_RE = re.compile(
    r"""
    \b(?:2160p|4k|1440p|1080p|720p|480p|360p|
         hdrip|bluray|blu-ray|bdrip|webrip|web-dl|webdl|hdtv|dvdrip|dvd|
         fhd|uhd|hevc|x264|x265|h264|h265|av1|
         esubs?\b|
         dual[\s._-]?audio|multi[\s._-]?audio|
         dubbed?\b|
         hollywood\s+movie|bollywood\s+movie|
         (?:amazon|netflix|hotstar|disney|zee5|sonyliv|prime|jio|mx)
           \s*(?:web-?dl|original|exclusive)?)
    .*$
    """,
    re.IGNORECASE | re.VERBOSE,
)

# Language tags in bracket styles — only match when bracket contains a language keyword
# Use non-greedy but stop before consuming a year like (2025)
_LANG_BRACKET_RE = re.compile(
    r"\s*"
    r"(?:"
    # Square or curly brackets — safe to consume closing bracket
    r"\[[^\]]*(?:hindi|english|tamil|telugu|korean|japanese|chinese|malayalam|kannada|bengali|marathi|dual|multi|dubbed)[^\]]*\]"
    r"|"
    r"\{[^}]*(?:hindi|english|tamil|telugu|korean|japanese|chinese|malayalam|kannada|bengali|marathi|dual|multi|dubbed)[^}]*\}"
    r"|"
    # Round brackets — only match if content doesn't look like a year
    r"\((?!\d{4}\))(?:[^)]*?)(?:hindi|english|tamil|telugu|korean|japanese|chinese|malayalam|kannada|bengali|marathi|dual|multi|dubbed)(?:[^)]*?)\)"
    r")",
    re.IGNORECASE,
)

# Curly-brace quality tags: {Hindi-English}1080p, {English With Subtitles}
_CURLY_TAG_RE = re.compile(r"\s*\{[^}]*\}")

# Site name suffixes: "– ExtraFlix", "| VegaMovieZ.TV", "» FilmyFly 2026"
_SITE_SUFFIX_RE = re.compile(
    r"\s*[-–|»]\s*(?:extraflix|vegamoviez|hdhub4u|filmyfly|bollyflix|hdwebmovies|4khdhub|filmycab|filmyfiy).*$",
    re.IGNORECASE,
)

# Leading noise: "Download ", "Watch ", "Free "
_LEADING_NOISE_RE = re.compile(r"^(?:download|watch|free|stream)\s+", re.IGNORECASE)

_MULTI_SPACE_RE = re.compile(r"\s{2,}")


def _clean_site_title(raw: str) -> str:
    """
    Strip quality/resolution/language suffixes from a site post title,
    leaving only the movie/series name and year.

    Examples:
      "Download How to Train Your Dragon (2025) Dual Audio (Hindi DD5.1-English)"
        → "How to Train Your Dragon (2025)"

      "Avengers: Doomsday (2026) [Hindi-English] 4K 2160p 1080p WEB-DL ESubs"
        → "Avengers: Doomsday (2026)"

      "How to Train Your Dragon (2025) (Hindi + English) Dual Audio Hollywood Movie HD"
        → "How to Train Your Dragon (2025)"

      "RRR (2022) {Hindi-English}1080p BluRay"
        → "RRR (2022)"
    """
    t = raw.strip()
    t = _LEADING_NOISE_RE.sub("", t)      # strip "Download " prefix
    t = _SITE_SUFFIX_RE.sub("", t)        # strip "– ExtraFlix" etc.
    t = _LANG_BRACKET_RE.sub("", t)       # strip (Hindi + English), [Hindi-English]
    t = _CURLY_TAG_RE.sub("", t)          # strip {Hindi-English}
    t = _QUALITY_SUFFIX_RE.sub("", t)     # strip from first quality tag onwards
    t = _MULTI_SPACE_RE.sub(" ", t).strip(" –-|")
    return t or raw.strip()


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
                hits.append(SearchHit(url=href, title=text, site="", year=_extract_year(text), clean_title=_clean_site_title(text)))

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
                hits.append(SearchHit(url=href, title=text, site="", year=_extract_year(text), clean_title=_clean_site_title(text)))

    return hits[:5]


async def _fetch_search(url: str, host: str, query: str, year: str, site_label: str, timeout: int = 20) -> list[SearchHit]:
    """Fetch a search URL via cf and extract hits."""
    from VexoraBypassBot import LOGGER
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
    lowered = text.lower()
    if (len(text) < 20000 and "just a moment" in lowered) or (
        len(text) < 2000 and "enable javascript" in lowered
    ):
        LOGGER.warning(f"[site_search] {site_label} got Cloudflare challenge page ({len(text)} chars)")
        return []

    hits = _extract_links(text, host, query, year)
    LOGGER.info(f"[site_search] {site_label} extracted {len(hits)} hit(s)")
    return [SearchHit(url=h.url, title=h.title, site=site_label, year=h.year, clean_title=_clean_site_title(h.title)) for h in hits]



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
                clean_title=_clean_site_title(post_title),
            ))
    return hits


async def _wp_scan_pages(
    base_url: str,
    title: str,
    year: str,
    site: str,
    max_pages: int = 5,
    per_page: int = 100,
    max_hits: int = 10,
) -> list[SearchHit]:
    """
    Scan WordPress REST API pages concurrently filtering by slug client-side.
    Fetches all pages in parallel then filters — much faster than sequential.
    """
    import json as _j
    import asyncio as _asyncio

    async def _fetch_page(page: int) -> list[dict]:
        try:
            resp = await cf.get(
                f"{base_url}per_page={per_page}&page={page}&orderby=date&order=desc",
                timeout=15,
            )
            if resp.status_code in (400, 404):
                return []
            if resp.status_code != 200:
                return []
            return _j.loads(resp.text) or []
        except Exception:
            return []

    # Fetch page 1 first to check total pages available
    page1 = await _fetch_page(1)
    if not page1:
        return []

    hits = _wp_api_hits(page1, title, year, site)
    if len(hits) >= max_hits:
        return hits[:max_hits]

    # Fetch remaining pages concurrently
    if max_pages > 1:
        pages = await _asyncio.gather(*[_fetch_page(p) for p in range(2, max_pages + 1)])
        for posts in pages:
            for h in _wp_api_hits(posts, title, year, site):
                if h.url not in {x.url for x in hits}:
                    hits.append(h)
                if len(hits) >= max_hits:
                    return hits[:max_hits]

    return hits[:max_hits]


def _typesense_hits(
    payload: dict,
    base_url: str,
    title_keys: tuple[str, ...],
    url_keys: tuple[str, ...],
    query: str,
    year: str,
    site: str,
    max_hits: int = 10,
) -> list[SearchHit]:
    """Extract SearchHit entries from a Typesense-style JSON search response."""
    hits: list[SearchHit] = []
    seen: set[str] = set()
    for item in payload.get("hits") or []:
        doc = item.get("document") or {}
        if not isinstance(doc, dict):
            continue
        raw_url = next((str(doc.get(k) or "").strip() for k in url_keys if doc.get(k)), "")
        if not raw_url:
            continue
        post_url = raw_url if raw_url.startswith(("http://", "https://")) else urljoin(base_url, raw_url)
        raw_title = next((str(doc.get(k) or "").strip() for k in title_keys if doc.get(k)), "")
        post_title = re.sub(r"<[^>]+>", "", raw_title).strip()
        if not post_title:
            slug = urlparse(post_url).path.rstrip("/").split("/")[-1]
            post_title = slug.replace("-", " ").title()
        if post_url not in seen and (
            _title_matches(query, post_title, year) or _title_matches(query, post_url, year)
        ):
            seen.add(post_url)
            hits.append(SearchHit(
                url=post_url,
                title=post_title,
                site=site,
                year=_extract_year(post_title),
                clean_title=_clean_site_title(post_title),
            ))
            if len(hits) >= max_hits:
                break
    return hits


def _filmyfly_slug(title: str) -> str:
    """Mirror ff_slug() from FilmyFly's search.html frontend."""
    cleaned = re.sub(r"[()]", "", title or "")
    cleaned = re.sub(r"[^A-Za-z0-9 ]", "", cleaned)
    cleaned = re.sub(r"\s+", "-", cleaned).strip("-")
    return cleaned or "item"


def _filmyfly_api_hits(
    payload: dict,
    base_url: str,
    query: str,
    year: str,
    max_hits: int = 10,
) -> list[SearchHit]:
    """Extract SearchHit entries from FilmyFly's JSON search API."""
    hits: list[SearchHit] = []
    seen: set[str] = set()
    for item in payload.get("results") or []:
        if not isinstance(item, dict):
            continue
        item_id = str(item.get("filmyfly") or "").strip()
        post_title = str(item.get("title") or "").strip()
        if not item_id or not post_title:
            continue
        post_url = (
            f"{base_url.rstrip('/')}/movie/{quote(item_id, safe='')}/"
            f"{quote(_filmyfly_slug(post_title), safe='')}.html"
        )
        if post_url not in seen and _title_matches(query, post_title, year):
            seen.add(post_url)
            hits.append(SearchHit(
                url=post_url,
                title=post_title,
                site="filmyfly",
                year=_extract_year(post_title) or str(item.get("year") or "").strip(),
                clean_title=_clean_site_title(post_title),
            ))
            if len(hits) >= max_hits:
                break
    return hits


async def search_hdhub4u(title: str, year: str = "") -> list[SearchHit]:
    """hdhub4u via WP REST API — concurrent page scan."""
    for host in ("new18.hdhub4u.cl", "hdhub4u.cfd", "hdhub4u.show", "hdhub4u.skin"):
        hits = await _wp_scan_pages(
            f"https://{host}/wp-json/wp/v2/posts?",
            title, year, "hdhub4u",
            max_pages=3,       # fewer pages to stay within timeout
            per_page=100,
        )
        if hits:
            return hits
    return []


async def search_vegamoviez(title: str, year: str = "") -> list[SearchHit]:
    """VegaMovieZ via its Typesense JSON proxy (/ts-search.php)."""
    from VexoraBypassBot import LOGGER
    q = quote_plus(title)
    for domain in ("vegamoviez.im", "vegamoviez.cv", "vegamoviez.bar"):
        base_url = f"https://{domain}"
        try:
            resp = await cf.get(
                f"{base_url}/ts-search.php?q={q}&page=1",
                headers={"Referer": f"{base_url}/search.html", "Accept": "application/json"},
                timeout=12,
            )
            if resp.status_code == 200:
                payload = json.loads(resp.text)
                if isinstance(payload, dict):
                    hits = _typesense_hits(
                        payload,
                        base_url,
                        ("post_title", "title"),
                        ("permalink", "url", "link"),
                        title,
                        year,
                        "vegamoviez",
                    )
                    LOGGER.info(f"[site_search] vegamoviez /ts-search.php → {len(hits)} hit(s)")
                    if hits:
                        return hits
        except Exception as e:
            LOGGER.warning(f"[site_search] vegamoviez {domain} ts-search error: {e}")

        html_hits = await _fetch_search(
            f"{base_url}/search.html?q={q}&page=1", domain, title, year, "vegamoviez", timeout=12
        )
        if html_hits:
            return html_hits
    return []


async def search_extraflix(title: str, year: str = "") -> list[SearchHit]:
    """ExtraFlix via its Typesense JSON proxy (/api/search.php)."""
    from VexoraBypassBot import LOGGER
    norm_q = quote_plus(_normalise(title) or title)
    for sub in ("e15", "e14", "e13", "e12", "www", ""):
        host = f"{sub + '.' if sub else ''}extraflix.mobi"
        base_url = f"https://{host}"
        try:
            resp = await cf.get(
                f"{base_url}/api/search.php?q={norm_q}&page=1",
                headers={"Referer": f"{base_url}/search.html", "Accept": "application/json"},
                timeout=12,
            )
            if resp.status_code == 200:
                payload = json.loads(resp.text)
                if isinstance(payload, dict):
                    hits = _typesense_hits(
                        payload,
                        base_url,
                        ("t", "title", "post_title"),
                        ("u", "url", "permalink"),
                        title,
                        year,
                        "extraflix",
                    )
                    LOGGER.info(f"[site_search] extraflix {host} api/search.php → {len(hits)} hit(s)")
                    if hits:
                        return hits
        except Exception as e:
            LOGGER.warning(f"[site_search] extraflix {host} api error: {e}")
    return []


async def _discover_filmyfly_api(base_url: str, query: str) -> str | None:
    """Extract FilmyFly's current search API origin from its search.html page."""
    try:
        resp = await cf.get(f"{base_url}/search.html?search={quote_plus(query)}", timeout=12)
        if resp.status_code == 200:
            m = re.search(r'var\s+API\s*=\s*["\'](https?://[^"\']+)["\']', resp.text or "")
            if m:
                return m.group(1).rstrip("/")
    except Exception:
        pass
    return None


async def search_filmyfly(title: str, year: str = "") -> list[SearchHit]:
    """FilmyFly via its JSON search API (discovered from search.html if needed)."""
    from VexoraBypassBot import LOGGER
    q = quote_plus(title)
    default_api = "https://webfind.filmyflydla.space"
    tried_apis: set[str] = set()

    for domain in ("filmyfly.ml", "filmyfly.net", "filmyfly.ws", "filmyfly.lol"):
        base_url = f"https://{domain}"
        api_candidates = [default_api]
        for api_base in api_candidates:
            if api_base in tried_apis:
                continue
            tried_apis.add(api_base)
            try:
                resp = await cf.get(
                    f"{api_base}/search?q={q}&page=1&per_page=20",
                    headers={"Referer": f"{base_url}/", "Accept": "application/json"},
                    timeout=12,
                )
                if resp.status_code in (200, 404):
                    payload = json.loads(resp.text)
                    if isinstance(payload, dict):
                        hits = _filmyfly_api_hits(payload, base_url, title, year)
                        LOGGER.info(f"[site_search] filmyfly {api_base} → {len(hits)} hit(s)")
                        return hits
            except Exception as e:
                LOGGER.warning(f"[site_search] filmyfly {api_base} error: {e}")

        discovered = await _discover_filmyfly_api(base_url, title)
        if discovered and discovered not in tried_apis:
            tried_apis.add(discovered)
            try:
                resp = await cf.get(
                    f"{discovered}/search?q={q}&page=1&per_page=20",
                    headers={"Referer": f"{base_url}/", "Accept": "application/json"},
                    timeout=12,
                )
                if resp.status_code in (200, 404):
                    payload = json.loads(resp.text)
                    if isinstance(payload, dict):
                        hits = _filmyfly_api_hits(payload, base_url, title, year)
                        LOGGER.info(f"[site_search] filmyfly {discovered} → {len(hits)} hit(s)")
                        return hits
            except Exception as e:
                LOGGER.warning(f"[site_search] filmyfly {discovered} error: {e}")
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


async def search_movies4u(title: str, year: str = "") -> list[SearchHit]:
    """Movies4u's WordPress search form, accepting its rotating subdomains."""
    from VexoraBypassBot import LOGGER

    q = quote_plus(title)
    for domain in ("movies4u.garden", "new12.movies4u.garden", "www.movies4u.garden"):
        url = f"https://{domain}/?s={q}"
        try:
            response = await cf.get(url, timeout=12)
        except NetworkError as exc:
            LOGGER.warning(f"[site_search] movies4u network error: {exc}")
            continue
        except Exception as exc:
            LOGGER.warning(f"[site_search] movies4u error: {exc}")
            continue

        if response.status_code not in (200, 203):
            continue
        final_url = str(getattr(response, "url", "") or url)
        final_host = (urlparse(final_url).hostname or "").lower()
        if not (
            final_host == "movies4u.garden"
            or final_host.endswith(".movies4u.garden")
        ):
            LOGGER.warning("[site_search] movies4u search redirected outside its domain")
            continue

        hits = _extract_links(
            response.text or "",
            final_host,
            title,
            year,
        )
        if hits:
            return [
                SearchHit(
                    url=hit.url,
                    title=hit.title,
                    site="movies4u",
                    year=hit.year,
                    clean_title=_clean_site_title(hit.title),
                )
                for hit in hits
            ]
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
    return SearchHit(url=url, title=display, site=site_label, year=year or _extract_year(display), clean_title=_clean_site_title(display))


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
    search_movies4u,
]


async def search_all_sites(
    title: str,
    year: str = "",
    max_hits: int = 10,
    timeout: float = 20.0,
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

    per_site_hits: list[list[SearchHit]] = []
    for task in tasks:
        if task not in done or task.cancelled():
            continue
        try:
            site_hits = task.result()
            if site_hits:
                per_site_hits.append(site_hits)
        except Exception:
            pass

    combined: list[SearchHit] = []
    seen_urls: set[str] = set()
    idx = 0
    while len(combined) < max_hits:
        added = False
        for site_hits in per_site_hits:
            if idx < len(site_hits):
                hit = site_hits[idx]
                if hit.url not in seen_urls:
                    seen_urls.add(hit.url)
                    combined.append(hit)
                    if len(combined) >= max_hits:
                        break
                added = True
        if not added:
            break
        idx += 1

    if not combined:
        slug_hits = await search_by_slug(title, year)
        for hit in slug_hits:
            if hit.url not in seen_urls:
                seen_urls.add(hit.url)
                combined.append(hit)

    return combined[:max_hits]