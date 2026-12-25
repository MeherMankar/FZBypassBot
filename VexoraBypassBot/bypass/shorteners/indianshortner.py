"""
indianshortner.in bypass.

The landing page is JS-only and redirects mobile devices to:
  https://fin.indianshortner.in/<slug>

Which is a standard AdLinkFly /links/go page.

Flow:
  1. Extract slug from the URL
  2. Fetch https://fin.indianshortner.in/<slug> with the correct referer
  3. Submit the go-link form → destination
"""
from __future__ import annotations

from .._ddl_runtime import DDLException, transcript


async def indianshortner(url: str) -> str:
    """Bypass indianshortner.in via fin.indianshortner.in AdLinkFly form."""
    # Extract slug from path
    slug = url.rstrip("/").split("/")[-1]
    if not slug or slug == url:
        raise DDLException("indianshortner: could not extract slug from URL")

    fin_url = f"https://fin.indianshortner.in/{slug}"
    return await transcript(fin_url, "https://fin.indianshortner.in", "https://moddingzone.in/", 5)
