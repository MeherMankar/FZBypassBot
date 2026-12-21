"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._dlinks_runtime import (
    DDLException,
    NetworkError,
    _json,
    cf,
    etree,
    findall,
    urlparse,
    uuid4,
)

async def sharer_scraper(url: str) -> str:
    """Uses cfscrape — the target scraper API is Cloudflare-protected."""
    try:
        r0 = await cf.get(url)
        url = r0.url
        raw = urlparse(url)
        r1 = await cf.get(
            url,
            headers={"useragent": "Mozilla/5.0 (Windows; U; Windows NT 5.1; en-US) AppleWebKit/534.10 Chrome/7.0.548.0 Safari/534.10"},
        )
    except NetworkError as e:
        raise DDLException(f"sharer_scraper: {type(e).__name__}") from e

    key_matches = findall(r'"key",\s+"(.*?)"', r1.text)
    if not key_matches:
        raise DDLException("sharer_scraper: Download Link Key not found!")
    key = key_matches[0]
    if not etree.HTML(r1.content).xpath("//button[@id='drc']"):
        raise DDLException("sharer_scraper: no direct download button on page")

    boundary = uuid4()
    hdrs = {
        "Content-Type": f"multipart/form-data; boundary=----WebKitFormBoundary{boundary}",
        "x-token": raw.hostname,
        "useragent": "Mozilla/5.0 (Windows; U; Windows NT 5.1; en-US) AppleWebKit/534.10 Chrome/7.0.548.0 Safari/534.10",
    }
    body = (
        f'------WebKitFormBoundary{boundary}\r\nContent-Disposition: form-data; name="action"\r\n\r\ndirect\r\n'
        f'------WebKitFormBoundary{boundary}\r\nContent-Disposition: form-data; name="key"\r\n\r\n{key}\r\n'
        f'------WebKitFormBoundary{boundary}\r\nContent-Disposition: form-data; name="action_token"\r\n\r\n\r\n'
        f"------WebKitFormBoundary{boundary}--\r\n"
    )
    try:
        res_r = await cf.post(url, data=body, headers=hdrs)
        res = _json.loads(res_r.content)
    except (NetworkError, _json.JSONDecodeError) as e:
        raise DDLException(f"sharer_scraper: POST failed — {type(e).__name__}") from e

    if "url" not in res:
        raise DDLException("sharer_scraper: Drive Link not found, Try in your browser")
    if "drive.google.com" in res["url"]:
        return res["url"]

    try:
        r2 = await cf.get(res["url"])
    except NetworkError as e:
        raise DDLException(f"sharer_scraper: follow-up GET failed — {type(e).__name__}") from e

    drive_links = etree.HTML(r2.content).xpath("//a[@href]/@href")
    for drive_link in drive_links:
        if drive_link.startswith(("http://", "https://")) and "drive.google.com" in drive_link:
            return drive_link
    raise DDLException("sharer_scraper: Drive Link not found, Try in your browser")
