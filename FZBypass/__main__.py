from FZBypass import Bypass, LOGGER, Config, conf
from FZBypass.core.commands import BotCommands
from FZBypass.api import serve_api
from FZBypass.core.site_watcher import run_watcher_loop
from wzgram import idle
from wzgram.filters import command, user
from os import path as ospath, execl
from asyncio import create_subprocess_exec
import asyncio
from sys import executable
from threading import Thread


def serve_health():
    port = int(conf("PORT", 8080))
    # Wait briefly for the event loop to be stored by main()
    import time as _t
    for _ in range(20):
        loop = _api_loop_holder.get("loop")
        if loop is not None and loop.is_running():
            break
        _t.sleep(0.5)
    else:
        loop = None

    if loop is None:
        LOGGER.warning("API server: event loop not ready, using fallback health server")
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer as _TS
        class _H(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200); self.send_header("Content-Type","text/plain"); self.end_headers()
                self.wfile.write(b"FZBypassBot OK")
            def do_HEAD(self):
                self.send_response(200); self.end_headers()
            def log_message(self,*a): pass
        _TS(("0.0.0.0", port), _H).serve_forever()
        return
    serve_api(loop, port)

_api_loop_holder: dict = {}


@Bypass.on_message(command(BotCommands.RestartCommand) & user(Config.OWNER_ID))
async def restart(client, message):
    restart_message = await message.reply("<i>Restarting...</i>")
    await (await create_subprocess_exec("python3", "update.py")).wait()
    with open(".restartmsg", "w") as f:
        f.write(f"{restart_message.chat.id}\n{restart_message.id}\n")
    try:
        execl(executable, executable, "-m", "FZBypass")
    except Exception:
        execl(executable, executable, "-m", "FZBypassBot/FZBypass")


async def notify_restart():
    if ospath.isfile(".restartmsg"):
        with open(".restartmsg") as f:
            chat_id, msg_id = map(int, f)
        try:
            await Bypass.edit_message_text(
                chat_id=chat_id, message_id=msg_id, text="<i>Restarted !</i>"
            )
        except Exception as e:
            LOGGER.error(e)
        finally:
            try:
                from os import remove as _rm
                _rm(".restartmsg")
            except OSError:
                pass


async def _keep_alive():
    """Ping our own health endpoint every 10 minutes to prevent Render spin-down."""
    import httpx as _httpx
    port = int(conf("PORT", 8080))
    url = f"http://localhost:{port}/"
    await asyncio.sleep(60)  # wait for health server to start
    while True:
        try:
            async with _httpx.AsyncClient() as c:
                await c.get(url, timeout=5)
        except Exception:
            pass
        await asyncio.sleep(600)  # ping every 10 minutes


async def main():
    # Store the running event loop so the API server thread can schedule
    # bypass coroutines onto it
    _api_loop_holder["loop"] = asyncio.get_running_loop()
    Thread(target=serve_health, daemon=True).start()
    asyncio.create_task(_keep_alive())
    Config.WEBSHARE_MANAGER.start_background_refresher()
    # Seed API key from env var (for Render/Koyeb where SQLite resets on deploy)
    from FZBypass.core.api_keys import seed_key_from_env
    seed_key_from_env()
    while True:
        try:
            await Bypass.start()
            break
        except Exception as e:
            err = str(e)
            if "FLOOD_WAIT" in err:
                import re as _re
                m = _re.search(r"A wait of (\d+) seconds", err)
                wait = int(m.group(1)) + 5 if m else 60
                LOGGER.warning(f"Telegram FloodWait — sleeping {wait}s before retry")
                await asyncio.sleep(wait)
            else:
                raise
    LOGGER.info("FZ Bot Started!")
    await notify_restart()
    asyncio.create_task(run_watcher_loop(Bypass))
    await idle()
    Config.WEBSHARE_MANAGER.stop_background_refresher()
    await Bypass.stop()


Bypass.loop.run_until_complete(main())
