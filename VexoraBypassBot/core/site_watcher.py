"""
Site watcher — polls hdhub4u (or any site hdhub4u() can scrape) for new posts
and auto-bypasses them to a Telegram channel.

Storage: shares the configured SQLite or PostgreSQL database with api_keys.

Usage (bot commands, owner only):
    /watch add <site_url> <channel_id> [interval_minutes]
    /watch list
    /watch remove <site_url>
    /watch pause <site_url>
    /watch resume <site_url>

The poller runs as an asyncio background task started from __main__.main().
"""
from __future__ import annotations

import asyncio
import threading
import time
from contextlib import closing
from typing import Optional
from urllib.parse import urlparse
from logging import getLogger

from VexoraBypassBot.core.storage import (
    connect_database,
    get_database_path,
    get_placeholder,
    uses_postgres,
)

LOGGER = getLogger(__name__)

_DB_PATH = None if uses_postgres() else get_database_path()
_PLACEHOLDER = get_placeholder()
_lock    = threading.Lock()


def _connect():
    return connect_database(_DB_PATH)


# ── Schema ─────────────────────────────────────────────────────────────────────

def _init_db() -> None:
    with _lock, closing(_connect()) as con:
        if uses_postgres():
            con.execute("""
                CREATE TABLE IF NOT EXISTS site_watchers (
                    id           BIGSERIAL PRIMARY KEY,
                    site_url     TEXT NOT NULL UNIQUE,
                    channel_id   BIGINT NOT NULL,
                    interval_min INTEGER NOT NULL DEFAULT 10,
                    active       INTEGER NOT NULL DEFAULT 1,
                    added_at     BIGINT NOT NULL,
                    last_checked BIGINT
                )
            """)
        else:
            con.execute("""
                CREATE TABLE IF NOT EXISTS site_watchers (
                    id           INTEGER PRIMARY KEY AUTOINCREMENT,
                    site_url     TEXT NOT NULL UNIQUE,
                    channel_id   INTEGER NOT NULL,
                    interval_min INTEGER NOT NULL DEFAULT 10,
                    active       INTEGER NOT NULL DEFAULT 1,
                    added_at     INTEGER NOT NULL,
                    last_checked INTEGER
                )
            """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS seen_posts (
                post_url   TEXT PRIMARY KEY,
                watcher_id BIGINT NOT NULL,
                seen_at    BIGINT NOT NULL
            )
        """)
        con.commit()


_init_db()


# ── Watcher CRUD ───────────────────────────────────────────────────────────────

def add_watcher(site_url: str, channel_id: int, interval_min: int = 10) -> bool:
    """Add a new watcher. Returns False if already exists (updates instead)."""
    now = int(time.time())
    with _lock, closing(_connect()) as con:
        existing = con.execute(
            f"SELECT id FROM site_watchers WHERE site_url = {_PLACEHOLDER}",
            (site_url,),
        ).fetchone()
        if existing:
            con.execute(
                "UPDATE site_watchers SET channel_id="
                f"{_PLACEHOLDER}, interval_min={_PLACEHOLDER}, active=1 "
                f"WHERE site_url={_PLACEHOLDER}",
                (channel_id, interval_min, site_url),
            )
            con.commit()
            return False
        con.execute(
            "INSERT INTO site_watchers (site_url, channel_id, interval_min, added_at) "
            f"VALUES ({', '.join([_PLACEHOLDER] * 4)})",
            (site_url, channel_id, interval_min, now),
        )
        con.commit()
        return True


def remove_watcher(site_url: str) -> bool:
    with _lock, closing(_connect()) as con:
        cur = con.execute(
            f"DELETE FROM site_watchers WHERE site_url={_PLACEHOLDER}",
            (site_url,),
        )
        con.commit()
        return cur.rowcount > 0


def set_active(site_url: str, active: bool) -> bool:
    with _lock, closing(_connect()) as con:
        cur = con.execute(
            f"UPDATE site_watchers SET active={_PLACEHOLDER} "
            f"WHERE site_url={_PLACEHOLDER}",
            (1 if active else 0, site_url),
        )
        con.commit()
        return cur.rowcount > 0


def list_watchers() -> list[dict]:
    with _lock, closing(_connect()) as con:
        rows = con.execute(
            "SELECT * FROM site_watchers ORDER BY added_at DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def _mark_seen(watcher_id: int, post_url: str) -> None:
    with _lock, closing(_connect()) as con:
        con.execute(
            "INSERT INTO seen_posts (post_url, watcher_id, seen_at) "
            f"VALUES ({', '.join([_PLACEHOLDER] * 3)}) "
            "ON CONFLICT (post_url) DO NOTHING",
            (post_url, watcher_id, int(time.time())),
        )
        con.commit()


def _is_seen(post_url: str) -> bool:
    with _lock, closing(_connect()) as con:
        return con.execute(
            f"SELECT 1 FROM seen_posts WHERE post_url={_PLACEHOLDER}",
            (post_url,),
        ).fetchone() is not None


def _update_last_checked(watcher_id: int) -> None:
    with _lock, closing(_connect()) as con:
        con.execute(
            f"UPDATE site_watchers SET last_checked={_PLACEHOLDER} "
            f"WHERE id={_PLACEHOLDER}",
            (int(time.time()), watcher_id),
        )
        con.commit()


# ── Post link extractor (from index page HTML) ─────────────────────────────────

def _extract_post_urls(html: str, site_url: str) -> list[str]:
    """
    Extract individual post URLs from an hdhub4u index page.
    Returns a deduplicated list of absolute post URLs, newest first.
    """
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    parsed = urlparse(site_url)
    site_host   = parsed.hostname or ""
    site_origin = f"{parsed.scheme}://{site_host}"

    skip_prefixes = (
        "/page/", "/category/", "/tag/", "/wp-", "/feed", "/author/",
        "/disclaimer", "/how-to", "/join-our", "/request-a", "/HDHub4u",
    )
    skip_exts = (".apk", ".zip", ".exe", ".png", ".jpg", ".ico")

    urls: list[str] = []
    seen: set[str] = set()

    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith("/"):
            href = f"{site_origin}{href}"
        elif not href.startswith("http"):
            continue

        p = urlparse(href)
        if (p.hostname or "") != site_host:
            continue
        path = p.path.rstrip("/")
        if not path or path == "/":
            continue
        if any(path.startswith(x) for x in skip_prefixes):
            continue
        if any(path.endswith(x) for x in skip_exts):
            continue

        title = a.get_text(strip=True)
        if len(title) <= 10:   # nav links are short
            continue

        if href not in seen:
            seen.add(href)
            urls.append(href)

    return urls


# ── Link resolver ──────────────────────────────────────────────────────────────

async def _resolve_intermediate_links(result: str) -> str:
    """
    Walk the scraper output HTML, find every href="https://..." URL,
    and replace intermediate shortener/DDL links (greenmotors, nexdrive,
    gdflix, hubcloud, etc.) with their final resolved CDN URL.

    Links that fail to resolve are left unchanged.
    """
    import re
    from VexoraBypassBot.bypass.checker import direct_link_checker
    from VexoraBypassBot.core.exceptions import DDLException

    # Extract all unique hrefs from the result
    hrefs = list(dict.fromkeys(re.findall(r'href="(https?://[^"]+)"', result)))
    if not hrefs:
        return result

    # Resolve concurrently, capture exceptions
    async def _try_resolve(url: str):
        try:
            resolved = await direct_link_checker(url)
            # Only use plain string results (not formatted HTML from scrapers)
            if isinstance(resolved, str) and not resolved.startswith("<"):
                return url, resolved
        except Exception:
            pass
        return url, None

    tasks = [_try_resolve(h) for h in hrefs]
    outcomes = await asyncio.gather(*tasks)

    # Replace in result HTML — longest URLs first to avoid partial matches
    for orig, resolved in sorted(outcomes, key=lambda x: -len(x[0])):
        if resolved and orig != resolved:
            result = result.replace(f'href="{orig}"', f'href="{resolved}"')
            # Also update the visible link text if it matches the original URL
            result = result.replace(f'>{orig}<', f'>{resolved}<')

    return result


# ── Core poll logic ────────────────────────────────────────────────────────────

async def _poll_watcher(watcher: dict, bot) -> None:
    """
    Check one watcher for new posts and send bypassed results to its channel.
    `bot` is the wzgram Client instance.
    """
    from VexoraBypassBot.core.networking import cf
    from VexoraBypassBot.bypass.scrape import hdhub4u, extraflix, vegamoviez
    from VexoraBypassBot.core.exceptions import DDLException

    watcher_id = watcher["id"]
    site_url   = watcher["site_url"]
    channel_id = watcher["channel_id"]

    # Pick the right per-post scraper based on the watched site's hostname
    _host  = urlparse(site_url).hostname or ""
    _hlabels = _host.split(".")
    if "extraflix" in _hlabels:
        _scraper      = extraflix
        _site_label   = "ExtraFlix"
    elif "vegamoviez" in _hlabels:
        _scraper      = vegamoviez
        _site_label   = "VegaMovieZ"
    else:
        # Default: hdhub4u-compatible scraper
        _scraper      = hdhub4u
        _site_label   = "HDHub4u"

    # Fetch index page
    try:
        resp = await cf.get(site_url)
        if resp.status_code != 200:
            LOGGER.warning(f"[Watcher] {site_url} returned {resp.status_code}")
            return
    except Exception as e:
        LOGGER.warning(f"[Watcher] fetch failed for {site_url}: {e}")
        return

    post_urls = _extract_post_urls(resp.text, site_url)
    new_posts  = [u for u in post_urls if not _is_seen(u)]

    if not new_posts:
        LOGGER.debug(f"[Watcher] no new posts on {site_url}")
        _update_last_checked(watcher_id)
        return

    LOGGER.info(f"[Watcher] {len(new_posts)} new post(s) on {site_url}")

    for post_url in new_posts:
        try:
            result = await _scraper(post_url)
        except DDLException as e:
            LOGGER.warning(f"[Watcher] scrape failed for {post_url}: {e}")
            _mark_seen(watcher_id, post_url)   # mark seen anyway to avoid retry loops
            continue
        except Exception as e:
            LOGGER.warning(f"[Watcher] unexpected error for {post_url}: {e}")
            continue

        # Resolve intermediate links (greenmotors, nexdrive, etc.) to final CDN URLs
        result = await _resolve_intermediate_links(result)

        # Send to channel — split if over 4096 chars
        header = f"🆕 <b>New on {_site_label}</b>\n<a href=\"{post_url}\">{post_url}</a>\n\n"
        full   = header + result
        chunks = _split_message(full, 4096)
        for chunk in chunks:
            try:
                await bot.send_message(channel_id, chunk,
                                       disable_web_page_preview=True)
                await asyncio.sleep(1)   # stay under Telegram rate limit
            except Exception as e:
                LOGGER.warning(f"[Watcher] send failed to {channel_id}: {e}")
                break

        _mark_seen(watcher_id, post_url)
        await asyncio.sleep(2)   # small gap between posts

    _update_last_checked(watcher_id)


def _split_message(text: str, limit: int) -> list[str]:
    """Split a long message on paragraph boundaries."""
    if len(text) <= limit:
        return [text]
    parts, current = [], ""
    for para in text.split("\n\n"):
        block = para + "\n\n"
        if len(current) + len(block) > limit:
            if current:
                parts.append(current.rstrip())
            current = block
        else:
            current += block
    if current:
        parts.append(current.rstrip())
    return parts or [text[:limit]]


# ── Background task ────────────────────────────────────────────────────────────

async def run_watcher_loop(bot) -> None:
    """
    Runs forever as an asyncio task.
    Checks each active watcher on its configured interval.
    """
    LOGGER.info("[Watcher] Background poller started")
    # Track next-due time per watcher id
    next_due: dict[int, float] = {}

    while True:
        await asyncio.sleep(60)   # wake up every minute, check what's due
        watchers = list_watchers()
        now = time.time()

        for w in watchers:
            if not w["active"]:
                continue
            wid      = w["id"]
            interval = w["interval_min"] * 60
            due      = next_due.get(wid, 0)
            if now < due:
                continue
            # Fire and forget — don't await so other watchers aren't blocked
            asyncio.create_task(_poll_watcher(w, bot))
            next_due[wid] = now + interval
