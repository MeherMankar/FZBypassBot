"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    DDLException,
    NetworkError,
    _SHORT_TIMEOUT,
    http,
    urlparse,
)

async def onedrive(url: str) -> str:
    """
    OneDrive / 1drv.ms direct link generator.

    Flow:
      1. Base64-encode the share URL (without query string)
      2. HEAD https://api.onedrive.com/v1.0/shares/u!<encoded>/root/content
      3. Follow the 302 redirect → direct download URL

    Uses httpx follow_redirects=False to capture the Location header.
    """
    import base64 as _b64

    # Strip query string for the API call
    link_no_query = urlparse(url)._replace(query=None).geturl()
    encoded = _b64.b64encode(link_no_query.encode()).decode()
    api_url = f"https://api.onedrive.com/v1.0/shares/u!{encoded}/root/content"

    try:
        resp = await http.get(
            api_url,
            follow_redirects=False,
            timeout=_SHORT_TIMEOUT,
        )
    except NetworkError as e:
        raise DDLException(f"OneDrive: {type(e).__name__}") from e

    if resp.status_code == 302:
        location = resp.headers.get("location", "")
        if location:
            return location
        raise DDLException("OneDrive: 302 redirect but no Location header")

    if resp.status_code == 401:
        raise DDLException("OneDrive: link is private / requires sign-in")

    raise DDLException(f"OneDrive: unexpected status {resp.status_code}")
