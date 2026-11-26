"""极简 JSON Schema 校验器。

只覆盖项目用到的关键字：type/required/properties/items/enum/minLength/
maxLength/minItems/maxItems/minimum/maximum。避免引入 jsonschema 依赖，
同时让 Skill 的 schema.json 真正参与运行时校验。
"""

from __future__ import annotations

from typing import Any, Mapping


def _type_name(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _matches_type(value: Any, expected: str) -> bool:
    if expected == "null":
        return value is None
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "string":
        return isinstance(value, str)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    return True


def validate_schema(value: Any, schema: Mapping[str, Any], path: str = "$") -> list[str]:
    """返回错误字符串列表；空列表表示通过。"""
    errors: list[str] = []
    if not isinstance(schema, Mapping):
        return [f"{path}: schema 必须是对象"]

    expected = schema.get("type")
    if expected is not None:
        expected_types = expected if isinstance(expected, list) else [expected]
        if not any(_matches_type(value, str(item)) for item in expected_types):
            errors.append(
                f"{path}: 期望类型 {'/'.join(map(str, expected_types))}，实际 {_type_name(value)}"
            )
            return errors

    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: 值 {value!r} 不在枚举 {schema['enum']!r} 中")

    if isinstance(value, str):
        if "minLength" in schema and len(value) < int(schema["minLength"]):
            errors.append(f"{path}: 字符串长度 {len(value)} 小于 {schema['minLength']}")
        if "maxLength" in schema and len(value) > int(schema["maxLength"]):
            errors.append(f"{path}: 字符串长度 {len(value)} 大于 {schema['maxLength']}")

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: {value} 小于最小值 {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path}: {value} 大于最大值 {schema['maximum']}")

    if isinstance(value, list):
        if "minItems" in schema and len(value) < int(schema["minItems"]):
            errors.append(f"{path}: 数组长度 {len(value)} 小于 {schema['minItems']}")
        if "maxItems" in schema and len(value) > int(schema["maxItems"]):
            errors.append(f"{path}: 数组长度 {len(value)} 大于 {schema['maxItems']}")
        item_schema = schema.get("items")
        if isinstance(item_schema, Mapping):
            for index, item in enumerate(value):
                errors.extend(validate_schema(item, item_schema, f"{path}[{index}]"))

    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}: 缺少必需字段 {key!r}")
        properties = schema.get("properties")
        if isinstance(properties, Mapping):
            for key, sub_schema in properties.items():
                if key in value and isinstance(sub_schema, Mapping):
                    errors.extend(validate_schema(value[key], sub_schema, f"{path}.{key}"))

    return errors
