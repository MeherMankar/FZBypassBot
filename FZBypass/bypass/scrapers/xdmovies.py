"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    Config,
    DDLException,
    NetworkError,
    cf,
    ts,
    urlparse,
)

async def xdmovies(url: str) -> str:
    """
    Follow XDMovie download wrappers to their downstream destination.

    XDMovie links currently redirect to ``latestnewsonline.sbs``. That
    downstream host may require a browser/Turnstile challenge, so the
    Peak-backed Turnstile client is used for the downstream request.
    """
    try:
        resp = await cf.get(url, allow_redirects=False)
    except NetworkError as e:
        raise DDLException(f"XDMovie: {type(e).__name__}") from e

    location = resp.headers.get("Location") or resp.headers.get("location")
    if not location:
        raise DDLException("XDMovie: no redirect location found")

    host = (urlparse(location).hostname or "").lower().removeprefix("www.")
    if host == "latestnewsonline.sbs":
        if not Config.PEAK_API_KEY:
            raise DDLException(
                "XDMovie: downstream latestnewsonline.sbs requires "
                "PEAK_API_KEY for Turnstile solving"
            )
        proxy = Config.next_proxy()
        if not proxy:
            raise DDLException(
                "XDMovie: Peak Turnstile solving requires a configured proxy"
            )
        try:
            solved = await ts.get(location, allow_redirects=True, proxy=proxy)
        except NetworkError as e:
            raise DDLException(
                f"XDMovie: Peak Turnstile solve failed "
                f"({type(e).__name__}: {e})"
            ) from e
        final_url = str(solved.url)
        if "latestnewsonline.sbs" in final_url and (
            solved.status_code in (403, 429, 503)
            or "just a moment" in solved.text.lower()
            or "turnstile" in solved.text.lower()
        ):
            raise DDLException(
                "XDMovie: downstream latestnewsonline.sbs remains "
                "Cloudflare-protected after Peak solving"
            )
        if final_url == location and not solved.text:
            raise DDLException(
                "XDMovie: Peak returned an empty downstream response"
            )
        return final_url
    return location
