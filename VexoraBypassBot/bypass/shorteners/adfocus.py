"""
AdFocus — adfoc.us shortlink bypass.

Extracts click_url JS variable from the page.
"""
from __future__ import annotations
import re

from bs4 import BeautifulSoup
from .._ddl_runtime import DDLException, NetworkError, _SHORT_TIMEOUT, http


async def adfocus(url: str) -> str:
    """Bypass adfoc.us shortlinks."""
    _UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
    )
    try:
        resp = await http.get(url, headers={"User-Agent": _UA}, timeout=_SHORT_TIMEOUT)
    except NetworkError as e:
        raise DDLException(f"adfocus: {type(e).__name__}") from e

    if resp.status_code == 404:
        raise DDLException("adfocus: link not found (404)")

    html = resp.text or ""

    # 1. JS variable click_url
    m = re.search(r'var\s+click_url\s*=\s*["\']([^"\']+)["\']', html)
    if m:
        return m.group(1)

    # 2. Skip button in HTML
    soup = BeautifulSoup(html, "html.parser")
    skip = soup.find("a", {"class": re.compile(r"skip", re.I)}) or soup.find(id="show_skip")
    if skip and skip.get("href", "").startswith("http"):
        return skip["href"]

    # 3. click_url as dict key
    m2 = re.search(r'click_url\s*:\s*["\']([^"\']+)["\']', html)
    if m2:
        return m2.group(1)

    raise DDLException("adfocus: could not extract destination URL")
