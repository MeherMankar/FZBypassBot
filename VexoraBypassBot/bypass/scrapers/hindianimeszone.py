"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._scrape_runtime import (
    BeautifulSoup,
    Config,
    DDLException,
    asyncio,
    urlparse,
)

async def hindianimeszone(url: str) -> str:
    """Solve the download page's Turnstile gate and list its server mirrors."""
    from html import escape
    from requests import Session

    if not Config.PEAK_API_KEY:
        raise DDLException(
            "HindiAnimesZone: PEAK_API_KEY is required for Turnstile solving"
        )

    def _format_options(soup: BeautifulSoup) -> str | None:
        title = (
            soup.select_one(".download-title, h1, h2")
            or soup.title
        )
        title_text = title.get_text(" ", strip=True) if title else "Download options"

        quality_cards = soup.select(".quality-card")
        groups: list[tuple[str, list[tuple[str, str]]]] = []
        seen: set[str] = set()
        for card in quality_cards:
            quality_title = card.select_one(".quality-title")
            quality = (
                quality_title.get_text(" ", strip=True)
                if quality_title
                else "Download"
            )
            mirrors: list[tuple[str, str]] = []
            for anchor in card.select("a.server-btn[href]"):
                href = anchor["href"].strip()
                if href.startswith(("http://", "https://")) and href not in seen:
                    seen.add(href)
                    label = anchor.get("data-label") or anchor.get_text(
                        " ", strip=True
                    )
                    mirrors.append(
                        (label or urlparse(href).hostname or "Mirror", href)
                    )
            if mirrors:
                groups.append((quality, mirrors))

        if not groups:
            mirrors = []
            for anchor in soup.select("a.server-btn[href]"):
                href = anchor["href"].strip()
                if href.startswith(("http://", "https://")) and href not in seen:
                    seen.add(href)
                    label = anchor.get("data-label") or anchor.get_text(
                        " ", strip=True
                    )
                    mirrors.append(
                        (label or urlparse(href).hostname or "Mirror", href)
                    )
            if mirrors:
                groups.append(("Download Links", mirrors))

        if not groups:
            return None

        lines = [f"<b>{escape(title_text)}</b>"]
        for quality, mirrors in groups:
            lines.extend(("", f"<b>Quality: {escape(quality)}</b>"))
            lines.append(
                " | ".join(
                    f'<b><a href="{escape(href, quote=True)}">'
                    f'{escape(label)}</a></b>'
                    for label, href in mirrors
                )
            )
        return "\n".join(lines)

    def _fetch() -> str:
        last_layout = "unknown response"
        for _ in range(3):
            proxy = Config.next_proxy()
            if not proxy:
                raise DDLException(
                    "HindiAnimesZone: a configured proxy is required"
                )
            session = Session()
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
                page = session.get(url, timeout=35)
                page.raise_for_status()
                soup = BeautifulSoup(page.text, "html.parser")
                form = soup.select_one("form#captchaForm")
                widget = soup.select_one(".cf-turnstile[data-sitekey]")
                if not form or not widget:
                    options = _format_options(soup)
                    if options:
                        return options
                    title = soup.title.get_text(" ", strip=True) if soup.title else ""
                    last_layout = (
                        f"title={title!r}, form={bool(form)}, "
                        f"turnstile={bool(widget)}"
                    )
                    continue

                response = session.post(
                    "https://api.peak.fo/solve",
                    headers={"X-API-Key": Config.PEAK_API_KEY},
                    json={
                        "task_type": "turnstiletask",
                        "url": page.url,
                        "sitekey": widget["data-sitekey"],
                        "proxy": proxy,
                    },
                    timeout=90,
                )
                response.raise_for_status()
                solved = response.json()
                token = (solved.get("data") or {}).get("token")
                if not solved.get("success") or not token:
                    raise DDLException(
                        "HindiAnimesZone: Turnstile solve failed — "
                        f"{solved.get('error', 'token missing')}"
                    )

                fields = {
                    field.get("name"): field.get("value", "")
                    for field in form.select("input[name]")
                }
                fields["cf-turnstile-response"] = token
                result = session.post(
                    page.url,
                    data=fields,
                    headers={
                        "Referer": page.url,
                        "Origin": (
                            f"{urlparse(page.url).scheme}://"
                            f"{urlparse(page.url).netloc}"
                        ),
                    },
                    timeout=35,
                )
                result.raise_for_status()
                result_soup = BeautifulSoup(result.text, "html.parser")
                options = _format_options(result_soup)
                if not options:
                    raise DDLException(
                        "HindiAnimesZone: no server mirror links found "
                        "after verification"
                    )
                return options
            except DDLException:
                raise
            except Exception as e:
                raise DDLException(
                    f"HindiAnimesZone: {type(e).__name__}"
                ) from e
            finally:
                session.close()

        raise DDLException(
            f"HindiAnimesZone: Turnstile form not found after 3 attempts "
            f"({last_layout})"
        )

    return await asyncio.to_thread(_fetch)
