"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    DDLException,
    NetworkError,
    _SHORT_TIMEOUT,
    _re,
    http,
)

async def boost(url: str) -> str:
    """
    boost.ink / mboost.me shortener bypass.

    The page embeds a base64-encoded destination in a JS variable `kekw`.
    Decode it to get the real URL.
    Adapted from KaramelliS/shortlink-bypass.
    """
    import base64 as _b64

    _UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    )

    try:
        resp = await http.get(url, headers={"User-Agent": _UA}, timeout=_SHORT_TIMEOUT)
        resp.raise_for_status()
    except NetworkError as e:
        raise DDLException(f"boost: {type(e).__name__}") from e

    m = _re.search(r'kekw\s*=\s*["\']([^"\']+)["\']', resp.text)
    if m:
        try:
            raw = m.group(1)
            padding = 4 - len(raw) % 4
            if padding != 4:
                raw += "=" * padding
            decoded = _b64.b64decode(raw).decode("utf-8", errors="replace")
            # Extract URL from decoded content
            url_m = _re.search(r'https?://[^\s"<>]+', decoded)
            if url_m:
                return url_m.group(0)
            if decoded.startswith("http"):
                return decoded.strip()
        except Exception as e:
            raise DDLException(f"boost: base64 decode failed — {e}") from e

    raise DDLException("boost: kekw variable not found on page")
