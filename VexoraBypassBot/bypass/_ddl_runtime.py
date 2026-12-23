"""
Bypass resolver functions — shortener / direct-link extraction.

HTTP architecture
-----------------
  http  (httpx)       — primary async client for all normal requests
  cf    (cfscrape)    — Cloudflare-compatible client; used only where
                        cloudscraper/JS-challenge behaviour is genuinely
                        needed, always called via asyncio.to_thread
  curl_cffi cSession  — retained for ouo.press (Chrome TLS fingerprint
                        required; neither httpx nor cfscrape replicates it)

Every network call has a bounded timeout.
No aiohttp ClientSession is created here any more.
"""

from __future__ import annotations

import json as _json

import re as _re

from asyncio import sleep as asleep

from asyncio import to_thread as _to_thread

from html import unescape as _html_unescape

from urllib.parse import parse_qs, quote, urljoin, urlparse

import httpx

from bs4 import BeautifulSoup

from curl_cffi.requests import Session as cSession

from requests import Session

from VexoraBypassBot import Config

from VexoraBypassBot.bypass.recaptcha import recaptchaV3

from VexoraBypassBot.core.exceptions import DDLException, ResolverStepError

from VexoraBypassBot.core.networking import cf, http, ts

from VexoraBypassBot.core.networking.client import DEFAULT_TIMEOUT

from VexoraBypassBot.core.networking.exceptions import NetworkError

_SHORT_TIMEOUT = httpx.Timeout(connect=10.0, read=20.0, write=15.0, pool=10.0)

_MOBILE_UA = (
    "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
)

_TRANSIENT_PHRASES = (
    "TimeoutException", "ConnectError", "ReadError", "RemoteProtocol",
    "ConnectionError", "ReadTimeout", "ConnectTimeout", "NetworkError",
)

async def _retry(coro_fn, *args, attempts: int = 2, **kwargs):
    """
    Retry an async bypass call up to `attempts` times on transient network
    errors.  A DDLException whose message contains one of _TRANSIENT_PHRASES
    is considered transient and eligible for a retry.  Any other DDLException
    (logic error, page structure change, CAPTCHA, …) is re-raised immediately.
    """
    last_exc: Exception | None = None
    for attempt in range(attempts):
        try:
            return await coro_fn(*args, **kwargs)
        except DDLException as e:
            msg = str(e)
            if any(p in msg for p in _TRANSIENT_PHRASES):
                last_exc = e
                if attempt < attempts - 1:
                    await asleep(1.5)
                continue
            raise  # non-transient — don't retry
    raise last_exc

async def transcript(url: str, DOMAIN: str, ref: str, sltime: float) -> str:
    """
    Generic countdown-shortener bypass using httpx.
    Used by ~40 different shortener patterns in checker.py.
    """
    code = url.rstrip("/").split("/")[-1]
    ua = _MOBILE_UA
    try:
        r = await http.get(
            f"{DOMAIN}/{code}",
            headers={"Referer": ref, "User-Agent": ua},
            timeout=_SHORT_TIMEOUT,
        )
    except NetworkError as e:
        raise DDLException(f"transcript: GET failed — {type(e).__name__}") from e

    soup = BeautifulSoup(r.text, "html.parser")
    title_tag = soup.find("title")
    if title_tag and title_tag.text == "Just a moment...":
        return "Unable To Bypass Due To Cloudflare Protected"

    data = {
        inp.get("name"): inp.get("value")
        for inp in soup.find_all("input")
        if inp.get("name") and inp.get("value")
    }
    # Preserve cookies from the GET for the POST
    jar: dict[str, str] = {}
    for ch in (r.headers.get("set-cookie") or "").split("\n"):
        kv = ch.split(";")[0].strip()
        if "=" in kv:
            k, v = kv.split("=", 1)
            jar[k.strip()] = v.strip()

    await asleep(sltime)
    try:
        resp = await http.post(
            f"{DOMAIN}/links/go",
            data=data,
            headers={
                "Referer": f"{DOMAIN}/{code}",
                "X-Requested-With": "XMLHttpRequest",
                "User-Agent": ua,
            },
            cookies=jar or None,
            timeout=_SHORT_TIMEOUT,
        )
    except NetworkError as e:
        raise DDLException(f"transcript: POST failed — {type(e).__name__}") from e

    ct = resp.headers.get("content-type", "")
    if "application/json" in ct:
        result = _json.loads(resp.content)
        if "url" in result:
            return result["url"]
    raise DDLException("transcript: no URL in response")

_PARTNER_CHAIN_SHORTENER_HOSTS = {"arolinks.com", "vplink.in", "vplinks.in"}

def _is_partner_chain_shortener_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    return host in _PARTNER_CHAIN_SHORTENER_HOSTS

def _is_manual_partner_ad_gate(html_text: str) -> bool:
    page_text = " ".join(BeautifulSoup(html_text, "html.parser").stripped_strings)
    normalized = " ".join(page_text.casefold().split())
    requires_ad_click = any(
        phrase in normalized
        for phrase in (
            "click any image",
            "click image",
            "click on the ads",
            "click the ads",
            "click ads",
        )
    )
    requires_return = any(
        phrase in normalized
        for phrase in ("come back", "return to this page", "back to this page")
    )
    return requires_ad_click and requires_return

def _extract_vplink_partner_url(html_text: str, page_url: str) -> str | None:
    def _external_url(raw_url: str) -> str | None:
        raw_url = _html_unescape(raw_url.strip()).replace("\\/", "/")
        if raw_url.startswith("//"):
            raw_url = f"https:{raw_url}"

        candidate = urljoin(page_url, raw_url)
        parsed = urlparse(candidate)
        host = (parsed.hostname or "").lower().rstrip(".")
        if parsed.scheme not in {"http", "https"} or not host:
            return None
        if host.removeprefix("www.") in _PARTNER_CHAIN_SHORTENER_HOSTS:
            return None
        return candidate

    soup = BeautifulSoup(html_text, "html.parser")
    anchors: list[tuple[int, str]] = []
    for anchor in soup.find_all("a", href=True):
        candidate = _external_url(anchor["href"])
        if candidate:
            query = parse_qs(urlparse(candidate).query)
            label = anchor.get_text(" ", strip=True).casefold()
            priority = 0 if "insurancesstudy" in query else 1 if label == "click here" else 2
            anchors.append((priority, candidate))
    if anchors:
        return min(anchors, key=lambda item: item[0])[1]

    for raw_url in _re.findall(
        r"""(?:window|document)\.location(?:\.href)?\s*=\s*["']([^"']+)["']""",
        html_text,
    ):
        candidate = _external_url(raw_url)
        if candidate:
            return candidate
    return None

__all__ = [

    'BeautifulSoup',

    'Config',

    'DDLException',

    'DEFAULT_TIMEOUT',

    'NetworkError',

    'ResolverStepError',

    'Session',

    '_MOBILE_UA',

    '_PARTNER_CHAIN_SHORTENER_HOSTS',

    '_SHORT_TIMEOUT',

    '_TRANSIENT_PHRASES',

    '_extract_vplink_partner_url',

    '_html_unescape',

    '_is_manual_partner_ad_gate',

    '_is_partner_chain_shortener_url',

    '_json',

    '_re',

    '_retry',

    '_to_thread',

    'asleep',

    'cSession',

    'cf',

    'http',

    'httpx',

    'parse_qs',

    'quote',

    'recaptchaV3',

    'transcript',

    'ts',

    'urljoin',

    'urlparse',

]
