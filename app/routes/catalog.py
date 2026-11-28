"""技能库、风格预设与用户画像。"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.errors import ApiError
from studio.memory.profile import DEFAULT_PROFILE, PRESETS_FILE, Profile
from studio.skills_loader import SkillError, load_all_skills
from studio.styles import style_choices

PROFILE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,60}$")


def skills_payload() -> list[dict[str, Any]]:
    try:
        skills = load_all_skills()
    except SkillError as exc:
        raise ApiError("SKILL_ERROR", str(exc), status=500) from exc
    result = []
    for skill in skills.values():
        result.append(
            {
                "name": skill.name,
                "description": skill.description,
                "role": skill.role,
                "version": skill.version,
                "triggers": list(skill.triggers),
                "tools": list(skill.tools),
                "temperature": skill.temperature,
                "max_tokens": skill.max_tokens,
                "body": skill.body,
                "schema": skill.schema,
            }
        )
    return result


def styles_payload() -> list[dict[str, Any]]:
    return style_choices()


def _profile_path(settings: Any, profile_id: str) -> Path:
    if not PROFILE_ID_RE.match(str(profile_id or "")):
        raise ApiError("BAD_PROFILE_ID", "画像 ID 非法", status=400)
    return Path(settings.data_root) / "profiles" / f"{profile_id}.json"


def _profile_summary(profile: Profile) -> dict[str, Any]:
    return {
        "id": profile.id,
        "label": profile.label,
        "preferred_genres": profile.preferred_genres,
        "preferred_length": profile.preferred_length,
        "rating": profile.rating,
        "taboos": profile.taboos,
        "language": profile.language,
        "address": profile.address,
    }


def profiles_payload(settings: Any) -> list[dict[str, Any]]:
    items: dict[str, Profile] = {}
    default = Profile.load()
    items[default.id] = default
    for preset in Profile.presets():
        items[preset.id] = preset
    root = Path(settings.data_root) / "profiles"
    if root.is_dir():
        for path in sorted(root.glob("*.json")):
            if path in {DEFAULT_PROFILE, PRESETS_FILE}:
                continue
            try:
                value = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(value, dict):
                profile = Profile.from_dict(value)
                items[profile.id] = profile
    return [_profile_summary(profile) for profile in items.values()]


def get_profile(settings: Any, profile_id: str) -> dict[str, Any]:
    if profile_id == "default":
        return _profile_summary(Profile.load())
    for preset in Profile.presets():
        if profile_id in {preset.id, preset.label}:
            return _profile_summary(preset)
    path = _profile_path(settings, profile_id)
    if not path.is_file():
        raise ApiError("PROFILE_NOT_FOUND", f"画像不存在：{profile_id}", status=404)
    try:
        return _profile_summary(Profile.from_dict(json.loads(path.read_text(encoding="utf-8"))))
    except (OSError, json.JSONDecodeError) as exc:
        raise ApiError("PROFILE_ERROR", f"读取画像失败：{exc}", status=500) from exc


def save_profile(settings: Any, profile_id: str, body: dict[str, Any]) -> dict[str, Any]:
    path = _profile_path(settings, profile_id)
    value = dict(body or {})
    value["id"] = profile_id
    profile = Profile.from_dict(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_profile_summary(profile), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return _profile_summary(profile)
