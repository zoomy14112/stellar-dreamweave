"""设置、环境变量导入与连接测试。"""

from __future__ import annotations

import json
import time
from typing import Any

from app.errors import ApiError
from app.settings import (
    ConfigError,
    SETTINGS_GROUPS,
    Settings,
    WRITABLE_ENV_KEYS,
    mask_secret,
    parse_env_text,
    write_env_file,
)
from studio.llm.client import LLMError, TextClient
from studio.tools.image import ImageError
from studio.tools.image_router import build_image_router
from studio.tools.search import SearchClient, SearchError
from studio.tools.tts import TTSClient, TTSError


def settings_payload(settings: Settings) -> dict[str, Any]:
    return settings.public_settings()


def save_settings(settings: Settings, body: dict[str, Any]) -> dict[str, Any]:
    values = body.get("values")
    if not isinstance(values, dict):
        raise ApiError("BAD_SETTINGS", "values 必须是对象", status=400)
    clear = body.get("clear") or []
    if not isinstance(clear, list):
        raise ApiError("BAD_SETTINGS", "clear 必须是数组", status=400)
    updates: dict[str, str] = {}
    fields = {
        field["key"]: field
        for group in SETTINGS_GROUPS
        for field in group["fields"]
    }
    for key, value in values.items():
        key = str(key)
        if key not in WRITABLE_ENV_KEYS:
            raise ApiError("BAD_SETTINGS", f"不允许写入 {key}", status=400)
        field = fields[key]
        if field.get("secret") and str(value or "").startswith("****"):
            # 页面回传的是掩码：保持原值，不覆盖真实密钥。
            continue
        if field.get("secret") and value == "" and key not in clear:
            continue
        updates[key] = str(value if value is not None else "")
    try:
        write_env_file(settings.env_file, updates, clear=clear)
    except ConfigError as exc:
        raise ApiError("BAD_SETTINGS", str(exc), status=400) from exc
    return {"updated": sorted(updates), "cleared": clear, "settings": settings.public_settings()}


def preview_env(text: str) -> dict[str, Any]:
    parsed = parse_env_text(str(text or ""))
    updates: dict[str, str] = {}
    ignored: list[str] = []
    for key, value in parsed.items():
        if key in WRITABLE_ENV_KEYS:
            field = next(
                (
                    item
                    for group in SETTINGS_GROUPS
                    for item in group["fields"]
                    if item["key"] == key
                ),
                {},
            )
            updates[key] = mask_secret(value) if field.get("secret") else value
        else:
            ignored.append(key)
    return {"updates": updates, "ignored": ignored, "count": len(updates)}


def apply_env(settings: Settings, text: str) -> dict[str, Any]:
    parsed = parse_env_text(str(text or ""))
    updates = {key: value for key, value in parsed.items() if key in WRITABLE_ENV_KEYS}
    if not updates:
        raise ApiError("EMPTY_ENV", "没有可导入的白名单配置", status=400)
    try:
        write_env_file(settings.env_file, updates)
    except ConfigError as exc:
        raise ApiError("BAD_ENV", str(exc), status=400) from exc
    return {"updated": sorted(updates), "ignored": sorted(set(parsed) - set(updates))}


def _timed(callable_) -> tuple[Any, int]:
    started = time.monotonic()
    value = callable_()
    return value, int((time.monotonic() - started) * 1000)


def test_connections(
    settings: Settings,
    services: list[str],
    *,
    mock: bool = False,
) -> dict[str, Any]:
    allowed = {"text", "search", "image", "voice"}
    selected = [str(item) for item in services if str(item) in allowed] or ["text"]
    results: list[dict[str, Any]] = []
    for service in selected:
        if mock:
            results.append({"service": service, "status": "mock", "latency_ms": 0, "message": "Mock 模式不调用外部服务"})
            continue
        try:
            if service == "text":
                client = TextClient(
                    api_url=settings.main_api_url,
                    api_key=settings.main_api_key,
                    model=settings.main_model,
                    protocol=settings.main_protocol,
                    thinking=settings.main_thinking,
                    timeout=min(45, settings.main_timeout),
                    max_tokens=32,
                )
                value, ms = _timed(
                    lambda: client.complete(
                        [{"role": "user", "content": "只回复 pong"}],
                        max_tokens=16,
                        temperature=0.0,
                    )
                )
                results.append(
                    {"service": service, "status": "ok", "latency_ms": ms, "message": value.text[:80]}
                )
            elif service == "search":
                client = SearchClient(
                    api_url=settings.search_api_url,
                    api_key=settings.search_api_key,
                    count=1,
                    timeout=min(30, settings.search_timeout),
                )
                value, ms = _timed(lambda: client.search("星辰织影", count=1))
                results.append(
                    {"service": service, "status": "ok", "latency_ms": ms, "message": f"返回 {len(value)} 条"}
                )
            elif service == "voice":
                client = TTSClient(
                    api_url=settings.voice_api_url,
                    api_key=settings.voice_api_key,
                    model_1=settings.voice_model_1,
                    model_2=settings.voice_model_2,
                    timeout=min(60, settings.voice_timeout),
                    max_attempts=1,
                )
                value, ms = _timed(lambda: client.synthesize("测试"))
                results.append(
                    {"service": service, "status": "ok", "latency_ms": ms, "message": f"{len(value.data)} bytes"}
                )
            elif service == "image":
                router = build_image_router(settings)
                value, ms = _timed(
                    lambda: router.generate(
                        "A simple five-pointed star, minimal, no text.",
                        size=settings.image_size,
                        timeout=min(90, settings.image_timeout),
                    )
                )
                results.append(
                    {
                        "service": service,
                        "status": value.status,
                        "latency_ms": ms,
                        "message": f"{value.provider} · {len(value.data)} bytes",
                    }
                )
        except (LLMError, SearchError, TTSError, ImageError, ConfigError) as exc:
            code = getattr(exc, "code", type(exc).__name__)
            results.append(
                {
                    "service": service,
                    "status": "error",
                    "latency_ms": 0,
                    "code": code,
                    "message": getattr(exc, "message", str(exc))[:300],
                }
            )
        except Exception as exc:  # noqa: BLE001
            results.append(
                {
                    "service": service,
                    "status": "error",
                    "latency_ms": 0,
                    "code": type(exc).__name__,
                    "message": str(exc)[:300],
                }
            )
    return {"results": results}
