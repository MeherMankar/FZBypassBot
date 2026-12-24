"""
Local Cloudflare Turnstile solver — wraps cfsolve (Rust binary).

cfsolve is an open-source, locally-runnable Turnstile solver written in Rust.
It performs a full reverse-engineered HTTP solve (proof-of-work + fingerprint)
without a browser or any paid external API.

GitHub: https://github.com/chris124567/cfsolve
License: MIT

Setup
------
1. Build cfsolve from source (requires Rust + CMake + libclang):
      git clone https://github.com/chris124567/cfsolve
      cd cfsolve
      cargo build --release --bin challenge

2. Set CFSOLVE_BIN in config.env to the full path of the compiled binary:
      CFSOLVE_BIN=/path/to/cfsolve/target/release/challenge

3. Set CFSOLVE_PROFILE to the browser profile JSON (included in the repo):
      CFSOLVE_PROFILE=/path/to/cfsolve/profiles/safari-26-ios.json

If CFSOLVE_BIN is not set, solve_turnstile_local() raises DDLException
immediately with a clear message.

Usage
------
    from VexoraBypassBot.core.networking.turnstile_solver import solve_turnstile_local

    token = await solve_turnstile_local(
        sitekey="0x4AAAAAAAxxxxxxx",
        page_url="https://new3.drivehub.dad/file/8578030",
        proxy="http://user:pass@host:port",  # optional
    )
"""
from __future__ import annotations

import asyncio
import os
import re
import tempfile
from typing import Optional

from VexoraBypassBot.core.exceptions import DDLException


def _get_cfsolve_bin() -> str:
    """Return the cfsolve binary path, or raise DDLException if not configured."""
    bin_path = os.environ.get("CFSOLVE_BIN", "").strip()
    if not bin_path:
        # Also check config.py
        try:
            from VexoraBypassBot import Config
            bin_path = getattr(Config, "CFSOLVE_BIN", "") or ""
        except Exception:
            pass
    if not bin_path or not os.path.isfile(bin_path):
        raise DDLException(
            "TurnstileSolver: CFSOLVE_BIN is not configured or the binary does not exist. "
            "Build cfsolve from https://github.com/chris124567/cfsolve and set "
            "CFSOLVE_BIN=/path/to/cfsolve/target/release/challenge in config.env."
        )
    return bin_path


def _get_cfsolve_profile() -> str:
    """Return the browser profile JSON path."""
    profile = os.environ.get("CFSOLVE_PROFILE", "").strip()
    if not profile:
        try:
            from VexoraBypassBot import Config
            profile = getattr(Config, "CFSOLVE_PROFILE", "") or ""
        except Exception:
            pass
    if not profile:
        # Try to find a default profile next to the binary
        try:
            bin_path = os.environ.get("CFSOLVE_BIN", "")
            if bin_path:
                # Walk up to find profiles/ directory
                parent = os.path.dirname(os.path.dirname(bin_path))
                candidate = os.path.join(parent, "profiles", "safari-26-ios.json")
                if os.path.isfile(candidate):
                    return candidate
        except Exception:
            pass
        raise DDLException(
            "TurnstileSolver: CFSOLVE_PROFILE is not configured. "
            "Set CFSOLVE_PROFILE=/path/to/cfsolve/profiles/safari-26-ios.json in config.env."
        )
    if not os.path.isfile(profile):
        raise DDLException(
            f"TurnstileSolver: CFSOLVE_PROFILE file does not exist: {profile}"
        )
    return profile


async def solve_turnstile_local(
    sitekey: str,
    page_url: str,
    proxy: Optional[str] = None,
    timeout: float = 60.0,
) -> str:
    """
    Solve a Cloudflare Turnstile widget using cfsolve (local Rust binary).
    No browser, no paid API — runs entirely on the local machine.

    Args:
        sitekey:  The widget's data-sitekey value (e.g. "0x4AAAAAAAxxxxxxx")
        page_url: The URL of the page containing the widget
        proxy:    Optional proxy URL ("http://user:pass@host:port")
        timeout:  Max seconds to wait for the solve (default 60s)

    Returns:
        A valid Turnstile token string (cf-turnstile-response)

    Raises:
        DDLException on failure or if cfsolve is not configured
    """
    bin_path = _get_cfsolve_bin()
    profile = _get_cfsolve_profile()

    # cfsolve needs an empty work directory for debug output
    with tempfile.TemporaryDirectory() as work_dir:
        cmd = [
            bin_path,
            "--page", page_url,
            work_dir,
            "--solve",
            "--fingerprint", profile,
            "--sitekey", sitekey,
            "--blank-page",
        ]
        if proxy:
            cmd += ["--proxy", proxy]

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(), timeout=timeout
                )
            except asyncio.TimeoutError as e:
                proc.kill()
                await proc.communicate()
                raise DDLException(
                    f"TurnstileSolver: cfsolve timed out after {timeout}s"
                ) from e

            stdout_text = stdout.decode("utf-8", errors="replace").strip()
            stderr_text = stderr.decode("utf-8", errors="replace").strip()

            if proc.returncode != 0:
                raise DDLException(
                    f"TurnstileSolver: cfsolve exited with code {proc.returncode} — "
                    f"stderr: {stderr_text[:300]}"
                )

            # cfsolve prints the token to stdout (one line)
            token = stdout_text.splitlines()[-1].strip() if stdout_text else ""

            # Validate — Turnstile tokens start with 0. and are ~1000+ chars
            if not token or not re.match(r"^0\.[A-Za-z0-9_\-]{20,}", token):
                raise DDLException(
                    f"TurnstileSolver: cfsolve output does not look like a token: "
                    f"{token[:100]!r} — stderr: {stderr_text[:200]}"
                )

            return token

        except DDLException:
            raise
        except Exception as e:
            raise DDLException(
                f"TurnstileSolver: failed to run cfsolve — {type(e).__name__}: {e}"
            ) from e
