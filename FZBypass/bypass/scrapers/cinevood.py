"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._scrape_runtime import (
    BeautifulSoup,
    DDLException,
)

async def cinevood(url: str) -> str:
    """Uses cloudscraper — cinevood has Cloudflare protection."""
    import cloudscraper as _cs
    import asyncio as _asyncio

    def _fetch() -> str:
        sess = _cs.create_scraper(
            browser={"browser": "chrome", "platform": "windows", "mobile": False}
        )
        r = sess.get(url, timeout=20)
        if r.status_code != 200:
            raise DDLException(f"Cinevood: HTTP {r.status_code}")
        return r.text

    try:
        html = await _asyncio.to_thread(_fetch)
    except DDLException:
        raise
    except Exception as e:
        raise DDLException(f"Cinevood: {type(e).__name__}") from e

    soup = BeautifulSoup(html, "html.parser")
    titles = soup.select("h6")
    post_title = soup.title.string.strip() if soup.title else "Unknown"

    links_by_title: dict[str, list[str]] = {}
    for title_el in titles:
        title_text = title_el.text.strip()
        _map = {
            "gdtot":    ("GDToT",    "gdtot"),
            "multiup":  ("MultiUp",  "multiup"),
            "filepress":("FilePress","filepress"),
            "gdflix":   ("GDFlix",   "gdflix"),
            "kolop":    ("Kolop",    "kolop"),
            "zipylink": ("ZipyLink", "zipylink"),
        }
        found: list[str] = []
        for key, (label, substr) in _map.items():
            a = title_el.find_next("a", href=lambda h, s=substr: h and s in h.lower())
            if a:
                found.append(
                    f'<a href="{a["href"]}" style="text-decoration:none;"><b>{label}</b></a>'
                )
        if found:
            links_by_title[title_text] = found

    prsd = f"<b>🔖 Title:</b> {post_title}\n"
    for title_text, links in links_by_title.items():
        prsd += f"\n┏<b>🏷️ Name:</b> <code>{title_text}</code>\n"
        prsd += "┗<b>🔗 Links:</b> " + " | ".join(links) + "\n"
    return prsd
