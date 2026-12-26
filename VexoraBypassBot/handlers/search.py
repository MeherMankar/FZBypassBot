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
    """Replace intermediate shortener/DDL hrefs with final resolved URLs.
    
    Handles nested scraper chains: if a href resolves to more HTML output
    (e.g. m4ulinks → hubcloud hrefs), recursively extracts and resolves those too.
    """
    import re as _re
    hrefs = list(dict.fromkeys(_re.findall(r'href="(https?://[^"]+)"', text)))
    if not hrefs:
        return text

    async def _try(url: str):
        try:
            r = await resolve_link(url)
            if isinstance(r, str):
                if r.startswith("<"):
                    # r is HTML from a nested scraper — extract hrefs and resolve them
                    nested_hrefs = list(dict.fromkeys(_re.findall(r'href="(https?://[^"]+)"', r)))
                    if nested_hrefs:
                        # Try to resolve each nested href
                        for nested_url in nested_hrefs[:5]:  # limit to 5
                            try:
                                nested_r = await resolve_link(nested_url)
                                if isinstance(nested_r, str) and not nested_r.startswith("<"):
                                    return url, nested_r  # return first successful CDN link
                                if isinstance(nested_r, list):
                                    for item in nested_r:
                                        if isinstance(item, str) and item.startswith("http"):
                                            return url, item
                            except Exception:
                                continue
                    # If no nested hrefs resolved, return the HTML as-is (not useful for replacement)
                    return url, None
                return url, r  # plain URL — use it
            if isinstance(r, list):
                # direct_link_checker returned a list of links — take the last CDN one
                for item in reversed(r):
                    if isinstance(item, str) and item.startswith("http"):
                        return url, item
        except Exception:
            pass
        return url, None

    from asyncio import gather
    outcomes = await gather(*[_try(h) for h in hrefs])
    for orig, resolved in sorted(outcomes, key=lambda x: -len(x[0])):
        if resolved and orig != resolved:
            text = text.replace(f'href="{orig}"', f'href="{resolved}"')
            text = text.replace(f'>{orig}<', f'>{resolved}<')
    return text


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
