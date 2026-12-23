"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    DDLException,
    NetworkError,
    _SHORT_TIMEOUT,
    _re,
    http,
)

async def nexdrive(url: str) -> str:
    """
    nexdrive.fit — pure-HTTP bypass via fastdl.zip embed extraction.

    Flow (confirmed Oct 2026):
      1. GET nexdrive.fit/<path>/
         → Page contains a "Download" button linking to:
           https://fastdl.zip/embed?download=<ID>
      2. GET fastdl.zip/embed?download=<ID>
         → JS embeds the destination in:
           var reurl = "https://fastdl.zip/dl.php?link=<encoded-GDrive-URL>"
      3. Extract the `link=` query-param value → URL-decode → return direct URL

    The final URL is always a Google/Googleusercontent CDN link that can be
    downloaded directly (e.g. video-downloads.googleusercontent.com/…).
    """
    from urllib.parse import unquote as _unquote

    _UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
    )

    try:
        # Step 1: GET nexdrive page
        r1 = await http.get(
            url,
            headers={"User-Agent": _UA},
            timeout=_SHORT_TIMEOUT,
        )
        r1.raise_for_status()

        # Find fastdl.zip embed URL
        m_embed = _re.search(
            r'https://fastdl\.zip/embed\?download=([A-Za-z0-9_-]+)',
            r1.text,
        )
        if not m_embed:
            raise DDLException("nexdrive: fastdl.zip embed link not found on page")

        embed_url = f"https://fastdl.zip/embed?download={m_embed.group(1)}"

        # Step 2: GET fastdl.zip embed page
        r2 = await http.get(
            embed_url,
            headers={"User-Agent": _UA, "Referer": url},
            timeout=_SHORT_TIMEOUT,
        )
        r2.raise_for_status()

        # Step 3: Extract var reurl
        m_reurl = _re.search(
            r"var\s+reurl\s*=\s*[\"']([^\"']+)[\"']",
            r2.text,
        )
        if not m_reurl:
            raise DDLException("nexdrive: reurl variable not found in fastdl.zip embed page")

        reurl = m_reurl.group(1)

        # reurl is "https://fastdl.zip/dl.php?link=<encoded-URL>"
        # Extract and decode the link= parameter
        m_link = _re.search(r'[?&]link=([^&\s"\'<>]+)', reurl)
        if m_link:
            return _unquote(m_link.group(1))

        # Fallback: reurl itself might be a direct URL
        if reurl.startswith("http"):
            return reurl

        raise DDLException(f"nexdrive: could not extract final URL from reurl: {reurl[:100]}")

    except DDLException:
        raise
    except NetworkError as e:
        raise DDLException(f"nexdrive: {type(e).__name__}") from e
    except Exception as e:
        raise DDLException(f"nexdrive: {type(e).__name__} — {e}") from e
