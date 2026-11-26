"""从模型输出里提取 JSON：容忍围栏、前后说明与嵌套括号。"""

from __future__ import annotations

import json
from typing import Any


class JSONExtractError(ValueError):
    """输出中找不到可解析的 JSON。"""


def strip_fences(text: str) -> str:
    value = str(text or "").strip()
    if not value.startswith("```"):
        return value
    lines = value.splitlines()
    if lines and lines[0].startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip().startswith("```"):
        lines = lines[:-1]
    return "\n".join(lines).strip()


def _find_balanced(text: str, start: int) -> str | None:
    opener = text[start]
    closer = "}" if opener == "{" else "]"
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == opener:
            depth += 1
        elif char == closer:
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
    return None


def extract_json(text: str) -> Any:
    """返回第一个可解析的 JSON 对象/数组。

    先尝试整段解析；失败后从第一个 ``{``/``[`` 起做括号平衡扫描，避免
    “模型先解释两句再给 JSON”时整个响应被丢弃。
    """
    value = strip_fences(text)
    if not value:
        raise JSONExtractError("模型输出为空")

    try:
        return json.loads(value)
    except json.JSONDecodeError:
        pass

    for index, char in enumerate(value):
        if char not in "{[":
            continue
        candidate = _find_balanced(value, index)
        if candidate is None:
            continue
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue
    raise JSONExtractError("模型输出中没有可解析的 JSON")


def extract_json_object(text: str) -> dict[str, Any]:
    value = extract_json(text)
    if not isinstance(value, dict):
        raise JSONExtractError("期望 JSON 对象，实际得到数组或其他类型")
    return value
