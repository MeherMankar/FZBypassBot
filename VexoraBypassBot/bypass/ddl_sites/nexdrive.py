"""
Nexdrive DDL site resolver — handles all nexdrive.* TLD variants.

Nexdrive hosts individual file download pages (one file per URL).
Each page embeds a fastdl.* iframe that provides the actual CDN link.

Supported domains (via _has_host_label "nexdrive"):
  nexdrive.fit   — uses fastdl.zip
  nexdrive.beer  — uses fastdl.beer
  nexdrive.*     — any future TLD with same structure

Flow
----
1. GET nexdrive.<tld>/<slug>/
   → Find: href="https://fastdl.<tld>/embed?download=<ID>"
2. GET fastdl.<tld>/embed?download=<ID>
   → Find: var reurl = "https://fastdl.<tld>/dl.php?link=<encoded-URL>"
3. URL-decode the link= param → return direct Google CDN URL.

Returns a plain URL string (direct download, no further bypass needed).
"""
from __future__ import annotations

from .._ddl_runtime import (
    DDLException,
    NetworkError,
    _SHORT_TIMEOUT,
    _re,
    http,
)

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
)


async def nexdrive(url: str) -> str:
    """
    Resolve a nexdrive.* file page to a direct Google CDN download URL.

    Handles both nexdrive.fit (fastdl.zip) and nexdrive.beer (fastdl.beer)
    and any future TLD with the same embed structure.
    """
    from urllib.parse import unquote as _unquote, urlparse as _up

    try:
        # ── Step 1: GET the nexdrive file page ──────────────────────────────
        r1 = await http.get(url, headers={"User-Agent": _UA}, timeout=_SHORT_TIMEOUT)
        r1.raise_for_status()

        # Find fastdl embed URL — matches fastdl.zip, fastdl.beer, fastdl.*
        m_embed = _re.search(
            r'(https://fastdl\.[a-z]+/embed\?download=[A-Za-z0-9_-]+)',
            r1.text,
        )
        if not m_embed:
            raise DDLException("nexdrive: fastdl embed link not found on page")

        embed_url = m_embed.group(1)

        # ── Step 2: GET the fastdl embed page ───────────────────────────────
        r2 = await http.get(
            embed_url,
            headers={"User-Agent": _UA, "Referer": url},
            timeout=_SHORT_TIMEOUT,
        )
        r2.raise_for_status()

        # ── Step 3: Extract var reurl ────────────────────────────────────────
        m_reurl = _re.search(
            r"var\s+reurl\s*=\s*[\"']([^\"']+)[\"']",
            r2.text,
        )
        if not m_reurl:
            raise DDLException("nexdrive: reurl variable not found in fastdl embed page")

        reurl = m_reurl.group(1)

        # reurl = "https://fastdl.<tld>/dl.php?link=<encoded-CDN-URL>"
        m_link = _re.search(r'[?&]link=([^&\s"\'<>]+)', reurl)
        if m_link:
            return _unquote(m_link.group(1))

        # Fallback: reurl itself is a direct CDN URL
        if reurl.startswith("http"):
            return reurl

        raise DDLException(
            f"nexdrive: could not extract final URL from reurl: {reurl[:100]}"
        )

    except DDLException:
        raise
    except NetworkError as e:
        raise DDLException(f"nexdrive: {type(e).__name__}") from e
    except Exception as e:
        raise DDLException(f"nexdrive: {type(e).__name__} — {e}") from e
