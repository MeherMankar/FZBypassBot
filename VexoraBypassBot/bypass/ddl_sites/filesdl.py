"""
FilesDL resolver — handles filesdl.in, filesdl.top and all rotating subdomains.

URL pattern:  https://new1.filesdl.in/drive/<id>
              https://new3.filesdl.top/drive/<id>

Anti-bot: vDDoS (not Cloudflare)
---------------------------------
The landing page returns HTTP 202 with a JS challenge:
  var a = toNumbers("<hex_key>")       -- AES-128 key
  var b = toNumbers("<hex_iv>")        -- AES-128 IV
  var c = toNumbers("<hex_cipher>")    -- ciphertext
  document.cookie = "vDDoS-cV=" + toHex(slowAES.decrypt(c, 2, a, b)) + "; path=/"
  location.href = "<url>?d=1"

slowAES mode 2 = AES-128-CBC. We replicate this with pycryptodome,
set the cookie, then GET the redirect URL to get the real page.

Flow (confirmed Dec 2026)
--------------------------
1. GET filesdl.*/<path> via curl_cffi Chrome136.
2. If 202 → extract AES params → decrypt cookie → retry with cookie + ?d=1.
3. On real page (200), extract download link via multi-strategy parser.
4. Return CDN URL or next intermediate hub URL for further bypass.
"""
from __future__ import annotations

import asyncio
import re as _re

from .._ddl_runtime import (
    DDLException,
    urlparse,
    urljoin,
    cSession,
)

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
)

_CDN_HOSTS = (
    "googleusercontent.com", "googlevideo.com",
    "storage.googleapis.com", "drive.google.com",
    "pixeldrain.com", "buzzheavier.com",
    "vikingfile.com", "streamtape.com", "mediafire.com",
)
_INTERMEDIATE_LABELS = (
    "nexdrive", "drivehub", "hubcloud", "gdflix",
    "gcloud", "gdshare", "filebee", "filepress",
    "hubdrive", "katdrive", "drivefire", "appdrive", "fastdl",
)


def _is_cdn(url: str) -> bool:
    try:
        h = (urlparse(url).hostname or "").lower()
        return any(cdn in h for cdn in _CDN_HOSTS)
    except Exception:
        return False


def _is_intermediate(url: str) -> bool:
    try:
        h = (urlparse(url).hostname or "").lower()
        return any(lbl in h.split(".") for lbl in _INTERMEDIATE_LABELS)
    except Exception:
        return False


def _solve_vddos(html: str) -> tuple[str, str] | None:
    """
    Parse the vDDoS JS challenge from the page and return (cookie_value, redirect_url).
    Returns None if the page does not contain a vDDoS challenge.
    """
    m = _re.search(
        r'var\s+a\s*=\s*toNumbers\("([0-9a-f]+)"\)\s*,\s*'
        r'b\s*=\s*toNumbers\("([0-9a-f]+)"\)\s*,\s*'
        r'c\s*=\s*toNumbers\("([0-9a-f]+)"\)',
        html, _re.IGNORECASE,
    )
    if not m:
        return None

    redirect_m = _re.search(r'location\.href\s*=\s*["\']([^"\']+)["\']', html)
    if not redirect_m:
        return None

    key_hex, iv_hex, cipher_hex = m.group(1), m.group(2), m.group(3)
    redirect_url = redirect_m.group(1)

    try:
        from Crypto.Cipher import AES  # pycryptodome
        key = bytes.fromhex(key_hex)
        iv = bytes.fromhex(iv_hex)
        ciphertext = bytes.fromhex(cipher_hex)
        cipher = AES.new(key, AES.MODE_CBC, iv)
        decrypted = cipher.decrypt(ciphertext)
        cookie_value = decrypted.hex()
        return cookie_value, redirect_url
    except Exception:
        return None


def _extract_best_link(html: str, base_url: str) -> str | None:
    """Multi-strategy link extractor."""
    from bs4 import BeautifulSoup

    # Meta refresh
    m = _re.search(
        r'<meta[^>]+http-equiv=["\']refresh["\'][^>]+content=[^"\']*url=([^\s"\'>;]+)',
        html, _re.IGNORECASE,
    )
    if m:
        u = urljoin(base_url, m.group(1).strip())
        if _is_cdn(u) or _is_intermediate(u):
            return u

    # JS redirect
    for m in _re.finditer(
        r"""(?:window\.location(?:\.href)?\s*=|location\.replace\s*\()\s*["']([^"']{10,})["']""",
        html,
    ):
        u = urljoin(base_url, m.group(1).strip())
        if _is_cdn(u) or _is_intermediate(u):
            return u

    # JS variable
    for m in _re.finditer(
        r"""(?:const|var|let)\s+(?:url|link|downloadUrl|fileUrl|src)\s*=\s*["']([^"']{15,})["']""",
        html, _re.IGNORECASE,
    ):
        u = urljoin(base_url, m.group(1).strip())
        if _is_cdn(u):
            return u

    soup = BeautifulSoup(html, "html.parser")
    candidates: list[str] = []

    for a in soup.find_all("a", href=True):
        href = str(a["href"]).strip()
        if not href or href.startswith(("#", "javascript")):
            continue
        if not href.startswith("http"):
            href = urljoin(base_url, href)
        if _is_cdn(href):
            return href
        if _is_intermediate(href):
            candidates.append(href)

    for tag in soup.find_all(["iframe", "embed", "frame"], src=True):
        src = str(tag["src"]).strip()
        if not src.startswith("http"):
            src = urljoin(base_url, src)
        if _is_cdn(src):
            return src
        if _is_intermediate(src):
            candidates.append(src)

    # Escaped hrefs in scripts
    for m in _re.finditer(r'href=\\?"(https?://[^\\"]{10,})\\?"', html):
        u = m.group(1)
        if _is_cdn(u):
            return u
        if _is_intermediate(u):
            candidates.append(u)

    return candidates[0] if candidates else None


def _run_filesdl(url: str) -> str:
    """Synchronous resolver — called via asyncio.to_thread."""
    c = cSession()
    headers = {"User-Agent": _UA}

    # Step 1: initial fetch (may hit vDDoS 202 challenge)
    r = c.get(url, impersonate="chrome136", timeout=30, allow_redirects=True,
              headers=headers)
    html = r.text or ""
    final_url = str(r.url)

    # Step 2: handle vDDoS anti-bot (HTTP 202 or body contains slowAES)
    if r.status_code == 202 or "slowAES" in html:
        result = _solve_vddos(html)
        if not result:
            raise DDLException(
                "filesdl: vDDoS challenge found but could not be solved "
                "(missing pycryptodome or unexpected page structure)"
            )
        cookie_value, redirect_url = result

        # Normalize redirect URL
        if redirect_url.startswith("//"):
            redirect_url = "https:" + redirect_url
        elif not redirect_url.startswith("http"):
            redirect_url = urljoin(final_url, redirect_url)

        # Retry with the solved cookie
        c.cookies.set("vDDoS-cV", cookie_value, domain=urlparse(redirect_url).hostname or "")
        r2 = c.get(redirect_url, impersonate="chrome136", timeout=30,
                   allow_redirects=True, headers=headers)
        if r2.status_code not in (200, 202):
            raise DDLException(f"filesdl: HTTP {r2.status_code} after vDDoS solve")
        html = r2.text or ""
        final_url = str(r2.url)

        # Second 202? Some sites chain the challenge
        if r2.status_code == 202 or "slowAES" in html:
            result2 = _solve_vddos(html)
            if result2:
                cookie_value2, redirect_url2 = result2
                if not redirect_url2.startswith("http"):
                    redirect_url2 = urljoin(final_url, redirect_url2)
                c.cookies.set("vDDoS-cV", cookie_value2, domain=urlparse(redirect_url2).hostname or "")
                r3 = c.get(redirect_url2, impersonate="chrome136", timeout=30,
                           allow_redirects=True, headers=headers)
                if r3.status_code != 200:
                    raise DDLException(f"filesdl: HTTP {r3.status_code} after second vDDoS solve")
                html = r3.text or ""
                final_url = str(r3.url)

    elif r.status_code != 200:
        raise DDLException(f"filesdl: HTTP {r.status_code}")

    if "just a moment" in html.lower() and len(html) < 20_000:
        raise DDLException("filesdl: Cloudflare challenge not bypassed")

    if _is_cdn(final_url):
        return final_url

    link = _extract_best_link(html, final_url)
    if link:
        return link

    raise DDLException(f"filesdl: no downloadable link found — {final_url}")


async def filesdl(url: str) -> str:
    try:
        return await asyncio.to_thread(_run_filesdl, url)
    except DDLException:
        raise
    except Exception as e:
        raise DDLException(f"filesdl: {type(e).__name__} — {e}") from e
