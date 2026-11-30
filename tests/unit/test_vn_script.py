from __future__ import annotations

import unittest

from studio.vn.script import (
    VNError,
    assert_valid,
    make_step,
    safe_json_for_html,
    validate_script,
)


def _script(**overrides):
    value = {
        "schema_version": 1,
        "meta": {"title": "测试", "author": "星辰织影"},
        "characters": {
            "CH-001": {"name": "沈砚", "sprite": "characters/CH-001.png"},
            "CH-002": {"name": "阿棠"},
        },
        "scenes": [
            {
                "id": "S01",
                "background": "backgrounds/S01.png",
                "steps": [
                    {"type": "narration", "text": "雨声。"},
                    {"type": "show", "character": "CH-001", "position": "center"},
                    {"type": "dialogue", "speaker": "CH-001", "text": "谁？"},
                    {"type": "choice", "prompt": "开口吗？", "options": [
                        {"text": "开口", "goto": "S02"},
                        {"text": "沉默", "goto": "S02"},
                    ]},
                ],
            },
            {
                "id": "S02",
                "steps": [
                    {"type": "jump", "target": "S03"},
                ],
            },
            {
                "id": "S03",
                "steps": [{"type": "end"}],
            },
        ],
    }
    value.update(overrides)
    return value


class VNScriptTests(unittest.TestCase):
    def test_valid_script_with_forward_jumps(self) -> None:
        self.assertEqual(validate_script(_script()), [])
        self.assertEqual(assert_valid(_script())["meta"]["title"], "测试")

    def test_missing_speaker(self) -> None:
        value = _script()
        value["scenes"][0]["steps"][2]["speaker"] = "CH-999"
        errors = validate_script(value)
        self.assertTrue(any("说话人不存在" in error for error in errors))

    def test_duplicate_scene_and_bad_jump(self) -> None:
        value = _script()
        value["scenes"][1]["id"] = "S01"
        value["scenes"][0]["steps"][3]["options"][0]["goto"] = "NOPE"
        errors = validate_script(value)
        self.assertTrue(any("重复" in error for error in errors))
        self.assertTrue(any("跳转目标不存在" in error for error in errors))

    def test_bad_shape(self) -> None:
        self.assertTrue(validate_script([]))
        value = _script(meta={}, scenes=[])
        errors = validate_script(value)
        self.assertTrue(any("title" in error for error in errors))
        self.assertTrue(any("scenes" in error for error in errors))

    def test_thought_narration_with_portrait(self) -> None:
        value = _script()
        value["scenes"][0]["steps"].insert(
            1,
            {
                "type": "narration",
                "mode": "thought",
                "speaker": "CH-001",
                "position": "left",
                "text": "她认出我了。",
            },
        )
        self.assertEqual(validate_script(value), [])

    def test_bad_thought_speaker_mode_and_position(self) -> None:
        value = _script()
        value["scenes"][0]["steps"].insert(
            1,
            {
                "type": "narration",
                "mode": "dream",
                "speaker": "CH-999",
                "position": "top",
                "text": "测试",
            },
        )
        errors = validate_script(value)
        self.assertTrue(any("旁白人物不存在" in error for error in errors))
        self.assertTrue(any("mode" in error for error in errors))
        self.assertTrue(any("position" in error for error in errors))

    def test_thought_without_speaker_is_rejected(self) -> None:
        value = _script()
        value["scenes"][0]["steps"].insert(
            1, {"type": "narration", "mode": "thought", "text": "她认出我了。"}
        )
        errors = validate_script(value)
        self.assertTrue(any("心声缺少 speaker" in error for error in errors))

    def test_make_step_and_html_escaping(self) -> None:
        self.assertEqual(make_step("narration", text="x")["type"], "narration")
        with self.assertRaises(VNError):
            make_step("unknown")
        escaped = safe_json_for_html({"text": "</script><script>alert(1)</script>"})
        self.assertNotIn("</script>", escaped)
        self.assertIn("<\\/script>", escaped)


if __name__ == "__main__":
    unittest.main()
