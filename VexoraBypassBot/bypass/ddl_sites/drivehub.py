"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    Config,
    DDLException,
    Session,
    _MOBILE_UA,
    _re,
    _to_thread,
    urlparse,
)

async def drivehub(url: str) -> str:
    """Solve DriveHub's Turnstile gate and resolve its secure mirror link."""
    if not Config.PEAK_API_KEY:
        raise DDLException("DriveHub: PEAK_API_KEY is required for Turnstile solving")
    proxy = Config.next_proxy()
    if not proxy:
        raise DDLException("DriveHub: a configured proxy is required")

    def _run_sync() -> str:
        session = Session()
        session.proxies.update({"http": proxy, "https": proxy})
        session.headers.update({"User-Agent": _MOBILE_UA})
        try:
            page = session.get(url, timeout=30)
            page.raise_for_status()
            sitekey_m = _re.search(r'data-sitekey="([^"]+)"', page.text)
            page_token_m = _re.search(r"const pageToken = '([^']+)'", page.text)
            if not sitekey_m or not page_token_m:
                raise DDLException("DriveHub: Turnstile parameters not found")

            peak = session.post(
                "https://api.peak.fo/solve",
                headers={"X-API-Key": Config.PEAK_API_KEY},
                json={
                    "task_type": "turnstiletask",
                    "url": page.url,
                    "sitekey": sitekey_m.group(1),
                    "proxy": proxy,
                },
                timeout=90,
            )
            peak.raise_for_status()
            peak_data = peak.json()
            token = (peak_data.get("data") or {}).get("token")
            if not peak_data.get("success") or not token:
                # If the proxy IP was flagged by Turnstile, evict it so the
                # next request gets a different proxy from the pool.
                if peak_data.get("error_code") == "challenge_flagged":
                    from VexoraBypassBot import Config as _Cfg
                    _Cfg.ban_proxy(proxy)
                raise DDLException(
                    f"DriveHub: Peak solve failed — "
                    f"{peak_data.get('error', peak_data)}"
                )

            verify = session.post(
                f"{urlparse(page.url).scheme}://{urlparse(page.url).netloc}/ajax.php?ajax=verify-captcha",
                json={
                    "token": token,
                    "id": urlparse(page.url).path.rstrip("/").split("/")[-1],
                    "pt": page_token_m.group(1),
                },
                headers={"Content-Type": "application/json"},
                timeout=30,
            )
            verify.raise_for_status()
            verified = verify.json()
            if not verified.get("success") or not verified.get("secure_token"):
                raise DDLException(
                    f"DriveHub: captcha verification failed — "
                    f"{verified.get('message', verified)}"
                )

            secure_token = verified["secure_token"]
            targets = _re.findall(r'data-target="([^"]+)"', verified.get("html", ""))
            for target in ["instant", "r2", "gdrive", "hubcloud", *targets]:
                response = session.post(
                    page.url,
                    data={
                        "ajax_secure_action": "resolve_mirror",
                        "secure_token": secure_token,
                        "target": target,
                    },
                    headers={"X-Requested-With": "XMLHttpRequest"},
                    timeout=30,
                )
                if response.ok:
                    resolved = response.json()
                    if resolved.get("url"):
                        return resolved["url"]

            raise DDLException("DriveHub: no secure mirror URL returned")
        except DDLException:
            raise
        except Exception as e:
            raise DDLException(f"DriveHub: {type(e).__name__}") from e

    return await _to_thread(_run_sync)
