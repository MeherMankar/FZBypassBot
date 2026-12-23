"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._dlinks_runtime import (
    BeautifulSoup,
    Config,
    DDLException,
    LOGGER,
    Session,
    _DESKTOP_UA,
    asyncio,
    findall,
    get_dl,
    urlparse,
)

from ..ddl_sites.hubcloud import hubcloud

async def drivescript(url: str, crypt: str, dtype: str) -> str:
    """
    HubDrive: now chains directly to hubcloud() — no crypt needed.
    KatDrive / DriveFire: uses synchronous requests.Session in
    asyncio.to_thread() — these sites require cookie-jar session
    management that aiohttp/httpx don't neatly replicate for this flow.
    """
    # ── HubDrive ──────────────────────────────────────────────────────────────
    if dtype == "HubDrive":
        def _sync_hubdrive() -> tuple[str, str, str | None]:
            rs = Session()
            rs.headers["User-Agent"] = _DESKTOP_UA
            resp = rs.get(url, timeout=20)
            soup = BeautifulSoup(resp.text, "html.parser")
            h6 = soup.find("h6", class_="font-weight-bold")
            title = h6.text.strip() if h6 else (
                soup.title.string.replace("HubDrive | ", "").strip()
                if soup.title else "Unknown"
            )
            tds = soup.select("td")
            size = tds[1].text.strip() if len(tds) > 1 else "Unknown"
            hc_tag = soup.find("a", href=lambda h: h and "hubcloud" in h)
            hc_href = hc_tag["href"] if hc_tag else None
            return title, size, hc_href

        try:
            title, size, hc_href = await asyncio.to_thread(_sync_hubdrive)
        except Exception as e:
            raise DDLException(f"HubDrive: fetch failed — {type(e).__name__}") from e

        if hc_href:
            try:
                return await hubcloud(hc_href)
            except DDLException:
                pass  # fall through to plain output
        parse_txt = (
            f"┏<b>Name:</b> <code>{title}</code>\n"
            f"┠<b>Size:</b> <code>{size}</code>\n"
            f"┠<b>HubDrive:</b> <a href=\"{url}\">Click Here</a>"
        )
        if hc_href:
            parse_txt += f"\n┗<b>HubCloud:</b> <a href=\"{hc_href}\">Click Here</a>"
        else:
            parse_txt += "\n┗<b>Note:</b> Login required for GDrive link"
        return parse_txt

    # ── KatDrive / DriveFire ──────────────────────────────────────────────────
    def _sync_drivescript() -> str:
        rs = Session()
        rs.headers["User-Agent"] = _DESKTOP_UA
        resp = rs.get(url, timeout=20)
        p_url = urlparse(url)

        titles = findall(r">(.*?)<\/h4>", resp.text)
        sizes = findall(r">(.*?)<\/td>", resp.text)
        title = titles[0] if titles else "Unknown"
        size = sizes[1] if len(sizes) > 1 else (sizes[0] if sizes else "Unknown")

        dlink = ""
        if dtype != "DriveFire":
            try:
                js_q = rs.post(
                    f"{p_url.scheme}://{p_url.hostname}/ajax.php?ajax=direct-download",
                    data={"id": url.split("/")[-1]},
                    headers={"x-requested-with": "XMLHttpRequest"},
                    timeout=15,
                ).json()
                if str(js_q.get("code")) == "200":
                    dlink = f"{p_url.scheme}://{p_url.hostname}{js_q['file']}"
            except Exception as e:
                LOGGER.error(f"drivescript direct-download: {e}")

        if not dlink and crypt:
            rs.get(url, cookies={"crypt": crypt}, timeout=15)
            try:
                js_q = rs.post(
                    f"{p_url.scheme}://{p_url.hostname}/ajax.php?ajax=download",
                    data={"id": url.split("/")[-1]},
                    headers={"x-requested-with": "XMLHttpRequest"},
                    timeout=15,
                ).json()
            except Exception as e:
                raise DDLException(f"{type(e).__name__}") from e
            if str(js_q.get("code")) == "200":
                dlink = f"{p_url.scheme}://{p_url.hostname}{js_q['file']}"

        if not dlink and not crypt:
            raise DDLException(f"{dtype} Crypt Not Provided and Direct Link Generate Failed")
        if not dlink:
            raise DDLException(js_q.get("file", f"{dtype}: failed to generate link"))

        res = rs.get(dlink, timeout=20)
        soup = BeautifulSoup(res.text, "html.parser")
        gd_data = soup.find_all("a", href=True)
        d_link = next(
            (
                anchor["href"].strip()
                for anchor in gd_data
                if anchor["href"].strip().startswith(("http://", "https://"))
                and "drive.google.com" in anchor["href"]
            ),
            None,
        )

        parse_txt = (
            f"┏<b>Name:</b> <code>{title}</code>\n"
            f"┠<b>Size:</b> <code>{size}</code>\n"
            f"┠<b>{dtype}:</b> <a href=\"{url}\">Click Here</a>"
        )
        if d_link and Config.DIRECT_INDEX:
            parse_txt += f"\n┠<b>Temp Index:</b> <a href='{get_dl(d_link)}'>Click Here</a>"
        if d_link:
            parse_txt += f"\n┗<b>GDrive:</b> <a href='{d_link}'>Click Here</a>"
        else:
            parse_txt += "\n┗<b>Note:</b> GDrive link not found on page"
        return parse_txt

    try:
        return await asyncio.to_thread(_sync_drivescript)
    except DDLException:
        raise
    except Exception as e:
        raise DDLException(f"{dtype}: {type(e).__name__}: {e}") from e
