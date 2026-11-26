"""项目对话历史：chat.jsonl 的追加、读取与上下文摘要。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from studio.ids import now_iso


@dataclass(frozen=True)
class ChatMessage:
    role: str
    content: str
    time: str = ""

    def to_dict(self) -> dict[str, str]:
        return {"role": self.role, "content": self.content, "time": self.time}


class ChatSession:
    def __init__(self, project: Any) -> None:
        self.project = project
        self.path = "chat.jsonl"

    def append(self, role: str, content: str) -> ChatMessage:
        message = ChatMessage(role=str(role), content=str(content), time=now_iso())
        self.project.append_jsonl(
            self.path,
            {"time": message.time, "role": message.role, "content": message.content},
        )
        return message

    def history(self, limit: int | None = None) -> list[ChatMessage]:
        path = self.project.path(self.path)
        if not path.is_file():
            return []
        messages: list[ChatMessage] = []
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    value = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(value, dict):
                    continue
                role = str(value.get("role") or "")
                content = str(value.get("content") or "")
                if role in {"user", "assistant"} and content:
                    messages.append(
                        ChatMessage(role=role, content=content, time=str(value.get("time") or ""))
                    )
        except OSError:
            return []
        if limit is not None and limit > 0:
            messages = messages[-limit:]
        return messages

    def render_history(self, limit: int = 8) -> str:
        messages = self.history(limit=limit)
        if not messages:
            return "暂无对话。"
        labels = {"user": "用户", "assistant": "制作人"}
        return "\n".join(
            f"{labels.get(message.role, message.role)}：{message.content}" for message in messages
        )
