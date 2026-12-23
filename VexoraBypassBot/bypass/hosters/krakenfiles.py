"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    BeautifulSoup,
    DDLException,
    NetworkError,
    _SHORT_TIMEOUT,
    _json,
    http,
)

async def krakenfiles(url: str) -> str:
    """
    KrakenFiles.com direct link extractor.

    Flow:
      1. GET krakenfiles.com/... → scrape form action URL + dl-token input
      2. POST <action_url> with {token: <dl-token>} → JSON {url: <direct_link>}
    """
    try:
        resp = await http.get(url, timeout=_SHORT_TIMEOUT)
        resp.raise_for_status()
    except NetworkError as e:
        raise DDLException(f"krakenfiles: {type(e).__name__}") from e

    soup = BeautifulSoup(resp.text, "html.parser")

    form = soup.find("form", {"id": "dl-form"})
    if not form:
        raise DDLException("krakenfiles: dl-form not found on page")

    action = form.get("action", "")
    if action.startswith("//"):
        action = "https:" + action
    elif action.startswith("/"):
        action = "https://krakenfiles.com" + action
    if not action:
        raise DDLException("krakenfiles: form action URL not found")

    token_inp = soup.find("input", {"id": "dl-token"})
    if not token_inp or not token_inp.get("value"):
        raise DDLException("krakenfiles: dl-token input not found")

    token = token_inp["value"]

    try:
        post_resp = await http.post(
            action,
            data={"token": token},
            timeout=_SHORT_TIMEOUT,
        )
        post_resp.raise_for_status()
        data = _json.loads(post_resp.content)
    except NetworkError as e:
        raise DDLException(f"krakenfiles: POST failed — {type(e).__name__}") from e

    dl_url = data.get("url")
    if not dl_url:
        raise DDLException("krakenfiles: no URL in POST response")

    return dl_url
