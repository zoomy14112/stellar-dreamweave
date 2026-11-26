"""创作参数：保守—发散滑杆到分角色 temperature 的映射。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

ROLE_TEMPERATURE_RANGES: dict[str, tuple[float, float]] = {
    "preprocess": (0.1, 0.5),
    "screenwrite": (0.2, 1.0),
    "supervise": (0.1, 0.1),
    "direct": (0.2, 1.0),
    "illustrate": (0.2, 0.7),
    "voice": (0.2, 0.2),
}

LENGTHS = {"short", "medium", "long"}
RATINGS = {"general", "mild"}


class ParamsError(ValueError):
    pass


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def dial_temperature(role: str, dial: int | float, *, model_max: float = 1.0) -> float:
    """把 0–100 滑杆映射到角色温度，并按模型上限截断。"""
    if role not in ROLE_TEMPERATURE_RANGES:
        raise ParamsError(f"未知角色：{role}")
    try:
        value = float(dial)
    except (TypeError, ValueError) as exc:
        raise ParamsError("dial 必须是 0–100 的数字") from exc
    if not 0.0 <= value <= 100.0:
        raise ParamsError("dial 必须在 0–100 之间")
    low, high = ROLE_TEMPERATURE_RANGES[role]
    mapped = low + (high - low) * value / 100.0
    upper = max(low, min(high, float(model_max)))
    return round(clamp(mapped, low, upper), 2)


@dataclass
class ProjectParams:
    dial: int = 50
    style: str = "auto"
    length: str = "short"
    chapters: int = 3
    rating: str = "general"
    search: bool = True
    pov: str = "third"
    tense: str = "past"
    custom_style: str = ""
    vn_tier: str = "standard"
    voice_mode: str = "key"
    extras: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not 0 <= int(self.dial) <= 100:
            raise ParamsError("dial 必须在 0–100 之间")
        if not 1 <= int(self.chapters) <= 12:
            raise ParamsError("chapters 必须在 1–12 之间")
        if self.length not in LENGTHS:
            raise ParamsError(f"length 只能是 {'/'.join(sorted(LENGTHS))}")
        if self.rating not in RATINGS:
            raise ParamsError(f"rating 只能是 {'/'.join(sorted(RATINGS))}")

    @classmethod
    def from_dict(cls, value: Mapping[str, Any] | None) -> "ProjectParams":
        data = dict(value or {})
        dial = int(data.get("dial", 50))
        chapters = int(data.get("chapters", 3))
        length = str(data.get("length", "short")).strip().lower()
        rating = str(data.get("rating", "general")).strip().lower()
        if not 0 <= dial <= 100:
            raise ParamsError("dial 必须在 0–100 之间")
        if not 1 <= chapters <= 12:
            raise ParamsError("chapters 必须在 1–12 之间")
        if length not in LENGTHS:
            raise ParamsError(f"length 只能是 {'/'.join(sorted(LENGTHS))}")
        if rating not in RATINGS:
            raise ParamsError(f"rating 只能是 {'/'.join(sorted(RATINGS))}")
        known = {
            "dial", "style", "length", "chapters", "rating", "search",
            "pov", "tense", "custom_style", "vn_tier", "voice_mode",
        }
        extras = {key: val for key, val in data.items() if key not in known}
        return cls(
            dial=dial,
            style=str(data.get("style", "auto")).strip() or "auto",
            length=length,
            chapters=chapters,
            rating=rating,
            search=bool(data.get("search", True)),
            pov=str(data.get("pov", "third")).strip() or "third",
            tense=str(data.get("tense", "past")).strip() or "past",
            custom_style=str(data.get("custom_style", "")).strip(),
            vn_tier=str(data.get("vn_tier", "standard")).strip() or "standard",
            voice_mode=str(data.get("voice_mode", "key")).strip() or "key",
            extras=extras,
        )

    def to_dict(self) -> dict[str, Any]:
        result = {
            "dial": self.dial,
            "style": self.style,
            "length": self.length,
            "chapters": self.chapters,
            "rating": self.rating,
            "search": self.search,
            "pov": self.pov,
            "tense": self.tense,
            "custom_style": self.custom_style,
            "vn_tier": self.vn_tier,
            "voice_mode": self.voice_mode,
        }
        result.update(self.extras)
        return result

    def temperature(self, role: str, *, model_max: float = 1.0) -> float:
        return dial_temperature(role, self.dial, model_max=model_max)
