"""Agent JSONL 日志：写入失败不阻断主流程，写入前做密钥脱敏。"""

from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from studio.net import redact


def text_hash(text: str) -> str:
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()[:16]


class AgentLogger:
    def __init__(self, path: Path, *, secrets: Iterable[str] = ()) -> None:
        self.path = Path(path)
        self.secrets = tuple(secret for secret in secrets if secret)
        self._lock = threading.Lock()
        self.last_error: str | None = None

    def log(self, event: dict[str, Any]) -> None:
        record = {
            "time": datetime.now().astimezone().isoformat(timespec="seconds"),
            **event,
        }
        try:
            line = json.dumps(record, ensure_ascii=False, default=str)
            line = redact(line, self.secrets)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self._lock:
                with self.path.open("a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
        except OSError as exc:  # 日志失败不能打断创作
            self.last_error = str(exc)
