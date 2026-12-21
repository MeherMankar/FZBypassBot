"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    BeautifulSoup,
    NetworkError,
    ResolverStepError,
    _re,
    cf,
)

async def mediafire(url: str) -> str:
    """
    Uses cfscrape — Mediafire applies bot-detection headers checks.
    """
    # Fast path: direct download URL already in the input
    if m := _re.findall(r"https?://download\d+\.mediafire\.com/\S+/\S+/\S+", url):
        return m[0]
    try:
        r1 = await cf.get(url)
    except NetworkError as e:
        raise ResolverStepError("MediaFire", "landing-page", type(e).__name__) from e
    url = r1.url
    try:
        r2 = await cf.get(url)
        page = r2.text
    except NetworkError as e:
        raise ResolverStepError("MediaFire", "download-page", type(e).__name__) from e

    if m := _re.findall(r"'(https?://download\d+\.mediafire\.com/\S+/\S+/\S+)'", page):
        return m[0]
    # Newer Mediafire layout uses <a id="downloadButton" href="...">
    soup_mf = BeautifulSoup(page, "html.parser")
    dl_btn = soup_mf.find("a", {"id": "downloadButton"})
    if dl_btn and dl_btn.get("href", "").startswith("http"):
        return dl_btn["href"]
    if m := _re.findall(r"(https?://download\d+\.mediafire\.com/[^\s\"'<>]+)", page):
        return m[0]
    if m := _re.findall(r"//(www\.mediafire\.com/file/\S+/\S+/file\?\S+)", page):
        return await mediafire("https://" + m[0].strip('"'))
    raise ResolverStepError(
        "MediaFire", "extract-download-link", "no download links found in page"
    )
