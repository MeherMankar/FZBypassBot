"""
Adf.ly network — XOR-cipher bypass.

Domains: adf.ly, j.gs, q.gs, ay.gy, zo.ee, and 30+ mirror domains.

Flow: GET page → extract ysmm JS variable → XOR decrypt → base64 decode → final URL.
"""
from __future__ import annotations
import base64
import re
from urllib.parse import unquote

from .._ddl_runtime import DDLException, NetworkError, _SHORT_TIMEOUT, http


def _decrypt_ysmm(code: str) -> str:
    """Decrypt adfly ysmm variable via XOR cipher."""
    a, b = "", ""
    for i in range(len(code)):
        if i % 2 == 0:
            a += code[i]
        else:
            b = code[i] + b
    key = list(a + b)
    i = 0
    while i < len(key):
        if key[i].isdigit():
            for j in range(i + 1, len(key)):
                if key[j].isdigit():
                    u = int(key[i]) ^ int(key[j])
                    if u < 10:
                        key[i] = str(u)
                    i = j
                    break
        i += 1
    decrypted = base64.b64decode("".join(key))[16:-16].decode("utf-8")
    return decrypted


_ADFLY_DOMAINS = {
    "adf.ly", "j.gs", "q.gs", "ay.gy", "zo.ee", "microify.com",
    "tinyium.com", "pintient.com", "atominik.com", "bluenik.com",
    "atomcurve.com", "picocurl.com", "brisktopia.com", "rapidtory.com",
    "swiftation.com", "zipteria.com", "fasttory.com", "sprysphere.com",
    "bullads.net", "clearload.bid",
}


async def adfly(url: str) -> str:
    """Bypass adf.ly and its mirror network via XOR ysmm decryption."""
    _UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
    )
    try:
        resp = await http.get(url, headers={"User-Agent": _UA}, timeout=_SHORT_TIMEOUT)
    except NetworkError as e:
        raise DDLException(f"adfly: {type(e).__name__}") from e

    html = resp.text or ""

    m = re.search(r"ysmm\s*=\s*['\"]([^'\"]+)['\"]", html)
    if not m:
        # Already redirected away from adfly domain
        final = str(getattr(resp, "url", url))
        if not any(d in final for d in _ADFLY_DOMAINS):
            return final
        raise DDLException("adfly: ysmm variable not found in page")

    try:
        decrypted = _decrypt_ysmm(m.group(1))
    except Exception as e:
        raise DDLException(f"adfly: XOR decrypt failed — {e}") from e

    if "go.php?u=" in decrypted:
        u_param = re.sub(r".*?u=", "", decrypted)
        return base64.b64decode(u_param).decode("utf-8")
    if "&dest=" in decrypted:
        return unquote(re.sub(r".*?dest=", "", decrypted))
    return decrypted
