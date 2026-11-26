"""火山方舟 Ark 图片生成 provider（Seedream）。

与 GPT 兼容通道的差异：
- 端点相同形态，但参数集不同：不发 quality / n；
- 支持 watermark / background / output_format / response_format / image 参考图；
- 5.5 同步接口固定 1 张；组图要用 4.0 的 sequential_image_generation；
- 返回 URL 24 小时有效，必须立即下载。
"""

from __future__ import annotations

import time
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
from studio.tools.image import (
    FALLBACK_STATUSES,
    GeneratedImage,
    ImageError,
    decode_b64_image,
    error_code_from_body,
    image_extension,
)


class ArkImageClient:
    def __init__(
        self,
        *,
        api_url: str,
        api_key: str,
        model: str,
        size: str = "2048x1152",
        timeout: float = 240,
        max_attempts: int = 3,
        watermark: bool = False,
        output_format: str = "png",
        background: str = "auto",
        response_format: str = "url",
        max_reference_images: int = 10,
    ) -> None:
        if not str(api_url or "").strip():
            raise ImageError("CONFIG_ERROR", "缺少 ARK_API_URL", provider="ark")
        if not str(api_key or "").strip():
            raise ImageError("CONFIG_ERROR", "缺少 ARK_API_KEY", provider="ark")
        if not str(model or "").strip():
            raise ImageError("CONFIG_ERROR", "缺少 ARK_MODEL", provider="ark")
        if timeout <= 0:
            raise ImageError("CONFIG_ERROR", "ARK_TIMEOUT 必须大于 0", provider="ark")
        if output_format not in {"png", "jpeg"}:
            raise ImageError("CONFIG_ERROR", "ARK_OUTPUT_FORMAT 只能是 png/jpeg", provider="ark")
        if background not in {"auto", "transparent", "opaque"}:
            raise ImageError("CONFIG_ERROR", "ARK_BACKGROUND 只能是 auto/transparent/opaque", provider="ark")
        self.api_url = str(api_url).strip()
        self.api_key = str(api_key).strip()
        self.model = str(model).strip()
        self.size = str(size or "2048x1152").strip()
        self.timeout = float(timeout)
        self.max_attempts = max(1, int(max_attempts))
        self.watermark = bool(watermark)
        self.output_format = output_format
        self.background = background
        self.response_format = str(response_format or "url").strip()
        self.max_reference_images = max(1, int(max_reference_images))
        self.endpoint = images_endpoint(self.api_url)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json; charset=utf-8",
        }

    def _payload(
        self,
        prompt: str,
        *,
        size: str | None,
        output_format: str | None,
        background: str | None,
        watermark: bool | None,
        reference_images: list[str] | None,
    ) -> dict[str, Any]:
        refs = [str(item).strip() for item in (reference_images or []) if str(item).strip()]
        if len(refs) > self.max_reference_images:
            raise ImageError(
                "BAD_REQUEST",
                f"方舟参考图最多 {self.max_reference_images} 张，当前 {len(refs)} 张",
                provider="ark",
                fallback_eligible=False,
            )
        resolved_format = str(output_format or self.output_format)
        if resolved_format not in {"png", "jpeg"}:
            raise ImageError(
                "BAD_REQUEST",
                "方舟 output_format 只能是 png/jpeg",
                provider="ark",
                fallback_eligible=False,
            )
        resolved_background = str(background or self.background)
        if resolved_background not in {"auto", "transparent", "opaque"}:
            raise ImageError(
                "BAD_REQUEST",
                "方舟 background 只能是 auto/transparent/opaque",
                provider="ark",
                fallback_eligible=False,
            )
        if resolved_background == "transparent" and resolved_format != "png":
            raise ImageError(
                "BAD_REQUEST",
                "方舟透明背景必须使用 output_format=png",
                provider="ark",
                fallback_eligible=False,
            )
        payload: dict[str, Any] = {
            "model": self.model,
            "prompt": prompt,
            "size": str(size or self.size),
            "response_format": self.response_format,
            "output_format": resolved_format,
            "watermark": self.watermark if watermark is None else bool(watermark),
            "background": resolved_background,
        }
        if refs:
            payload["image"] = refs
        # 刻意不发送 quality / n / sequential_image_generation / stream
        return payload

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
            raise ImageError("BAD_REQUEST", "生图提示词不能为空", provider="ark")
        if n != 1:
            raise ImageError(
                "UNSUPPORTED",
                "方舟 5.5 同步接口固定返回 1 张；多图请用 4.0 的 sequential_image_generation",
                provider="ark",
                fallback_eligible=False,
            )
        request_timeout = float(timeout if timeout is not None else self.timeout)
        if request_timeout <= 0:
            raise ImageError("BAD_REQUEST", "timeout 必须大于 0", provider="ark")
        payload = self._payload(
            prompt,
            size=size,
            output_format=output_format,
            background=background,
            watermark=watermark,
            reference_images=reference_images,
        )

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
                if exc.status in {401, 403}:
                    hint = (
                        "检查 ARK_API_KEY 是否为控制台里的完整 Key 值（不是 Key 名称），"
                        "并确认 Key 属于当前项目空间、已开通图片模型"
                    )
                raise ImageError(
                    code,
                    redact(error_message_from_body(exc.body), [self.api_key]),
                    status=exc.status,
                    hint=hint,
                    provider="ark",
                    provider_code=error_code_from_body(exc.body),
                    fallback_eligible=exc.status in FALLBACK_STATUSES,
                ) from None

            if isinstance(body, Mapping) and isinstance(body.get("error"), Mapping):
                error = body["error"]
                raise ImageError(
                    "PROVIDER_ERROR",
                    redact(str(error.get("message") or "方舟生图失败"), [self.api_key]),
                    provider="ark",
                    provider_code=str(error.get("code") or ""),
                    fallback_eligible=False,
                )

            items = body.get("data") if isinstance(body, Mapping) else None
            if not isinstance(items, list) or not items:
                if attempt < self.max_attempts:
                    time.sleep(retry_delay(attempt))
                    continue
                raise ImageError("EMPTY_IMAGE", "方舟没有返回任何图片", provider="ark")

            item = items[0]
            if not isinstance(item, Mapping):
                raise ImageError("BAD_IMAGE", "方舟返回的 data 项格式不正确", provider="ark")
            if isinstance(item.get("error"), Mapping):
                error = item["error"]
                raise ImageError(
                    "PROVIDER_ITEM_ERROR",
                    redact(str(error.get("message") or "方舟单图生成失败"), [self.api_key]),
                    provider="ark",
                    provider_code=str(error.get("code") or ""),
                    fallback_eligible=False,
                )

            encoded = item.get("b64_json")
            url = item.get("url")
            if isinstance(encoded, str) and encoded.strip():
                try:
                    data = decode_b64_image(encoded)
                except ImageError as exc:
                    raise ImageError(
                        exc.code,
                        exc.message,
                        provider="ark",
                        fallback_eligible=exc.fallback_eligible,
                    ) from None
            elif isinstance(url, str) and url.strip():
                if url.startswith("data:") and "," in url:
                    try:
                        data = decode_b64_image(url)
                    except ImageError as exc:
                        raise ImageError(
                            exc.code,
                            exc.message,
                            provider="ark",
                            fallback_eligible=exc.fallback_eligible,
                        ) from None
                else:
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
                            "方舟图片下载失败："
                            + redact(error_message_from_body(exc.body), [self.api_key]),
                            status=exc.status,
                            provider="ark",
                            fallback_eligible=exc.status in FALLBACK_STATUSES,
                        ) from None
            else:
                raise ImageError("BAD_IMAGE", "方舟既没有返回 url 也没有 b64_json", provider="ark")

            declared = str(
                item.get("output_format") or body.get("output_format") or output_format or ""
            )
            try:
                extension = image_extension(data, declared)
            except ImageError as exc:
                raise ImageError(
                    exc.code,
                    exc.message,
                    provider="ark",
                    fallback_eligible=exc.fallback_eligible,
                ) from None
            return GeneratedImage(
                data=data,
                extension=extension,
                model=str(body.get("model") or self.model),
                revised_prompt=None,
                latency_ms=response.elapsed_ms,
                endpoint=self.endpoint,
                provider="ark",
                usage=body.get("usage") if isinstance(body.get("usage"), Mapping) else {},
            )

        raise ImageError("RETRY_EXHAUSTED", "方舟生图重试次数已用尽", provider="ark")
