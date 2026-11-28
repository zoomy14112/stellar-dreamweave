"""流水线取消信号。"""

from __future__ import annotations


class PipelineCancelled(RuntimeError):
    def __init__(self, stage: str = "", message: str = "任务已取消") -> None:
        super().__init__(message)
        self.stage = stage
        self.message = message
