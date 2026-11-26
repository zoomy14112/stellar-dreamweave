"""SiliconFlow 语音合成客户端（CosyVoice2 / MOSS-TTSD）。"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass

from studio.llm.protocols import classify_http_error, speech_endpoint
from studio.net import (
    HttpError,
    error_message_from_body,
    is_retryable,
    redact,
    request,
    retry_delay,
)


class TTSError(RuntimeError):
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
class SpeechResult:
    data: bytes
    model: str
    voice: str
    trace_id: str | None
    latency_ms: int
    endpoint: str


def is_mp3(data: bytes) -> bool:
    """粗判 MP3：ID3 头或 MPEG 帧同步，且长度足够。"""
    return len(data) > 512 and (
        data.startswith(b"ID3")
        or (len(data) >= 2 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0)
    )


class TTSClient:
    def __init__(
        self,
        *,
        api_url: str,
        api_key: str,
        model_1: str,
        model_2: str = "",
        timeout: float = 180,
        max_attempts: int = 3,
    ) -> None:
        if not str(api_url or "").strip():
            raise TTSError("CONFIG_ERROR", "缺少 VOICE_API_URL")
        if not str(api_key or "").strip():
            raise TTSError("CONFIG_ERROR", "缺少 VOICE_API_KEY")
        if not str(model_1 or "").strip():
            raise TTSError("CONFIG_ERROR", "缺少 VOICE_MODEL_1")
        if timeout <= 0:
            raise TTSError("CONFIG_ERROR", "VOICE_TIMEOUT 必须大于 0")
        self.api_url = str(api_url).strip()
        self.api_key = str(api_key).strip()
        self.model_1 = str(model_1).strip()
        self.model_2 = str(model_2 or "").strip()
        self.timeout = float(timeout)
        self.max_attempts = max(1, int(max_attempts))
        self.endpoint = speech_endpoint(self.api_url)

    def resolve_model(self, selector: str = "1") -> str:
        value = str(selector or "1").strip()
        lowered = value.lower()
        if lowered in {"1", "cosyvoice", "cosyvoice2", "cosyvoice-2"}:
            return self.model_1
        if lowered in {"2", "moss", "moss-ttsd", "moss-ttsd-v0.5"}:
            if not self.model_2:
                raise TTSError("CONFIG_ERROR", "未配置 VOICE_MODEL_2")
            return self.model_2
        if value:
            return value
        raise TTSError("BAD_REQUEST", "model 不能为空")

    @staticmethod
    def default_voice(model: str) -> str:
        return "alex" if "moss" in str(model).lower() else "claire"

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json; charset=utf-8",
        }

    def synthesize(
        self,
        text: str,
        *,
        model: str = "1",
        voice: str | None = None,
        speed: float = 1.0,
        gain: float = 0.0,
        timeout: float | None = None,
    ) -> SpeechResult:
        text = str(text or "").strip()
        if not text:
            raise TTSError("BAD_REQUEST", "朗读文本不能为空")
        if not 0.25 <= float(speed) <= 4.0:
            raise TTSError("BAD_REQUEST", "speed 必须在 0.25–4.0 之间")
        if not -10.0 <= float(gain) <= 10.0:
            raise TTSError("BAD_REQUEST", "gain 必须在 -10–10 dB 之间")
        request_timeout = float(timeout if timeout is not None else self.timeout)
        if request_timeout <= 0:
            raise TTSError("BAD_REQUEST", "timeout 必须大于 0")

        model_id = self.resolve_model(model)
        voice_id = str(voice or self.default_voice(model_id)).strip()
        if ":" not in voice_id:
            voice_id = f"{model_id}:{voice_id}"

        payload = {
            "model": model_id,
            "input": text,
            "voice": voice_id,
            "response_format": "mp3",
            "sample_rate": 44100,
            "speed": float(speed),
            "gain": float(gain),
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")

        last_reason = "未知错误"
        for attempt in range(1, self.max_attempts + 1):
            try:
                response = request(
                    "POST",
                    self.endpoint,
                    headers=self._headers(),
                    data=body,
                    timeout=request_timeout,
                    max_bytes=16 * 1024 * 1024,
                )
            except HttpError as exc:
                if is_retryable(exc) and attempt < self.max_attempts:
                    time.sleep(retry_delay(attempt, exc.headers))
                    continue
                code, hint = classify_http_error(exc.status)
                raise TTSError(
                    code,
                    redact(error_message_from_body(exc.body), [self.api_key]),
                    status=exc.status,
                    hint=hint,
                ) from None

            data = response.body
            if is_mp3(data):
                return SpeechResult(
                    data=data,
                    model=model_id,
                    voice=voice_id,
                    trace_id=response.headers.get("x-siliconcloud-trace-id"),
                    latency_ms=response.elapsed_ms,
                    endpoint=self.endpoint,
                )

            last_reason = "接口未返回有效 MP3 音频"
            if attempt < self.max_attempts:
                time.sleep(retry_delay(attempt))
                continue

        raise TTSError("BAD_AUDIO", last_reason)
