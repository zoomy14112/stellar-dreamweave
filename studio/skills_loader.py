"""六个角色 Skill 的加载器。

只解析受限 YAML 子集（标量、引号字符串、`[a, b]` 内联列表），避免引入
PyYAML；`SKILL.md` 正文原样作为角色系统提示词的一部分。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

SKILLS_ROOT = Path(__file__).resolve().parent / "skills"
REQUIRED_SKILLS = ("preprocess", "screenwrite", "supervise", "direct", "illustrate", "voice")
_REQUIRED_FIELDS = ("name", "description", "role", "version", "schema")
_INT_RE = re.compile(r"^-?\d+$")
_FLOAT_RE = re.compile(r"^-?\d+\.\d+$")


class SkillError(ValueError):
    """Skill 缺失、frontmatter 非法或 schema 无法加载。"""


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    role: str
    version: str
    triggers: tuple[str, ...]
    tools: tuple[str, ...]
    temperature: float
    max_tokens: int
    schema: Mapping[str, Any]
    body: str
    directory: Path
    schema_path: Path


def _parse_value(raw: str) -> Any:
    value = raw.strip()
    if value.startswith("[") and value.endswith("]"):
        inner = value[1:-1].strip()
        items: list[str] = []
        if inner:
            for part in inner.split(","):
                item = part.strip()
                if len(item) >= 2 and item[0] == item[-1] and item[0] in {"'", '"'}:
                    item = item[1:-1]
                items.append(item)
        return items
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    lowered = value.lower()
    if lowered in {"true", "false"}:
        return lowered == "true"
    if _INT_RE.match(value):
        return int(value)
    if _FLOAT_RE.match(value):
        return float(value)
    return value


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """解析 `---` 包起来的 frontmatter 与正文。"""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise SkillError("SKILL.md 必须以 --- frontmatter 开头")
    end = next((index for index in range(1, len(lines)) if lines[index].strip() == "---"), None)
    if end is None:
        raise SkillError("SKILL.md frontmatter 缺少结束的 ---")

    header: dict[str, Any] = {}
    for raw in lines[1:end]:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition(":")
        if not separator:
            raise SkillError(f"无法解析 frontmatter 行：{raw!r}")
        header[key.strip()] = _parse_value(value)

    body = "\n".join(lines[end + 1 :]).strip()
    if not body:
        raise SkillError("SKILL.md 正文为空")
    return header, body


def load_skill(directory: Path) -> Skill:
    directory = Path(directory)
    skill_file = directory / "SKILL.md"
    if not skill_file.is_file():
        raise SkillError(f"缺少 {skill_file}")

    try:
        header, body = parse_frontmatter(skill_file.read_text(encoding="utf-8"))
    except OSError as exc:
        raise SkillError(f"读取 {skill_file} 失败：{exc}") from exc

    missing = [field for field in _REQUIRED_FIELDS if not header.get(field)]
    if missing:
        raise SkillError(f"{skill_file} 缺少字段：{', '.join(missing)}")

    name = str(header["name"]).strip()
    if name != directory.name:
        raise SkillError(f"Skill name {name!r} 与目录名 {directory.name!r} 不一致")

    schema_name = str(header["schema"]).strip()
    schema_path = directory / schema_name
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise SkillError(f"读取 {schema_path} 失败：{exc}") from exc
    except json.JSONDecodeError as exc:
        raise SkillError(f"{schema_path} 不是合法 JSON：{exc}") from exc
    if not isinstance(schema, dict):
        raise SkillError(f"{schema_path} 必须是 JSON 对象")

    triggers = header.get("triggers") or []
    tools = header.get("tools") or []
    if not isinstance(triggers, list) or not isinstance(tools, list):
        raise SkillError(f"{skill_file} 的 triggers/tools 必须是内联列表")

    try:
        temperature = float(header.get("temperature", 0.5))
        max_tokens = int(header.get("max_tokens", 3000))
    except (TypeError, ValueError) as exc:
        raise SkillError(f"{skill_file} 的 temperature/max_tokens 非法") from exc
    if not 0.0 <= temperature <= 2.0:
        raise SkillError(f"{skill_file} 的 temperature 超出 0–2")
    if max_tokens <= 0:
        raise SkillError(f"{skill_file} 的 max_tokens 必须大于 0")

    return Skill(
        name=name,
        description=str(header["description"]),
        role=str(header["role"]),
        version=str(header["version"]),
        triggers=tuple(str(item) for item in triggers),
        tools=tuple(str(item) for item in tools),
        temperature=temperature,
        max_tokens=max_tokens,
        schema=schema,
        body=body,
        directory=directory,
        schema_path=schema_path,
    )


def load_all_skills(root: Path | None = None) -> dict[str, Skill]:
    base = Path(root) if root is not None else SKILLS_ROOT
    missing = [name for name in REQUIRED_SKILLS if not (base / name / "SKILL.md").is_file()]
    if missing:
        raise SkillError(f"缺少 Skill：{', '.join(missing)}（根目录：{base}）")
    return {name: load_skill(base / name) for name in REQUIRED_SKILLS}
