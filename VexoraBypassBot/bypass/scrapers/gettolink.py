"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._scrape_runtime import (
    BeautifulSoup,
    Config,
    DDLException,
    asyncio,
    sub,
    urlparse,
)

async def gettolink(url: str) -> str:
    """Resolve Get-To's Cloudflare-gated continuation page and list its mirrors."""
    if not Config.PEAK_API_KEY:
        raise DDLException("Get-To: PEAK_API_KEY is required for Cloudflare solving")
    proxy = Config.next_proxy()
    if not proxy:
        raise DDLException("Get-To: a configured proxy is required")

    def _fetch() -> str:
        import cloudscraper_turnstile

        session = cloudscraper_turnstile.create_scraper(
            api_key=Config.PEAK_API_KEY,
            proxy=proxy,
        )
        session.peak_proxy = proxy
        session.proxies.update({"http": proxy, "https": proxy})
        session.headers.update(
            {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/136.0.0.0 Safari/537.36"
                )
            }
        )
        try:
            response = session.get(url, timeout=90)
            response.raise_for_status()
            soup = BeautifulSoup(response.text, "html.parser")
            form = soup.select_one("form#query_form")
            challenge = soup.select_one('a[href*="/cdn-cgi/content"]')
            title_slug = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1]
            if form and challenge:
                downid = form.select_one('input[name="downid"]')
                if downid and downid.get("value"):
                    title_slug = urlparse(downid["value"]).path.rstrip("/").rsplit(
                        "/", 1
                    )[-1]
                session.get(
                    challenge["href"],
                    headers={"Referer": url},
                    timeout=90,
                ).raise_for_status()
                action = form.get("action")
                if not action:
                    raise DDLException("Get-To: continuation form action missing")
                data = {
                    field.get("name"): field.get("value", "")
                    for field in form.select("input[name]")
                }
                response = session.post(
                    action,
                    data=data,
                    headers={"Referer": url},
                    timeout=90,
                )
                response.raise_for_status()

            page = BeautifulSoup(response.text, "html.parser")
            content = (
                page.select_one(".entry-content")
                or page.select_one("article")
                or page.select_one("main")
                or page
            )

            title = sub(r"-\d+$", "", title_slug).replace("-", " ").title()
            links: list[tuple[str, str]] = []
            seen: set[str] = set()
            containers = [content] if content is page else [content, page]
            for container in containers:
                for anchor in container.find_all("a", href=True):
                    href = anchor["href"].strip()
                    host = (urlparse(href).hostname or "").lower()
                    if (
                        href.startswith(("http://", "https://"))
                        and host not in {"get-to.link", "www.get-to.link"}
                        and href not in seen
                    ):
                        seen.add(href)
                        label = anchor.get_text(" ", strip=True) or host
                        links.append((label, href))
                if links:
                    break

            if not links:
                raise DDLException("Get-To: no external download mirrors found")

            lines = [f"<b>🎬 {title}</b>", "", "<b>Download Links</b>"]
            lines.extend(
                f'<a href="{href}">{label}</a>' for label, href in links
            )
            return "\n".join(lines)
        except DDLException:
            raise
        except Exception as e:
            raise DDLException(f"Get-To: {type(e).__name__}") from e

    return await asyncio.to_thread(_fetch)
