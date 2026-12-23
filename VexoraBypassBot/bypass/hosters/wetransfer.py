"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    DDLException,
    NetworkError,
    _json,
    cf,
)

async def wetransfer(url: str) -> str:
    """
    WeTransfer direct link extractor.

    Flow:
      1. GET the we.tl / wetransfer.com URL to resolve the final transfer URL
      2. POST /api/v4/transfers/<transfer_id>/download
         with {"security_hash": "<hash>", "intent": "entire_transfer"}
      3. Return direct_link from JSON response
    """
    try:
        # Follow redirects to get the canonical URL with transfer_id + hash
        resp = await cf.get(url)
        final_url = str(resp.url)
    except NetworkError as e:
        raise DDLException(f"wetransfer: {type(e).__name__}") from e

    # Extract transfer_id and security_hash from URL
    # Format: https://wetransfer.com/downloads/<transfer_id>/<security_hash>
    url_parts = final_url.rstrip("/").split("/")
    if len(url_parts) < 2:
        raise DDLException("wetransfer: could not parse transfer URL")

    transfer_id = url_parts[-2]
    security_hash = url_parts[-1]

    try:
        api_resp = await cf.post(
            f"https://wetransfer.com/api/v4/transfers/{transfer_id}/download",
            json={"security_hash": security_hash, "intent": "entire_transfer"},
            headers={"Content-Type": "application/json"},
        )
        data = _json.loads(api_resp.content)
    except NetworkError as e:
        raise DDLException(f"wetransfer: API call failed — {type(e).__name__}") from e

    if "direct_link" in data:
        return data["direct_link"]
    elif "message" in data:
        raise DDLException(f"wetransfer: {data['message']}")
    elif "error" in data:
        raise DDLException(f"wetransfer: {data['error']}")
    raise DDLException("wetransfer: no direct link in API response")
