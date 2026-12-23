"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    DDLException,
    NetworkError,
    _SHORT_TIMEOUT,
    _json,
    http,
)

async def gofile(url: str) -> str:
    """
    Gofile direct link generator.

    GoFile rotated their websiteToken (wt) away from a static constant.
    It is now a SHA-256 computed client-side:

        wt = sha256(f"{user_agent}::{language}::{account_token}::{window}::{salt}")
        window = floor(unix_time / 14400)   # 4-hour rotating bucket

    The salt ("12af056dacea0b") is embedded in wt.obf.js. It may change;
    override with the env var GOFILE_WT_SALT when that happens.

    The /contents request requires:
        Authorization: Bearer <token>
        X-Website-Token: <computed wt>
        X-BL: en-US
    """
    import hashlib as _hashlib
    import time as _time

    _API = "https://api.gofile.io"
    _GF_UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    )
    _GF_LANG = "en-US"
    _GF_SALT = "12af056dacea0b"  # from wt.obf.js; set GOFILE_WT_SALT env var to override

    import os as _os
    _GF_SALT = _os.environ.get("GOFILE_WT_SALT", _GF_SALT)

    content_id = url.rstrip("/").split("/")[-1]

    def _make_wt(account_token: str, window_offset: int = 0) -> str:
        window = int(_time.time() // 14400) + window_offset
        raw = f"{_GF_UA}::{_GF_LANG}::{account_token}::{window}::{_GF_SALT}"
        return _hashlib.sha256(raw.encode()).hexdigest()

    # Step 1: create guest account
    try:
        acc_resp = await http.post(
            f"{_API}/accounts",
            headers={"User-Agent": _GF_UA, "Origin": "https://gofile.io"},
            timeout=_SHORT_TIMEOUT,
        )
        acc_resp.raise_for_status()
        acc_data = _json.loads(acc_resp.content)
    except NetworkError as e:
        raise DDLException(f"Gofile: {type(e).__name__} creating account") from e

    if acc_data.get("status") != "ok":
        raise DDLException(f"Gofile: account creation failed — {acc_data.get('status', '')}")

    token = acc_data["data"]["token"]

    # Step 2: fetch content — retry once with previous time window on notPremium
    for window_offset in (0, -1):
        wt = _make_wt(token, window_offset)
        _content_headers = {
            "Authorization": f"Bearer {token}",
            "X-Website-Token": wt,
            "X-BL": _GF_LANG,
            "User-Agent": _GF_UA,
            "Origin": "https://gofile.io",
            "Referer": "https://gofile.io/",
        }
        try:
            content_resp = await http.get(
                f"{_API}/contents/{content_id}?contentFilter=&page=1&pageSize=1000"
                f"&sortField=createTime&sortDirection=-1",
                headers=_content_headers,
                timeout=_SHORT_TIMEOUT,
            )
            content_resp.raise_for_status()
            content_data = _json.loads(content_resp.content)
        except NetworkError as e:
            raise DDLException(f"Gofile: {type(e).__name__} fetching content") from e

        status = content_data.get("status", "")
        if status == "error-notPremium" and window_offset == 0:
            continue  # retry with previous 4-hour window
        if status != "ok":
            raise DDLException(f"Gofile: {status}")
        break

    children = content_data.get("data", {}).get("children", {})
    if not children:
        # Some responses use "contents" key instead
        children = content_data.get("data", {}).get("contents", {})
    if not children:
        raise DDLException("Gofile: no files found in content")

    for item in children.values():
        if item.get("type") == "file":
            link = item.get("link") or item.get("directLink")
            if link:
                return link

    raise DDLException("Gofile: no direct link found in content")
