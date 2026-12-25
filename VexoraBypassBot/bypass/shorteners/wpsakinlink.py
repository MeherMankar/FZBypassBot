"""
WordPress SafeLink / WPSafeLink bypass.

Many Indian shorteners (linkshortx.in, xpshort.com, bindaaslinks.com, etc.)
use a WordPress SafeLink plugin as an intermediate. The flow is:

1. Shortener redirects to: https://intermediateblog.com/q7m4vk29.php?id=<encoded>&t=<token>
   OR: https://intermediateblog.com/?data=<encoded>
2. The PHP page sets cookies and redirects (meta-refresh) to a blog post
3. The blog post has a final "Get Link" or "Skip Ad" button
4. That button makes a POST to get the actual destination

Since this is multi-step and blog-dependent, we do a simplified version:
- Follow the redirect chain via curl_cffi
- Look for the final destination URL in JS/meta redirects
- Also try extracting from the safelink API if the blog exposes it
"""
from __future__ import annotations
import re
import base64
from urllib.parse import unquote, urlparse, parse_qs

from .._ddl_runtime import (
    DDLException,
    NetworkError,
    _SHORT_TIMEOUT,
    _re,
    asleep,
    http,
)


def _extract_wpsakinlink_dest(html: str, page_url: str) -> str | None:
    """Try to extract the destination from a WordPress SafeLink page."""
    # 1. Meta refresh redirect
    m = _re.search(
        r'<meta[^>]+http-equiv=["\']refresh["\'][^>]+content=["\'][^"\']*url=([^\s"\'>;]+)',
        html, _re.IGNORECASE,
    )
    if m:
        dest = unquote(m.group(1).strip())
        if dest.startswith("http") and "safelink" not in dest.lower():
            return dest

    # 2. window.location = "..." redirect
    for pat in (
        r"""window\.location(?:\.href)?\s*=\s*["']([^"']+)["']""",
        r"""location\.replace\s*\(\s*["']([^"']+)["']\s*\)""",
    ):
        for m in _re.finditer(pat, html):
            dest = m.group(1).strip()
            if dest.startswith("http") and "safelink" not in dest.lower():
                return dest

    # 3. Base64 in wpsakinlink cookie: wpsafelink_go=<base64>
    m2 = _re.search(r'wpsafelink_go=([A-Za-z0-9+/=]+)', html)
    if m2:
        try:
            decoded = base64.b64decode(m2.group(1)).decode("utf-8")
            if decoded.startswith("http"):
                return decoded
        except Exception:
            pass

    # 4. href to external site (not the intermediate blog's own domain)
    base_domain = urlparse(page_url).hostname or ""
    for m3 in _re.finditer(r'href=["\']([^"\']+)["\']', html):
        dest = m3.group(1)
        if dest.startswith("http") and urlparse(dest).hostname != base_domain:
            return dest

    return None


async def wpsakinlink(url: str) -> str:
    """
    Follow the WordPress SafeLink redirect chain and extract the final URL.
    Works for xpshort.com, linkshortx.in, bindaaslinks.com, and similar sites.
    """
    _UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
    )

    # Step 1: Hit the shortener to get the intermediate blog URL
    try:
        r1 = await http.get(url, headers={"User-Agent": _UA}, timeout=_SHORT_TIMEOUT)
    except NetworkError as e:
        raise DDLException(f"wpsakinlink: {type(e).__name__}") from e

    html1 = r1.text or ""
    intermediate_url = str(getattr(r1, "url", url))

    # Try to extract destination directly from first page
    dest = _extract_wpsakinlink_dest(html1, intermediate_url)
    if dest:
        return dest

    # Step 2: If redirected to a blog post, fetch it
    if intermediate_url != url and "safelink" not in intermediate_url.lower():
        await asleep(2)
        try:
            r2 = await http.get(
                intermediate_url,
                headers={"User-Agent": _UA, "Referer": url},
                timeout=_SHORT_TIMEOUT,
            )
            html2 = r2.text or ""
            dest = _extract_wpsakinlink_dest(html2, str(getattr(r2, "url", intermediate_url)))
            if dest:
                return dest
        except Exception:
            pass

    raise DDLException(
        f"wpsakinlink: could not extract final URL from SafeLink chain at {url}"
    )
