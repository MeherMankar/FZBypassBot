"""
/apikey command — owner-only API key management.

Usage
-----
/apikey new <label> [days]      Create a new key (optional expiry in days)
/apikey list                    List all keys with status
/apikey revoke <label_or_key>   Delete a key immediately
/apikey extend <label_or_key> <days>  Extend expiry by N more days

Examples
--------
/apikey new my_downloader_bot
/apikey new my_downloader_bot 30
/apikey list
/apikey revoke my_downloader_bot
/apikey extend my_downloader_bot 15
"""
from wzgram.filters import command, user

from VexoraBypassBot import Bypass, Config
from VexoraBypassBot.core.commands import BotCommands
from VexoraBypassBot.core.api_keys import (
    create_key, revoke_key, extend_key, list_keys,
    _fmt_ts,
)
import time


@Bypass.on_message(command(BotCommands.ApiKeyCommand) & user(Config.OWNER_ID))
async def apikey_cmd(client, message):
    parts = (message.text or "").strip().split(maxsplit=3)
    # parts[0] = /apikey, parts[1] = subcommand, parts[2+] = args

    if len(parts) < 2:
        return await _send_help(message)

    sub = parts[1].lower()

    # ── /apikey new <label> [days] ────────────────────────────────────────────
    if sub == "new":
        if len(parts) < 3:
            return await message.reply(
                "⚠️ Usage: <code>/apikey new &lt;label&gt; [days]</code>\n"
                "Example: <code>/apikey new my_other_bot 30</code>"
            )
        label = parts[2]
        days: int | None = None
        if len(parts) >= 4:
            try:
                days = int(parts[3])
                if days <= 0:
                    raise ValueError
            except ValueError:
                return await message.reply("⚠️ Days must be a positive integer.")

        key = create_key(label, days)
        expiry_line = (
            f"\n📅 <b>Expires:</b> {days} days from now"
            if days else
            "\n📅 <b>Expires:</b> Never"
        )
        await message.reply(
            f"✅ <b>API Key Created</b>\n\n"
            f"🏷 <b>Label:</b> <code>{label}</code>"
            f"{expiry_line}\n\n"
            f"🔑 <b>Key:</b>\n<code>{key}</code>\n\n"
            f"<i>Keep this secret — share it only with the bot that needs it.</i>",
        )

    # ── /apikey list ──────────────────────────────────────────────────────────
    elif sub == "list":
        keys = list_keys()
        if not keys:
            return await message.reply("📋 No API keys configured yet.\nUse /apikey new to create one.")

        lines = ["📋 <b>API Keys</b>\n"]
        for k in keys:
            status_icon = "✅" if k["status"] == "active" else "❌"
            last = (
                f"Last used: {_fmt_ts(k['last_used'])}"
                if k["last_used"]
                else "Never used"
            )
            # Show only first 8 + last 4 chars of key for security
            key_preview = k["key"][:8] + "..." + k["key"][-4:]
            lines.append(
                f"{status_icon} <b>{k['label'] or '(no label)'}</b>\n"
                f"   🔑 <code>{key_preview}</code>\n"
                f"   📅 Expires: {k['expires_str']}\n"
                f"   🕐 {last}"
            )
        await message.reply("\n\n".join(lines))

    # ── /apikey revoke <label_or_key> ─────────────────────────────────────────
    elif sub == "revoke":
        if len(parts) < 3:
            return await message.reply("⚠️ Usage: <code>/apikey revoke &lt;label_or_key&gt;</code>")
        target = parts[2]
        ok = revoke_key(target)
        if ok:
            await message.reply(f"🗑 Key <code>{target}</code> revoked.")
        else:
            await message.reply(f"⚠️ No key found matching <code>{target}</code>.")

    # ── /apikey extend <label_or_key> <days> ──────────────────────────────────
    elif sub == "extend":
        if len(parts) < 4:
            return await message.reply(
                "⚠️ Usage: <code>/apikey extend &lt;label_or_key&gt; &lt;days&gt;</code>"
            )
        target = parts[2]
        try:
            days = int(parts[3])
            if days <= 0:
                raise ValueError
        except ValueError:
            return await message.reply("⚠️ Days must be a positive integer.")
        ok = extend_key(target, days)
        if ok:
            await message.reply(f"⏳ Key <code>{target}</code> extended by {days} day(s).")
        else:
            await message.reply(f"⚠️ No key found matching <code>{target}</code>.")

    else:
        await _send_help(message)


async def _send_help(message):
    await message.reply(
        "🔑 <b>API Key Management</b>\n\n"
        "<code>/apikey new &lt;label&gt; [days]</code>\n"
        "  Create a new key (optionally expires in N days)\n\n"
        "<code>/apikey list</code>\n"
        "  Show all keys with status and expiry\n\n"
        "<code>/apikey revoke &lt;label_or_key&gt;</code>\n"
        "  Delete a key immediately\n\n"
        "<code>/apikey extend &lt;label_or_key&gt; &lt;days&gt;</code>\n"
        "  Push a key's expiry forward by N days"
    )
