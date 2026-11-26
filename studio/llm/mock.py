"""确定性 Mock 文本客户端：P0 用于无密钥启动与测试。"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from .client import TextResult


class MockTextClient:
    """按队列返回固定文本；队列空时给出可读的 Mock 占位。"""

    def __init__(
        self,
        responses: Sequence[str] | None = None,
        *,
        model: str = "mock-model",
        protocol: str = "mock",
    ) -> None:
        self._responses = list(responses or [])
        self.model = model
        self.protocol = protocol

    @property
    def endpoint(self) -> str:
        return "mock://text"

    def complete(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        system: str | None = None,
        temperature: float = 0.6,
        max_tokens: int | None = None,
        top_p: float | None = None,
        timeout: float | None = None,
    ) -> TextResult:
        if self._responses:
            text = self._responses.pop(0)
        else:
            text = "（Mock）星辰织影已收到请求；真实模型将在配置密钥后接入。"
        return TextResult(
            text=text,
            model=self.model,
            protocol=self.protocol,
            input_tokens=0,
            output_tokens=0,
            finish_reason="stop",
            latency_ms=0,
            endpoint=self.endpoint,
            auth_style="none",
            thinking_supported=None,
            warnings=("mock",),
        )
