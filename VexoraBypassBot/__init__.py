from os import getenv
from time import time
from wzgram import Client
from wzgram.enums import ParseMode
from logging import getLogger, FileHandler, StreamHandler, INFO, ERROR, basicConfig
try:
    from uvloop import install
    install()
except ImportError:
    pass  # uvloop is Linux-only; Windows uses the default asyncio event loop
basicConfig(
    format="[%(asctime)s] [%(levelname)s] - %(message)s",  #  [%(filename)s:%(lineno)d]
    datefmt="%d-%b-%y %I:%M:%S %p",
    handlers=[FileHandler("log.txt"), StreamHandler()],
    level=INFO,
)

getLogger("pyrogram").setLevel(ERROR)
LOGGER = getLogger(__name__)

try:
    import config
except ImportError:
    config = None

from VexoraBypassBot.core.webshare import webshare


def conf(key, default=""):
    return getattr(config, key, None) or getenv(key, default)


BOT_START = time()


class Config:
    BOT_TOKEN = conf("BOT_TOKEN")
    API_HASH = conf("API_HASH")
    API_ID = conf("API_ID")
    OWNER_ID = int(conf("OWNER_ID", 0) or 0)
    if not BOT_TOKEN or not API_HASH or not API_ID or not OWNER_ID:
        LOGGER.critical("Variables Missing. Exiting Now...")
        exit(1)
    CMD_SUFFIX = str(conf("CMD_SUFFIX") or "")
    AUTO_BYPASS = str(conf("AUTO_BYPASS", "False")).lower() == "true"
    _auth = conf("AUTH_CHATS")
    AUTH_CHATS = _auth.split() if isinstance(_auth, str) else [str(c) for c in _auth]
    DIRECT_INDEX = conf("DIRECT_INDEX").rstrip("/")
    LARAVEL_SESSION = conf("LARAVEL_SESSION")
    XSRF_TOKEN = conf("XSRF_TOKEN")
    GDTOT_CRYPT = conf("GDTOT_CRYPT")
    DRIVEFIRE_CRYPT = conf("DRIVEFIRE_CRYPT")
    HUBDRIVE_CRYPT = conf("HUBDRIVE_CRYPT")
    KATDRIVE_CRYPT = conf("KATDRIVE_CRYPT")
    TERA_COOKIE = conf("TERA_COOKIE")
    TERABOX_API_URL = conf("TERABOX_API_URL").rstrip("/")
    GRABX_API_URL = conf("GRABX_API_URL").rstrip("/")
    GRABX_API_KEY = conf("GRABX_API_KEY")
    BYPASS_API_URL = conf("BYPASS_API_URL").rstrip("/")
    PEAK_API_KEY = conf("PEAK_API_KEY")  # Peak.fo API key for Turnstile solving (fallback)
    CFSOLVE_BIN = conf("CFSOLVE_BIN")       # Path to cfsolve binary (local Turnstile solver)
    CFSOLVE_PROFILE = conf("CFSOLVE_PROFILE")  # Path to cfsolve browser profile JSON
    # Webshare proxy API manager
    WEBSHARE_MANAGER = webshare

    # Comma-separated proxy URLs or host:port:user:pass entries
    _proxy_raw = conf("PROXY_URL").strip()
    PROXY_LIST: list[str] = [p.strip() for p in _proxy_raw.split(",") if p.strip()] if _proxy_raw else []

    @classmethod
    def next_proxy(cls) -> str | None:
        """Return a random proxy URL.
        1. If Webshare API keys are configured, randomly selects an API key
           and a proxy from that API's pool.
        2. Falls back to PROXY_LIST (from PROXY_URL) if Webshare has no proxies or is unconfigured.
        """
        if cls.WEBSHARE_MANAGER.has_keys():
            proxy = cls.WEBSHARE_MANAGER.get_proxy()
            if proxy:
                return proxy
        if not cls.PROXY_LIST:
            return None
        import random as _random
        raw = _random.choice(cls.PROXY_LIST)
        # Support both http://user:pass@host:port and host:port:user:pass formats
        if raw.startswith(("http://", "https://", "socks5://")):
            return raw
        parts = raw.split(":")
        if len(parts) == 4:
            host, port, user, pwd = parts
            return f"http://{user}:{pwd}@{host}:{port}"
        if len(parts) == 2:
            return f"http://{raw}"
        return raw

    @classmethod
    def ban_proxy(cls, proxy_url: str) -> None:
        """Evict a proxy from the Webshare pool after a flagged/failed challenge."""
        if proxy_url and cls.WEBSHARE_MANAGER.has_keys():
            cls.WEBSHARE_MANAGER.ban_proxy(proxy_url)

    _channels = conf("AUTH_CHANNELS")
    AUTH_CHANNELS = _channels.split() if isinstance(_channels, str) and _channels else []


Bypass = Client(
    "VexoraBypassBot",
    api_id=Config.API_ID,
    api_hash=Config.API_HASH,
    bot_token=Config.BOT_TOKEN,
    plugins=dict(root="VexoraBypassBot/handlers"),
    parse_mode=ParseMode.HTML,
)
