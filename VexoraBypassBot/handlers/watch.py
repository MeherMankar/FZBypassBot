"""
/watch command — owner-only site watcher management.

Usage
-----
/watch add <site_url> <channel_id> [interval_minutes]
    Start watching a site. Posts new content to the channel.
    Default interval: 10 minutes.
    Example: /watch add https://new18.hdhub4u.cl/ -1001234567890 10

/watch list
    Show all configured watchers with status and last-checked time.

/watch remove <site_url>
    Stop watching and delete the watcher.

/watch pause <site_url>
    Pause without deleting (keeps seen-post history).

/watch resume <site_url>
    Resume a paused watcher.
"""
import time
from wzgram.filters import command, user

from VexoraBypassBot import Bypass, Config
from VexoraBypassBot.core.commands import BotCommands
from VexoraBypassBot.core.site_watcher import (
    add_watcher, remove_watcher, set_active, list_watchers,
)


def _fmt_ts(ts: int | None) -> str:
    if ts is None:
        return "never"
    import datetime
    return datetime.datetime.utcfromtimestamp(ts).strftime("%d-%m-%Y %H:%M UTC")


@Bypass.on_message(command(BotCommands.WatchCommand) & user(Config.OWNER_ID))
async def watch_cmd(client, message):
    parts = (message.text or "").strip().split(maxsplit=4)
    # parts[0] = /watch, parts[1] = subcommand, parts[2+] = args

    if len(parts) < 2:
        return await _send_help(message)

    sub = parts[1].lower()

    # ── /watch add <url> <channel_id> [interval] ──────────────────────────────
    if sub == "add":
        if len(parts) < 4:
            return await message.reply(
                "⚠️ Usage: <code>/watch add &lt;site_url&gt; &lt;channel_id&gt; [interval_minutes]</code>\n"
                "Example: <code>/watch add https://new18.hdhub4u.cl/ -1001234567890 10</code>"
            )
        site_url   = parts[2].rstrip("/") + "/"
        try:
            channel_id = int(parts[3])
        except ValueError:
            return await message.reply("⚠️ Channel ID must be an integer (e.g. -1001234567890).")

        interval = 10
        if len(parts) >= 5:
            try:
                interval = max(1, int(parts[4]))
            except ValueError:
                return await message.reply("⚠️ Interval must be a positive integer (minutes).")

        created = add_watcher(site_url, channel_id, interval)
        verb    = "added" if created else "updated"
        await message.reply(
            f"{'✅' if created else '🔄'} Watcher <b>{verb}</b>\n\n"
            f"🌐 <b>Site:</b> <code>{site_url}</code>\n"
            f"📢 <b>Channel:</b> <code>{channel_id}</code>\n"
            f"⏱ <b>Interval:</b> every {interval} min\n\n"
            f"<i>New posts will be bypassed and sent to the channel automatically.</i>"
        )

    # ── /watch list ───────────────────────────────────────────────────────────
    elif sub == "list":
        watchers = list_watchers()
        if not watchers:
            return await message.reply("📋 No watchers configured.\nUse /watch add to add one.")

        lines = ["📋 <b>Active Watchers</b>\n"]
        for w in watchers:
            icon   = "▶️" if w["active"] else "⏸"
            lines.append(
                f"{icon} <code>{w['site_url']}</code>\n"
                f"   📢 Channel: <code>{w['channel_id']}</code>\n"
                f"   ⏱ Every: {w['interval_min']} min\n"
                f"   🕐 Last checked: {_fmt_ts(w['last_checked'])}"
            )
        await message.reply("\n\n".join(lines))

    # ── /watch remove <url> ───────────────────────────────────────────────────
    elif sub == "remove":
        if len(parts) < 3:
            return await message.reply("⚠️ Usage: <code>/watch remove &lt;site_url&gt;</code>")
        site_url = parts[2].rstrip("/") + "/"
        ok = remove_watcher(site_url)
        if ok:
            await message.reply(f"🗑 Watcher for <code>{site_url}</code> removed.")
        else:
            await message.reply(f"⚠️ No watcher found for <code>{site_url}</code>.")

    # ── /watch pause <url> ────────────────────────────────────────────────────
    elif sub == "pause":
        if len(parts) < 3:
            return await message.reply("⚠️ Usage: <code>/watch pause &lt;site_url&gt;</code>")
        site_url = parts[2].rstrip("/") + "/"
        ok = set_active(site_url, False)
        if ok:
            await message.reply(f"⏸ Watcher for <code>{site_url}</code> paused.")
        else:
            await message.reply(f"⚠️ No watcher found for <code>{site_url}</code>.")

    # ── /watch resume <url> ───────────────────────────────────────────────────
    elif sub == "resume":
        if len(parts) < 3:
            return await message.reply("⚠️ Usage: <code>/watch resume &lt;site_url&gt;</code>")
        site_url = parts[2].rstrip("/") + "/"
        ok = set_active(site_url, True)
        if ok:
            await message.reply(f"▶️ Watcher for <code>{site_url}</code> resumed.")
        else:
            await message.reply(f"⚠️ No watcher found for <code>{site_url}</code>.")

    else:
        await _send_help(message)


async def _send_help(message):
    await message.reply(
        "👁 <b>Site Watcher</b>\n\n"
        "<code>/watch add &lt;url&gt; &lt;channel_id&gt; [minutes]</code>\n"
        "  Watch a site. New posts are bypassed and sent to the channel.\n"
        "  Default interval: 10 minutes.\n\n"
        "<code>/watch list</code>\n"
        "  Show all watchers.\n\n"
        "<code>/watch remove &lt;url&gt;</code>\n"
        "  Stop watching a site.\n\n"
        "<code>/watch pause &lt;url&gt;</code> / <code>/watch resume &lt;url&gt;</code>\n"
        "  Pause or resume without losing history.\n\n"
        "<i>Example:</i>\n"
        "<code>/watch add https://new18.hdhub4u.cl/ -1001234567890 10</code>"
    )
