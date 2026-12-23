"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    BeautifulSoup,
    DDLException,
    _to_thread,
    cSession,
)

async def justpaste(url: str) -> str:
    """Uses curl_cffi — justpaste.it blocks cfscrape with NetworkConnectionError."""
    def _run_sync() -> str:
        sess = cSession(impersonate="chrome136")
        try:
            resp = sess.get(url, timeout=20)
        except Exception as e:
            raise DDLException(f"justpaste: {type(e).__name__}") from e
        soup = BeautifulSoup(resp.text, "html.parser")
        inps = soup.select('div[id="articleContent"] > p')
        parts = [p.get_text() for p in inps if p.get_text()]
        if not parts:
            raise DDLException("justpaste: no content paragraphs found")
        return ", ".join(parts)

    try:
        return await _to_thread(_run_sync)
    except DDLException:
        raise
    except Exception as e:
        raise DDLException(f"justpaste: {type(e).__name__}") from e
