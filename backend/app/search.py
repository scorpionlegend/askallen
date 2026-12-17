from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlparse

import httpx


class SearchError(RuntimeError):
    """Raised when the upstream web search fails."""


class SearchTimeoutError(SearchError):
    """Raised when the upstream web search times out."""


@dataclass(frozen=True, slots=True)
class WebSearchResult:
    title: str
    url: str
    snippet: str


async def search_web(
    query: str,
    *,
    provider: str,
    api_key: str,
    limit: int,
    timeout_seconds: float,
    client: httpx.AsyncClient,
) -> list[WebSearchResult]:
    timeout = httpx.Timeout(
        timeout_seconds, connect=min(5.0, timeout_seconds)
    )

    try:
        if provider == "brave":
            raw_results = await _search_brave(
                client, query, api_key, limit, timeout
            )
        elif provider == "serper":
            raw_results = await _search_serper(
                client, query, api_key, limit, timeout
            )
        else:
            raise SearchError(f"Unsupported search provider: {provider}.")
    except httpx.TimeoutException as exc:
        raise SearchTimeoutError("The web search timed out.") from exc
    except httpx.HTTPError as exc:
        raise SearchError("The web search request failed.") from exc

    return _normalize_results(raw_results, limit)


async def _search_brave(
    client: httpx.AsyncClient,
    query: str,
    api_key: str,
    limit: int,
    timeout: httpx.Timeout,
) -> list[tuple[object, object, object]]:
    response = await client.get(
        "https://api.search.brave.com/res/v1/web/search",
        params={
            "q": query,
            "count": limit,
            "safesearch": "moderate",
        },
        headers={
            "Accept": "application/json",
            "X-Subscription-Token": api_key,
        },
        timeout=timeout,
    )
    _check_response(response, "Brave")

    payload = _json_payload(response, "Brave")
    web = payload.get("web")
    items = web.get("results") if isinstance(web, dict) else None
    if not isinstance(items, list):
        return []

    return [
        (item.get("title"), item.get("url"), item.get("description"))
        for item in items
        if isinstance(item, dict)
    ]


async def _search_serper(
    client: httpx.AsyncClient,
    query: str,
    api_key: str,
    limit: int,
    timeout: httpx.Timeout,
) -> list[tuple[object, object, object]]:
    response = await client.post(
        "https://google.serper.dev/search",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-API-KEY": api_key,
        },
        json={"q": query, "num": limit},
        timeout=timeout,
    )
    _check_response(response, "Serper")

    payload = _json_payload(response, "Serper")
    items = payload.get("organic")
    if not isinstance(items, list):
        return []

    return [
        (item.get("title"), item.get("link"), item.get("snippet"))
        for item in items
        if isinstance(item, dict)
    ]


def _check_response(response: httpx.Response, provider: str) -> None:
    if not response.is_success:
        raise SearchError(
            f"{provider} search returned HTTP {response.status_code}."
        )


def _json_payload(response: httpx.Response, provider: str) -> dict:
    try:
        payload = response.json()
    except ValueError as exc:
        raise SearchError(f"{provider} search returned invalid JSON.") from exc

    if not isinstance(payload, dict):
        raise SearchError(f"{provider} search returned an unexpected response.")
    return payload


def _normalize_results(
    raw_results: list[tuple[object, object, object]], limit: int
) -> list[WebSearchResult]:
    results: list[WebSearchResult] = []
    seen_urls: set[str] = set()

    for raw_title, raw_url, raw_snippet in raw_results:
        if not isinstance(raw_url, str):
            continue

        url = raw_url.strip()
        if not _is_http_url(url) or len(url) > 2048 or url in seen_urls:
            continue

        title = _clean_text(raw_title, 300)
        if not title:
            title = urlparse(url).netloc

        results.append(
            WebSearchResult(
                title=title,
                url=url,
                snippet=_clean_text(raw_snippet, 1200),
            )
        )
        seen_urls.add(url)

        if len(results) >= limit:
            break

    return results


def _clean_text(value: object, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())[:limit].strip()


def _is_http_url(value: str) -> bool:
    try:
        parsed = urlparse(value)
    except ValueError:
        return False
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)
