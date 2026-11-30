from __future__ import annotations

import json
import unittest

from studio.agents.director import DirectorAgent, extract_characters
from studio.contracts import Bible
from studio.llm.backend import ScriptedBackend
from studio.params import ProjectParams
from studio.skills_loader import load_all_skills


class DirectorVNTests(unittest.TestCase):
    def test_extract_characters_strips_speech_verb_suffix(self) -> None:
        text = (
            "沈砚心想她认出自己了。阿棠说：“客官，把剑收好。”"
            "沈砚说：“谁？”阿棠擦着杯子：“三天前你倒在门口。”"
        )
        names = {item["name"] for item in extract_characters(text).values()}
        self.assertIn("沈砚", names)
        self.assertIn("阿棠", names)
        self.assertNotIn("阿棠说", names)

    def test_bible_location_aliases_share_background(self) -> None:
        manuscript = """# 客栈

沈砚说：“谁？”

# 大堂

阿棠说：“客官醒了。”
"""
        bible = Bible(
            title="雨夜客栈",
            genre=["测试"],
            world={
                "time_place": "古代",
                "rules": [],
                "locations": [
                    {"id": "L1", "name": "客栈大堂", "aliases": ["客栈", "大堂"]}
                ],
            },
            characters=[
                {"id": "CH-001", "name": "沈砚", "appearance": {"hair": "黑发"}},
                {"id": "CH-002", "name": "阿棠", "appearance": {"hair": "低髻"}},
            ],
            style={"label": "测试"},
            outline={},
        )
        script = DirectorAgent(
            load_all_skills()["direct"],
            bible,
            backend=None,
            params=ProjectParams(),
            use_llm=False,
        ).build_script(manuscript, tier="preview")
        self.assertEqual(
            {scene["staging"]["location"] for scene in script["scenes"]},
            {"客栈大堂"},
        )
        self.assertEqual(len({scene["background"] for scene in script["scenes"]}), 1)

    def test_no_heading_novel_detects_locations_per_chunk(self) -> None:
        manuscript = (
            "客栈大堂里，沈砚按住剑柄。\n\n"
            "阿棠在客栈柜台后擦杯子。\n\n"
            "沈砚说：“谁？”\n\n"
            "后院的雨顺着屋檐落下。\n\n"
            "沈砚走到后院枯井边。\n\n"
            "阿棠说：“别下去。”"
        )
        bible = Bible(
            title="无标题小说",
            genre=["测试"],
            world={},
            characters=[
                {"id": "CH-001", "name": "沈砚", "appearance": {"hair": "黑发"}},
                {"id": "CH-002", "name": "阿棠", "appearance": {"hair": "低髻"}},
            ],
            style={"label": "测试"},
            outline={},
        )
        script = DirectorAgent(
            load_all_skills()["direct"],
            bible,
            backend=None,
            params=ProjectParams(),
            use_llm=False,
        ).build_script(manuscript, tier="preview")
        locations = {scene["staging"]["location"] for scene in script["scenes"]}
        self.assertEqual(locations, {"客栈大堂", "后院"})
        self.assertEqual(len({scene["background"] for scene in script["scenes"]}), 2)

    def test_thought_portraits_positions_and_shared_backgrounds(self) -> None:
        manuscript = """# 雨夜客栈

沈砚心想：“她认出我了。”

阿棠说：“客官，把剑收好。”

沈砚说：“谁？”

# 雨夜客栈

沈砚说：“我该走了。”
"""
        bible = Bible(
            title="雨夜客栈",
            genre=["测试"],
            world={},
            characters=[
                {"id": "CH-001", "name": "沈砚", "appearance": {"hair": "黑发"}, "voice": {"voice_id": "claire"}},
                {"id": "CH-002", "name": "阿棠", "appearance": {"hair": "低髻"}, "voice": {"voice_id": "alex"}},
            ],
            style={"label": "测试"},
            outline={},
        )
        script = DirectorAgent(
            load_all_skills()["direct"],
            bible,
            backend=None,
            params=ProjectParams(),
            use_llm=False,
        ).build_script(manuscript, tier="preview")
        self.assertEqual(len(script["scenes"]), 2)
        self.assertEqual(
            len({scene["background"] for scene in script["scenes"]}), 1
        )
        self.assertEqual(script["meta"]["backgrounds_total"], 1)
        steps = [
            step
            for scene in script["scenes"]
            for step in scene["steps"]
        ]
        thoughts = [
            step
            for step in steps
            if step.get("type") == "narration" and step.get("mode") == "thought"
        ]
        self.assertTrue(thoughts)
        self.assertEqual(thoughts[0]["speaker"], "CH-001")
        self.assertEqual(thoughts[0]["position"], "left")
        self.assertIn("她认出我了", thoughts[0]["text"])
        self.assertNotIn("心想", thoughts[0]["text"])
        self.assertTrue(
            any(
                step.get("type") == "show" and step.get("character") == "CH-001"
                for step in steps
            )
        )
        positions = {
            step.get("position")
            for step in steps
            if step.get("type") == "dialogue"
        }
        self.assertIn("left", positions)
        self.assertIn("right", positions)


    def test_llm_scene_thought_and_portrait_positions(self) -> None:
        response = json.dumps(
            {
                "scene_id": "S01",
                "beats": [
                    {"type": "narration", "text": "雨声。"},
                    {
                        "type": "thought",
                        "text": "她认出我了。",
                        "speaker": "CH-001",
                        "position": "left",
                        "emotion": "警觉",
                    },
                ],
                "dialogue": [
                    {
                        "speaker": "CH-002",
                        "line": "客官醒了。",
                        "position": "right",
                        "emotion": "平静",
                    }
                ],
                "staging": {"location": "客栈大堂", "time": "三更", "lighting": "油灯"},
                "character_memory_updates": [],
            },
            ensure_ascii=False,
        )
        bible = Bible(
            title="雨夜客栈",
            genre=["测试"],
            world={},
            characters=[
                {"id": "CH-001", "name": "沈砚", "appearance": {"hair": "黑发"}},
                {"id": "CH-002", "name": "阿棠", "appearance": {"hair": "低髻"}},
            ],
            style={"label": "测试"},
            outline={},
        )
        backend = ScriptedBackend([response])
        script = DirectorAgent(
            load_all_skills()["direct"],
            bible,
            backend=backend,
            params=ProjectParams(),
            use_llm=True,
        ).build_script("雨夜客栈里，沈砚心想她认出了自己。阿棠说：“客官醒了。”", tier="preview")
        steps = script["scenes"][0]["steps"]
        self.assertTrue(
            any(
                step.get("type") == "narration"
                and step.get("mode") == "thought"
                and step.get("speaker") == "CH-001"
                and step.get("position") == "left"
                for step in steps
            )
        )
        self.assertTrue(
            any(
                step.get("type") == "show" and step.get("character") == "CH-001"
                for step in steps
            )
        )
        self.assertTrue(
            any(
                step.get("type") == "dialogue"
                and step.get("speaker") == "CH-002"
                and step.get("position") == "right"
                for step in steps
            )
        )
        self.assertEqual(script["scenes"][0]["staging"]["location"], "客栈大堂")


class DirectorCompletenessTests(unittest.TestCase):
    def test_preview_tier_does_not_truncate_script(self) -> None:
        manuscript = "\n\n".join(
            f"第{i}段：沈砚说：“这是第{i}段。”阿棠说：“我知道。”"
            for i in range(1, 13)
        )
        bible = Bible(
            title="完整小说",
            genre=["测试"],
            world={},
            characters=[
                {"id": "CH-001", "name": "沈砚", "appearance": {"hair": "黑发"}, "voice": {"voice_id": "claire"}},
                {"id": "CH-002", "name": "阿棠", "appearance": {"hair": "低髻"}, "voice": {"voice_id": "alex"}},
            ],
            style={"label": "测试"},
            outline={},
        )
        script = DirectorAgent(
            load_all_skills()["direct"],
            bible,
            backend=None,
            params=ProjectParams(),
            use_llm=False,
        ).build_script(manuscript, tier="preview")
        self.assertGreaterEqual(len(script["scenes"]), 4)
        self.assertEqual(script["scenes"][-1]["steps"][-1]["type"], "end")
        self.assertEqual(script["meta"]["source_chars"], len(manuscript))


if __name__ == "__main__":
    unittest.main()
