"""生图双备案路由：GPT 主用 + 方舟备用 + 占位兜底。"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from studio.tools.image import GeneratedImage, ImageError
from studio.tools.image_ark import ArkImageClient
from studio.tools.image_placeholder import PlaceholderImageProvider


class ImageRouter:
    def __init__(
        self,
        *,
        primary_name: str,
        primary: Any,
        fallback_name: str | None = None,
        fallback: Any = None,
        fallback_policy: str = "availability",
        placeholder: PlaceholderImageProvider | None = None,
    ) -> None:
        self.primary_name = primary_name
        self.primary = primary
        self.fallback_name = fallback_name if fallback is not None else None
        self.fallback = fallback
        self.fallback_policy = str(fallback_policy or "availability").lower()
        self.placeholder = placeholder

    @staticmethod
    def _attempt(
        provider: str,
        *,
        status: int,
        code: str,
        message: str = "",
        provider_code: str = "",
    ) -> dict[str, Any]:
        record = {"provider": provider, "status": status, "code": code}
        if provider_code:
            record["provider_code"] = provider_code
        if message:
            record["message"] = message
        return record

    @staticmethod
    def _degrade_for_fallback(provider_name: str, kwargs: dict[str, Any]) -> list[str]:
        degraded: list[str] = []
        if provider_name == "gpt":
            if kwargs.get("background") == "transparent":
                degraded.append("transparent_background")
            if kwargs.get("reference_images"):
                degraded.append("reference_images")
        return degraded

    def generate(self, prompt: str, **kwargs: Any) -> GeneratedImage:
        attempts: list[dict[str, Any]] = []
        try:
            result = self.primary.generate(prompt, **kwargs)
            degraded = self._degrade_for_fallback(self.primary_name, kwargs)
            return replace(
                result,
                degraded=tuple(result.degraded) + tuple(degraded),
                attempts=tuple(
                    attempts
                    + [
                        self._attempt(
                            self.primary_name,
                            status=200,
                            code="OK",
                        )
                    ]
                ),
            )
        except ImageError as exc:
            attempts.append(
                self._attempt(
                    self.primary_name,
                    status=exc.status,
                    code=exc.code,
                    message=exc.message,
                    provider_code=exc.provider_code,
                )
            )
            last_error = exc

        fallback_attempted = False
        if (
            self.fallback_policy != "none"
            and self.fallback is not None
            and self.fallback_name
            and last_error.fallback_eligible
        ):
            fallback_attempted = True
            degraded = self._degrade_for_fallback(self.fallback_name, kwargs)
            try:
                result = self.fallback.generate(prompt, **kwargs)
                return replace(
                    result,
                    fallback_from=self.primary_name,
                    degraded=tuple(result.degraded) + tuple(degraded),
                    attempts=tuple(
                        attempts
                        + [
                            self._attempt(
                                self.fallback_name,
                                status=200,
                                code="OK",
                            )
                        ]
                    ),
                )
            except ImageError as exc:
                attempts.append(
                    self._attempt(
                        self.fallback_name,
                        status=exc.status,
                        code=exc.code,
                        message=exc.message,
                        provider_code=exc.provider_code,
                    )
                )
                last_error = exc

        # 只有“服务不可用/网络/额度”这类可回退错误才用占位图；
        # 内容审核、参数非法等 4xx 属于需要用户处理的问题，不静默掩盖。
        if self.placeholder is not None and last_error.fallback_eligible:
            result = self.placeholder.generate(prompt, **kwargs)
            return replace(
                result,
                fallback_from=self.primary_name if fallback_attempted else None,
                degraded=tuple(result.degraded)
                + (("fallback_failed",) if fallback_attempted else ()),
                attempts=tuple(attempts),
            )

        raise last_error


def _gpt_client(settings: Any) -> Any:
    from studio.tools.image import ImageClient

    return ImageClient(
        api_url=settings.image_api_url,
        api_key=settings.image_api_key,
        model=settings.image_model,
        size=settings.image_size,
        quality=settings.image_quality,
        timeout=settings.image_timeout,
    )


def _ark_client(settings: Any) -> Any:
    return ArkImageClient(
        api_url=settings.ark_api_url,
        api_key=settings.ark_api_key,
        model=settings.ark_model,
        size=settings.ark_size,
        timeout=settings.ark_timeout,
        watermark=settings.ark_watermark,
        output_format=settings.ark_output_format,
        background=settings.ark_background,
    )


def build_image_router(settings: Any) -> ImageRouter:
    primary_name = str(getattr(settings, "image_provider", "gpt") or "gpt").lower()
    fallback_name = str(getattr(settings, "image_fallback_provider", "none") or "none").lower()
    def get_provider(name: str) -> Any:
        if name == "gpt":
            return _gpt_client(settings)
        if name == "ark":
            return _ark_client(settings)
        raise ImageError("CONFIG_ERROR", f"未知生图 provider：{name}", provider=name)

    if primary_name not in {"gpt", "ark"}:
        raise ImageError("CONFIG_ERROR", f"IMAGE_PROVIDER 只能是 gpt/ark，当前 {primary_name}")
    try:
        primary = get_provider(primary_name)
    except ImageError:
        # 主用 provider 配置缺失时，如果备用可用，直接把备用提为主用；
        # 避免“Ark 主用但 Key 未填”导致整个生图链路不可用。
        if fallback_name in {"gpt", "ark"} and fallback_name != primary_name:
            primary = get_provider(fallback_name)
            primary_name, fallback_name = fallback_name, "none"
        else:
            raise

    fallback = None
    if str(getattr(settings, "image_fallback_policy", "availability")).lower() == "none":
        fallback_name = "none"
    if fallback_name == primary_name:
        fallback_name = "none"
    if fallback_name in {"gpt", "ark"}:
        try:
            fallback = get_provider(fallback_name)
        except ImageError:
            # 备用未配置不阻断主用；健康检查会显示未配置。
            fallback = None
    elif fallback_name != "none":
        raise ImageError("CONFIG_ERROR", f"IMAGE_FALLBACK_PROVIDER 只能是 none/gpt/ark，当前 {fallback_name}")

    placeholder = (
        PlaceholderImageProvider()
        if bool(getattr(settings, "image_placeholder_on_failure", True))
        else None
    )
    return ImageRouter(
        primary_name=primary_name,
        primary=primary,
        fallback_name=fallback_name if fallback is not None else None,
        fallback=fallback,
        fallback_policy=str(getattr(settings, "image_fallback_policy", "availability")),
        placeholder=placeholder,
    )
