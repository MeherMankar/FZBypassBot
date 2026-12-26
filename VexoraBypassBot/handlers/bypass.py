from time import time
from asyncio import create_task, gather, sleep as asleep, wait
from urllib.parse import urlparse as _urlparse
from wzgram.filters import user
from wzgram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQueryResultArticle,
    InputTextMessageContent,
)
from wzgram.enums import MessageEntityType
from wzgram.errors import QueryIdInvalid

from VexoraBypassBot import Config, Bypass, LOGGER
from VexoraBypassBot.bypass.checker import is_excep_link
from VexoraBypassBot.core.resolver_queue import resolve_link
from VexoraBypassBot.handlers.search import _resolve_links_in_text
from VexoraBypassBot.core.bot_utils import AuthChatsTopics, AuthChannels, convert_time, BypassFilter

# Image/poster CDN domains that appear as decorative TEXT_LINK entities — skip silently
_SKIP_DOMAINS = (
    "mzstatic.com", "media-amazon.com", "images-amazon.com",
    "is1-ssl.mzstatic.com", "m.media-amazon.com",
    "t.me", "telegram.me", "telegram.dog",
)
_LINK_RESOLUTION_TIMEOUT = 120  # reduced from 180 — per-link timeout is 25s, max 20 links
_PROGRESS_UPDATE_INTERVAL = 20
_TELEGRAM_ACTION_TIMEOUT = 10


def extract_inline_link(query_text: str) -> str | None:
    command, separator, link = query_text.strip().partition(" ")
    if command.casefold() != "!bp" or not separator:
        return None
    return link.strip() or None


async def _resolve_link_chain(link: str) -> str | list | None:
    """Resolve a submitted link and recursively process scraper HTML output."""
    result = await resolve_link(link)
    if (
        isinstance(result, str)
        and "<a" in result.lower()
        and "href=" in result.lower()
    ):
        return await _resolve_links_in_text(result, drop_unresolved=True)
    return result


async def _resolve_link_with_timeout(link: str) -> str | list | None:
    task = create_task(_resolve_link_chain(link))
    done, _ = await wait({task}, timeout=_LINK_RESOLUTION_TIMEOUT)
    if task not in done:
        task.add_done_callback(_observe_background_task)
        task.cancel()
        raise TimeoutError(
            f"Resolution timed out after {_LINK_RESOLUTION_TIMEOUT} seconds."
        )
    return await task


def _observe_background_task(task) -> None:
    if task.cancelled():
        return
    error = task.exception()
    if error is not None:
        LOGGER.warning(f"Timed-out background task ended with an error: {error}")


async def _run_telegram_action(action, *args, label: str, **kwargs):
    task = create_task(action(*args, **kwargs))
    done, _ = await wait({task}, timeout=_TELEGRAM_ACTION_TIMEOUT)
    if task not in done:
        task.add_done_callback(_observe_background_task)
        task.cancel()
        LOGGER.warning(
            f"Telegram {label} timed out after {_TELEGRAM_ACTION_TIMEOUT}s"
        )
        return False, None
    return True, await task


async def _edit_progress_status(wait_msg, elapsed: int) -> None:
    await _run_telegram_action(
        wait_msg.edit,
        f"⏳ <b>Still processing your link...</b> "
        f"<i>{elapsed}s elapsed; each link is limited to "
        f"{_LINK_RESOLUTION_TIMEOUT}s.</i>",
        label="progress edit",
        disable_web_page_preview=True,
    )


@Bypass.on_message(BypassFilter & (user(Config.OWNER_ID) | AuthChatsTopics))
async def bypass_check(client, message):
    if (reply_to := message.reply_to_message) and (
        reply_to.text is not None or reply_to.caption is not None
    ):
        txt = reply_to.text or reply_to.caption
        entities = reply_to.entities or reply_to.caption_entities
    elif Config.AUTO_BYPASS or len((message.text or "").split()) > 1:
        txt = message.text or message.caption
        entities = message.entities or message.caption_entities
    else:
        return await message.reply("<i>No Link Provided!</i>")

    if not txt or not entities:
        return await message.reply("<i>No Link Provided!</i>")

    wait_msg = await message.reply("⏳ <b>Processing your link...</b>")
    start = time()

    link, tlinks, no = "", [], 0
    atasks = []
    for enty in entities:
        if enty.type == MessageEntityType.URL:
            link = txt[enty.offset : (enty.offset + enty.length)]
        elif enty.type == MessageEntityType.TEXT_LINK:
            link = enty.url

        if link:
            host = _urlparse(link).hostname or ""
            if not any(s in host for s in _SKIP_DOMAINS):
                no += 1
                tlinks.append(link)
                atasks.append(create_task(_resolve_link_with_timeout(link)))
            link = ""

    pending_tasks = set(atasks)
    while pending_tasks:
        _, pending_tasks = await wait(
            pending_tasks,
            timeout=_PROGRESS_UPDATE_INTERVAL,
        )
        if pending_tasks:
            elapsed = int(time() - start)
            await _edit_progress_status(wait_msg, elapsed)
    completed_tasks = await gather(*atasks, return_exceptions=True)

    parse_data = []
    pack_messages = []  # GDFlix pack items sent as separate messages
    for result, link in zip(completed_tasks, tlinks):
        if result is None:
            no -= 1  # skipped silently by checker
            continue
        if isinstance(result, BaseException):
            bp_link = f"\n┖ ⚠️ <b>Error:</b> {result}"
        elif is_excep_link(link):
            bp_link = result
        elif isinstance(result, list):
            # GDFlix pack — each item is a pre-formatted multi-line string
            # Send as individual messages rather than cramming into one
            if result and isinstance(result[0], str) and result[0].startswith("┏"):
                pack_messages.extend(result)
                continue
            # Simple list of plain URLs
            bp_link, ui = "", "┖"
            for ind, lplink in reversed(list(enumerate(result, start=1))):
                bp_link = f"\n{ui} <b>{ind}x Bypass Link:</b> {lplink}" + bp_link
                ui = "┠"
        else:
            bp_link = f"\n┖ ✅ <b>Result:</b> {result}"

        if is_excep_link(link):
            parse_data.append(f"🔗 <b>Resolved Link</b>\n\n{bp_link.lstrip()}\n\n")
        else:
            parse_data.append(
                f"┏ <b>Source</b>\n"
                f"┃ <a href=\"{link}\">{link}</a>\n"
                f"┗ <b>Output</b>{bp_link}\n\n"
            )

    end = time()

    if len(parse_data) != 0:
        parse_data[-1] = (
            parse_data[-1]
            + f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📊 <b>{no} link{'s' if no != 1 else ''} processed</b>  "
            f"⏱ <code>{convert_time(end - start)}</code>\n"
            f"👤 {message.from_user.mention} <code>#{message.from_user.id}</code>"
        )
    tg_txt = "✨ <b>Vexora Bypass Result</b>\n\n"
    for tg_data in parse_data:
        tg_txt += tg_data
        if len(tg_txt) > 4000:
            edited, _ = await _run_telegram_action(
                wait_msg.edit,
                tg_txt,
                label="result edit",
                disable_web_page_preview=True,
            )
            if not edited:
                await _run_telegram_action(
                    message.reply,
                    tg_txt,
                    label="fallback result reply",
                    disable_web_page_preview=True,
                )
            sent, next_wait_msg = await _run_telegram_action(
                message.reply,
                "📦 <b>Sending remaining results...</b>",
                label="continuation status reply",
                reply_to_message_id=wait_msg.id,
            )
            if not sent or next_wait_msg is None:
                return
            wait_msg = next_wait_msg
            tg_txt = ""
            await asleep(2.5)

    if parse_data:
        edited, _ = await _run_telegram_action(
            wait_msg.edit,
            tg_txt,
            label="final result edit",
            disable_web_page_preview=True,
        )
        if not edited:
            await _run_telegram_action(
                message.reply,
                tg_txt,
                label="fallback final result reply",
                disable_web_page_preview=True,
            )
    else:
        await wait_msg.delete()

    # Send GDFlix pack items as individual messages
    for item in pack_messages:
        await message.reply(item, disable_web_page_preview=True)
        await asleep(0.5)


@Bypass.on_message(AuthChannels, group=10)
async def channel_bypass(client, message):
    """
    Auto-bypass links in channel posts.
    The bot must be an admin with 'Edit Messages' permission in the channel.

    Only plain-URL bypass results are substituted inline (shortener → direct URL).
    Pre-formatted HTML results from DDL scrapers (hubcloud, gdflix, filepress, etc.)
    are skipped for in-place replacement — they would break the message structure.
    """
    txt = message.text or message.caption
    entities = message.entities or message.caption_entities
    LOGGER.info(
        f"Channel bypass triggered: chat={message.chat.id} "
        f"has_text={bool(txt)} has_entities={bool(entities)}"
    )
    if not txt or not entities:
        return

    links, atasks = [], []
    for enty in entities:
        if enty.type == MessageEntityType.URL:
            link = txt[enty.offset: enty.offset + enty.length]
        elif enty.type == MessageEntityType.TEXT_LINK:
            link = enty.url
        else:
            continue
        host = _urlparse(link).hostname or ""
        if any(s in host for s in _SKIP_DOMAINS):
            continue
        links.append(link)
        atasks.append(create_task(resolve_link(link)))

    if not atasks:
        return

    results = await gather(*atasks, return_exceptions=True)

    # Build replacement map: original_link → bypassed plain URL only.
    # Skip None, exceptions, and multi-line HTML scraper output (DDL sites).
    replacements = {}
    for link, result in zip(links, results):
        if result is None or isinstance(result, Exception):
            continue
        if isinstance(result, list):
            # Use only the first plain-URL entry; skip HTML-formatted list items
            plain = [r for r in result if isinstance(r, str) and not r.startswith("┏")]
            if plain:
                replacements[link] = plain[0]
        elif isinstance(result, str) and not result.startswith("┏"):
            # Only substitute plain URLs — skip pre-formatted HTML scraper output
            replacements[link] = result

    if not replacements:
        return

    new_txt = txt
    for orig, bypassed in replacements.items():
        new_txt = new_txt.replace(orig, bypassed)

    if new_txt == txt:
        return

    try:
        if message.text:
            await message.edit_text(new_txt, disable_web_page_preview=True)
        else:
            await message.edit_caption(new_txt)
    except Exception as e:
        LOGGER.warning(f"channel_bypass: failed to edit message {message.id} in {message.chat.id}: {e}")


@Bypass.on_inline_query()
async def inline_query(client, query):
    answers = []
    link = extract_inline_link(query.query)
    if link:
        start = time()
        try:
            bp_link = await resolve_link(link, True)
            end = time()

            if not is_excep_link(link):
                bp_link = (
                    f"🔗 <b>Source</b>\n"
                    f"┃ <a href=\"{link}\">{link}</a>\n"
                    f"┗ ✅ <b>Result:</b> {bp_link}"
                )
            answers.append(
                InlineQueryResultArticle(
                    title="✅️ Bypass Link Success !",
                    input_message_content=InputTextMessageContent(
                        f"✨ <b>Vexora Bypass Result</b>\n\n"
                        f"{bp_link}\n\n"
                        f"━━━━━━━━━━━━━━━━━━━━\n"
                        f"⏱ <b>Completed in</b> <code>{convert_time(end - start)}</code>",
                        disable_web_page_preview=True,
                    ),
                    description=f"Bypass via !bp {link}",
                    reply_markup=InlineKeyboardMarkup(
                        [
                            [
                                InlineKeyboardButton(
                                    "Bypass Again",
                                    switch_inline_query_current_chat="!bp ",
                                )
                            ]
                        ]
                    ),
                )
            )
        except Exception as e:
            bp_link = f"⚠️ <b>Error:</b> {e}"
            end = time()

            answers.append(
                InlineQueryResultArticle(
                    title="❌️ Bypass Link Error !",
                    input_message_content=InputTextMessageContent(
                        f"✨ <b>Vexora Bypass Result</b>\n\n"
                        f"🔗 <b>Source</b>\n"
                        f"┃ <a href=\"{link}\">{link}</a>\n"
                        f"┗ {bp_link}\n\n"
                        f"━━━━━━━━━━━━━━━━━━━━\n"
                        f"⏱ <b>Completed in</b> <code>{convert_time(end - start)}</code>",
                        disable_web_page_preview=True,
                    ),
                    description=f"Bypass via !bp {link}",
                    reply_markup=InlineKeyboardMarkup(
                        [
                            [
                                InlineKeyboardButton(
                                    "Bypass Again",
                                    switch_inline_query_current_chat="!bp ",
                                )
                            ]
                        ]
                    ),
                )
            )

    else:
        answers.append(
            InlineQueryResultArticle(
                title="♻️ Bypass Usage: In Line",
                input_message_content=InputTextMessageContent(
                    """<b><i>Vexora Bypass Bot!</i></b>
    
    <i>A Powerful Elegant Multi Threaded Bot written in Python... which can Bypass Various Shortener Links, Scrape links, and More ... </i>
    
🎛 <b>Inline Use :</b> !bp [Single Link]""",
                ),
                description="Bypass via !bp [link]",
                reply_markup=InlineKeyboardMarkup(
                    [
                        [
                            InlineKeyboardButton(
                                "Telegram Channel", url="https://t.me/FXTorrentz"
                            ),
                            InlineKeyboardButton(
                                "Try Bypass", switch_inline_query_current_chat="!bp "
                            ),
                        ]
                    ]
                ),
            )
        )
    try:
        await query.answer(results=answers, cache_time=0)
    except QueryIdInvalid:
        pass
