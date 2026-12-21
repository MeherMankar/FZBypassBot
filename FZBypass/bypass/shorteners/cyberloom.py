"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    BeautifulSoup,
    DDLException,
    Session,
    _MOBILE_UA,
    _to_thread,
    urlparse,
)

async def cyberloom(url: str) -> str:
    """Follow CyberLoom's redirect and extract the signed MessyCloud link."""
    def _run_sync() -> str:
        session = Session()
        session.headers["User-Agent"] = _MOBILE_UA
        try:
            response = session.get(url, timeout=30, allow_redirects=True)
            response.raise_for_status()
            for _ in range(5):
                soup = BeautifulSoup(response.text, "html.parser")
                for anchor in soup.find_all("a", href=True):
                    href = anchor["href"].strip()
                    host = (urlparse(href).hostname or "").lower()
                    if (
                        href.startswith(("http://", "https://"))
                        and host not in {
                            "messycloud.ink",
                            "www.messycloud.ink",
                            "cyberloom.best",
                            "www.cyberloom.best",
                        }
                        and not href.rstrip("/").endswith(("/out", "/go"))
                    ):
                        return href
                next_link = soup.select_one("a#cta[href], a[href*='/out?']")
                if not next_link:
                    break
                response = session.get(
                    next_link["href"], headers={"Referer": response.url},
                    timeout=30, allow_redirects=True,
                )
                response.raise_for_status()
            raise DDLException("CyberLoom: signed download link not found")
        except DDLException:
            raise
        except Exception as e:
            raise DDLException(f"CyberLoom: {type(e).__name__}") from e

    return await _to_thread(_run_sync)
