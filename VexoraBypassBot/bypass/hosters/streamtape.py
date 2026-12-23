"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    DDLException,
    NetworkError,
    _SHORT_TIMEOUT,
    _re,
    http,
)

async def streamtape(url: str) -> str:
    """
    Streamtape direct link extractor.

    The page embeds a JS expression of the form:
      document.getElementById('robotlink').innerHTML = '/get_video?...' + ('...')
    We regex-extract the two string fragments and assemble the URL.
    """
    # Fast path: already a direct CDN URL (/get_video?id=...)
    if "/get_video?" in url:
        if not url.startswith("http"):
            url = f"https://streamtape.com{url}"
        return url
    try:
        resp = await http.get(url, timeout=_SHORT_TIMEOUT)
        resp.raise_for_status()
    except NetworkError as e:
        raise DDLException(f"streamtape: {type(e).__name__}") from e

    text = resp.text

    # Pattern 1: modern inline JS  `document.xxx = "..."`
    m = _re.findall(r"robotlink['\"]?\)?[^>]*>([^<]+)<", text)
    if m:
        raw = m[-1].strip()
        if raw.startswith("/"):
            return f"https://streamtape.com{raw}"

    # Pattern 2: split JS concatenation  `= '/get_video?id=...' + '...'`
    parts = _re.findall(r"document[^=]+=\s*\"([^\"]+)\"", text)
    if len(parts) >= 2:
        fragment = (parts[-2] + parts[-1]).lstrip("/")
        return f"https://streamtape.com/{fragment}"

    # Pattern 3: single variable  `document.xxx = '/get_video?...'`
    m2 = _re.findall(r"document\.(?:getElementById\(['\"]robotlink['\"]\)|[^=]+)\s*=\s*['\"]([^'\"]+)['\"]", text)
    if m2:
        raw = m2[-1].strip()
        if raw.startswith("/"):
            return f"https://streamtape.com{raw}"

    raise DDLException("streamtape: could not extract video link from page")
