"""
VexoraBypassBot networking abstraction layer.

Public API
----------
    from VexoraBypassBot.core.networking import http, cf
    from VexoraBypassBot.core.networking.exceptions import (
        NetworkError, NetworkTimeout, NetworkConnectionError,
        NetworkHTTPError, NetworkRateLimited, NetworkCloudflareBlock,
        NetworkParseError, NetworkRedirectLoop,
    )
    from VexoraBypassBot.core.networking.models import HTTPResponse

    # Async HTTP (httpx) — use for all normal requests
    resp = await http.get(url)

    # Cloudflare-compatible (cfscrape) — use only when needed
    resp = await cf.get(url)
"""
from VexoraBypassBot.core.networking.client import http, AsyncHTTPClient
from VexoraBypassBot.core.networking.cfscrape_adapter import cf, CloudflareClient
from VexoraBypassBot.core.networking.turnstile_adapter import ts, TurnstileClient
from VexoraBypassBot.core.networking.exceptions import (
    NetworkError,
    NetworkTimeout,
    NetworkConnectionError,
    NetworkHTTPError,
    NetworkRateLimited,
    NetworkCloudflareBlock,
    NetworkParseError,
    NetworkRedirectLoop,
)
from VexoraBypassBot.core.networking.models import HTTPResponse

__all__ = [
    # singletons
    "http",
    "cf",
    "ts",
    # classes
    "AsyncHTTPClient",
    "CloudflareClient",
    "TurnstileClient",
    "HTTPResponse",
    # exceptions
    "NetworkError",
    "NetworkTimeout",
    "NetworkConnectionError",
    "NetworkHTTPError",
    "NetworkRateLimited",
    "NetworkCloudflareBlock",
    "NetworkParseError",
    "NetworkRedirectLoop",
]
