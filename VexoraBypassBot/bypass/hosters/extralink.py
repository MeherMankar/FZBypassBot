"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    DDLException,
    Session,
    _MOBILE_UA,
    _to_thread,
    parse_qs,
    urljoin,
    urlparse,
)

async def extralink(url: str) -> str:
    """Resolve ExtraLink file pages through their session-bound /wk endpoint."""
    def _run_sync() -> str:
        import time

        session = Session()
        session.headers.update({"User-Agent": _MOBILE_UA})
        try:
            page = session.get(url, timeout=30, allow_redirects=True)
            page.raise_for_status()
            parsed = urlparse(str(page.url))
            server_id = parse_qs(parsed.query).get("id", [None])[0]
            if not server_id:
                raise DDLException("ExtraLink: download session ID not found")

            base = f"{parsed.scheme}://{parsed.netloc}"
            time.sleep(5)
            response = session.get(
                f"{base}/wk/{server_id}",
                timeout=30,
                allow_redirects=False,
                headers={"Referer": str(page.url)},
            )
            location = response.headers.get("Location") or response.headers.get(
                "location"
            )
            if not location:
                raise DDLException("ExtraLink: no direct download redirect found")
            if location.rstrip("/").endswith("/404"):
                raise DDLException("ExtraLink: file is unavailable")
            return urljoin(base, location)
        except DDLException:
            raise
        except Exception as e:
            raise DDLException(f"ExtraLink: {type(e).__name__} — {e}") from e

    return await _to_thread(_run_sync)
