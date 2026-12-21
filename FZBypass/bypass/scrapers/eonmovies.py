"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    BeautifulSoup,
    DDLException,
    NetworkError,
    _SHORT_TIMEOUT,
    _re,
    http,
    urlparse,
)

async def eonmovies(url: str) -> str:
    """
    new4.eonmovies.click bypass — handles both /dl/ and /links/ pages.

    /dl/<id> endpoint flow (confirmed Oct 2026):
      • 302 → /links/<alias>       → own mirror-list page (scraped below)
      • 302 → azonahub.biz/file/…  → DDL hoster (checker recurses)
      • 302 → dtflix.ink/share/…   → dotflix-compatible (checker recurses)
      • 302 → other external URL   → checker recurses

    /links/<alias> page flow:
      • Custom mirror-list page showing multiple <a href="/dl/<id>"> buttons
      • Each button goes back through /dl/ to an external hoster
      • Scrape all /dl/ hrefs, follow each until a non-/links/ URL is found

    Both paths ultimately hand off to direct_link_checker via a returned URL.
    """
    _BASE = "https://new4.eonmovies.click"
    _UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
    )

    def _resolve(loc: str) -> str:
        """Make a relative Location header absolute."""
        if loc.startswith("/"):
            return f"{_BASE}{loc}"
        if not loc.startswith("http"):
            return f"{_BASE}/{loc}"
        return loc

    async def _follow_dl(dl_url: str) -> str | None:
        """
        Follow a single /dl/<id> redirect one hop.
        Returns the resolved Location URL, or None on error.
        """
        try:
            r = await http.get(
                dl_url,
                headers={"User-Agent": _UA},
                follow_redirects=False,
                timeout=_SHORT_TIMEOUT,
            )
        except NetworkError:
            return None
        if r.status_code not in (301, 302, 303, 307, 308):
            return None
        loc = r.headers.get("location", "")
        return _resolve(loc) if loc else None

    parsed = urlparse(url)
    path = parsed.path.rstrip("/")

    # ── /links/<alias> page: scrape mirror buttons, try each dl ──────────────
    if "/links/" in path:
        try:
            r_page = await http.get(
                url,
                headers={"User-Agent": _UA},
                timeout=_SHORT_TIMEOUT,
            )
            r_page.raise_for_status()
        except NetworkError as e:
            raise DDLException(f"eonmovies: {type(e).__name__}") from e

        soup = BeautifulSoup(r_page.text, "html.parser")
        dl_hrefs = [
            _resolve(a["href"])
            for a in soup.find_all("a", href=_re.compile(r"^/dl/"))
            if a.get("href")
        ]
        if not dl_hrefs:
            raise DDLException("eonmovies: no /dl/ mirror links found on /links/ page")

        # Try each mirror in order; return first non-/links/ resolved URL
        errors: list[str] = []
        for dl_url in dl_hrefs:
            resolved = await _follow_dl(dl_url)
            if resolved and "/links/" not in resolved:
                return resolved
            elif resolved:
                errors.append(f"{dl_url} → loops back to /links/")
            else:
                errors.append(f"{dl_url} → no redirect")

        raise DDLException(
            f"eonmovies: all {len(dl_hrefs)} mirrors failed or looped — "
            + "; ".join(errors[:3])
        )

    # ── /dl/<id>: follow single redirect ─────────────────────────────────────
    resolved = await _follow_dl(url)
    if not resolved:
        try:
            # Re-fetch to get proper error message
            r2 = await http.get(url, headers={"User-Agent": _UA},
                                follow_redirects=False, timeout=_SHORT_TIMEOUT)
            raise DDLException(f"eonmovies: expected redirect, got {r2.status_code}")
        except NetworkError as e:
            raise DDLException(f"eonmovies: {type(e).__name__}") from e

    return resolved
