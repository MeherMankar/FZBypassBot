"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    DDLException,
    NetworkError,
    _json,
    cf,
)

async def yandex_disk(url: str) -> str:
    """
    Uses cfscrape (via adapter) — Yandex Cloud API requires
    browser-like headers which cfscrape provides reliably.
    """
    api = f"https://cloud-api.yandex.net/v1/disk/public/resources/download?public_key={url}"
    try:
        resp = await cf.get(api)
        resp.raise_for_status()
        data = _json.loads(resp.content)
        return data["href"]
    except KeyError:
        raise DDLException("Yandex: File not Found / Download Limit Exceeded")
    except NetworkError as e:
        raise DDLException(f"Yandex: {e}") from e
