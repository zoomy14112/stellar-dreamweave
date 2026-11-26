"""最小 HTTP 出口：标准库 urllib、统一错误、超时、限长与脱敏。

设计约束（与计划一致）：
- 只有后端出网；浏览器永远不接触 API Key；
- 下载第三方图片时**不携带** Authorization；
- 错误信息在抛给上层前做密钥脱敏；
- 响应体有硬上限，避免异常服务撑爆内存。
"""

from __future__ import annotations

import json
import random
import re
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Iterable, Mapping

USER_AGENT = "StellarDreamweave/0.1 (local)"
MAX_JSON_BYTES = 8 * 1024 * 1024
MAX_BINARY_BYTES = 64 * 1024 * 1024
RETRYABLE_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}


class HttpError(RuntimeError):
    """HTTP 非 2xx 或网络错误；status=0 表示没拿到响应。"""

    def __init__(
        self,
        status: int,
        url: str,
        body: str,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        self.status = status
        self.url = url
        self.body = body
        self.headers = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        super().__init__(f"HTTP {status}: {body[:300]}")


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: dict[str, str]
    body: bytes
    elapsed_ms: int


def request(
    method: str,
    url: str,
    *,
    headers: Mapping[str, str] | None = None,
    data: bytes | None = None,
    timeout: float = 60,
    max_bytes: int = MAX_JSON_BYTES,
) -> HttpResponse:
    """发一次 HTTP 请求；非 2xx 抛 HttpError，网络错误抛 status=0。"""
    request_headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        request_headers.update({str(k): str(v) for k, v in headers.items()})

    req = urllib.request.Request(url, data=data, headers=request_headers, method=method)
    started = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(max_bytes + 1)
            elapsed_ms = int((time.monotonic() - started) * 1000)
            if len(raw) > max_bytes:
                raise HttpError(413, url, f"响应体超过上限 {max_bytes} 字节")
            return HttpResponse(
                status=int(resp.status),
                headers={str(k).lower(): str(v) for k, v in resp.headers.items()},
                body=raw,
                elapsed_ms=elapsed_ms,
            )
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read(max_bytes + 1)
        except Exception:  # noqa: BLE001 - 读错误体失败不应掩盖原始状态码
            raw = b""
        text = raw.decode("utf-8", "replace")[:4000]
        raise HttpError(
            int(exc.code),
            url,
            text,
            headers={str(k).lower(): str(v) for k, v in (exc.headers or {}).items()},
        ) from None
    except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as exc:
        raise HttpError(0, url, f"网络错误：{exc}") from None


def post_json(
    url: str,
    payload: Mapping[str, Any],
    *,
    headers: Mapping[str, str] | None = None,
    timeout: float = 60,
    max_bytes: int = MAX_JSON_BYTES,
) -> tuple[Any, HttpResponse]:
    """POST JSON 并解析 JSON 响应。"""
    merged = {"Content-Type": "application/json; charset=utf-8"}
    if headers:
        merged.update({str(k): str(v) for k, v in headers.items()})
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    resp = request("POST", url, headers=merged, data=body, timeout=timeout, max_bytes=max_bytes)
    try:
        parsed = json.loads(resp.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        preview = resp.body.decode("utf-8", "replace")[:500]
        raise HttpError(resp.status, url, f"响应不是合法 JSON：{preview}") from exc
    return parsed, resp


def get_bytes(
    url: str,
    *,
    timeout: float = 60,
    max_bytes: int = MAX_BINARY_BYTES,
) -> tuple[bytes, HttpResponse]:
    """下载二进制；刻意不传 Authorization，避免把 Key 发给第三方存储。"""
    resp = request(
        "GET",
        url,
        headers={"Accept": "*/*"},
        timeout=timeout,
        max_bytes=max_bytes,
    )
    return resp.body, resp


def error_message_from_body(body: str) -> str:
    """从常见的错误 JSON 中提取一句人话；失败时退回截断后的原文。"""
    try:
        payload = json.loads(body)
    except (TypeError, json.JSONDecodeError):
        payload = None

    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict) and error.get("message"):
            return str(error["message"])
        if isinstance(error, str) and error:
            return error
        for key in ("message", "detail", "msg", "error_msg"):
            value = payload.get(key)
            if value:
                return str(value)
    elif isinstance(payload, list) and payload:
        return str(payload[0])[:500]

    text = re.sub(r"\s+", " ", str(body or "")).strip()
    return text[:500] or "未知错误"


def redact(text: str, secrets: Iterable[str] = ()) -> str:
    """把已知密钥、Bearer 头与 sk- 形态的串替换掉。"""
    result = str(text or "")
    for secret in secrets:
        secret = str(secret or "")
        if len(secret) >= 6:
            result = result.replace(secret, "[REDACTED]")
    result = re.sub(r"\bsk-[A-Za-z0-9_-]{6,}\b", "[REDACTED]", result)
    result = re.sub(
        r"(?i)(authorization|x-api-key)(\s*[:=]\s*)(\S+)",
        r"\1\2[REDACTED]",
        result,
    )
    return result


def is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, HttpError):
        return exc.status == 0 or exc.status in RETRYABLE_STATUS
    return False


def retry_delay(attempt: int, headers: Mapping[str, str] | None = None) -> float:
    """指数退避 + 抖动；尊重 Retry-After（秒）。"""
    if headers:
        retry_after = headers.get("retry-after")
        if retry_after:
            try:
                return min(30.0, max(0.0, float(retry_after)))
            except (TypeError, ValueError):
                pass
    return min(8.0, 0.6 * (2 ** max(0, attempt - 1))) + random.uniform(0.0, 0.3)
