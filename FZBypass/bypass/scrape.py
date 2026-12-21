"""
HTML scraper resolvers — sites that return structured page content
rather than plain redirect URLs.

HTTP architecture
-----------------
  cf   (cfscrape)  — primary client; all target sites here have Cloudflare
                     or similar bot protection.  All calls are async via the
                     cf adapter (asyncio.to_thread with semaphore).
  http (httpx)     — used for toonworld4all's known-clean intermediate hops
                     where no Cloudflare is expected.

Fixes applied vs previous version
----------------------------------
  sharespark   — returns DDLException instead of None when no links found
  toonworld4all — bounded redirect loop (MAX_REDIRECT_DEPTH=10) with
                  visited-URL set; raises DDLException on loop/depth exceeded
  All resolvers  — explicit error paths instead of silent fall-through
"""
from __future__ import annotations

import asyncio
from asyncio import gather, create_task
from re import search, match, sub, DOTALL
from urllib.parse import urlparse

from bs4 import BeautifulSoup, NavigableString, Tag

from FZBypass import Config
from FZBypass.bypass.ddl import transcript
from FZBypass.core.exceptions import DDLException
from FZBypass.core.networking import cf, http
from FZBypass.core.networking.client import DEFAULT_TIMEOUT as _SHORT_TIMEOUT
from FZBypass.core.networking.exceptions import (
    NetworkConnectionError,
    NetworkError,
    NetworkTimeout,
)

# Maximum hops when following redirect chains in toonworld4all
_MAX_REDIRECT_DEPTH = 10


# ═══════════════════════════════════════════════════════════════════════════════
# ShareSpark
# ═══════════════════════════════════════════════════════════════════════════════

async def sharespark(url: str) -> str:
    """
    Scrapes ShareSpark article pages for GDToT download links.
    Uses cfscrape — ShareSpark uses Cloudflare.
    Raises DDLException instead of returning None when no links are found.
    """
    try:
        res = await cf.get("?action=printpage;".join(url.split("?")))
    except NetworkError as e:
        raise DDLException(f"ShareSpark: {type(e).__name__}") from e

    soup = BeautifulSoup(res.text, "html.parser")
    gd_txt = ""

    for br in soup.findAll("br"):
        next_s = br.nextSibling
        if not (next_s and isinstance(next_s, NavigableString)):
            continue
        next2_s = next_s.nextSibling
        if not (next2_s and isinstance(next2_s, Tag) and next2_s.name == "br"):
            continue
        if not str(next_s).strip():
            continue
        if match(r"^(480p|720p|1080p)(.+)? Links:\Z", next_s):
            gd_txt += f'<b>{next_s.replace("Links:", "GDToT Links :")}</b>\n\n'
        for s in next_s.split():
            ns = sub(r"\(|\)", "", s)
            if match(r"https?://.+\.gdtot\.\S+", ns):
                try:
                    page_r = await cf.get(ns)
                    page_soup = BeautifulSoup(page_r.text, "html.parser")
                    items = page_soup.select('meta[property^="og:description"]')
                    if items:
                        parse_data = (
                            items[0]["content"]
                            .replace("Download ", "")
                            .rsplit("-", maxsplit=1)
                        )
                        gd_txt += (
                            f"┎ <b>Name :</b> {parse_data[0]}\n"
                            f"┠ <b>Size :</b> {parse_data[-1]}\n"
                            f"┃\n"
                            f"┖ <b>GDTot :</b> {ns}\n\n"
                        )
                except (NetworkError, Exception):
                    gd_txt += f"┖ <b>GDTot :</b> {ns}\n\n"
            elif match(r"https?://pastetot\.\S+", ns):
                nxt = sub(r"\(|\)|(https?://pastetot\.\S+)", "", next_s)
                gd_txt += f"\n<b>{nxt}</b>\n┖ {ns}\n"

        # Hard limit to prevent Telegram message overflow
        if len(gd_txt) > 4000:
            break

    if not gd_txt:
        raise DDLException("ShareSpark: no GDToT links found on page")
    return gd_txt


# ═══════════════════════════════════════════════════════════════════════════════
# SkyMoviesHD
# ═══════════════════════════════════════════════════════════════════════════════

async def skymovieshd(url: str) -> str:
    """Uses cfscrape — skymovieshd has Cloudflare protection."""
    try:
        r = await cf.get(url, allow_redirects=False)
    except NetworkError as e:
        raise DDLException(f"SkyMoviesHD: {type(e).__name__}") from e

    soup = BeautifulSoup(r.text, "html.parser")
    t = soup.select('div[class^="Robiul"]')
    if not t:
        raise DDLException("SkyMoviesHD: title element not found")
    gd_txt = f"<i>{t[-1].text.replace('Download ', '')}</i>"
    _cache: list[str] = []

    for link in soup.select('a[href*="howblogs.xyz"]'):
        if link["href"] in _cache:
            continue
        _cache.append(link["href"])
        gd_txt += f"\n\n<b>{link.text} :</b> \n"
        try:
            nsoup_r = await cf.get(link["href"], allow_redirects=False)
            nsoup = BeautifulSoup(nsoup_r.text, "html.parser")
            atag = nsoup.select('div[class="cotent-box"] > a[href]')
            for no, a in enumerate(atag, start=1):
                gd_txt += f"{no}. {a['href']}\n"
        except NetworkError:
            gd_txt += "<i>Error fetching links</i>\n"

    return gd_txt


# ═══════════════════════════════════════════════════════════════════════════════
# Cinevood
# ═══════════════════════════════════════════════════════════════════════════════

async def cinevood(url: str) -> str:
    """Uses cloudscraper — cinevood has Cloudflare protection."""
    import cloudscraper as _cs
    import asyncio as _asyncio

    def _fetch() -> str:
        sess = _cs.create_scraper(
            browser={"browser": "chrome", "platform": "windows", "mobile": False}
        )
        r = sess.get(url, timeout=20)
        if r.status_code != 200:
            raise DDLException(f"Cinevood: HTTP {r.status_code}")
        return r.text

    try:
        html = await _asyncio.to_thread(_fetch)
    except DDLException:
        raise
    except Exception as e:
        raise DDLException(f"Cinevood: {type(e).__name__}") from e

    soup = BeautifulSoup(html, "html.parser")
    titles = soup.select("h6")
    post_title = soup.title.string.strip() if soup.title else "Unknown"

    links_by_title: dict[str, list[str]] = {}
    for title_el in titles:
        title_text = title_el.text.strip()
        _map = {
            "gdtot":    ("GDToT",    "gdtot"),
            "multiup":  ("MultiUp",  "multiup"),
            "filepress":("FilePress","filepress"),
            "gdflix":   ("GDFlix",   "gdflix"),
            "kolop":    ("Kolop",    "kolop"),
            "zipylink": ("ZipyLink", "zipylink"),
        }
        found: list[str] = []
        for key, (label, substr) in _map.items():
            a = title_el.find_next("a", href=lambda h, s=substr: h and s in h.lower())
            if a:
                found.append(
                    f'<a href="{a["href"]}" style="text-decoration:none;"><b>{label}</b></a>'
                )
        if found:
            links_by_title[title_text] = found

    prsd = f"<b>🔖 Title:</b> {post_title}\n"
    for title_text, links in links_by_title.items():
        prsd += f"\n┏<b>🏷️ Name:</b> <code>{title_text}</code>\n"
        prsd += "┗<b>🔗 Links:</b> " + " | ".join(links) + "\n"
    return prsd


# ═══════════════════════════════════════════════════════════════════════════════
# Kayoanime
# ═══════════════════════════════════════════════════════════════════════════════

async def kayoanime(url: str) -> str:
    """Uses cfscrape — kayoanime has Cloudflare protection."""
    try:
        resp = await cf.get(url)
    except NetworkError as e:
        raise DDLException(f"Kayoanime: {type(e).__name__}") from e

    soup = BeautifulSoup(resp.text, "html.parser")
    gdlinks = soup.select('a[href*="drive.google.com"], a[href*="tinyurl"]')
    prsd = f"<b>{soup.title.string if soup.title else 'Unknown'}</b>"
    gd_txt = "GDrive"

    for n, gd in enumerate(gdlinks, start=1):
        link = gd["href"]
        if "tinyurl" in link:
            try:
                r = await http.get(link, follow_redirects=True, timeout=_SHORT_TIMEOUT)
                link = r.url
                domain = urlparse(link).hostname or ""
                gd_txt = (
                    "Mega" if "mega" in domain
                    else "G Group" if "groups" in domain
                    else "Direct Link"
                )
            except NetworkError:
                pass
        prsd += f"\n\n{n}. <i><b>{gd.string}</b></i>\n┗ <b>Links :</b> <a href='{link}'><b>{gd_txt}</b></a>"

    return prsd


# ═══════════════════════════════════════════════════════════════════════════════
# Toonworld4all — bounded redirect loop (was unbounded)
# ═══════════════════════════════════════════════════════════════════════════════

async def toonworld4all(url: str) -> str:
    """
    Scrapes toonworld4all episode/series pages.

    archive.toonworld4all.me is a Vite/React SPA — all data lives in
    window.__PROPS__ JSON, not in HTML <a> tags.  The /episode/ branch
    detects this and parses __PROPS__ directly, then delegates each
    /redirect/<hash> link to tw4all_redirect().

    Non-archive or legacy URLs fall through to the original cfscrape path.
    """
    if "/redirect/main.php?url=" in url:
        try:
            r = await http.get(url, follow_redirects=True, timeout=_SHORT_TIMEOUT)
            return f"┎ <b>Source Link:</b> {url}\n┃\n┖ <b>Bypass Link:</b> {r.url}"
        except NetworkError as e:
            raise DDLException(f"toonworld4all redirect: {type(e).__name__}") from e

    # ── archive.toonworld4all.me /episode/ — SPA with window.__PROPS__ ───────
    if "archive.toonworld4all.me" in url and "/episode/" in url:
        import json as _json2
        try:
            resp = await http.get(url, follow_redirects=True, timeout=_SHORT_TIMEOUT)
        except NetworkError as e:
            raise DDLException(f"toonworld4all episode: {type(e).__name__}") from e
        if resp.status_code != 200:
            raise DDLException(f"toonworld4all episode: HTTP {resp.status_code}")

        m_props = search(
            r'window\.__PROPS__\s*=\s*(\{.+?\})\s*;?\s*</script>',
            resp.text, DOTALL,
        )
        if not m_props:
            raise DDLException("toonworld4all episode: window.__PROPS__ not found")

        try:
            props = _json2.loads(m_props.group(1))
        except Exception as e:
            raise DDLException(f"toonworld4all episode: __PROPS__ parse failed — {e}") from e

        ep_data  = (props.get("data") or {}).get("data") or {}
        metadata = ep_data.get("metadata") or {}
        encodes  = ep_data.get("encodes") or []

        show    = metadata.get("show", "Unknown")
        season  = metadata.get("season", "?")
        episode = metadata.get("episode", "?")
        name    = metadata.get("name", "")
        try:
            title = f"{show} S{int(season):02d}E{int(episode):02d} — {name}"
        except (TypeError, ValueError):
            title = f"{show} S{season}E{episode} — {name}"

        base = "https://archive.toonworld4all.me"

        # Collect all /redirect/<hash> file entries grouped by resolution
        file_entries: list[tuple[str, str, str]] = []
        for enc in encodes:
            res = enc.get("resolution", "?")
            for f in enc.get("files") or []:
                link_path = f.get("link", "")
                if link_path.startswith("/redirect/"):
                    file_entries.append((res, f.get("host", "?"), f"{base}{link_path}"))

        if not file_entries:
            raise DDLException("toonworld4all episode: no /redirect/ links in __PROPS__")

        # Resolve all redirect links concurrently
        atasks2 = [create_task(tw4all_redirect(entry[2])) for entry in file_entries]
        results = await gather(*atasks2, return_exceptions=True)

        prsd = f"<b><i>{title}</i></b>"
        for (res, host, _), result in zip(file_entries, results):
            if isinstance(result, Exception):
                prsd += f"\n\n<b>[{res}] {host}:</b> <i>unavailable</i>"
            else:
                prsd += f"\n\n<b>[{res}] {host}:</b> <a href='{result}'>{host}</a>"
        return prsd

    # ── Legacy / non-archive pages ────────────────────────────────────────────
    try:
        resp = await cf.get(url)
    except NetworkError as e:
        raise DDLException(f"toonworld4all: {type(e).__name__}") from e

    xml = resp.text
    soup = BeautifulSoup(xml, "html.parser")

    # ── Series/episode list page ──────────────────────────────────────────────
    if "/episode/" not in url:
        epl = soup.select('a[href*="/episode/"]')
        tls = soup.select('div[class*="mks_accordion_heading"]')
        m = search(r'"name":"(.+)"', xml)
        stitle = m.group(1).split('"')[0] if m else "Unknown"
        prsd = f"<b><i>{stitle}</i></b>"
        for n, (t, lnk) in enumerate(zip(tls, epl), start=1):
            prsd += f"\n\n{n}. <i><b>{t.strong.string}</b></i>\n┖ <b>Link :</b> {lnk['href']}"
        return prsd

    # ── Single episode page ───────────────────────────────────────────────────
    links = soup.select('a[href*="/redirect/main.php?url="]')
    titles_els = soup.select("h5")
    if not titles_els:
        raise DDLException("toonworld4all: no h5 title elements found")
    prsd = f"<b><i>{titles_els[0].string}</i></b>"
    titles_els.pop(0)

    if not links:
        raise DDLException("toonworld4all: no redirect links found on episode page")

    slicer, _ = divmod(len(links), max(len(titles_els), 1))
    slicer = max(slicer, 1)

    async def _resolve_link(sl_href: str) -> str:
        """Follow the redirect chain with depth + cycle protection."""
        current = sl_href
        visited: set[str] = set()
        for depth in range(_MAX_REDIRECT_DEPTH):
            if current in visited:
                raise DDLException(f"toonworld4all: redirect loop detected at {current}")
            visited.add(current)
            # Check if we've landed on the new archive redirect page
            if "archive.toonworld4all.me/redirect/" in current:
                return await tw4all_redirect(current)
            # Check if we've landed on a known shortener
            if "rocklinks" in current:
                return await transcript(
                    current,
                    "https://insurance.techymedies.com/",
                    "https://highkeyfinance.com/",
                    5,
                )
            if "link1s" in current:
                return await transcript(
                    current, "https://link1s.com", "https://anhdep24.com/", 9
                )
            # Follow one hop
            try:
                r = await http.get(
                    current,
                    follow_redirects=False,
                    timeout=_SHORT_TIMEOUT,
                )
            except NetworkError as e:
                raise DDLException(
                    f"toonworld4all: hop failed at depth {depth} — {type(e).__name__}"
                ) from e
            location = r.headers.get("location") or r.headers.get("Location")
            if not location:
                raise DDLException(
                    f"toonworld4all: no Location header at depth {depth} for {current}"
                )
            current = location

        raise DDLException(
            f"toonworld4all: max redirect depth ({_MAX_REDIRECT_DEPTH}) exceeded"
        )

    atasks = [create_task(_resolve_link(sl["href"])) for sl in links]
    com_tasks = await gather(*atasks, return_exceptions=True)
    lstd = [com_tasks[i: i + slicer] for i in range(0, len(com_tasks), slicer)]

    for no, tl in enumerate(titles_els):
        prsd += f"\n\n<b>{tl.string}</b>\n┃\n┖ <b>Links :</b> "
        chunk = lstd[no] if no < len(lstd) else []
        parts: list[str] = []
        for sl, resolved in zip(links, chunk):
            if isinstance(resolved, Exception):
                parts.append(str(resolved))
            else:
                parts.append(f"<a href='{resolved}'>{sl.string}</a>")
        prsd += ", ".join(parts)

    return prsd


# ═══════════════════════════════════════════════════════════════════════════════
# TamilMV
# ═══════════════════════════════════════════════════════════════════════════════

async def tamilmv(url: str) -> str:
    """Uses cfscrape — tamilmv has Cloudflare protection."""
    try:
        resp = await cf.get(url)
    except NetworkError as e:
        raise DDLException(f"TamilMV: {type(e).__name__}") from e

    soup = BeautifulSoup(resp.text, "html.parser")
    mag = soup.select('a[href^="magnet:?xt=urn:btih:"]')
    tor = soup.select('a[data-fileext="torrent"]')
    title_str = soup.title.string if soup.title else "Unknown"
    parse_data = f"<b><u>{title_str}</u></b>"

    for no, (t, m) in enumerate(zip(tor, mag), start=1):
        filename = sub(r"www\S+|\- |\.torrent", "", t.string or "")
        parse_data += (
            f"\n\n{no}. <code>{filename}</code>\n"
            f"┖ <b>Links :</b> "
            f"<a href=\"https://t.me/share/url?url={m['href'].split('&')[0]}\"><b>Magnet </b>🧲</a>"
            f"  | <a href=\"{t['href']}\"><b>Torrent 🌐</b></a>"
        )
    return parse_data


# ═══════════════════════════════════════════════════════════════════════════════
# HDHub4u
# ═══════════════════════════════════════════════════════════════════════════════

async def hdstream4u(url: str) -> str:
    """Extract the download URL exposed by an HDStream4u file page."""
    try:
        resp = await cf.get(url)
    except NetworkError as e:
        raise DDLException(f"HDStream4u: {type(e).__name__}") from e

    soup = BeautifulSoup(resp.text, "html.parser")
    download_field = soup.select_one("#tab_down_link textarea")
    download_url = download_field.get_text(strip=True) if download_field else ""
    if not download_url.startswith(("http://", "https://")):
        raise DDLException("HDStream4u: download link not found on page")

    try:
        download_resp = await cf.get(download_url)
    except NetworkError as e:
        raise DDLException(f"HDStream4u: download page unavailable ({type(e).__name__})") from e
    if "downloads disabled for this file" in download_resp.text.lower():
        raise DDLException("HDStream4u: downloads are disabled for this file")

    return download_url


async def hdhub4u(url: str) -> str:
    """
    Scrape download links from hdhub4u.* movie pages.

    hdhub4u is a WordPress-based site.  Each movie/series post contains a
    download section with buttons linking to GDFlix, HubDrive, HubCloud,
    or direct shorteners.  The buttons are typically inside <article> or
    <div class="entry-content"> as plain <a> tags.

    If the URL is a site index / archive page (homepage, category, page/N)
    rather than an individual movie post, the scraper returns a formatted
    list of movie post links instead of trying to find download buttons.
    """
    request_urls = [url]
    parsed_url = urlparse(url)
    if parsed_url.hostname == "new1.hdhub4u.free":
        request_urls.append(
            parsed_url._replace(netloc="new2.hdhub4u.free").geturl()
        )

    resp = None
    last_error: NetworkError | None = None
    for request_url in request_urls:
        try:
            resp = await cf.get(request_url)
            break
        except (NetworkTimeout, NetworkConnectionError) as e:
            last_error = e
            # Some hdhub4u mirrors block HTTPS — try HTTP before giving up
            if request_url.startswith("https://"):
                http_url = "http://" + request_url[len("https://"):]
                try:
                    resp = await cf.get(http_url)
                    break
                except NetworkError as e2:
                    last_error = e2
            if request_url == request_urls[-1]:
                raise DDLException(f"HDHub4u: {type(last_error).__name__}") from last_error
        except NetworkError as e:
            raise DDLException(f"HDHub4u: {type(e).__name__}") from e
    if resp is None:
        raise DDLException(
            f"HDHub4u: {type(last_error).__name__ if last_error else 'request failed'}"
        )

    soup = BeautifulSoup(resp.text, "html.parser")
    post_title = soup.title.string.strip() if soup.title else "Unknown"

    # ── Index / archive page detection ───────────────────────────────────────
    # If the page has no article content but has a list of post links,
    # it is a homepage or category index — return the post URLs instead.
    _path = urlparse(url).path.rstrip("/")
    _site_host = urlparse(url).hostname or ""
    _is_index = (
        _path == ""
        or _path.startswith("/page/")
        or _path.startswith("/category/")
        or _path.startswith("/tag/")
    )
    if not _is_index:
        # Also detect by absence of download-link headings AND known download domains
        _content_check = (
            soup.select_one("article")
            or soup.select_one("div.entry-content")
        )
        # Only treat as index if no article wrapper AND no known download-domain links at all
        if _content_check is None:
            _has_dl_links = any(
                any(d in (urlparse(a.get("href","")).hostname or "") for d in (
                    "gdflix","hubdrive","hubcloud","filepress","appdrive","katdrive",
                    "drivefire","filebee","pressbee","hdstream4u","hubstream","greenmotors",
                ))
                for a in soup.find_all("a", href=True)
            )
            _is_index = not _has_dl_links

    if _is_index:
        # ── Deep-scrape index: resolve each post and return all DDL links ─────
        _site_origin = f"{urlparse(url).scheme}://{_site_host}"
        _post_urls: list[tuple[str, str]] = []  # (href, title)
        _seen: set[str] = set()

        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if href.startswith("/"):
                href = f"{_site_origin}{href}"
            elif not href.startswith("http"):
                continue
            parsed_href = urlparse(href)
            if (parsed_href.hostname or "") != _site_host:
                continue
            path = parsed_href.path.rstrip("/")
            if any(path.startswith(p) for p in (
                "/page/", "/category/", "/tag/", "/wp-", "/feed", "/author/",
                "/disclaimer", "/how-to", "/join-our", "/request-a", "/HDHub4u",
            )):
                continue
            # Skip .apk and static files
            if any(path.endswith(ext) for ext in (".apk", ".zip", ".exe", ".png", ".jpg")):
                continue
            if not path or path == "/":
                continue
            if href not in _seen:
                _seen.add(href)
                title = a.get_text(strip=True) or path.strip("/").replace("-", " ").title()
                # Only add if title looks like a movie/series (not nav links)
                if len(title) > 10:
                    _post_urls.append((href, title[:100]))

        if not _post_urls:
            raise DDLException(
                "HDHub4u: index page has no movie/series links"
            )

        # Cap at 20 posts per index scrape to keep output manageable
        _POST_CAP = 20
        _capped = _post_urls[:_POST_CAP]

        # Scrape all post pages concurrently
        async def _scrape_post(post_url: str, post_title: str) -> str:
            try:
                return await hdhub4u(post_url)
            except DDLException as exc:
                return f"<b>{post_title[:60]}</b>\n<i>Error: {exc}</i>"
            except Exception as exc:
                return f"<b>{post_title[:60]}</b>\n<i>Error: {type(exc).__name__}</i>"

        _tasks = [
            create_task(_scrape_post(href, title))
            for href, title in _capped
        ]
        _results = await gather(*_tasks)

        header = (
            f"<b>HDHub4u — {post_title}</b>\n"
            f"<i>Showing {len(_capped)} of {len(_post_urls)} posts</i>\n"
        )
        return header + "\n\n━━━━━━━━━━━━━━━\n\n".join(_results)
    # ── End index detection ───────────────────────────────────────────────────

    # Known download link domains on hdhub4u posts
    _DL_DOMAINS = (
        "gdflix", "hubdrive", "hubcloud", "drivescript",
        "gdtot", "filepress", "appdrive", "katdrive",
        "drivefire", "filebee", "pressbee", "hdstream4u",
        "hubstream", "greenmotors",
    )

    # Collect all external download links, grouped by quality label
    # hdhub4u wraps each quality block in a <h3> or <strong> heading
    # followed by <a> download buttons
    sections: dict[str, list[str]] = {}
    current_heading = "Download Links"

    content = soup.select_one("article") or soup.select_one("div.entry-content") or soup

    for el in content.find_all(["h3", "h4", "strong", "a"]):
        tag = el.name
        if tag in ("h3", "h4"):
            current_heading = el.get_text(strip=True) or current_heading
        elif tag == "strong" and el.get_text(strip=True):
            text = el.get_text(strip=True)
            # Only use as heading if it looks like a quality label
            if any(q in text.upper() for q in ("480P", "720P", "1080P", "4K", "DOWNLOAD", "QUALITY")):
                current_heading = text
        elif tag == "a":
            href = el.get("href", "")
            if not href.startswith("http"):
                continue
            # Skip internal links and ads
            if "hdhub4u" in href or "bit.ly" in href.lower():
                continue
            host = (urlparse(href).hostname or "").lower()
            if any(
                host == d
                or host.startswith(f"{d}.")
                or f".{d}." in host
                for d in _DL_DOMAINS
            ):
                label = el.get_text(strip=True) or href.split("/")[2]
                sections.setdefault(current_heading, []).append(
                    f'<a href="{href}">{label}</a>'
                )

    if not sections:
        raise DDLException("HDHub4u: no download links found on page")

    out = f"<b>🎬 {post_title}</b>\n"
    for heading, links in sections.items():
        out += f"\n<b>{heading}</b>\n"
        out += " | ".join(links) + "\n"

    return out


async def extraflix(url: str) -> str:
    """
    Scrape ExtraFlix movie pages and their Linkshub mirror pages.

    ExtraFlix posts expose quality-specific ``links.linkshub.fun/view/...``
    buttons. Each Linkshub page then lists one or more DriveHub mirrors.
    """
    try:
        response = await cf.get(url)
    except NetworkError as e:
        raise DDLException(f"ExtraFlix: {type(e).__name__}") from e

    soup = BeautifulSoup(response.text, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else "ExtraFlix"
    mirror_pages: list[str] = []
    seen_pages: set[str] = set()

    for anchor in soup.find_all("a", href=True):
        href = anchor["href"].strip()
        host = (urlparse(href).hostname or "").lower().removeprefix("www.")
        if host == "links.linkshub.fun" and "/view/" in href and href not in seen_pages:
            seen_pages.add(href)
            mirror_pages.append(href)

    if not mirror_pages:
        raise DDLException("ExtraFlix: no Linkshub download pages found")

    links: list[tuple[str, str]] = []
    seen_links: set[str] = set()
    for mirror_page in mirror_pages:
        try:
            mirror_response = await cf.get(mirror_page)
        except NetworkError as e:
            raise DDLException(
                f"ExtraFlix: mirror page unavailable ({type(e).__name__})"
            ) from e

        mirror_soup = BeautifulSoup(mirror_response.text, "html.parser")
        filename = (
            mirror_soup.title.get_text(" ", strip=True)
            if mirror_soup.title
            else "Download"
        )
        for anchor in mirror_soup.find_all("a", href=True):
            href = anchor["href"].strip()
            host = (urlparse(href).hostname or "").lower().removeprefix("www.")
            if (
                host.endswith("drivehub.dad")
                or host == "hubdrive.pics"
            ) and href not in seen_links:
                seen_links.add(href)
                links.append((filename, href))

    if not links:
        raise DDLException("ExtraFlix: no DriveHub mirrors found")

    lines = [f"<b>🎬 {title}</b>", "", "<b>Download Links</b>"]
    for filename, href in links:
        lines.append(f"\n<b>{filename}</b>\n<a href=\"{href}\">Download</a>")
    return "\n".join(lines)


async def linkshub(url: str) -> str:
    """Extract DriveHub mirrors from a Linkshub view page."""
    try:
        response = await cf.get(url)
    except NetworkError as e:
        raise DDLException(f"Linkshub: {type(e).__name__}") from e

    soup = BeautifulSoup(response.text, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else "Linkshub"
    links: list[str] = []
    for anchor in soup.find_all("a", href=True):
        href = anchor["href"].strip()
        host = (urlparse(href).hostname or "").lower().removeprefix("www.")
        if (
            host.endswith("drivehub.dad") or host == "hubdrive.pics"
        ) and href not in links:
            links.append(href)

    if not links:
        raise DDLException("Linkshub: no DriveHub mirrors found")

    lines = [f"<b>🎬 {title}</b>", "", "<b>Download Links</b>"]
    for href in links:
        lines.append(f"\n<a href=\"{href}\">Download</a>")
    return "\n".join(lines)


async def katlinks(url: str) -> str:
    """Scrape KatLinks WordPress posts for their download mirrors."""
    try:
        response = await cf.get(url)
    except NetworkError as e:
        raise DDLException(f"KatLinks: {type(e).__name__}") from e

    soup = BeautifulSoup(response.text, "html.parser")
    article = soup.select_one("article") or soup
    title = (
        article.select_one(".entry-title").get_text(" ", strip=True)
        if article.select_one(".entry-title")
        else "KatLinks"
    )
    allowed_hosts = (
        "send.now",
        "gdflix",
        "filebee",
        "gkyfilehost",
        "filepress",
        "hubcloud",
        "hubdrive",
        "drivehub",
    )
    links: list[tuple[str, str]] = []
    seen: set[str] = set()
    for anchor in article.find_all("a", href=True):
        href = anchor["href"].strip()
        host = (urlparse(href).hostname or "").lower().removeprefix("www.")
        if (
            any(label in host for label in allowed_hosts)
            and href not in seen
        ):
            seen.add(href)
            label = anchor.get_text(" ", strip=True) or host
            links.append((label, href))

    if not links:
        raise DDLException("KatLinks: no download mirrors found")

    lines = [f"<b>🎬 {title}</b>", "", "<b>Download Links</b>"]
    for label, href in links:
        lines.append(f"\n<b>{label}</b>\n<a href=\"{href}\">Download</a>")
    return "\n".join(lines)


async def gettolink(url: str) -> str:
    """Resolve Get-To's Cloudflare-gated continuation page and list its mirrors."""
    if not Config.PEAK_API_KEY:
        raise DDLException("Get-To: PEAK_API_KEY is required for Cloudflare solving")
    proxy = Config.next_proxy()
    if not proxy:
        raise DDLException("Get-To: a configured proxy is required")

    def _fetch() -> str:
        import cloudscraper_turnstile

        session = cloudscraper_turnstile.create_scraper(
            api_key=Config.PEAK_API_KEY,
            proxy=proxy,
        )
        session.peak_proxy = proxy
        session.proxies.update({"http": proxy, "https": proxy})
        session.headers.update(
            {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/136.0.0.0 Safari/537.36"
                )
            }
        )
        try:
            response = session.get(url, timeout=90)
            response.raise_for_status()
            soup = BeautifulSoup(response.text, "html.parser")
            form = soup.select_one("form#query_form")
            challenge = soup.select_one('a[href*="/cdn-cgi/content"]')
            title_slug = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1]
            if form and challenge:
                downid = form.select_one('input[name="downid"]')
                if downid and downid.get("value"):
                    title_slug = urlparse(downid["value"]).path.rstrip("/").rsplit(
                        "/", 1
                    )[-1]
                session.get(
                    challenge["href"],
                    headers={"Referer": url},
                    timeout=90,
                ).raise_for_status()
                action = form.get("action")
                if not action:
                    raise DDLException("Get-To: continuation form action missing")
                data = {
                    field.get("name"): field.get("value", "")
                    for field in form.select("input[name]")
                }
                response = session.post(
                    action,
                    data=data,
                    headers={"Referer": url},
                    timeout=90,
                )
                response.raise_for_status()

            page = BeautifulSoup(response.text, "html.parser")
            content = (
                page.select_one(".entry-content")
                or page.select_one("article")
                or page.select_one("main")
                or page
            )

            title = sub(r"-\d+$", "", title_slug).replace("-", " ").title()
            links: list[tuple[str, str]] = []
            seen: set[str] = set()
            containers = [content] if content is page else [content, page]
            for container in containers:
                for anchor in container.find_all("a", href=True):
                    href = anchor["href"].strip()
                    host = (urlparse(href).hostname or "").lower()
                    if (
                        href.startswith(("http://", "https://"))
                        and host not in {"get-to.link", "www.get-to.link"}
                        and href not in seen
                    ):
                        seen.add(href)
                        label = anchor.get_text(" ", strip=True) or host
                        links.append((label, href))
                if links:
                    break

            if not links:
                raise DDLException("Get-To: no external download mirrors found")

            lines = [f"<b>🎬 {title}</b>", "", "<b>Download Links</b>"]
            lines.extend(
                f'<a href="{href}">{label}</a>' for label, href in links
            )
            return "\n".join(lines)
        except DDLException:
            raise
        except Exception as e:
            raise DDLException(f"Get-To: {type(e).__name__}") from e

    return await asyncio.to_thread(_fetch)


async def bollyflix(url: str) -> str:
    """
    Scrape Bollyflix movie/series pages for supported DDL mirror links.

    Bollyflix pages are WordPress-style index pages. Download buttons may be
    grouped below quality headings and commonly point to GDFlix, HubCloud,
    HubDrive, DriveHub, or related mirror hosts.
    """
    try:
        response = await cf.get(url)
    except NetworkError as e:
        raise DDLException(f"Bollyflix: {type(e).__name__}") from e

    soup = BeautifulSoup(response.text, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else "Bollyflix"
    content = (
        soup.select_one("article")
        or soup.select_one("div.entry-content")
        or soup.select_one("main")
        or soup
    )
    mirror_hosts = (
        "gdflix", "hubcloud", "hubdrive", "drivehub", "drivescript",
        "gdtot", "filepress", "appdrive", "katdrive", "drivefire",
        "filebee", "pressbee", "hdstream4u", "hubstream",
    )
    sections: dict[str, list[str]] = {}
    heading = "Download Links"
    seen: set[str] = set()

    for element in content.find_all(["h2", "h3", "h4", "strong", "a"]):
        if element.name in {"h2", "h3", "h4"}:
            heading = element.get_text(" ", strip=True) or heading
            continue
        if element.name == "strong":
            text = element.get_text(" ", strip=True)
            if any(
                token in text.upper()
                for token in ("480P", "720P", "1080P", "2160P", "4K", "DOWNLOAD")
            ):
                heading = text
            continue

        href = element.get("href", "").strip()
        if not href.startswith(("http://", "https://")) or href in seen:
            continue
        host = (urlparse(href).hostname or "").lower().removeprefix("www.")
        if any(
            host == mirror
            or host.startswith(f"{mirror}.")
            or host.endswith(f".{mirror}")
            or f".{mirror}." in host
            for mirror in mirror_hosts
        ):
            seen.add(href)
            label = element.get_text(" ", strip=True) or "Download"
            sections.setdefault(heading, []).append(f'<a href="{href}">{label}</a>')

    if not sections:
        raise DDLException("Bollyflix: no supported download links found")

    lines = [f"<b>🎬 {title}</b>"]
    for section, links in sections.items():
        lines.extend(["", f"<b>{section}</b>", " | ".join(links)])
    return "\n".join(lines)


async def hdwebmovies(url: str) -> str:
    """
    Scrape HDWebMovies pages for TMBCloud quality and episode links.

    Movie pages expose ``download`` URLs, while series pages also expose
    ``drivepacks.php`` URLs whose pages contain individual episode downloads.
    """
    try:
        response = await cf.get(url)
    except NetworkError as e:
        raise DDLException(f"HDWebMovies: {type(e).__name__}") from e

    soup = BeautifulSoup(response.text, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else "HDWebMovies"
    content = soup.select_one("article") or soup.select_one("main") or soup
    quality_links: dict[str, list[str]] = {}
    pack_pages: list[str] = []
    seen: set[str] = set()

    for anchor in content.find_all("a", href=True):
        href = anchor["href"].strip()
        if not href.startswith(("http://", "https://")):
            continue
        host = (urlparse(href).hostname or "").lower().removeprefix("www.")
        if not (host == "tmbcloud.dev" or host == "tmbcloud.lol"):
            continue
        label = anchor.get_text(" ", strip=True) or "Download"
        if "drivepacks.php" in href:
            if href not in pack_pages:
                pack_pages.append(href)
        elif "/download/" in href and href not in seen:
            seen.add(href)
            quality_links.setdefault(label, []).append(href)

    for pack_page in pack_pages:
        try:
            pack_response = await cf.get(pack_page)
        except NetworkError as e:
            raise DDLException(
                f"HDWebMovies: drive pack unavailable ({type(e).__name__})"
            ) from e
        pack_soup = BeautifulSoup(pack_response.text, "html.parser")
        for anchor in pack_soup.find_all("a", href=True):
            href = anchor["href"].strip()
            if "/download/" not in href or href in seen:
                continue
            host = (urlparse(href).hostname or "").lower().removeprefix("www.")
            if host not in {"tmbcloud.dev", "tmbcloud.lol"}:
                continue
            seen.add(href)
            label = anchor.get_text(" ", strip=True) or "Episode"
            quality_links.setdefault("Drive Pack", []).append(href)

    if not quality_links:
        raise DDLException("HDWebMovies: no TMBCloud download links found")

    lines = [f"<b>🎬 {title}</b>"]
    for label, links in quality_links.items():
        lines.extend(["", f"<b>{label}</b>"])
        lines.extend(f'<a href="{link}">Download</a>' for link in links)
    return "\n".join(lines)


async def filmyfly(url: str) -> str:
    """
    Scrape FilmyFly/FilmyFiy pages through their Linkmake download pages.

    FilmyFly-family posts expose one Linkmake URL. Linkmake then lists the
    quality/size-labelled filesdl.in mirrors for the title.
    """
    try:
        response = await cf.get(url)
    except NetworkError as e:
        raise DDLException(f"FilmyFly: {type(e).__name__}") from e

    soup = BeautifulSoup(response.text, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else "FilmyFly"
    linkmake_url = next(
        (
            anchor["href"].strip()
            for anchor in soup.find_all("a", href=True)
            if (urlparse(anchor["href"]).hostname or "").lower().removeprefix("www.")
            == "linkmake.in"
            and "/view/" in anchor["href"]
        ),
        None,
    )
    if not linkmake_url:
        raise DDLException("FilmyFly: Linkmake download page not found")

    try:
        linkmake_response = await cf.get(linkmake_url)
    except NetworkError as e:
        raise DDLException(f"FilmyFly: Linkmake unavailable ({type(e).__name__})") from e

    linkmake_soup = BeautifulSoup(linkmake_response.text, "html.parser")
    links: list[tuple[str, str]] = []
    seen: set[str] = set()
    for anchor in linkmake_soup.find_all("a", href=True):
        href = anchor["href"].strip()
        host = (urlparse(href).hostname or "").lower().removeprefix("www.")
        if (
            host == "filesdl.in"
            or host.endswith(".filesdl.in")
        ) and href not in seen:
            seen.add(href)
            label = anchor.get_text(" ", strip=True) or "Download"
            links.append((label, href))

    if not links:
        raise DDLException("FilmyFly: no filesdl download links found")

    lines = [f"<b>🎬 {title}</b>", "", "<b>Download Links</b>"]
    lines.extend(f'<a href="{href}">{label}</a>' for label, href in links)
    return "\n".join(lines)


# ═══════════════════════════════════════════════════════════════════════════════
# 4KHDHub
# ═══════════════════════════════════════════════════════════════════════════════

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
    from FZBypass.bypass.ddl import greenmotors as _greenmotors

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


async def hindianimeszone(url: str) -> str:
    """Solve the download page's Turnstile gate and list its server mirrors."""
    from html import escape
    from requests import Session

    if not Config.PEAK_API_KEY:
        raise DDLException(
            "HindiAnimesZone: PEAK_API_KEY is required for Turnstile solving"
        )

    def _format_options(soup: BeautifulSoup) -> str | None:
        title = (
            soup.select_one(".download-title, h1, h2")
            or soup.title
        )
        title_text = title.get_text(" ", strip=True) if title else "Download options"

        quality_cards = soup.select(".quality-card")
        groups: list[tuple[str, list[tuple[str, str]]]] = []
        seen: set[str] = set()
        for card in quality_cards:
            quality_title = card.select_one(".quality-title")
            quality = (
                quality_title.get_text(" ", strip=True)
                if quality_title
                else "Download"
            )
            mirrors: list[tuple[str, str]] = []
            for anchor in card.select("a.server-btn[href]"):
                href = anchor["href"].strip()
                if href.startswith(("http://", "https://")) and href not in seen:
                    seen.add(href)
                    label = anchor.get("data-label") or anchor.get_text(
                        " ", strip=True
                    )
                    mirrors.append(
                        (label or urlparse(href).hostname or "Mirror", href)
                    )
            if mirrors:
                groups.append((quality, mirrors))

        if not groups:
            mirrors = []
            for anchor in soup.select("a.server-btn[href]"):
                href = anchor["href"].strip()
                if href.startswith(("http://", "https://")) and href not in seen:
                    seen.add(href)
                    label = anchor.get("data-label") or anchor.get_text(
                        " ", strip=True
                    )
                    mirrors.append(
                        (label or urlparse(href).hostname or "Mirror", href)
                    )
            if mirrors:
                groups.append(("Download Links", mirrors))

        if not groups:
            return None

        lines = [f"<b>{escape(title_text)}</b>"]
        for quality, mirrors in groups:
            lines.extend(("", f"<b>Quality: {escape(quality)}</b>"))
            lines.append(
                " | ".join(
                    f'<b><a href="{escape(href, quote=True)}">'
                    f'{escape(label)}</a></b>'
                    for label, href in mirrors
                )
            )
        return "\n".join(lines)

    def _fetch() -> str:
        last_layout = "unknown response"
        for _ in range(3):
            proxy = Config.next_proxy()
            if not proxy:
                raise DDLException(
                    "HindiAnimesZone: a configured proxy is required"
                )
            session = Session()
            session.proxies.update({"http": proxy, "https": proxy})
            session.headers.update(
                {
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/136.0.0.0 Safari/537.36"
                    )
                }
            )
            try:
                page = session.get(url, timeout=35)
                page.raise_for_status()
                soup = BeautifulSoup(page.text, "html.parser")
                form = soup.select_one("form#captchaForm")
                widget = soup.select_one(".cf-turnstile[data-sitekey]")
                if not form or not widget:
                    options = _format_options(soup)
                    if options:
                        return options
                    title = soup.title.get_text(" ", strip=True) if soup.title else ""
                    last_layout = (
                        f"title={title!r}, form={bool(form)}, "
                        f"turnstile={bool(widget)}"
                    )
                    continue

                response = session.post(
                    "https://api.peak.fo/solve",
                    headers={"X-API-Key": Config.PEAK_API_KEY},
                    json={
                        "task_type": "turnstiletask",
                        "url": page.url,
                        "sitekey": widget["data-sitekey"],
                        "proxy": proxy,
                    },
                    timeout=90,
                )
                response.raise_for_status()
                solved = response.json()
                token = (solved.get("data") or {}).get("token")
                if not solved.get("success") or not token:
                    raise DDLException(
                        "HindiAnimesZone: Turnstile solve failed — "
                        f"{solved.get('error', 'token missing')}"
                    )

                fields = {
                    field.get("name"): field.get("value", "")
                    for field in form.select("input[name]")
                }
                fields["cf-turnstile-response"] = token
                result = session.post(
                    page.url,
                    data=fields,
                    headers={
                        "Referer": page.url,
                        "Origin": (
                            f"{urlparse(page.url).scheme}://"
                            f"{urlparse(page.url).netloc}"
                        ),
                    },
                    timeout=35,
                )
                result.raise_for_status()
                result_soup = BeautifulSoup(result.text, "html.parser")
                options = _format_options(result_soup)
                if not options:
                    raise DDLException(
                        "HindiAnimesZone: no server mirror links found "
                        "after verification"
                    )
                return options
            except DDLException:
                raise
            except Exception as e:
                raise DDLException(
                    f"HindiAnimesZone: {type(e).__name__}"
                ) from e
            finally:
                session.close()

        raise DDLException(
            f"HindiAnimesZone: Turnstile form not found after 3 attempts "
            f"({last_layout})"
        )

    return await asyncio.to_thread(_fetch)


async def hblinks(url: str) -> list:
    """
    Scrape download links from hblinks.lol archive pages.

    hblinks.lol is a WordPress-based DDL index (HUBLinks).
    Each post contains direct download buttons inside <article>
    pointing to hubcloud, hubdrive, hubcdn, and similar DDL hosts.

    Returns a list of DDL URLs found in the article body.
    """
    try:
        resp = await cf.get(url)
    except NetworkError as e:
        raise DDLException(f"HBLinks: {type(e).__name__}") from e

    if resp.status_code == 404:
        raise DDLException("HBLinks: page not found")

    soup = BeautifulSoup(resp.text, "html.parser")

    # Extract from article, fallback to entry-content, then whole body
    content = (
        soup.select_one("article")
        or soup.select_one("div.entry-content")
        or soup.select_one("main")
        or soup
    )

    # Collect all external links that aren't site-internal or ad networks
    _SKIP_DOMAINS = ("hblinks.lol", "facebook.com", "twitter.com", "t.me",
                     "instagram.com", "whatsapp.com", "google.com")
    links = [
        a["href"]
        for a in content.find_all("a", href=True)
        if a["href"].startswith("http")
        and not any(d in a["href"] for d in _SKIP_DOMAINS)
    ]

    if not links:
        raise DDLException("HBLinks: no download links found on page")

    return links


# ═══════════════════════════════════════════════════════════════════════════════
# ToonWorld4All archive redirect  (archive.toonworld4all.me/redirect/<hash>)
# ═══════════════════════════════════════════════════════════════════════════════

async def tw4all_redirect(url: str) -> str:
    """
    Bypass archive.toonworld4all.me/redirect/<hash> — pure HTTP, no JS.

    The page is server-side rendered (Vite/React SSR).  The server decrypts
    the AES-CTR token and injects the result into the HTML as:

        window.__PROPS__ = {"destination":"https://...","link":{...},"total":3}

    We simply GET the page and extract `destination` from that JSON blob.
    The `destination` is either the final DDL URL or a shortener link
    (e.g. exe.io) that the bot will resolve further via LoopBypass.
    """
    import json as _json
    import re as _re

    try:
        r = await http.get(
            url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/125.0.0.0 Safari/537.36"
                ),
                "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
            },
            follow_redirects=True,
            timeout=_SHORT_TIMEOUT,
        )
    except NetworkError as e:
        raise DDLException(f"tw4all_redirect: {type(e).__name__}") from e

    if r.status_code != 200:
        raise DDLException(f"tw4all_redirect: HTTP {r.status_code}")

    # If the server redirected us away from archive.toonworld4all.me,
    # that redirect target IS the destination (server served it directly)
    if "archive.toonworld4all.me" not in str(r.url):
        return str(r.url)

    m = _re.search(r'window\.__PROPS__\s*=\s*(\{.+?\})\s*;', r.text, _re.S)
    if not m:
        raise DDLException("tw4all_redirect: window.__PROPS__ not found in page")

    try:
        props = _json.loads(m.group(1))
    except Exception:
        raise DDLException("tw4all_redirect: failed to parse __PROPS__ JSON")

    destination = props.get("destination")
    if not destination:
        raise DDLException("tw4all_redirect: no destination in __PROPS__")

    return destination


# ═══════════════════════════════════════════════════════════════════════════════
# VegaMovieZ — nexdrive.beer download links
# ═══════════════════════════════════════════════════════════════════════════════

async def vegamoviez(url: str) -> str:
    """
    Scrape VegaMovieZ (vegamoviez.cv) post pages for nexdrive.beer DDL links.

    Post structure:
      <h5> quality/language/size label
      <p><a href="https://nexdrive.beer/..."><button>Download Now</button></a></p>

    Each nexdrive.beer link is passed through checker.py -> nexdrive() to get
    the final Google CDN direct download URL.
    """
    try:
        resp = await cf.get(url)
    except NetworkError as e:
        raise DDLException(f"VegaMovieZ: {type(e).__name__}") from e

    if resp.status_code != 200:
        raise DDLException(f"VegaMovieZ: HTTP {resp.status_code}")

    soup = BeautifulSoup(resp.text, "html.parser")
    post_title = soup.title.get_text(" ", strip=True) if soup.title else "VegaMovieZ"

    sections: dict[str, list[str]] = {}
    current_heading = "Download Links"
    content = (
        soup.select_one("article")
        or soup.select_one("div.entry-content")
        or soup
    )

    for el in content.find_all(["h1", "h5", "a"]):
        tag = el.name
        if tag in ("h1", "h5"):
            text = el.get_text(strip=True)
            if text:
                current_heading = text
        elif tag == "a":
            href = el.get("href", "")
            if not href.startswith("http"):
                continue
            host = (urlparse(href).hostname or "").lower()
            if "nexdrive" in host:
                label = el.get_text(strip=True) or "Download"
                sections.setdefault(current_heading, []).append(
                    f'<a href="{href}">{label}</a>'
                )

    if not sections:
        raise DDLException("VegaMovieZ: no nexdrive download links found on page")

    out = f"<b>\U0001f3ac {post_title}</b>\n"
    for heading, links in sections.items():
        out += f"\n<b>{heading}</b>\n"
        out += " | ".join(links) + "\n"
    return out
