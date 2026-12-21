"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    BeautifulSoup,
    DDLException,
    NetworkError,
    _re,
    cf,
    urlparse,
)

async def vcloud(url: str) -> str:
    """Resolve VCloud's double-base64 token page to a direct mirror."""
    import base64

    try:
        first = await cf.get(url)
        token_match = _re.search(
            r"var\s+url\s*=\s*atob\s*\(\s*atob\s*\(\s*['\"]([^'\"]+)",
            first.text,
        )
        if not token_match:
            raise DDLException("VCloud: token URL not found")
        token_url = base64.b64decode(
            base64.b64decode(token_match.group(1))
        ).decode("utf-8")
        second = await cf.get(token_url)
    except NetworkError as e:
        raise DDLException(f"VCloud: {type(e).__name__}") from e
    except (ValueError, UnicodeDecodeError) as e:
        raise DDLException("VCloud: invalid encoded token URL") from e

    soup = BeautifulSoup(second.text, "html.parser")
    for anchor in soup.find_all("a", href=True):
        href = anchor["href"].strip()
        host = (urlparse(href).hostname or "").lower()
        if host.endswith(".r2.dev") or host.endswith(".r2.cloudflarestorage.com"):
            return href

    direct_match = _re.search(
        r"var\s+url\s*=\s*['\"](https?://[^'\"]+)",
        second.text,
    )
    if direct_match:
        return direct_match.group(1)
    raise DDLException("VCloud: no direct download mirror found")
