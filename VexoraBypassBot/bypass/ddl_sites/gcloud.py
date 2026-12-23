"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    DDLException,
    NetworkError,
    _SHORT_TIMEOUT,
    _re,
    http,
)

async def gcloud(url: str) -> str:
    """
    GCloud / GDShare pure-HTTP bypass.

    Accepts both gdshare.top/download/<token> and gcloud.cyou/download/<token> URLs.

    Flow
    ----
    1. GET the download page → follows any redirect to gcloud.cyou/download/<signed_token>/
    2. GET /download/<signed_token>/generate-links/ with HX-Request: true
       → HTMX partial contains an ``href="https://gdshare.top/instant/<instant_token>"``
    3. GET <instant_url>?ajax=1&_t=<ms_timestamp> with X-Requested-With: XMLHttpRequest
       → {"success": true, "download_url": "https://video-downloads.googleusercontent.com/..."}
    4. If no instant URL found (some files omit it), fall back to
       POST /download/<signed_token>/filepress/ → {"success": true, "download_url": "..."}

    The vault-based links (xCloud, GoFile, Buzzheavier) require a Cloudflare Turnstile
    challenge at /download/resolve/ and cannot be resolved via plain HTTP.
    """
    import time as _time

    _UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
    )
    _HEADERS = {
        "User-Agent": _UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }

    # ── Step 1: fetch download page (follows redirect gdshare.top → gcloud.cyou) ──
    try:
        r1 = await http.get(url, headers=_HEADERS, timeout=_SHORT_TIMEOUT)
    except NetworkError as e:
        raise DDLException(f"gcloud: page fetch failed — {type(e).__name__}") from e

    if r1.status_code == 404:
        raise DDLException("gcloud: file not found (link may have expired)")
    if r1.status_code != 200:
        raise DDLException(f"gcloud: unexpected HTTP {r1.status_code} on download page")

    page_url = str(r1.url)
    # The signed token sits between /download/ and the trailing slash
    m_tok = _re.search(r"/download/([^/]+)/?$", page_url)
    if not m_tok:
        raise DDLException(f"gcloud: could not extract signed token from URL: {page_url}")
    signed_token = m_tok.group(1)

    # Grab CSRF token from the download page cookie
    csrf = r1.cookies.get("csrftoken", "")

    # ── Step 2: fetch generate-links HTMX partial ────────────────────────────
    gen_url = f"https://gcloud.cyou/download/{signed_token}/generate-links/"
    try:
        r2 = await http.get(
            gen_url,
            headers={
                **_HEADERS,
                "HX-Request": "true",
                "HX-Current-URL": page_url,
            },
            timeout=_SHORT_TIMEOUT,
        )
    except NetworkError as e:
        raise DDLException(f"gcloud: generate-links fetch failed — {type(e).__name__}") from e

    if r2.status_code == 404:
        raise DDLException("gcloud: generate-links returned 404 — file may have expired")
    if r2.status_code != 200:
        raise DDLException(f"gcloud: generate-links HTTP {r2.status_code}")

    gen_html = r2.text

    # Update CSRF from HTMX script block (more reliable than cookie alone)
    csrf_m = _re.search(r"CSRF\s*=\s*'([^']+)'", gen_html)
    if csrf_m:
        csrf = csrf_m.group(1)

    # ── Step 3: extract instant URL and resolve via AJAX ────────────────────
    instant_m = _re.search(
        r'href="(https://(?:gdshare\.top|gcloud\.cyou)/instant/[^"]+)"',
        gen_html,
    )
    if instant_m:
        instant_url = instant_m.group(1)
        ts_ms = int(_time.time() * 1000)
        ajax_url = f"{instant_url}?ajax=1&_t={ts_ms}"
        try:
            ra = await http.get(
                ajax_url,
                headers={
                    **_HEADERS,
                    "X-Requested-With": "XMLHttpRequest",
                    "Cache-Control": "no-cache, no-store, must-revalidate",
                    "Referer": instant_url,
                },
                timeout=_SHORT_TIMEOUT,
            )
        except NetworkError as e:
            raise DDLException(f"gcloud: instant AJAX failed — {type(e).__name__}") from e

        if ra.status_code == 200:
            try:
                data = ra.json()
            except Exception:
                raise DDLException("gcloud: instant AJAX returned non-JSON response")
            if data.get("success") and data.get("download_url"):
                return data["download_url"]

    # ── Step 4: FilePress fallback ────────────────────────────────────────────
    fp_url = f"https://gcloud.cyou/download/{signed_token}/filepress/"
    try:
        rf = await http.post(
            fp_url,
            headers={
                **_HEADERS,
                "X-CSRFToken": csrf,
                "X-Requested-With": "XMLHttpRequest",
                "Content-Type": "application/x-www-form-urlencoded",
                "Referer": page_url,
                "Origin": "https://gcloud.cyou",
            },
            content=b"",
            timeout=_SHORT_TIMEOUT,
        )
    except NetworkError as e:
        raise DDLException(f"gcloud: filepress fallback failed — {type(e).__name__}") from e

    if rf.status_code == 200:
        try:
            fp_data = rf.json()
        except Exception:
            raise DDLException("gcloud: filepress returned non-JSON response")
        if fp_data.get("success") and fp_data.get("download_url"):
            return fp_data["download_url"]
        msg = fp_data.get("message", "FilePress link unavailable")
        raise DDLException(f"gcloud: {msg}")

    raise DDLException(
        "gcloud: no downloadable link available — "
        "instant link missing and FilePress disabled by file owner"
    )
