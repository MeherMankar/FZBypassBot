"""Provider resolver extracted from the legacy module."""
from __future__ import annotations

from .._ddl_runtime import (
    BeautifulSoup,
    DDLException,
    NetworkError,
    _json,
    _re,
    asleep,
    cf,
    urljoin,
    urlparse,
)

async def just2earn(url: str) -> str:
    """Resolve a Just2Earn AdLinkFly-style go-link form when accessible."""
    parsed = urlparse(url)
    base = f"{parsed.scheme}://{parsed.netloc}"
    try:
        page = await cf.get(url, timeout=30)
    except NetworkError as e:
        raise DDLException(f"Just2Earn: page request failed — {type(e).__name__}") from e

    soup = BeautifulSoup(page.text, "html.parser")
    form = soup.select_one("form#go-link")
    if form is None:
        form = next(
            (
                candidate
                for candidate in soup.find_all("form")
                if "/links/go" in (candidate.get("action") or "")
            ),
            None,
        )
    if form is None:
        if page.status_code in (403, 503) or "Just a moment" in page.text:
            raise DDLException("Just2Earn: Cloudflare challenge blocks the page")
        raise DDLException("Just2Earn: go-link form not found")

    fields = {
        item.get("name"): item.get("value", "")
        for item in form.select("input[name]")
    }
    if not fields:
        raise DDLException("Just2Earn: go-link form has no submission fields")

    action = urljoin(page.url, form.get("action") or "/links/go")
    counter_match = _re.search(
        r'"counter_value"\s*:\s*(\d+)|counter_value["\s:=]+(\d+)',
        page.text,
    )
    counter = int(next(value for value in counter_match.groups() if value)) if counter_match else 0
    if counter:
        await asleep(counter + 1)

    try:
        response = await cf.post(
            action,
            data=fields,
            headers={
                "Referer": page.url,
                "Origin": base,
                "X-Requested-With": "XMLHttpRequest",
                "Accept": "application/json, text/javascript, */*; q=0.01",
            },
            timeout=30,
        )
    except NetworkError as e:
        raise DDLException(f"Just2Earn: go-link submission failed — {type(e).__name__}") from e

    try:
        data = _json.loads(response.content)
    except _json.JSONDecodeError as e:
        raise DDLException("Just2Earn: invalid go-link response") from e
    destination = data.get("url")
    if not destination or not isinstance(destination, str):
        raise DDLException(
            f"Just2Earn: {data.get('message', 'destination missing from response')}"
        )
    return destination
