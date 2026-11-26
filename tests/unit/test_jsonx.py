from __future__ import annotations

import unittest

from studio.llm.jsonx import (
    JSONExtractError,
    extract_json,
    extract_json_object,
    strip_fences,
)


class JsonExtractionTests(unittest.TestCase):
    def test_plain_object(self) -> None:
        self.assertEqual(extract_json('{"a": 1}'), {"a": 1})

    def test_fenced_object(self) -> None:
        text = '```json\n{"a": 1, "b": "x"}\n```'
        self.assertEqual(extract_json(text), {"a": 1, "b": "x"})

    def test_leading_explanation(self) -> None:
        text = '好的，结果如下：\n{"a": 2}\n希望有帮助。'
        self.assertEqual(extract_json(text), {"a": 2})

    def test_nested_and_string_braces(self) -> None:
        text = 'prefix {"a": {"b": 3}, "text": "a } b"} suffix'
        self.assertEqual(
            extract_json(text),
            {"a": {"b": 3}, "text": "a } b"},
        )

    def test_array(self) -> None:
        self.assertEqual(extract_json("[1, 2, 3]"), [1, 2, 3])

    def test_object_required(self) -> None:
        with self.assertRaises(JSONExtractError):
            extract_json_object("[1, 2]")

    def test_empty(self) -> None:
        with self.assertRaises(JSONExtractError):
            extract_json("")

    def test_invalid(self) -> None:
        with self.assertRaises(JSONExtractError):
            extract_json("没有 JSON")

    def test_strip_fences_plain(self) -> None:
        self.assertEqual(strip_fences("  {\"a\":1}  "), '{"a":1}')


if __name__ == "__main__":
    unittest.main()
