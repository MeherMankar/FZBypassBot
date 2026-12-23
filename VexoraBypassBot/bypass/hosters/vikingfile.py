"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    Config,
    DDLException,
    Session,
    _MOBILE_UA,
    _re,
    _to_thread,
)

async def vikingfile(url: str) -> str:
    """Solve VikingFile's Turnstile gate and extract its JSON download link."""
    if not Config.PEAK_API_KEY:
        raise DDLException(
            "VikingFile: PEAK_API_KEY is required for Turnstile solving"
        )
    proxy = Config.next_proxy()
    if not proxy:
        raise DDLException("VikingFile: a configured proxy is required")

    def _run_sync() -> str:
        session = Session()
        session.proxies.update({"http": proxy, "https": proxy})
        session.headers.update({"User-Agent": _MOBILE_UA})
        try:
            page = session.get(url, timeout=30)
            page.raise_for_status()
            sitekey_m = _re.search(
                r"sitekey\s*:\s*['\"]([^'\"]+)['\"]", page.text
            )
            if not sitekey_m:
                raise DDLException("VikingFile: Turnstile sitekey not found")

            solve_url = url if url.endswith("/") else url + "/"
            peak = session.post(
                "https://api.peak.fo/solve",
                headers={"X-API-Key": Config.PEAK_API_KEY},
                json={
                    "task_type": "turnstiletask",
                    "url": solve_url,
                    "sitekey": sitekey_m.group(1),
                    "proxy": proxy,
                },
                timeout=90,
            )
            peak.raise_for_status()
            peak_data = peak.json()
            token = (peak_data.get("data") or {}).get("token")
            if not peak_data.get("success") or not token:
                if peak_data.get("error_code") == "challenge_flagged":
                    from VexoraBypassBot import Config as _Cfg
                    _Cfg.ban_proxy(proxy)
                raise DDLException(
                    f"VikingFile: Peak solve failed — "
                    f"{peak_data.get('error', peak_data)}"
                )

            result = session.post(
                page.url,
                data={"cf-turnstile-response": token},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=30,
            )
            result.raise_for_status()
            data = result.json()
            link = data.get("link")
            if not link:
                raise DDLException(
                    f"VikingFile: download link missing — "
                    f"{data.get('error', data)}"
                )
            return link
        except DDLException:
            raise
        except Exception as e:
            raise DDLException(f"VikingFile: {type(e).__name__} — {e}") from e

    return await _to_thread(_run_sync)
