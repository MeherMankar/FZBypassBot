"""
/searchdebug <url>  — owner only

Fetches the given URL via the cf client and shows:
- HTTP status code
- First 800 chars of the response
- Number of <a href> links found
- Any links matching known movie post patterns

Used to diagnose why site_search is finding no results.
"""
from __future__ import annotations

import re
from wzgram.filters import command, user

from VexoraBypassBot import Config, Bypass
from VexoraBypassBot.core.networking import cf
from VexoraBypassBot.core.networking.exceptions import NetworkError


@Bypass.on_message(command("searchdebug") & user(Config.OWNER_ID))
async def searchdebug_cmd(client, message):
    parts = (message.text or "").strip().split(None, 1)
    if len(parts) < 2 or not parts[1].strip().startswith("http"):
        await message.reply("Usage: /searchdebug <url>")
        return

    url = parts[1].strip()
    wait = await message.reply(f"⏳ Fetching <code>{url}</code>…")

    try:
        resp = await cf.get(url, timeout=20)
    except NetworkError as e:
        await wait.edit(f"❌ Network error: <code>{e}</code>")
        return
    except Exception as e:
        await wait.edit(f"❌ Error: <code>{e}</code>")
        return

    text = resp.text or ""
    status = resp.status_code
    total_len = len(text)

    # Count all <a href> links
    all_hrefs = re.findall(r'href="(https?://[^"]+)"', text)
    # Find post-like links (not nav/tag/category)
    post_links = [
        h for h in all_hrefs
        if not any(p in h for p in ("/category/", "/tag/", "/page/", "/wp-", "/feed", "/author/"))
        and len(h.split("/")) >= 4
    ]

    # Title from page
    title_match = re.search(r"<title[^>]*>([^<]+)", text)
    page_title = title_match.group(1).strip() if title_match else "no <title>"

    # First 600 chars of body text (strip tags)
    snippet = re.sub(r"<[^>]+>", " ", text[:2000])
    snippet = re.sub(r"\s+", " ", snippet).strip()[:500]

    # CF challenge detection
    is_challenge = "just a moment" in text.lower() or "enable javascript" in text.lower()

    out = (
        f"🔍 <b>Debug: {url[:60]}</b>\n\n"
        f"📡 <b>Status:</b> {status}\n"
        f"📄 <b>Response size:</b> {total_len:,} chars\n"
        f"🔖 <b>Page title:</b> <code>{page_title[:80]}</code>\n"
        f"🔗 <b>Total href links:</b> {len(all_hrefs)}\n"
        f"🎬 <b>Post-like links:</b> {len(post_links)}\n"
        f"☁️ <b>CF challenge:</b> {'YES ⚠️' if is_challenge else 'No ✅'}\n\n"
    )

    if post_links:
        out += "<b>Sample post links:</b>\n"
        for link in post_links[:5]:
            out += f"  • <code>{link[:80]}</code>\n"
        out += "\n"

    out += f"<b>Text snippet:</b>\n<code>{snippet[:300]}</code>"

    await wait.edit(out, disable_web_page_preview=True)
