"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._dlinks_runtime import (
    BeautifulSoup,
    DDLException,
    NetworkError,
    _DESKTOP_UA,
    _LONG_TIMEOUT,
    _re,
    http,
    urlparse,
)

async def hubcloud(url: str) -> str:
    """
    Two-step HubCloud bypass — httpx for both steps.
    Step 1: GET hubcloud drive page → extract gamerxyt.com URL.
    Step 2: GET gamerxyt endpoint → parse all download buttons.
    """
    ua = _DESKTOP_UA
    parsed_url = urlparse(url)
    source_host = (parsed_url.hostname or "").lower()
    request_url = (
        parsed_url._replace(netloc="hubcloud.ist").geturl()
        if "hubcloud" in source_host.split(".")
        and source_host != "hubcloud.ist"
        else url
    )
    try:
        r1 = await http.get(
            request_url,
            headers={"User-Agent": ua},
            timeout=_LONG_TIMEOUT,
        )
    except NetworkError as e:
        raise DDLException(f"HubCloud: step 1 failed — {type(e).__name__}") from e

    m = _re.search(
        r"""(?:var\s+url|["']url["'])\s*[:=]\s*["'](https?://[^"']+/hubcloud\.php[^"']*)["']""",
        r1.text,
        _re.IGNORECASE,
    )
    if m:
        ajax_url = m.group(1)
    else:
        soup1 = BeautifulSoup(r1.text, "html.parser")
        dl = soup1.find("a", id="download")
        if not dl or not dl.get("href"):
            raise DDLException("HubCloud: could not find download URL in page")
        ajax_url = dl["href"]

    try:
        r2 = await http.get(
            ajax_url,
            headers={"User-Agent": ua, "Referer": "https://hubcloud.ist/"},
            timeout=_LONG_TIMEOUT,
        )
    except NetworkError as e:
        raise DDLException(f"HubCloud: step 2 failed — {type(e).__name__}") from e

    soup2 = BeautifulSoup(r2.text, "html.parser")
    size_el = soup2.find(id="size")
    if size_el and size_el.text.strip() in ("NAN", "NAN "):
        raise DDLException("HubCloud: token expired — retry")

    title = soup2.find("title")
    filename = title.text.strip() if title else "Unknown"
    size_text = size_el.text.strip() if size_el else "Unknown"

    EXCLUDED_HOSTS = {
        "gamerxyt.com", "tinyurl.com", "t.me",
        "snvhost.com", "one.one.one.one", "hdhub4u.ms", "www.google.com",
    }

    def _label(href: str) -> str:
        host = urlparse(href).hostname or ""
        if "pongala" in host or "lenin.buzz" in host:
            return "FSLv2 Server"
        if "r2.cloudflarestorage.com" in host:
            return "FSL Server"
        if "storage.googleapis.com" in host or "googleusercontent.com" in host:
            return "10Gbps Server"
        if "pixeldrain" in host:
            return "Pixeldrain"
        if "fuckingfast.net" in host:
            return "Buzz Server"
        if "gpdl" in host:
            return "Gpdl Server"
        if "hbplay" in host:
            return "Hbplay Server"
        if "instant.busycdn" in host:
            return "Instant DL"
        if "ddl2." in host:
            return "ZipDisk Server"
        return host.replace("www.", "").split(".")[0].capitalize() + " Server"

    seen: set[str] = set()
    links: list[tuple[str, str]] = []
    for a in soup2.find_all("a", href=True):
        href = a["href"].strip()
        if not href.startswith("https://"):
            continue
        host = urlparse(href).hostname or ""
        if not host or host in EXCLUDED_HOSTS or "hubcloud" in host.split("."):
            continue
        # Skip Telegram bot links and watch/online buttons
        if "hubcloud.ist/tg/" in href:
            continue
        # Skip watch/online buttons
        page_text_raw = a.get_text(strip=True).lower()
        if any(kw in page_text_raw for kw in ["watch", "online", "stream", "telegram"]):
            continue
        if href in seen:
            continue
        seen.add(href)
        # Use page label if available, fall back to domain-based label
        page_text = a.get_text(strip=True)
        if page_text and "Download" in page_text:
            m_label = _re.search(r'\[(.+?)\]', page_text)
            if m_label:
                raw_label = m_label.group(1).strip()
                # Normalize known labels
                label_lower = raw_label.lower()
                if "pixel" in label_lower:
                    label = "Pixeldrain"
                elif "fsl" in label_lower or "r2.cloud" in href:
                    label = "FSL Server"
                elif "10gbps" in label_lower or "gpdl" in label_lower:
                    label = "10Gbps Server"
                elif "buzz" in label_lower:
                    label = "Buzz Server"
                else:
                    label = raw_label
            else:
                label = _label(href)
        else:
            label = _label(href)
        links.append((label, href))

    if not links:
        raise DDLException("HubCloud: no download links found")

    lines = [
        f"▸ <b>Title</b> (<a href=\"{url}\">{url}</a>) ➙ <code>{filename}</code>",
        f"",
        f"▸ <b>Size</b> ➙ <code>{size_text}</code>",
        f"",
        f"▸ <b>Download Links</b> ➙",
        f"",
    ]
    for label, link in links:
        lines.append(f"    • <a href=\"{link}\">{label}</a>")
    return "\n".join(lines)
