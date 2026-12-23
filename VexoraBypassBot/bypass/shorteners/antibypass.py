"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    DDLException,
    _re,
    _to_thread,
    cSession,
)

async def antibypass(url: str) -> str:
    """
    antibypass.koyeb.app / avbypassbot.koyeb.app — MrSagarBots bypass proxy.

    These pages contain: let finalUrl = "https://t.me/..."
    Accessible with Referer: https://vplink.in/
    """
    _UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )

    def _run_sync() -> str:
        for referer in [
            "https://vplink.in/",
            "https://entiredust.in/studyscholorhiipss/top-5-fully-funded-global-enterprise-scholarships-2026/",
        ]:
            try:
                sess = cSession(impersonate="chrome120")
                r = sess.get(url, headers={"User-Agent": _UA, "Referer": referer}, timeout=20)
                if r.status_code == 200:
                    m = _re.search(
                        r'(?:var|let|const)\s+finalUrl\s*=\s*["\x27]([^"\']+)["\x27]',
                        r.text,
                    )
                    if m:
                        return m.group(1)
            except Exception:
                continue
        raise DDLException(
            "antibypass: could not extract finalUrl — must arrive from vplink.in"
        )

    try:
        return await _to_thread(_run_sync)
    except DDLException:
        raise
    except Exception as exc:
        raise DDLException(f"antibypass: {type(exc).__name__} — {exc}") from exc
