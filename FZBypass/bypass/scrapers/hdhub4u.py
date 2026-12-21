"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._scrape_runtime import (
    BeautifulSoup,
    DDLException,
    NetworkConnectionError,
    NetworkError,
    NetworkTimeout,
    cf,
    create_task,
    gather,
    urlparse,
)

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
