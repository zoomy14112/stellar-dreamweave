from __future__ import annotations

import unittest

from studio.schema import validate_schema


class SchemaTests(unittest.TestCase):
    def test_valid_object(self) -> None:
        schema = {
            "type": "object",
            "required": ["name", "age"],
            "properties": {
                "name": {"type": "string", "minLength": 1},
                "age": {"type": "integer", "minimum": 0, "maximum": 130},
                "tags": {"type": "array", "items": {"type": "string"}},
            },
        }
        self.assertEqual(
            validate_schema({"name": "沈砚", "age": 27, "tags": ["剑客"]}, schema),
            [],
        )

    def test_missing_and_wrong_types(self) -> None:
        schema = {
            "type": "object",
            "required": ["name", "age"],
            "properties": {
                "name": {"type": "string"},
                "age": {"type": "integer"},
            },
        }
        errors = validate_schema({"name": 3}, schema)
        self.assertTrue(any("缺少必需字段 'age'" in error for error in errors))
        self.assertTrue(any("$.name" in error for error in errors))

    def test_enum_and_limits(self) -> None:
        schema = {
            "type": "object",
            "required": ["verdict", "score"],
            "properties": {
                "verdict": {"type": "string", "enum": ["pass", "revise"]},
                "score": {"type": "integer", "minimum": 0, "maximum": 100},
            },
        }
        self.assertEqual(validate_schema({"verdict": "pass", "score": 0}, schema), [])
        self.assertTrue(validate_schema({"verdict": "no", "score": 101}, schema))

    def test_bool_is_not_integer(self) -> None:
        errors = validate_schema(True, {"type": "integer"})
        self.assertTrue(errors)

    def test_array_items(self) -> None:
        schema = {"type": "array", "items": {"type": "string"}, "minItems": 1}
        self.assertEqual(validate_schema(["a"], schema), [])
        self.assertTrue(validate_schema([], schema))
        self.assertTrue(validate_schema(["a", 2], schema))

    def test_nested_path(self) -> None:
        schema = {
            "type": "object",
            "properties": {
                "world": {
                    "type": "object",
                    "required": ["rules"],
                    "properties": {"rules": {"type": "array", "minItems": 1}},
                }
            },
        }
        errors = validate_schema({"world": {"rules": []}}, schema)
        self.assertTrue(any("$.world.rules" in error for error in errors))

    def test_union_type_with_object_required(self) -> None:
        schema = {
            "type": "array",
            "items": {
                "type": ["string", "object"],
                "required": ["text"],
                "properties": {"text": {"type": "string"}},
            },
        }
        self.assertEqual(validate_schema(["旁白", {"text": "心声"}], schema), [])
        self.assertTrue(validate_schema([{"nope": 1}], schema))

    def test_optional_properties_ignored_when_absent(self) -> None:
        schema = {
            "type": "object",
            "properties": {"a": {"type": "string"}},
        }
        self.assertEqual(validate_schema({}, schema), [])


if __name__ == "__main__":
    unittest.main()
