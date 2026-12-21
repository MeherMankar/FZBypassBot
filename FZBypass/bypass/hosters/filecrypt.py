"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    BeautifulSoup,
    DDLException,
    NetworkError,
    _SHORT_TIMEOUT,
    _json,
    _re,
    cf,
    http,
)

async def filecrypt(url: str) -> str:
    """
    Filecrypt.co DLC container extractor via dcrypt.it.

    Flow:
      1. GET filecrypt.co/... → find DownloadDLC('<id>') in button onclick
      2. GET filecrypt.co/DLC/<id>.html → DLC file content
      3. POST dcrypt.it/decrypt/paste → JSON list of real links
      4. Return the links as a newline-separated string
    """
    _HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
        "Referer": url,
    }

    try:
        resp = await cf.get(url, headers={"Referer": url})
    except NetworkError as e:
        raise DDLException(f"filecrypt: {type(e).__name__}") from e

    soup = BeautifulSoup(resp.content, "html.parser")
    dlc_id: str | None = None
    for btn in soup.find_all("button"):
        onclick = btn.get("onclick", "")
        if "DownloadDLC(" in onclick:
            m = _re.search(r"DownloadDLC\('([^']+)'\)", onclick)
            if m:
                dlc_id = m.group(1)
                break

    if not dlc_id:
        raise DDLException("filecrypt: DLC button not found on page")

    dlc_url = f"https://filecrypt.co/DLC/{dlc_id}.html"
    try:
        dlc_resp = await cf.get(dlc_url, headers=_HEADERS)
    except NetworkError as e:
        raise DDLException(f"filecrypt: DLC fetch failed — {type(e).__name__}") from e

    dlc_content = dlc_resp.text

    # Decrypt via dcrypt.it
    try:
        decrypt_resp = await http.post(
            "http://dcrypt.it/decrypt/paste",
            data={"content": dlc_content},
            headers={
                "User-Agent": _HEADERS["User-Agent"],
                "X-Requested-With": "XMLHttpRequest",
                "Origin": "http://dcrypt.it",
                "Referer": "http://dcrypt.it/",
            },
            timeout=_SHORT_TIMEOUT,
        )
        decrypt_resp.raise_for_status()
        result = _json.loads(decrypt_resp.content)
    except NetworkError as e:
        raise DDLException(f"filecrypt: dcrypt.it failed — {type(e).__name__}") from e

    links = result.get("success", {}).get("links", [])
    if not links:
        raise DDLException("filecrypt: dcrypt.it returned no links")

    return "\n\n".join(links)
