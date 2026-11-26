"""Anthropic Messages 与 OpenAI Chat Completions 的纯函数适配。

P0 的探针需要先回答一个关键问题：``MAIN_API_URL`` 到底该走哪个协议、
端点怎么拼、鉴权头怎么放。把这些问题收在这里，客户端只负责重试与错误分类。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Iterable, Mapping
from urllib.parse import urlparse


class Protocol(str, Enum):
    ANTHROPIC = "anthropic"
    OPENAI = "openai"


@dataclass(frozen=True)
class ParsedText:
    text: str
    model: str
    input_tokens: int
    output_tokens: int
    finish_reason: str | None


def normalize_protocol(value: str) -> Protocol:
    normalized = str(value or "").strip().lower()
    if normalized == "anthropic":
        return Protocol.ANTHROPIC
    if normalized in {"openai", "oai", "chat"}:
        return Protocol.OPENAI
    raise ValueError(f"未知协议：{value!r}")


def detect_protocol(api_url: str, override: str = "auto") -> Protocol:
    """按显式设置或 URL 特征判断协议。

    - ``/anthropic`` 或 host 里含 ``anthropic`` → Anthropic Messages；
    - 其余（含 ``/v1``、``/chat/completions``）→ OpenAI 兼容。
    """
    value = str(override or "auto").strip().lower()
    if value and value != "auto":
        return normalize_protocol(value)

    url = str(api_url or "").strip()
    if not url:
        raise ValueError("API URL 为空，无法判断协议")
    parsed = urlparse(url)
    haystack = f"{parsed.hostname or ''}{parsed.path or ''}".lower()
    if "anthropic" in haystack:
        return Protocol.ANTHROPIC
    return Protocol.OPENAI


def _base(api_url: str) -> str:
    base = str(api_url or "").strip().rstrip("/")
    if not base:
        raise ValueError("API URL 为空")
    return base


def text_endpoint(api_url: str, protocol: Protocol) -> str:
    """拼接文本端点。

    Anthropic：``{base}/v1/messages``；base 已含 ``/v1`` 时只补 ``/messages``。
    OpenAI：``{base}/chat/completions``；base 以 ``/v1`` 结尾时补
    ``/chat/completions``；完整端点原样返回。DeepSeek 的 base 是
    ``https://api.deepseek.com``，因此默认补 ``/chat/completions``。
    若 base 是无路径的 ``api.openai.com``，按 OpenAI 官方习惯补 ``/v1``。
    """
    base = _base(api_url)
    if protocol is Protocol.ANTHROPIC:
        if base.endswith("/v1/messages") or base.endswith("/messages"):
            return base
        if base.endswith("/v1"):
            return base + "/messages"
        return base + "/v1/messages"

    if base.endswith("/chat/completions"):
        return base
    if base.endswith("/v1"):
        return base + "/chat/completions"
    parsed = urlparse(base)
    host = (parsed.hostname or "").lower()
    if parsed.path in {"", "/"} and host.endswith("openai.com"):
        return base + "/v1/chat/completions"
    return base + "/chat/completions"


def images_endpoint(api_url: str) -> str:
    base = _base(api_url)
    if base.endswith("/images/generations"):
        return base
    return base + "/images/generations"


def speech_endpoint(api_url: str) -> str:
    base = _base(api_url)
    if base.endswith("/audio/speech"):
        return base
    return base + "/audio/speech"


def search_endpoint(api_url: str) -> str:
    base = _base(api_url)
    if base.endswith("/web-search"):
        return base
    return base + "/web-search"


def anthropic_headers(api_key: str, auth_style: str = "x-api-key") -> dict[str, str]:
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "anthropic-version": "2023-06-01",
    }
    if auth_style == "bearer":
        headers["Authorization"] = f"Bearer {api_key}"
    else:
        headers["x-api-key"] = api_key
    return headers


def openai_headers(api_key: str) -> dict[str, str]:
    return {
        "Content-Type": "application/json; charset=utf-8",
        "Authorization": f"Bearer {api_key}",
    }


def _clean_message(message: Mapping[str, Any]) -> dict[str, Any]:
    role = str(message.get("role") or "user")
    content = message.get("content")
    if content is None:
        content = ""
    return {"role": role, "content": content}


def build_anthropic_payload(
    *,
    model: str,
    messages: Iterable[Mapping[str, Any]],
    system: str | None = None,
    temperature: float = 0.6,
    max_tokens: int = 6000,
    top_p: float | None = None,
    thinking: str = "auto",
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": model,
        "messages": [_clean_message(message) for message in messages],
        "max_tokens": int(max_tokens),
        "temperature": float(temperature),
    }
    if system:
        payload["system"] = system
    if top_p is not None:
        payload["top_p"] = float(top_p)
    if thinking in {"on", "off"}:
        payload["thinking"] = {"type": "enabled" if thinking == "on" else "disabled"}
    return payload


def build_openai_payload(
    *,
    model: str,
    messages: Iterable[Mapping[str, Any]],
    system: str | None = None,
    temperature: float = 0.6,
    max_tokens: int = 6000,
    top_p: float | None = None,
    thinking: str = "auto",
) -> dict[str, Any]:
    normalized: list[dict[str, Any]] = []
    if system:
        normalized.append({"role": "system", "content": system})
    normalized.extend(_clean_message(message) for message in messages)
    payload: dict[str, Any] = {
        "model": model,
        "messages": normalized,
        "max_tokens": int(max_tokens),
        "temperature": float(temperature),
    }
    if top_p is not None:
        payload["top_p"] = float(top_p)
    if thinking in {"on", "off"}:
        payload["thinking"] = {"type": "enabled" if thinking == "on" else "disabled"}
    return payload


def _as_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def parse_anthropic_payload(payload: Mapping[str, Any]) -> ParsedText:
    if not isinstance(payload, Mapping):
        raise ValueError("Anthropic 响应不是 JSON 对象")
    content = payload.get("content")
    parts: list[str] = []
    if isinstance(content, str):
        parts.append(content)
    elif isinstance(content, list):
        for block in content:
            if isinstance(block, Mapping):
                text = block.get("text")
                if isinstance(text, str) and (block.get("type") in {None, "text"}):
                    parts.append(text)
    usage = payload.get("usage") if isinstance(payload.get("usage"), Mapping) else {}
    return ParsedText(
        text="".join(parts).strip(),
        model=str(payload.get("model") or ""),
        input_tokens=_as_int(usage.get("input_tokens")),
        output_tokens=_as_int(usage.get("output_tokens")),
        finish_reason=(
            str(payload.get("stop_reason"))
            if payload.get("stop_reason") is not None
            else None
        ),
    )


def parse_openai_payload(payload: Mapping[str, Any]) -> ParsedText:
    if not isinstance(payload, Mapping):
        raise ValueError("OpenAI 响应不是 JSON 对象")
    choices = payload.get("choices")
    choice: Mapping[str, Any] = {}
    if isinstance(choices, list) and choices and isinstance(choices[0], Mapping):
        choice = choices[0]
    message = choice.get("message") if isinstance(choice.get("message"), Mapping) else {}
    content = message.get("content")
    parts: list[str] = []
    if isinstance(content, str):
        parts.append(content)
    elif isinstance(content, list):
        for block in content:
            if isinstance(block, Mapping) and isinstance(block.get("text"), str):
                parts.append(block["text"])
            elif isinstance(block, str):
                parts.append(block)
    usage = payload.get("usage") if isinstance(payload.get("usage"), Mapping) else {}
    input_tokens = usage.get("prompt_tokens", usage.get("input_tokens"))
    output_tokens = usage.get("completion_tokens", usage.get("output_tokens"))
    return ParsedText(
        text="".join(parts).strip(),
        model=str(payload.get("model") or ""),
        input_tokens=_as_int(input_tokens),
        output_tokens=_as_int(output_tokens),
        finish_reason=(
            str(choice.get("finish_reason"))
            if choice.get("finish_reason") is not None
            else None
        ),
    )


def parse_text_payload(protocol: Protocol, payload: Mapping[str, Any]) -> ParsedText:
    if protocol is Protocol.ANTHROPIC:
        return parse_anthropic_payload(payload)
    return parse_openai_payload(payload)


def classify_http_error(status: int, body: str = "") -> tuple[str, str]:
    """把 HTTP 状态翻译成稳定错误码与可操作提示。"""
    if status == 0:
        return "NETWORK_ERROR", "检查网络、代理或超时设置"
    if status in {401, 403}:
        return "AUTH_ERROR", "检查 API Key 与鉴权方式（x-api-key 或 Bearer）"
    if status == 404:
        return "ENDPOINT_NOT_FOUND", "检查 API URL 与协议（Anthropic 通常以 /v1/messages 结尾）"
    if status == 429:
        return "RATE_LIMIT", "降低并发或稍后重试"
    if status >= 500:
        return "SERVER_ERROR", "服务端错误，稍后重试"
    if status == 400:
        return "BAD_REQUEST", "检查模型名、参数或 thinking 字段"
    if status == 413:
        return "PAYLOAD_TOO_LARGE", "减小输入或响应体上限"
    return "HTTP_ERROR", "查看服务返回的错误信息"
