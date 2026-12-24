"""
FilesDL resolver — handles filesdl.in, filesdl.top and all rotating subdomains.

URL pattern:  https://new1.filesdl.in/drive/<id>
              https://new3.filesdl.top/drive/<id>

Flow (confirmed Dec 2026)
--------------------------
1. GET filesdl.*/<id> (follow redirects across filesdl.* subdomains/TLDs)
2. The landing page contains either:
   a) A direct Google CDN / GoogleAPIs URL in a <meta> refresh or JS redirect
   b) An iframe/embed linking to a fastdl.* or nexdrive.* page
   c) A button linking to a gcloud / hubcloud / gdflix intermediate
   d) A direct <a href="...download..."> link to a CDN

The resolver tries each extraction strategy in order and returns the first
successful direct-download URL.

If no direct URL is found, the page URL itself is returned as an intermediate
so the caller can try a secondary bypass (betafiles / VexoraBypassBot /bypass).
"""
from __future__ import annotations

from .._ddl_runtime import (
    DDLException,
    NetworkError,
    _SHORT_TIMEOUT,
    _re,
    http,
    urlparse,
    urljoin,
)

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
)

_HEADERS = {
    "User-Agent": _UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

# Domains that are already final CDN links — return them directly
_CDN_HOSTS = (
    "googleusercontent.com",
    "googlevideo.com",
    "storage.googleapis.com",
    "drive.google.com",
    "pixeldrain.com",
    "buzzheavier.com",
    "vikingfile.com",
    "streamtape.com",
    "mediafire.com",
)

# Intermediate DDL hubs — pass back for further resolution
_INTERMEDIATE_LABELS = (
    "nexdrive", "drivehub", "hubcloud", "gdflix",
    "gcloud", "gdshare", "filebee", "filepress",
    "hubdrive", "katdrive", "drivefire", "appdrive",
)


def _is_cdn(url: str) -> bool:
    try:
        h = urlparse(url).hostname or ""
        return any(cdn in h for cdn in _CDN_HOSTS)
    except Exception:
        return False


def _is_intermediate(url: str) -> bool:
    try:
        h = urlparse(url).hostname or ""
        labels = h.split(".")
        return any(label in labels for label in _INTERMEDIATE_LABELS)
    except Exception:
        return False


def _extract_best_link(html: str, base_url: str) -> str | None:
    """
    Try multiple extraction strategies on the page HTML.
    Returns the best URL found (CDN > intermediate > None).
    """
    from bs4 import BeautifulSoup

    # Strategy 1: <meta http-equiv="refresh" content="0; url=...">
    m = _re.search(r'<meta[^>]+http-equiv=["\']refresh["\'][^>]+content=["\'][^"\']*url=([^"\'>\s]+)', html, _re.IGNORECASE)
    if m:
        url = urljoin(base_url, m.group(1).strip())
        if _is_cdn(url) or _is_intermediate(url):
            return url

    # Strategy 2: JS window.location = "..." or location.href = "..."
    for m in _re.finditer(r"""(?:window\.location(?:\.href)?\s*=|location\.replace\s*\()\s*["']([^"']+)["']""", html):
        url = urljoin(base_url, m.group(1).strip())
        if _is_cdn(url) or _is_intermediate(url):
            return url

    # Strategy 3: var url = "..." or var link = "..."
    for m in _re.finditer(r"""var\s+(?:url|link|downloadUrl|fileUrl)\s*=\s*["']([^"']+)["']""", html, _re.IGNORECASE):
        url = urljoin(base_url, m.group(1).strip())
        if _is_cdn(url):
            return url

    # Strategy 4: <a href="..."> download buttons / CDN links
    soup = BeautifulSoup(html, "html.parser")
    candidates: list[str] = []
    for a in soup.find_all("a", href=True):
        href = str(a.get("href", "")).strip()
        if not href.startswith("http"):
            href = urljoin(base_url, href)
        if _is_cdn(href):
            return href  # CDN wins immediately
        if _is_intermediate(href):
            candidates.append(href)

    # Strategy 5: iframe / embed src pointing to nexdrive / fastdl
    for tag in soup.find_all(["iframe", "embed"], src=True):
        src = str(tag.get("src", "")).strip()
        if not src.startswith("http"):
            src = urljoin(base_url, src)
        if _is_cdn(src):
            return src
        if _is_intermediate(src) or "fastdl" in src:
            candidates.append(src)

    # Strategy 6: href attributes in scripts — raw URL patterns
    for m in _re.finditer(r'href=\\"(https?://[^\\"]+)\\"', html):
        url = m.group(1)
        if _is_cdn(url):
            return url
        if _is_intermediate(url):
            candidates.append(url)

    return candidates[0] if candidates else None


async def filesdl(url: str) -> str:
    """
    Resolve a FilesDL drive page to a direct CDN download URL or the
    next intermediate hub link in the chain.
    """
    # Follow redirects manually — filesdl rotates across TLDs/subdomains
    current_url = url
    for _ in range(5):
        try:
            resp = await http.get(
                current_url,
                headers=_HEADERS,
                timeout=_SHORT_TIMEOUT,
                follow_redirects=False,
            )
        except NetworkError as e:
            raise DDLException(f"filesdl: request failed — {type(e).__name__}") from e

        if resp.status_code in (301, 302, 303, 307, 308):
            location = resp.headers.get("location", "")
            if not location:
                break
            current_url = urljoin(current_url, location)
            continue

        if resp.status_code != 200:
            raise DDLException(f"filesdl: HTTP {resp.status_code}")

        html = resp.text or ""

        # Quick check: is the final URL itself a CDN link?
        if _is_cdn(current_url):
            return current_url

        link = _extract_best_link(html, current_url)
        if link:
            return link

        # If no link found in page, raise so caller can try betafiles
        raise DDLException(
            f"filesdl: no downloadable link found on page — {current_url}"
        )

    raise DDLException(f"filesdl: too many redirects from {url}")
