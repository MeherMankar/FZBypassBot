"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._dlinks_runtime import (
    BeautifulSoup,
    DDLException,
    NetworkError,
    _DESKTOP_UA,
    _SHORT_TIMEOUT,
    http,
    urlparse,
)

async def multiup(url: str) -> str:
    """
    MultiUp.io / goflix.sbs mirror-list page resolver.

    Accepts three URL shapes:
      - validate.multiup2.workers.dev/<hash>  (Cloudflare Worker shim → 302 → goflix.sbs)
      - goflix.sbs/en/mirror/<hash>           (direct MultiUp instance)
      - multiup.io/en/mirror/<hash>           (original MultiUp domain)

    Flow:
      1. GET with follow_redirects=True — handles the workers.dev 302 to goflix.sbs.
      2. Parse <a class="host"> tags by their `link` attribute.
      3. Return all mirrors sorted valid → unknown → invalid.
    """
    import re as _re2
    try:
        r = await http.get(
            url,
            follow_redirects=True,
            timeout=_SHORT_TIMEOUT,
            headers={"User-Agent": _DESKTOP_UA},
        )
    except NetworkError as e:
        raise DDLException(f"MultiUp: fetch failed — {type(e).__name__}") from e

    if r.status_code != 200:
        raise DDLException(f"MultiUp: HTTP {r.status_code}")

    soup = BeautifulSoup(r.text, "html.parser")

    # Extract filename and size.
    # The description meta (name="description") has: "Mirror list <filename> (<size>) on ..."
    # Title has: "Mirror list <filename> - Mirror Upload - MultiUp.io" (no size)
    filename, size = "Unknown", "Unknown"
    desc_meta = soup.find("meta", attrs={"name": "description"})
    if desc_meta and desc_meta.get("content"):
        m = _re2.search(r"Mirror list (.+?)\s*\(([^)]+)\)", desc_meta["content"])
        if m:
            filename = m.group(1).strip()
            size = m.group(2).strip()
    if filename == "Unknown":
        # Fallback to title
        title_tag = soup.find("title")
        if title_tag:
            m = _re2.search(r"Mirror list (.+?)(?:\s*-\s*Mirror|\s*\()", title_tag.text)
            if m:
                filename = m.group(1).strip()

    # Collect all mirror links from <a class="host"> tags
    links: list[tuple[str, str, str]] = []  # (nameHost, href, validity)
    for a in soup.find_all("a", class_="host"):
        href = (a.get("link") or a.get("href") or "").strip()
        if not href.startswith("http"):
            continue
        name = (a.get("namehost") or a.get("nameHost") or
                urlparse(href).hostname or "Mirror")
        validity = a.get("validity", "unknown")
        links.append((name, href, validity))

    if not links:
        raise DDLException("MultiUp: no mirror links found on page")

    # Sort: valid first, then unknown, then invalid
    _order = {"valid": 0, "unknown": 1, "invalid": 2}
    links.sort(key=lambda x: _order.get(x[2], 1))

    source_url = str(r.url)
    lines = [
        f"<b>Name:</b> <code>{filename}</code>",
        f"<b>Size:</b> <code>{size}</code>",
        f"<b>Source:</b> <a href=\"{source_url}\">MultiUp Mirror Page</a>",
        "",
        "<b>Mirrors:</b>",
    ]
    for name, href, validity in links:
        badge = "✅" if validity == "valid" else ("❓" if validity == "unknown" else "❌")
        lines.append(f"  {badge} <b>{name}</b> — <a href=\"{href}\">Download</a>")

    return "\n".join(lines)
