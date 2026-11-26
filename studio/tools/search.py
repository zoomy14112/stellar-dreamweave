"""博查（Bocha）网页搜索客户端。

P0 只验证“能查到结果并解析”；缓存、来源归一化与事实核查在 P2/P3 接入。
外部文本进入提示词前必须清洗；本模块先只返回结构化字段，不自动打开 URL。
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Mapping

from studio.llm.protocols import classify_http_error, search_endpoint
from studio.net import (
    HttpError,
    error_message_from_body,
    is_retryable,
    post_json,
    redact,
    retry_delay,
)

FRESHNESS = {
    "day": "oneDay",
    "oneDay": "oneDay",
    "week": "oneWeek",
    "oneWeek": "oneWeek",
    "month": "oneMonth",
    "oneMonth": "oneMonth",
    "year": "oneYear",
    "oneYear": "oneYear",
    "none": "noLimit",
    "noLimit": "noLimit",
}


class SearchError(RuntimeError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 0,
        hint: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.hint = hint


@dataclass(frozen=True)
class SearchResult:
    title: str
    url: str
    snippet: str
    summary: str
    site: str
    published: str


def _unwrap(payload: Any) -> Mapping[str, Any]:
    if not isinstance(payload, Mapping):
        return {}
    for key in ("data", "result"):
        inner = payload.get(key)
        if isinstance(inner, Mapping) and "webPages" in inner:
            return inner
    return payload


def parse_web_results(payload: Any) -> list[SearchResult]:
    root = _unwrap(payload)
    pages = root.get("webPages") if isinstance(root, Mapping) else None
    items = pages.get("value") if isinstance(pages, Mapping) else None
    if not isinstance(items, list):
        return []

    results: list[SearchResult] = []
    for item in items:
        if not isinstance(item, Mapping):
            continue
        results.append(
            SearchResult(
                title=str(item.get("name") or "").strip(),
                url=str(item.get("url") or item.get("displayUrl") or "").strip(),
                snippet=str(item.get("snippet") or "").strip(),
                summary=str(item.get("summary") or "").strip(),
                site=str(item.get("siteName") or "").strip(),
                published=str(
                    item.get("datePublished") or item.get("dateLastCrawled") or ""
                ).strip(),
            )
        )
    return results


class SearchClient:
    def __init__(
        self,
        *,
        api_url: str,
        api_key: str,
        count: int = 5,
        freshness: str = "noLimit",
        timeout: float = 30,
        max_attempts: int = 3,
    ) -> None:
        if not str(api_url or "").strip():
            raise SearchError("CONFIG_ERROR", "缺少 SEARCH_API_URL")
        if not str(api_key or "").strip():
            raise SearchError("CONFIG_ERROR", "缺少 SEARCH_API_KEY")
        if timeout <= 0:
            raise SearchError("CONFIG_ERROR", "SEARCH_TIMEOUT 必须大于 0")
        self.api_url = str(api_url).strip()
        self.api_key = str(api_key).strip()
        self.count = max(1, min(int(count), 50))
        self.freshness = str(freshness or "noLimit").strip()
        self.timeout = float(timeout)
        self.max_attempts = max(1, int(max_attempts))
        self.endpoint = search_endpoint(self.api_url)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json; charset=utf-8",
        }

    def search(
        self,
        query: str,
        *,
        count: int | None = None,
        freshness: str | None = None,
    ) -> list[SearchResult]:
        query = str(query or "").strip()
        if not query:
            raise SearchError("BAD_REQUEST", "搜索词不能为空")
        limit = max(1, min(int(count if count is not None else self.count), 50))
        freshness_value = str(freshness or self.freshness or "noLimit").strip()
        payload = {
            "query": query,
            "freshness": FRESHNESS.get(freshness_value, freshness_value),
            "summary": True,
            "count": limit,
        }

        for attempt in range(1, self.max_attempts + 1):
            try:
                body, _ = post_json(
                    self.endpoint,
                    payload,
                    headers=self._headers(),
                    timeout=self.timeout,
                )
            except HttpError as exc:
                if is_retryable(exc) and attempt < self.max_attempts:
                    time.sleep(retry_delay(attempt, exc.headers))
                    continue
                code, hint = classify_http_error(exc.status)
                raise SearchError(
                    code,
                    redact(error_message_from_body(exc.body), [self.api_key]),
                    status=exc.status,
                    hint=hint,
                ) from None
            return parse_web_results(body)

        raise SearchError("RETRY_EXHAUSTED", "搜索重试次数已用尽")
