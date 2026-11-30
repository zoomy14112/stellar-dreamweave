"""视觉小说脚本：数据结构、校验与安全序列化。

脚本是构建器的唯一输入。所有文本都会在播放器中通过 textContent 渲染；
这里只做结构校验，不把文本当 HTML。
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any, Mapping

SCHEMA_VERSION = 1
STEP_TYPES = {
    "narration",
    "dialogue",
    "show",
    "hide",
    "background",
    "choice",
    "jump",
    "end",
    "wait",
    "bgm",
    "sfx",
}
POSITIONS = {"left", "center", "right"}
NARRATION_MODES = {"normal", "thought"}
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


class VNError(ValueError):
    pass


def _text(value: Any, *, limit: int = 4000) -> str:
    return str(value or "").strip()[:limit]


def empty_script(title: str = "未命名视觉小说", author: str = "星辰织影") -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "meta": {"title": title, "author": author, "style": ""},
        "characters": {},
        "scenes": [],
    }


def make_step(kind: str, **fields: Any) -> dict[str, Any]:
    kind = str(kind or "").strip()
    if kind not in STEP_TYPES:
        raise VNError(f"未知步骤类型：{kind}")
    step: dict[str, Any] = {"type": kind}
    for key, value in fields.items():
        if value is not None:
            step[key] = value
    return step


def validate_script(script: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(script, Mapping):
        return ["脚本必须是 JSON 对象"]
    if int(script.get("schema_version") or 0) != SCHEMA_VERSION:
        errors.append(f"schema_version 必须是 {SCHEMA_VERSION}")
    meta = script.get("meta")
    if not isinstance(meta, Mapping):
        errors.append("meta 必须是对象")
        meta = {}
    if not _text(meta.get("title")):
        errors.append("meta.title 不能为空")

    characters = script.get("characters")
    if not isinstance(characters, Mapping):
        errors.append("characters 必须是对象")
        characters = {}
    char_ids: set[str] = set()
    for raw_id, value in characters.items():
        cid = str(raw_id)
        char_ids.add(cid)
        if not ID_RE.match(cid):
            errors.append(f"人物 ID 非法：{cid!r}")
        if not isinstance(value, Mapping):
            errors.append(f"人物 {cid} 必须是对象")
            continue
        if not _text(value.get("name")):
            errors.append(f"人物 {cid} 缺少 name")

    scenes = script.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        errors.append("scenes 必须是非空数组")
        scenes = []
    scenes = [scene for scene in scenes if isinstance(scene, Mapping)]
    scene_ids: set[str] = set()
    for index, scene in enumerate(scenes, 1):
        sid = _text(scene.get("id"))
        if not sid:
            continue
        if not ID_RE.match(sid):
            errors.append(f"场景 ID 非法：{sid!r}")
        if sid in scene_ids:
            errors.append(f"场景 ID 重复：{sid}")
        scene_ids.add(sid)

    for index, scene in enumerate(scenes, 1):
        sid = _text(scene.get("id"))
        if not sid:
            errors.append(f"第 {index} 个场景缺少 id")
            continue
        steps = scene.get("steps")
        if not isinstance(steps, list) or not steps:
            errors.append(f"场景 {sid} 的 steps 必须是非空数组")
            continue
        for step_index, step in enumerate(steps, 1):
            prefix = f"场景 {sid} 第 {step_index} 步"
            if not isinstance(step, Mapping):
                errors.append(f"{prefix} 必须是对象")
                continue
            kind = _text(step.get("type"))
            if kind not in STEP_TYPES:
                errors.append(f"{prefix} 类型未知：{kind!r}")
                continue
            if kind in {"narration", "dialogue"}:
                text = _text(step.get("text"), limit=8000)
                if not text:
                    errors.append(f"{prefix} 文本不能为空")
                position = _text(step.get("position"))
                if position and position not in POSITIONS:
                    errors.append(f"{prefix} position 只能是 left/center/right")
                if kind == "dialogue":
                    speaker = _text(step.get("speaker"))
                    if speaker not in char_ids:
                        errors.append(f"{prefix} 说话人不存在：{speaker!r}")
                else:
                    speaker = _text(step.get("speaker"))
                    if speaker and speaker not in char_ids:
                        errors.append(f"{prefix} 旁白人物不存在：{speaker!r}")
                    mode = _text(step.get("mode"))
                    if mode and mode not in NARRATION_MODES:
                        errors.append(f"{prefix} mode 只能是 normal/thought")
                    if mode == "thought" and not speaker:
                        errors.append(f"{prefix} 心声缺少 speaker，无法显示对应人物立绘")
            elif kind == "show":
                cid = _text(step.get("character"))
                if cid not in char_ids:
                    errors.append(f"{prefix} 人物不存在：{cid!r}")
                position = _text(step.get("position") or "center")
                if position not in POSITIONS:
                    errors.append(f"{prefix} position 只能是 left/center/right")
            elif kind == "hide":
                cid = _text(step.get("character"))
                if cid and cid not in char_ids:
                    errors.append(f"{prefix} 人物不存在：{cid!r}")
            elif kind == "choice":
                options = step.get("options")
                if not isinstance(options, list) or len(options) < 2:
                    errors.append(f"{prefix} choice 至少需要两个选项")
                    continue
                for option in options:
                    if not isinstance(option, Mapping):
                        errors.append(f"{prefix} 选项必须是对象")
                        continue
                    if not _text(option.get("text")):
                        errors.append(f"{prefix} 选项文本不能为空")
                    target = _text(option.get("goto"))
                    if target and target not in scene_ids:
                        errors.append(f"{prefix} 选项跳转目标不存在：{target!r}")
            elif kind == "jump":
                target = _text(step.get("target"))
                if not target:
                    errors.append(f"{prefix} jump 缺少 target")
                elif target not in scene_ids:
                    errors.append(f"{prefix} jump 目标不存在：{target!r}")
            elif kind in {"wait", "bgm", "sfx"}:
                if kind == "wait":
                    try:
                        ms = int(step.get("ms") or 0)
                    except (TypeError, ValueError):
                        ms = 0
                    if not 0 <= ms <= 10000:
                        errors.append(f"{prefix} wait.ms 必须在 0–10000")
            elif kind == "background":
                if not _text(step.get("asset")):
                    errors.append(f"{prefix} background 缺少 asset")
    return errors


def assert_valid(script: Any) -> dict[str, Any]:
    errors = validate_script(script)
    if errors:
        raise VNError("；".join(errors[:20]))
    return copy.deepcopy(dict(script))


def load_script(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise VNError(f"读取 VN 脚本失败：{exc}") from exc
    return assert_valid(value)


def save_script(path: Path, script: dict[str, Any]) -> None:
    value = assert_valid(script)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def script_stats(script: Mapping[str, Any]) -> dict[str, Any]:
    scenes = list(script.get("scenes") or [])
    steps = [step for scene in scenes for step in scene.get("steps", []) if isinstance(step, dict)]
    dialogue = [step for step in steps if step.get("type") == "dialogue"]
    narration = [step for step in steps if step.get("type") == "narration"]
    thoughts = [
        step
        for step in narration
        if str(step.get("mode") or "") == "thought"
    ]
    backgrounds = {
        str(scene.get("background"))
        for scene in scenes
        if isinstance(scene, Mapping) and scene.get("background")
    }
    chars = sum(len(str(step.get("text") or "")) for step in dialogue + narration)
    return {
        "scenes": len(scenes),
        "steps": len(steps),
        "dialogue": len(dialogue),
        "narration": len(narration),
        "thoughts": len(thoughts),
        "backgrounds": len(backgrounds),
        "characters": len(script.get("characters") or {}),
        "text_chars": chars,
    }


def safe_json_for_html(value: Any) -> str:
    """JSON 内嵌到 <script> 时转义结束标签，避免提前闭合。"""
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return text.replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
