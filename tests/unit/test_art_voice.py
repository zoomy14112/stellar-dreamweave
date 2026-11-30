from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from studio.agents.director import CharacterAgent
from studio.contracts import Bible
from studio.llm.backend import ScriptedBackend
from studio.memory.project import Project
from studio.params import ProjectParams
from studio.tools.art import ArtService, collect_assets
from studio.tools.voice import VoiceService, build_cast, clean_speech

BIBLE = Bible(
    title="测试",
    genre=["仙侠"],
    world={},
    characters=[
        {"id": "CH-001", "name": "沈砚", "appearance": {"hair": "黑发", "outfit": "青衫"}, "voice": {"voice_id": "alex"}},
        {"id": "CH-002", "name": "阿棠", "appearance": {"hair": "挽起"}, "voice": {"voice_id": "claire"}},
    ],
    style={"label": "水墨", "imagery": ["雨", "灯"]},
    outline={},
)
SCRIPT = {
    "schema_version": 1,
    "meta": {"title": "测试", "author": "星辰织影"},
    "characters": {"CH-001": {"name": "沈砚"}, "CH-002": {"name": "阿棠"}},
    "scenes": [
        {
            "id": "S01",
            "background": "backgrounds/S01.png",
            "steps": [
                {"type": "narration", "text": "雨声。"},
                {"type": "show", "character": "CH-001", "position": "center"},
                {"type": "dialogue", "speaker": "CH-001", "text": "谁？"},
                {"type": "end"},
            ],
        }
    ],
}

SHARED_SCRIPT = {
    "schema_version": 1,
    "meta": {"title": "测试", "author": "星辰织影"},
    "characters": {"CH-001": {"name": "沈砚"}, "CH-002": {"name": "阿棠"}},
    "scenes": [
        {
            "id": "S01",
            "background": "backgrounds/bg_inn.png",
            "staging": {"location": "客栈大堂"},
            "steps": [
                {"type": "narration", "text": "雨声。"},
                {"type": "narration", "mode": "thought", "speaker": "CH-001", "text": "她认出我了。"},
                {"type": "show", "character": "CH-001", "position": "left"},
                {"type": "dialogue", "speaker": "CH-001", "text": "谁？", "position": "left"},
                {"type": "end"},
            ],
        },
        {
            "id": "S02",
            "background": "backgrounds/bg_inn.png",
            "staging": {"location": "客栈大堂"},
            "steps": [
                {"type": "show", "character": "CH-002", "position": "right"},
                {"type": "dialogue", "speaker": "CH-002", "text": "客官醒了。", "position": "right"},
                {"type": "end"},
            ],
        },
    ],
}


class ArtTests(unittest.TestCase):
    def test_collect_assets_dedup(self) -> None:
        assets = collect_assets(SCRIPT, BIBLE, tier="preview")
        kinds = [item["kind"] for item in assets]
        self.assertEqual(kinds.count("background"), 1)
        self.assertEqual(kinds.count("character"), 2)
        self.assertIn("不要出现任何人物", assets[0]["prompt"])
        self.assertIn("不要其他人物", assets[1]["prompt"])
        self.assertIn("纯色浅灰背景", assets[1]["prompt"])
        self.assertEqual(assets[1]["background"], "opaque")

    def test_shared_location_reuses_one_background(self) -> None:
        assets = collect_assets(SHARED_SCRIPT, BIBLE, tier="preview")
        backgrounds = [item for item in assets if item["kind"] == "background"]
        self.assertEqual(len(backgrounds), 1)
        self.assertEqual(backgrounds[0]["location"], "客栈大堂")
        self.assertEqual(
            len({scene["background"] for scene in SHARED_SCRIPT["scenes"]}), 1
        )

    def test_mock_art_writes_placeholders(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Project.create(
                mode="vn", brief="x", params=ProjectParams(), base_root=Path(tmp) / "projects"
            )
            result = ArtService(mock=True).generate_assets(project, SCRIPT, BIBLE, tier="preview")
            self.assertEqual(result["count"], 3)
            self.assertTrue(project.path("assets/backgrounds/S01.png").is_file())
            self.assertTrue(project.path("assets/characters/CH-001.png").is_file())
            self.assertTrue(project.path("assets/characters/CH-002.png").is_file())
            manifest = json.loads(project.path("vn/assets_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(len(manifest["assets"]), 3)


class CharacterAgentTests(unittest.TestCase):
    def test_character_subagent_isolated(self) -> None:
        agent = CharacterAgent(
            {"id": "CH-001", "name": "沈砚", "speech": {"rhythm": "短句"}},
            ScriptedBackend(["……谁？"]),
        )
        line = agent.speak("雨夜客栈，门外有人敲锣。")
        self.assertEqual(line, "……谁？")
        self.assertIn("沈砚", agent.system_prompt())
        self.assertIn("知识边界", agent.system_prompt())


class VoiceTests(unittest.TestCase):
    def test_cast_and_clean(self) -> None:
        cast = build_cast(SCRIPT, BIBLE)
        self.assertEqual(cast["cast"][0]["voice_id"], "alex")
        self.assertEqual(clean_speech("（低声）你*听*得见吗？"), "你听得见吗？")

    def test_mock_voice_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Project.create(
                mode="vn", brief="x", params=ProjectParams(), base_root=Path(tmp) / "projects"
            )
            manifest = VoiceService(mock=True).generate(project, SCRIPT, BIBLE, mode="key")
            self.assertEqual(manifest["mode"], "key")
            self.assertEqual(len(manifest["items"]), 1)
            self.assertEqual(manifest["items"][0]["status"], "mock")
            self.assertTrue(project.path("vn/voice_cast.json").is_file())

    def test_full_mode_thought_uses_speaker_voice(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Project.create(
                mode="vn", brief="x", params=ProjectParams(), base_root=Path(tmp) / "projects"
            )
            manifest = VoiceService(mock=True).generate(
                project, SHARED_SCRIPT, BIBLE, mode="full"
            )
            items = {item["text"]: item for item in manifest["items"]}
            self.assertEqual(items["她认出我了。"]["speaker"], "CH-001")
            self.assertEqual(items["她认出我了。"]["voice_id"], "alex")
            self.assertEqual(items["雨声。"]["speaker"], "")
            self.assertEqual(items["雨声。"]["voice_id"], "claire")


if __name__ == "__main__":
    unittest.main()
