"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    DDLException,
    NetworkError,
    _re,
    cf,
    parse_qs,
    urlparse,
)

async def hubcdn(url: str) -> str:
    """Extract the encoded R2 object URL from a HubCDN redirect page."""
    import base64

    try:
        response = await cf.get(url)
    except NetworkError as e:
        raise DDLException(f"HubCDN: {type(e).__name__}") from e

    match_reurl = _re.search(r'var\s+reurl\s*=\s*["\']([^"\']+)', response.text)
    if not match_reurl:
        raise DDLException("HubCDN: redirect URL not found")

    encoded = parse_qs(urlparse(match_reurl.group(1)).query).get("r", [""])[0]
    if not encoded:
        raise DDLException("HubCDN: encoded destination not found")
    try:
        decoded = base64.b64decode(encoded).decode("utf-8")
    except (ValueError, UnicodeDecodeError) as e:
        raise DDLException("HubCDN: invalid encoded destination") from e

    destination = parse_qs(urlparse(decoded).query).get("link", [""])[0]
    if not destination.startswith(("http://", "https://")):
        raise DDLException("HubCDN: direct destination not found")
    return destination
