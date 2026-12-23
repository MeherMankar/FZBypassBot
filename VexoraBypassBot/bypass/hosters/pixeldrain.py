"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    Config,
    DDLException,
    _re,
    _to_thread,
    cSession,
    urlparse,
)

async def pixeldrain(url: str) -> str:
    """
    Pixeldrain direct link generator.

    Supports single files (/u/<id>) and lists (/l/<id>).
    Supports Pixeldrain domains with any valid DNS suffix, including
    multi-label suffixes such as .co.uk.
    Single file  → https://pixeldrain.<domain>/api/file/<id>?download
    List         → https://pixeldrain.<domain>/api/list/<id>/zip?download
    Verifies the file exists via the info endpoint before returning.
    """
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    domain = host.removeprefix("www.")
    if not _re.fullmatch(
        r"pixeldrain\."
        r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
        r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*",
        domain,
    ):
        raise DDLException("Pixeldrain: unsupported hostname")

    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) != 2 or parts[0] not in {"u", "l"}:
        raise DDLException("Pixeldrain: unsupported URL format")
    kind, file_id = parts
    base_url = f"{parsed.scheme or 'https'}://{domain}"

    if kind == "l":
        info_link = f"{base_url}/api/list/{file_id}"
        dl_link = f"{base_url}/api/list/{file_id}/zip?download"
    else:
        info_link = f"{base_url}/api/file/{file_id}/info"
        dl_link = f"{base_url}/api/file/{file_id}?download"

    proxy = Config.next_proxy()

    def _fetch_info() -> dict:
        with cSession(
            impersonate="chrome136",
            proxies={"http": proxy, "https": proxy} if proxy else None,
        ) as session:
            response = session.get(info_link, timeout=30)
            response.raise_for_status()
            return response.json()

    try:
        data = await _to_thread(_fetch_info)
    except Exception as e:
        raise DDLException(f"Pixeldrain: {type(e).__name__}") from e

    if not data.get("success", True):
        raise DDLException(f"Pixeldrain: {data.get('message', 'File not accessible')}")

    return dl_link
