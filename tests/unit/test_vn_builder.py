from __future__ import annotations

import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from studio.memory.project import Project
from studio.params import ProjectParams
from studio.vn.builder import build_vn, export_manuscript, export_zip, verify_bundle
from studio.vn.script import save_script

SCRIPT = {
    "schema_version": 1,
    "meta": {"title": "雨夜测试", "author": "星辰织影", "style": "水墨"},
    "characters": {
        "CH-001": {"name": "沈砚", "sprite": "characters/CH-001.png"},
        "CH-002": {"name": "阿棠", "sprite": "characters/CH-002.png"},
    },
    "scenes": [
        {
            "id": "S01",
            "background": "backgrounds/S01.png",
            "steps": [
                {"type": "narration", "text": "雨声像一层薄铁。"},
                {"type": "show", "character": "CH-001", "position": "center"},
                {"type": "dialogue", "speaker": "CH-001", "text": "谁？"},
                {"type": "jump", "target": "S02"},
            ],
        },
        {
            "id": "S02",
            "background": "backgrounds/S02.png",
            "steps": [
                {"type": "show", "character": "CH-002", "position": "left"},
                {"type": "dialogue", "speaker": "CH-002", "text": "客官，雨大。"},
                {"type": "end"},
            ],
        },
    ],
}


class VNBuilderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.project = Project.create(
            mode="vn",
            brief="测试",
            params=ProjectParams(),
            base_root=Path(self.tmp.name) / "projects",
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_build_offline_bundle_with_placeholders(self) -> None:
        result = build_vn(self.project, SCRIPT)
        index = self.project.path("vn/index.html")
        self.assertTrue(index.is_file())
        text = index.read_text(encoding="utf-8")
        self.assertIn("window.__STORY__", text)
        self.assertNotIn("fetch(", text)
        self.assertNotIn("https://", text)
        self.assertNotIn("http://", text)
        self.assertNotIn("__STORY_JSON__", text)
        self.assertIn("雨夜测试", text)
        self.assertEqual(result["stats"]["scenes"], 2)
        self.assertTrue(self.project.path("vn/script.json").is_file())
        manifest = json.loads(self.project.path("vn/assets.json").read_text(encoding="utf-8"))
        self.assertEqual(len(manifest["resources"]), 4)
        self.assertEqual(len(manifest["missing"]), 4)
        self.assertTrue(self.project.path("vn/assets/backgrounds/S01.png").is_file())

    def test_missing_character_sprite_uses_convention_fallback(self) -> None:
        script = json.loads(json.dumps(SCRIPT))
        del script["characters"]["CH-002"]["sprite"]
        build_vn(self.project, script)
        manifest = json.loads(
            self.project.path("vn/assets.json").read_text(encoding="utf-8")
        )
        paths = {item["path"] for item in manifest["resources"]}
        self.assertIn("characters/CH-002.png", paths)
        self.assertTrue(self.project.path("vn/assets/characters/CH-002.png").is_file())

    def test_player_auto_shows_dialogue_and_thought_portraits(self) -> None:
        build_vn(self.project, SCRIPT)
        text = self.project.path("vn/index.html").read_text(encoding="utf-8")
        self.assertIn("showCharacter(step.speaker", text)
        self.assertIn('step.mode === "thought"', text)
        self.assertIn("is-thought", text)
        self.assertIn("spritePosition", text)

    def test_verify_and_single_file(self) -> None:
        build_vn(self.project, SCRIPT, single_file=True)
        verify = verify_bundle(self.project)
        self.assertTrue(verify["ok"], verify["errors"])
        self.assertTrue(self.project.path("vn/index_single.html").is_file())
        single = self.project.path("vn/index_single.html").read_text(encoding="utf-8")
        self.assertIn("data:image/png;base64,", single)

    def test_export_zip_and_manuscript(self) -> None:
        build_vn(self.project, SCRIPT)
        target = export_zip(self.project, name="demo")
        self.assertTrue(target.is_file())
        with zipfile.ZipFile(target) as archive:
            names = archive.namelist()
        self.assertIn("index.html", names)
        self.assertIn("script.json", names)
        self.project.write_text("manuscript/full.md", "# 标题\n\n正文。\n")
        txt = export_manuscript(self.project, format="txt")
        self.assertEqual(txt.read_text(encoding="utf-8").strip(), "标题\n\n正文。")

    def test_save_script_rejects_invalid(self) -> None:
        bad = json.loads(json.dumps(SCRIPT))
        bad["scenes"][0]["steps"][1]["character"] = "CH-404"
        with self.assertRaises(ValueError):
            save_script(self.project.path("vn/script.json"), bad)


if __name__ == "__main__":
    unittest.main()
