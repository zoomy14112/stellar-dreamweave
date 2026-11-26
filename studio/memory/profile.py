"""用户画像：只影响默认值与提示词摘要，不替代用户的明确指令。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_PROFILE = Path(__file__).resolve().parents[2] / "data" / "profiles" / "default.json"
PRESETS_FILE = Path(__file__).resolve().parents[2] / "data" / "profiles" / "presets.json"


@dataclass
class Profile:
    id: str = "default"
    label: str = "默认创作者"
    preferred_genres: list[str] = field(default_factory=list)
    preferred_length: str = "short"
    rating: str = "general"
    taboos: list[str] = field(default_factory=list)
    language: str = "zh"
    address: str = ""

    @classmethod
    def from_dict(cls, value: dict) -> "Profile":
        return cls(
            id=str(value.get("id") or "default"),
            label=str(value.get("label") or "默认创作者"),
            preferred_genres=[str(item) for item in value.get("preferred_genres", [])],
            preferred_length=str(value.get("preferred_length") or "short"),
            rating=str(value.get("rating") or "general"),
            taboos=[str(item) for item in value.get("taboos", [])],
            language=str(value.get("language") or "zh"),
            address=str(value.get("address") or ""),
        )

    @classmethod
    def load(cls, path: Path | None = None) -> "Profile":
        target = Path(path) if path is not None else DEFAULT_PROFILE
        if not target.is_file():
            return cls()
        try:
            value = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls()
        if not isinstance(value, dict):
            return cls()
        return cls.from_dict(value)

    @classmethod
    def presets(cls, path: Path | None = None) -> list["Profile"]:
        target = Path(path) if path is not None else PRESETS_FILE
        if not target.is_file():
            return []
        try:
            value = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        items = value.get("presets") if isinstance(value, dict) else None
        return [cls.from_dict(item) for item in items or [] if isinstance(item, dict)]

    @classmethod
    def from_preset(cls, name: str, path: Path | None = None) -> "Profile":
        target = str(name or "").strip()
        for preset in cls.presets(path):
            if target in {preset.id, preset.label}:
                return preset
        raise ValueError(f"未知用户画像预设：{name!r}")

    def summary(self) -> str:
        parts = [f"画像：{self.label}"]
        if self.preferred_genres:
            parts.append("偏好题材：" + "、".join(self.preferred_genres))
        parts.append(f"偏好长度：{self.preferred_length}")
        parts.append(f"内容分级：{self.rating}")
        if self.taboos:
            parts.append("禁忌：" + "、".join(self.taboos))
        return "；".join(parts) + "。"
