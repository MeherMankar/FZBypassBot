"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._dlinks_runtime import (
    BeautifulSoup,
    DDLException,
    asyncio,
    cSession,
    create_task,
    gather,
    urlparse,
)

async def gdflix(url: str) -> str | list:
    """
    GDFlix bypass — uses curl_cffi Chrome impersonation to bypass Cloudflare.
    - /file/ pages: extracts all download buttons directly
    - /pack/ pages: iterates each file in batches to avoid 429, returns list of results
    curl_cffi is retained here because Cloudflare's TLS/JA3 fingerprint check
    rejects both httpx and cfscrape on this domain.
    """
    _up = urlparse

    c = cSession()

    # ── Pack handler ──────────────────────────────────────────────────────────
    if "/pack/" in url:
        raw = _up(url)
        base = f"{raw.scheme}://{raw.hostname}"

        def _sync_get_pack() -> tuple[str, str]:
            r = c.get(url, impersonate="chrome136", timeout=30)
            return r.text, str(r.url)

        try:
            html_text, _ = await asyncio.to_thread(_sync_get_pack)
        except Exception as e:
            raise DDLException(f"GDFlix: pack fetch failed — {e}") from e

        if "Just a moment" in html_text:
            raise DDLException("GDFlix: Cloudflare challenge not bypassed")
        soup = BeautifulSoup(html_text, "html.parser")
        title_tag = soup.find("title")
        pack_name = title_tag.text.replace("GDFlix | ", "").strip() if title_tag else "Pack"

        file_links = [base + a["href"] for a in soup.select("a[href^='/file/']")]
        if not file_links:
            raise DDLException("GDFlix: no files found in pack")

        BATCH = 3
        results: list = []
        for i in range(0, len(file_links), BATCH):
            batch = file_links[i: i + BATCH]
            tasks = [create_task(gdflix(fl)) for fl in batch]
            batch_results = await gather(*tasks, return_exceptions=True)
            results.extend(batch_results)
            if i + BATCH < len(file_links):
                await asyncio.sleep(1.5)

        output = [
            f"┏<b>Pack:</b> <code>{pack_name}</code>\n"
            f"┠<b>GDFlix:</b> <a href=\"{url}\">Source</a>\n"
            f"┠<b>Files:</b> {len(file_links)}"
        ]
        for i, (fl, result) in enumerate(zip(file_links, results), start=1):
            if isinstance(result, Exception):
                output.append(f"┎ <b>File {i} Error:</b> {result}")
            else:
                output.append(result)
        return output

    # ── Single file handler ───────────────────────────────────────────────────
    # Exclude gdflix-family domains used as self-links or redirect aliases.
    # GDFlix rotates numbered instances (new4, new11, new12 …) so we match by
    # label rather than maintaining a static hostname list.
    EXCLUDED_HOSTS = {
        "t.me", "telegram.me", "telegram.dog",
        "cdn2.iconfinder.com", "challenges.cloudflare.com",
    }

    def _is_gdflix_self_link(host: str) -> bool:
        parts = host.lower().split(".")
        return "gdflix" in parts or "goflix" in parts

    def _sync_get_file() -> str:
        r = c.get(
            url,
            impersonate="chrome136",
            timeout=30,
            allow_redirects=True,
        )
        if r.status_code != 200:
            raise DDLException(f"GDFlix: HTTP {r.status_code}")
        return r.text

    try:
        text = await asyncio.to_thread(_sync_get_file)
    except DDLException:
        raise
    except Exception as e:
        raise DDLException(f"GDFlix: fetch failed — {e}") from e

    if "Just a moment" in text:
        raise DDLException("GDFlix: Cloudflare challenge not bypassed")

    soup = BeautifulSoup(text, "html.parser")
    title_tag = soup.find("title")
    filename = title_tag.text.replace("GDFlix | ", "").strip() if title_tag else "Unknown"
    desc = soup.find("meta", property="og:description")
    size = "Unknown"
    if desc and " - " in (desc.get("content") or ""):
        size = desc["content"].rsplit(" - ", 1)[-1]

    seen: set[str] = set()
    links: list[tuple[str, str]] = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href.startswith("http"):
            continue
        host = urlparse(href).hostname or ""
        if not host or _is_gdflix_self_link(host) or host in EXCLUDED_HOSTS:
            continue
        if href in seen:
            continue
        seen.add(href)
        label = " ".join(a.text.strip().split()) or host.split(".")[0].capitalize() + " Server"
        links.append((label, href))

    if not links:
        raise DDLException("GDFlix: no download links found")

    lines = [
        f"┏<b>Name:</b> <code>{filename}</code>",
        f"┠<b>Size:</b> <code>{size}</code>",
        f"┠<b>GDFlix:</b> <a href=\"{url}\">Source</a>",
    ]
    for i, (label, link) in enumerate(links):
        prefix = "┗" if i == len(links) - 1 else "┠"
        lines.append(f"{prefix}<b>{label}:</b> <a href=\"{link}\">Click Here</a>")
    return "\n".join(lines)
