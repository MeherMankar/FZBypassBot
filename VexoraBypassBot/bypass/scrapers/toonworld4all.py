"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._scrape_runtime import (
    BeautifulSoup,
    DDLException,
    DOTALL,
    NetworkError,
    _MAX_REDIRECT_DEPTH,
    _SHORT_TIMEOUT,
    cf,
    create_task,
    gather,
    http,
    search,
    transcript,
)

from ..scrapers.tw4all_redirect import tw4all_redirect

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
