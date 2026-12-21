"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    BeautifulSoup,
    DDLException,
    NetworkError,
    _re,
    cf,
)

async def fichier(url: str) -> str:
    """
    1fichier.com direct link generator.

    Supports password-protected links via the :: separator:
      https://1fichier.com/?<id>::<password>

    Uses cfscrape — 1fichier checks TLS fingerprint / browser headers.
    """
    # Strip password if present
    pswd: str | None = None
    if "::" in url:
        url, pswd = url.rsplit("::", 1)

    # Strip affiliate/referral params (&af=, &aff=) — they redirect to homepage
    url = _re.sub(r'&af=[^&]+', '', url).rstrip('&')

    # Validate URL shape
    if not _re.match(r"^https?://.*1fichier\.com/\?.+", url):
        raise DDLException("1fichier: invalid URL format")

    post_data = {"pass": pswd} if pswd else {}

    try:
        resp = await cf.post(url, data=post_data)
    except NetworkError as e:
        raise DDLException(f"1fichier: {type(e).__name__}") from e

    if resp.status_code == 404:
        raise DDLException("1fichier: file not found")

    soup = BeautifulSoup(resp.content, "html.parser")

    # Success: orange download button
    btn = soup.find("a", {"class": "ok btn-general btn-orange"})
    if btn and btn.get("href"):
        return btn["href"]

    # Rate-limited or password-protected
    warnings = soup.find_all("div", {"class": "ct_warn"})
    for w in warnings:
        text = w.get_text(separator=" ").lower()
        if "you must wait" in text:
            nums = [int(x) for x in text.split() if x.isdigit()]
            wait = nums[0] if nums else "a few"
            raise DDLException(f"1fichier: rate limited — please wait {wait} minute(s)")
        if "protect access" in text:
            raise DDLException(
                "1fichier: password required — append ::<password> to the URL"
            )

    raise DDLException("1fichier: could not extract direct link from page")
