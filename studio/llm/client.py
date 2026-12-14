"""文本模型客户端：协议适配、重试、鉴权回退与错误脱敏。"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from studio.net import (
    HttpError,
    error_message_from_body,
    is_retryable,
    post_json,
    redact,
    retry_delay,
)

from .protocols import (
    Protocol,
    anthropic_headers,
    build_anthropic_payload,
    build_openai_payload,
    classify_http_error,
    detect_protocol,
    openai_headers,
    parse_text_payload,
    text_endpoint,
)


class LLMError(RuntimeError):
    """文本模型调用失败；code 是稳定错误码，message 已脱敏。"""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 0,
        hint: str | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.hint = hint
        self.retryable = retryable


@dataclass(frozen=True)
class TextResult:
    text: str
    model: str
    protocol: str
    input_tokens: int
    output_tokens: int
    finish_reason: str | None
    latency_ms: int
    endpoint: str
    auth_style: str = ""
    thinking_supported: bool | None = None
    warnings: tuple[str, ...] = ()


def _normalize_messages(
    messages: Sequence[Mapping[str, Any]],
    system: str | None,
) -> tuple[list[dict[str, Any]], str | None]:
    """把 system 消息从 messages 里拆出来，避免 Anthropic 收到 system role。"""
    normalized: list[dict[str, Any]] = []
    system_parts: list[str] = []
    if system:
        system_parts.append(system)

    for message in messages:
        role = str(message.get("role") or "user").strip().lower()
        content = message.get("content")
        if content is None:
            continue
        if role == "system":
            system_parts.append(str(content))
            continue
        if role not in {"user", "assistant"}:
            role = "user"
        normalized.append({"role": role, "content": content})

    if not normalized:
        raise ValueError("messages 不能为空")
    combined_system = "\n\n".join(part for part in system_parts if part).strip() or None
    return normalized, combined_system


class TextClient:
    """一个最小的、可观测的文本调用客户端。

    - Anthropic 协议默认 ``x-api-key``，401 时自动回退一次 ``Authorization: Bearer``；
    - 若显式发送 ``thinking`` 字段被端点拒绝，自动去掉该字段重试一次；
    - 429/5xx/网络错误按退避重试；4xx 参数/鉴权错误不盲目重试。
    """

    def __init__(
        self,
        *,
        api_url: str,
        api_key: str,
        model: str,
        protocol: str = "auto",
        thinking: str = "off",
        timeout: float = 180,
        max_tokens: int = 6000,
        max_attempts: int = 3,
    ) -> None:
        if not str(api_url or "").strip():
            raise LLMError("CONFIG_ERROR", "缺少 MAIN_API_URL")
        if not str(api_key or "").strip():
            raise LLMError("CONFIG_ERROR", "缺少 MAIN_API_KEY")
        if not str(model or "").strip():
            raise LLMError("CONFIG_ERROR", "缺少 MAIN_MODEL")
        if max_attempts < 1:
            raise LLMError("CONFIG_ERROR", "max_attempts 必须大于等于 1")
        if timeout <= 0:
            raise LLMError("CONFIG_ERROR", "timeout 必须大于 0")

        self.api_url = str(api_url).strip()
        self.api_key = str(api_key).strip()
        self.model = str(model).strip()
        self.protocol = detect_protocol(self.api_url, protocol)
        self.thinking = str(thinking or "auto").strip().lower()
        if self.thinking not in {"auto", "on", "off"}:
            raise LLMError("CONFIG_ERROR", "thinking 只能是 auto/on/off")
        self.timeout = float(timeout)
        self.max_tokens = int(max_tokens)
        self.max_attempts = int(max_attempts)
        self.endpoint = text_endpoint(self.api_url, self.protocol)
        self._auth_style = (
            "x-api-key" if self.protocol is Protocol.ANTHROPIC else "bearer"
        )
        self.thinking_supported: bool | None = None

    def _headers(self) -> dict[str, str]:
        if self.protocol is Protocol.ANTHROPIC:
            return anthropic_headers(self.api_key, self._auth_style)
        return openai_headers(self.api_key)

    def _payload(
        self,
        messages: Sequence[Mapping[str, Any]],
        system: str | None,
        temperature: float,
        max_tokens: int,
        top_p: float | None,
        thinking: str | None = None,
    ) -> dict[str, Any]:
        normalized, combined_system = _normalize_messages(messages, system)
        thinking_mode = self.thinking if thinking is None else str(thinking).strip().lower()
        if thinking_mode not in {"auto", "on", "off"}:
            raise LLMError("CONFIG_ERROR", "thinking 只能是 auto/on/off")
        if self.protocol is Protocol.ANTHROPIC:
            return build_anthropic_payload(
                model=self.model,
                messages=normalized,
                system=combined_system,
                temperature=temperature,
                max_tokens=max_tokens,
                top_p=top_p,
                thinking=thinking_mode,
            )
        return build_openai_payload(
            model=self.model,
            messages=normalized,
            system=combined_system,
            temperature=temperature,
            max_tokens=max_tokens,
            top_p=top_p,
            thinking=thinking_mode,
        )

    def complete(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        system: str | None = None,
        temperature: float = 0.6,
        max_tokens: int | None = None,
        top_p: float | None = None,
        timeout: float | None = None,
        thinking: str | None = None,
    ) -> TextResult:
        if not 0.0 <= float(temperature) <= 2.0:
            raise ValueError("temperature 必须在 0–2 之间")
        output_limit = int(max_tokens if max_tokens is not None else self.max_tokens)
        if output_limit <= 0:
            raise ValueError("max_tokens 必须大于 0")
        request_timeout = float(timeout if timeout is not None else self.timeout)
        if request_timeout <= 0:
            raise ValueError("timeout 必须大于 0")

        payload = self._payload(
            messages, system, float(temperature), output_limit, top_p, thinking
        )
        warnings: list[str] = []
        auth_fallback_done = False
        thinking_fallback_done = False
        empty_retry_done = False

        for attempt in range(1, self.max_attempts + 1):
            try:
                data, response = post_json(
                    self.endpoint,
                    payload,
                    headers=self._headers(),
                    timeout=request_timeout,
                )
            except HttpError as exc:
                # 1) Anthropic 的鉴权头差异：x-api-key 被拒时试一次 Bearer。
                if (
                    exc.status == 401
                    and self.protocol is Protocol.ANTHROPIC
                    and self._auth_style == "x-api-key"
                    and not auth_fallback_done
                ):
                    self._auth_style = "bearer"
                    auth_fallback_done = True
                    warnings.append("x-api-key 被拒，已改用 Authorization: Bearer 重试")
                    continue

                # 2) thinking 是可选扩展；端点不认识时去掉它再试一次。
                if (
                    exc.status in {400, 422}
                    and "thinking" in payload
                    and not thinking_fallback_done
                ):
                    lowered = exc.body.lower()
                    if any(
                        token in lowered
                        for token in ("thinking", "reasoning", "unknown", "unrecognized", "invalid")
                    ):
                        payload.pop("thinking", None)
                        thinking_fallback_done = True
                        self.thinking_supported = False
                        warnings.append(
                            "端点不接受 thinking 字段，已省略；temperature 是否生效需另行确认"
                        )
                        continue

                if is_retryable(exc) and attempt < self.max_attempts:
                    time.sleep(retry_delay(attempt, exc.headers))
                    continue

                code, hint = classify_http_error(exc.status)
                message = error_message_from_body(exc.body)
                if message == "未知错误":
                    # 上游 502/429 偶尔返回空正文；保留状态码，方便定位是服务端还是脚本。
                    message = (
                        f"HTTP {exc.status} 返回空响应"
                        if exc.status
                        else "网络请求失败，响应为空"
                    )
                message = redact(message, [self.api_key])
                raise LLMError(
                    code,
                    message,
                    status=exc.status,
                    hint=hint,
                    retryable=is_retryable(exc),
                ) from None

            try:
                parsed = parse_text_payload(self.protocol, data)
            except (TypeError, ValueError, KeyError) as exc:
                if attempt < self.max_attempts:
                    time.sleep(retry_delay(attempt))
                    continue
                raise LLMError(
                    "BAD_RESPONSE",
                    f"无法解析模型响应：{exc}",
                    hint="检查端点是否返回了预期协议的 JSON",
                ) from None

            if not parsed.text:
                if attempt < self.max_attempts and not empty_retry_done:
                    empty_retry_done = True
                    time.sleep(retry_delay(attempt))
                    continue
                hint = "检查 max_tokens 是否被 thinking 推理耗尽，或尝试 MAIN_THINKING=off"
                raise LLMError(
                    "EMPTY_RESPONSE",
                    "模型返回了空文本",
                    hint=hint,
                )

            sent_thinking = "thinking" in payload
            if sent_thinking:
                self.thinking_supported = True

            return TextResult(
                text=parsed.text,
                model=parsed.model or self.model,
                protocol=self.protocol.value,
                input_tokens=parsed.input_tokens,
                output_tokens=parsed.output_tokens,
                finish_reason=parsed.finish_reason,
                latency_ms=response.elapsed_ms,
                endpoint=self.endpoint,
                auth_style=self._auth_style,
                thinking_supported=self.thinking_supported,
                warnings=tuple(warnings),
            )

        raise LLMError("RETRY_EXHAUSTED", "重试次数已用尽")
