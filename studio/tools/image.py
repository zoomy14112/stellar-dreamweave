"""OpenAI 兼容生图接口的客户端。

GPT 兼容通道客户端；P3 起由 ImageRouter 统一接入缓存、占位与单资产重试。
"""

from __future__ import annotations

import base64
import binascii
import json
import time
from dataclasses import dataclass, field
from typing import Any, Mapping

from studio.llm.protocols import classify_http_error, images_endpoint
from studio.net import (
    HttpError,
    error_message_from_body,
    get_bytes,
    is_retryable,
    post_json,
    redact,
    retry_delay,
)


FALLBACK_STATUSES = {0, 401, 403, 404, 408, 409, 425, 429, 500, 502, 503, 504}


class ImageError(RuntimeError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 0,
        hint: str | None = None,
        provider: str = "gpt",
        provider_code: str = "",
        fallback_eligible: bool | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.hint = hint
        self.provider = provider
        self.provider_code = provider_code
        self.fallback_eligible = (
            status in FALLBACK_STATUSES if fallback_eligible is None else fallback_eligible
        )


@dataclass(frozen=True)
class GeneratedImage:
    data: bytes
    extension: str
    model: str
    revised_prompt: str | None
    latency_ms: int
    endpoint: str
    provider: str = "gpt"
    usage: Mapping[str, Any] = field(default_factory=dict)
    fallback_from: str | None = None
    degraded: tuple[str, ...] = ()
    attempts: tuple[dict[str, Any], ...] = ()
    status: str = "ok"


def image_extension(data: bytes, declared_format: str = "") -> str:
    """按文件头判断格式，其次采用接口声明；无法识别则报错。"""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[:6] in {b"GIF87a", b"GIF89a"}:
        return ".gif"

    declared = str(declared_format or "").strip().lower().lstrip(".")
    if declared in {"png", "jpeg", "jpg", "webp", "gif"}:
        return "." + ("jpg" if declared == "jpeg" else declared)
    raise ImageError("BAD_IMAGE", "接口返回的内容不是可识别的图片")


def decode_b64_image(value: str) -> bytes:
    encoded = value.strip()
    if encoded.startswith("data:") and "," in encoded:
        encoded = encoded.split(",", 1)[1]
    try:
        return base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ImageError("BAD_IMAGE", "接口返回的 base64 图片无法解码") from exc


def _decode_b64(value: str) -> bytes:
    return decode_b64_image(value)


def error_code_from_body(body: str) -> str:
    """从 OpenAI/方舟错误体里提取 provider 自己的错误码。"""
    try:
        payload = json.loads(body)
    except (TypeError, ValueError):
        return ""
    if isinstance(payload, Mapping):
        error = payload.get("error")
        if isinstance(error, Mapping):
            return str(error.get("code") or "")
        return str(payload.get("code") or "")
    return ""


class ImageClient:
    def __init__(
        self,
        *,
        api_url: str,
        api_key: str,
        model: str,
        size: str = "1024x1024",
        quality: str = "medium",
        timeout: float = 240,
        max_attempts: int = 3,
    ) -> None:
        if not str(api_url or "").strip():
            raise ImageError("CONFIG_ERROR", "缺少 IMAGE_API_URL")
        if not str(api_key or "").strip():
            raise ImageError("CONFIG_ERROR", "缺少 IMAGE_API_KEY")
        if not str(model or "").strip():
            raise ImageError("CONFIG_ERROR", "缺少 IMAGE_MODEL")
        if timeout <= 0:
            raise ImageError("CONFIG_ERROR", "IMAGE_TIMEOUT 必须大于 0")
        self.api_url = str(api_url).strip()
        self.api_key = str(api_key).strip()
        self.model = str(model).strip()
        self.size = str(size or "1024x1024").strip()
        self.quality = str(quality or "medium").strip()
        self.timeout = float(timeout)
        self.max_attempts = max(1, int(max_attempts))
        self.endpoint = images_endpoint(self.api_url)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json; charset=utf-8",
        }

    def generate(
        self,
        prompt: str,
        *,
        size: str | None = None,
        quality: str | None = None,
        n: int = 1,
        output_format: str | None = None,
        timeout: float | None = None,
        background: str | None = None,
        watermark: bool | None = None,
        reference_images: list[str] | None = None,
    ) -> GeneratedImage:
        prompt = str(prompt or "").strip()
        if not prompt:
            raise ImageError("BAD_REQUEST", "生图提示词不能为空")
        if n < 1:
            raise ImageError("BAD_REQUEST", "n 必须大于等于 1")
        request_timeout = float(timeout if timeout is not None else self.timeout)
        if request_timeout <= 0:
            raise ImageError("BAD_REQUEST", "timeout 必须大于 0")

        payload: dict[str, Any] = {
            "model": self.model,
            "prompt": prompt,
            "n": int(n),
            "size": str(size or self.size),
            "quality": str(quality or self.quality),
        }
        if output_format:
            payload["output_format"] = str(output_format)

        for attempt in range(1, self.max_attempts + 1):
            try:
                body, response = post_json(
                    self.endpoint,
                    payload,
                    headers=self._headers(),
                    timeout=request_timeout,
                )
            except HttpError as exc:
                if is_retryable(exc) and attempt < self.max_attempts:
                    time.sleep(retry_delay(attempt, exc.headers))
                    continue
                code, hint = classify_http_error(exc.status)
                raise ImageError(
                    code,
                    redact(error_message_from_body(exc.body), [self.api_key]),
                    status=exc.status,
                    hint=hint,
                    provider="gpt",
                    provider_code=error_code_from_body(exc.body),
                ) from None

            items = body.get("data") if isinstance(body, Mapping) else None
            if not isinstance(items, list) or not items:
                if attempt < self.max_attempts:
                    time.sleep(retry_delay(attempt))
                    continue
                raise ImageError("EMPTY_IMAGE", "生图接口没有返回任何图片")

            item = items[0]
            if not isinstance(item, Mapping):
                raise ImageError("BAD_IMAGE", "生图接口返回的 data 项格式不正确")

            encoded = item.get("b64_json")
            url = item.get("url")
            if isinstance(encoded, str) and encoded.strip():
                data = _decode_b64(encoded)
            elif isinstance(url, str) and url.strip():
                try:
                    data, _ = get_bytes(
                        url.strip(),
                        timeout=request_timeout,
                        max_bytes=64 * 1024 * 1024,
                    )
                except HttpError as exc:
                    if is_retryable(exc) and attempt < self.max_attempts:
                        time.sleep(retry_delay(attempt, exc.headers))
                        continue
                    raise ImageError(
                        "DOWNLOAD_ERROR",
                        "图片下载失败："
                        + redact(error_message_from_body(exc.body), [self.api_key]),
                        status=exc.status,
                        provider="gpt",
                        provider_code=error_code_from_body(exc.body),
                    ) from None
            else:
                raise ImageError("BAD_IMAGE", "生图接口既没有返回 url 也没有 b64_json")

            declared = str(body.get("output_format") or output_format or "")
            extension = image_extension(data, declared)
            return GeneratedImage(
                data=data,
                extension=extension,
                model=str(body.get("model") or self.model),
                revised_prompt=(
                    str(item.get("revised_prompt"))
                    if item.get("revised_prompt")
                    else None
                ),
                latency_ms=response.elapsed_ms,
                endpoint=self.endpoint,
                provider="gpt",
                usage=body.get("usage") if isinstance(body.get("usage"), Mapping) else {},
            )

        raise ImageError("RETRY_EXHAUSTED", "生图重试次数已用尽")
