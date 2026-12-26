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


async def _resolve_links_in_text(text: str) -> str:
    """Resolve scraper links recursively and replace them with terminal URLs."""
    import re as _re
    from asyncio import gather

    max_depth = 4
    max_links = 20

    async def _resolve_url(url: str, depth: int, seen: frozenset[str]) -> list[str]:
        if depth >= max_depth or url in seen:
            return []
        seen = seen | {url}
        try:
            result = await resolve_link(url)
        except Exception:
            return []

        if isinstance(result, list):
            branches: list[list[str]] = []
            for item in result:
                if not isinstance(item, str):
                    continue
                item = item.strip()
                if item.startswith(("http://", "https://")):
                    branches.append(await _resolve_url(item, depth + 1, seen))
                elif item.startswith("<"):
                    branches.append(await _resolve_html(item, depth + 1, seen))
            resolved = list(dict.fromkeys(url for branch in branches for url in branch))
            if resolved:
                return resolved
            return [
                item.strip()
                for item in reversed(result)
                if isinstance(item, str)
                and item.strip().startswith(("http://", "https://"))
            ][:1]

        if isinstance(result, str):
            result = result.strip()
            if result.startswith(("http://", "https://")):
                return [result]
            if result.startswith("<") or _re.search(r'href=["\']https?://', result):
                return await _resolve_html(result, depth + 1, seen)
        return []

    async def _resolve_html(html: str, depth: int, seen: frozenset[str]) -> list[str]:
        hrefs = list(dict.fromkeys(
            _re.findall(r'href=["\'](https?://[^"\']+)["\']', html)
        ))[:max_links]
        if not hrefs:
            return []
        outcomes = await gather(
            *[_resolve_url(href, depth, seen) for href in hrefs],
            return_exceptions=True,
        )
        return list(dict.fromkeys(
            url
            for outcome in outcomes
            if isinstance(outcome, list)
            for url in outcome
        ))

    href_pattern = _re.compile(
        r'(<a\b[^>]*\bhref=["\'])(https?://[^"\']+)(["\'][^>]*>.*?</a>)',
        _re.IGNORECASE | _re.DOTALL,
    )
    hrefs = list(dict.fromkeys(match.group(2) for match in href_pattern.finditer(text)))[
        :max_links
    ]
    if not hrefs:
        return text

    outcomes = await gather(
        *[_resolve_url(href, 0, frozenset()) for href in hrefs],
        return_exceptions=True,
    )
    replacements: dict[str, list[str]] = {}
    for href, outcome in zip(hrefs, outcomes):
        if isinstance(outcome, list) and outcome:
            replacements[href] = outcome

    def replace_anchor(match: re.Match[str]) -> str:
        original_url = match.group(2)
        resolved_urls = replacements.get(original_url)
        if not resolved_urls:
            return match.group(0)
        prefix, suffix = match.group(1), match.group(3)
        return "".join(f"{prefix}{url}{suffix}" for url in resolved_urls)

    return href_pattern.sub(replace_anchor, text)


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

        serialised = _serialise(result)

        if is_excep_link(hit.url):
            # Resolve any intermediate links (nexdrive, greenmotors, etc.) in the output
            serialised = await _resolve_links_in_text(serialised)
            # Count resolved CDN links as download links
            import re as _re
            cdn_links = _re.findall(r'href="(https?://(?:video-downloads\.googleusercontent|storage\.googleapis|drive\.google)[^"]+)"', serialised)
            total_links += len(cdn_links) if cdn_links else _re.findall(r'href="https?://', serialised).__len__()
            output_parts.append(
                f"🔗 <b>{hit.site.upper()} — {hit.title[:60]}</b>\n\n"
                f"{serialised.lstrip()}\n\n"
            )
        elif isinstance(result, list):
            links_text = ""
            ui = "┖"
            for idx, link in reversed(list(enumerate(result, 1))):
                links_text = f"\n{ui} ✅ <b>{idx}x Link:</b> {link}" + links_text
                ui = "┠"
            output_parts.append(
                f"┏ <b>{hit.site.upper()}</b>\n"
                f"┃ <a href=\"{hit.url}\">{hit.title[:80]}</a>\n"
                f"┗ <b>Links</b>{links_text}\n\n"
            )
            total_links += len(result)
        else:
            output_parts.append(
                f"┏ <b>{hit.site.upper()}</b>\n"
                f"┃ <a href=\"{hit.url}\">{hit.title[:80]}</a>\n"
                f"┗ ✅ <b>Link:</b> {serialised}\n\n"
            )
            total_links += 1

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
