"""
/search <movie title> [year]

Searches index sites for a movie or series, then immediately bypasses
the found page URLs to get download/stream links.

Usage:
  /search lord of the rings
  /search lord of the rings 2001
  /search breaking bad 2008

Owner and AUTH_CHATS only.
"""
from __future__ import annotations

import re
from time import time
from wzgram.filters import command, user

from VexoraBypassBot import Config, Bypass, LOGGER
from VexoraBypassBot.core.commands import BotCommands
from VexoraBypassBot.core.bot_utils import AuthChatsTopics
from VexoraBypassBot.bypass.site_search import search_all_sites
from VexoraBypassBot.bypass.checker import is_excep_link
from VexoraBypassBot.core.resolver_queue import resolve_link
from VexoraBypassBot.core.exceptions import DDLException


async def _resolve_links_in_text(text: str, *, drop_unresolved: bool = False) -> str:
    """Resolve every embedded link recursively and replace it with terminal URLs."""
    from asyncio import gather

    max_depth = 3          # reduced from 10 — 3 levels is enough for m4ulinks→hubcloud→CDN
    max_parallel = 6       # keep concurrent but cap total
    max_total_links = 20   # stop resolving after this many unique links found
    anchor_pattern = re.compile(
        r'(<a\b[^>]*\bhref=["\'])(https?://[^"\']+)(["\'][^>]*>.*?</a>)',
        re.IGNORECASE | re.DOTALL,
    )
    url_pattern = re.compile(r'https?://[^\s<>"\']+', re.IGNORECASE)

    def _trim_url_token(token: str) -> tuple[str, str]:
        url = token
        while url and url[-1] in ".,;:!?)]}":
            url = url[:-1]
        return url, token[len(url):]

    def _embedded_urls(source: str) -> list[str]:
        anchors = list(anchor_pattern.finditer(source))
        found = [match.group(2) for match in anchors]
        for match in url_pattern.finditer(source):
            if any(anchor.start() <= match.start() < anchor.end() for anchor in anchors):
                continue
            url, _ = _trim_url_token(match.group(0))
            if url:
                found.append(url)
        return list(dict.fromkeys(found))

    async def _resolve_many(
        urls: list[str], depth: int, seen: frozenset[str]
    ) -> list[str]:
        resolved: list[str] = []
        # Cap total URLs processed at this level to avoid runaway expansion
        capped = urls[:max_parallel * 2]
        for offset in range(0, len(capped), max_parallel):
            outcomes = await gather(
                *[
                    _resolve_url(url, depth, seen)
                    for url in capped[offset : offset + max_parallel]
                ]
            )
            resolved.extend(url for outcome in outcomes for url in outcome)
            if len(resolved) >= max_total_links:
                break
        return list(dict.fromkeys(resolved))[:max_total_links]

    async def _resolve_url(url: str, depth: int, seen: frozenset[str]) -> list[str]:
        if depth >= max_depth or url in seen:
            return []
        seen = seen | {url}
        try:
            import asyncio as _asyncio
            result = await _asyncio.wait_for(resolve_link(url), timeout=25.0)
        except _asyncio.TimeoutError:
            LOGGER.warning(f"[search] nested bypass timed out for {url}")
            return []
        except Exception as error:
            LOGGER.warning(f"[search] nested bypass failed for {url}: {error}")
            return [] if is_excep_link(url) else [url]

        if isinstance(result, list):
            branches: list[list[str]] = []
            for item in result:
                if not isinstance(item, str):
                    continue
                item = item.strip()
                if item == url:
                    continue
                if item.startswith(("http://", "https://")):
                    branches.append(await _resolve_url(item, depth + 1, seen))
                elif _embedded_urls(item):
                    branches.append(await _resolve_html(item, depth + 1, seen))
            resolved = list(dict.fromkeys(url for branch in branches for url in branch))
            return resolved

        if isinstance(result, str):
            result = result.strip()
            if result.startswith(("http://", "https://")):
                if result == url:
                    return [result]
                return await _resolve_url(result, depth + 1, seen)
            if _embedded_urls(result):
                # At depth > 0 (nested scraper), only resolve the first working link
                # to avoid exponential blowup (e.g. m4ulinks page with 6 hubcloud links)
                nested_urls = _embedded_urls(result)
                if depth >= 1:
                    # Try each nested URL and return the first success
                    for nested_url in nested_urls[:4]:
                        sub = await _resolve_url(nested_url, depth + 1, seen)
                        if sub:
                            return sub
                    return []
                return await _resolve_html(result, depth + 1, seen)
        return []

    async def _resolve_html(html: str, depth: int, seen: frozenset[str]) -> list[str]:
        return await _resolve_many(_embedded_urls(html), depth, seen)

    anchors = list(anchor_pattern.finditer(text))
    urls = _embedded_urls(text)
    if not urls:
        return text

    # Resolve each unique URL once, preserving the original order in the message.
    # Cap at max_total_links to prevent runaway on pages with many links (e.g. movies4u)
    replacements: dict[str, list[str]] = {}
    pending = list(dict.fromkeys(urls))[:max_total_links]
    for offset in range(0, len(pending), max_parallel):
        batch = pending[offset : offset + max_parallel]
        batch_outcomes = await gather(
            *[_resolve_url(url, 0, frozenset()) for url in batch]
        )
        replacements.update(zip(batch, batch_outcomes))

    events: list[tuple[int, int, str, str, str]] = []
    for match in anchors:
        events.append((match.start(), match.end(), "anchor", match.group(2), match.group(0)))
    for match in url_pattern.finditer(text):
        if any(anchor.start() <= match.start() < anchor.end() for anchor in anchors):
            continue
        url, trailing = _trim_url_token(match.group(0))
        if url:
            events.append((match.start(), match.end(), "bare", url, trailing))

    output: list[str] = []
    cursor = 0
    for start, end, kind, url, original in sorted(events):
        if start < cursor:
            continue
        output.append(text[cursor:start])
        resolved_urls = replacements.get(url, [])
        if not resolved_urls:
            output.append(
                "<i>Nested bypass did not produce a direct link.</i>"
                if drop_unresolved
                else (original if kind == "anchor" else url + original)
            )
        elif kind == "anchor":
            match = anchor_pattern.fullmatch(original)
            if match is None:
                output.append(original)
            else:
                output.append(
                    "".join(
                        f"{match.group(1)}{resolved}{match.group(3)}"
                        for resolved in resolved_urls
                    )
                )
        else:
            output.append(" ".join(resolved_urls) + original)
        cursor = end
    output.append(text[cursor:])
    return "".join(output)


def _split_title_year(text: str) -> tuple[str, str]:
    """Extract optional trailing year from query, e.g. 'lord of the rings 2001'."""
    m = re.search(r"\b((?:19|20)\d{2})\s*$", text.strip())
    if m:
        year = m.group(1)
        title = text[: m.start()].strip()
        return title, year
    return text.strip(), ""


def _serialise(result) -> str:
    if isinstance(result, list):
        return "\n".join(str(r) for r in result)
    return str(result)


@Bypass.on_message(command(BotCommands.SearchCommand) & (user(Config.OWNER_ID) | AuthChatsTopics))
async def search_cmd(client, message):
    query = (message.text or "").strip()
    # Strip the command prefix
    parts = query.split(None, 1)
    if len(parts) < 2 or not parts[1].strip():
        await message.reply(
            f"<b>Usage:</b> <code>/{BotCommands.SearchCommand} &lt;title&gt; [year]</code>\n\n"
            "<b>Examples:</b>\n"
            f"  <code>/{BotCommands.SearchCommand} lord of the rings</code>\n"
            f"  <code>/{BotCommands.SearchCommand} lord of the rings 2001</code>\n"
            f"  <code>/{BotCommands.SearchCommand} breaking bad 2008</code>",
            disable_web_page_preview=True,
        )
        return

    raw_query = parts[1].strip()
    title, year = _split_title_year(raw_query)

    if not title:
        await message.reply("Please provide a movie or series title.")
        return

    wait_msg = await message.reply(
        f"🔍 <b>Searching for:</b> <i>{title}</i>{f' ({year})' if year else ''}…",
        disable_web_page_preview=True,
    )

    start = time()

    # ── Step 1: Find movie page URLs on index sites ───────────────────────────
    try:
        hits = await search_all_sites(title, year, max_hits=10)
    except Exception as e:
        LOGGER.error(f"[search] search_all_sites error: {e}")
        await wait_msg.edit(f"❌ <b>Search failed:</b> {e}")
        return

    if not hits:
        await wait_msg.edit(
            f"❌ <b>No results found</b> for <i>{title}</i>.\n\n"
            "<i>Try a different spelling or add the release year.</i>"
        )
        return

    # ── Step 2: Bypass each found page to get download links ─────────────────
    await wait_msg.edit(
        f"⏳ <b>Found {len(hits)} result(s)</b> — resolving download links…",
        disable_web_page_preview=True,
    )

    output_parts: list[str] = []
    total_links = 0

    for hit in hits:
        try:
            result = await resolve_link(hit.url)
        except DDLException as e:
            output_parts.append(
                f"┏ <b>{hit.site.upper()}</b>\n"
                f"┃ <a href=\"{hit.url}\">{hit.title[:80]}</a>\n"
                f"┗ ⚠️ <i>{e}</i>\n"
            )
            continue
        except Exception as e:
            LOGGER.warning(f"[search] bypass error for {hit.url}: {e}")
            continue

        serialised = await _resolve_links_in_text(
            _serialise(result),
            drop_unresolved=True,
        )
        link_count = len(
            set(re.findall(r'https?://[^\s<>"\']+', serialised, re.IGNORECASE))
        )
        if not link_count:
            LOGGER.warning(f"[search] no terminal links found for {hit.url}")
            continue

        output_parts.append(
            f"🔗 <b>{hit.site.upper()} — {hit.title[:60]}</b>\n\n"
            f"{serialised.lstrip()}\n\n"
        )
        total_links += link_count

    elapsed = time() - start

    if not output_parts:
        await wait_msg.edit(
            f"❌ <b>No download links found</b> for <i>{title}</i>.\n\n"
            "<i>The pages were found but could not be bypassed. Try again later.</i>"
        )
        return

    header = f"🎬 <b>Search: {title}</b>{f' ({year})' if year else ''}\n\n"
    footer = (
        f"\n━━━━━━━━━━━━━━━━━━━━\n"
        f"📊 <b>{len(hits)} site(s) · {total_links} link(s)</b>  "
        f"⏱ <code>{elapsed:.1f}s</code>"
    )

    full = header + "".join(output_parts) + footer

    # Split and send if over 4096 chars
    await wait_msg.delete()
    chunks: list[str] = []
    current = ""
    for part in [header] + output_parts + [footer]:
        if len(current) + len(part) > 4000:
            chunks.append(current.rstrip())
            current = part
        else:
            current += part
    if current:
        chunks.append(current.rstrip())

    for i, chunk in enumerate(chunks):
        if i == 0:
            await message.reply(chunk, disable_web_page_preview=True)
        else:
            await message.reply(chunk, disable_web_page_preview=True)
