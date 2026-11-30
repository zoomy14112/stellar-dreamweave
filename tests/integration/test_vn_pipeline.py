from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from studio.llm.backend import MockBackend
from studio.memory.project import Project
from studio.params import ProjectParams
from studio.pipeline.text_mode import WishPipeline
from studio.pipeline.vn_mode import VNMode
from studio.vn.script import validate_script


class VNPipelineTests(unittest.TestCase):
    def test_mock_wish_to_playable_vn(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Project.create(
                mode="wish",
                brief="雨夜客栈",
                params=ProjectParams(chapters=3),
                base_root=Path(tmp) / "projects",
            )
            backend = MockBackend()
            WishPipeline(project, backend).run()
            result = VNMode(
                project,
                MockBackend(),
                settings=None,
                mock=True,
                tier="preview",
                voice_mode="key",
            ).run()
            self.assertEqual(result.status, "done")
            self.assertEqual(validate_script(result.script), [])
            self.assertTrue(project.path("vn/index.html").is_file())
            self.assertTrue(project.path("vn/script.json").is_file())
            self.assertTrue(project.path("vn/assets_manifest.json").is_file())
            self.assertTrue(project.path("vn/voice_manifest.json").is_file())
            self.assertTrue(project.path("review/vn_script.json").is_file())
            build = json.loads(project.path("vn/build.json").read_text(encoding="utf-8"))
            self.assertEqual(build["supervisor"]["verdict"], "pass")
            index = project.path("vn/index.html").read_text(encoding="utf-8")
            self.assertNotIn("fetch(", index)
            self.assertNotIn("http://", index)
            art = json.loads(project.path("vn/assets_manifest.json").read_text(encoding="utf-8"))
            self.assertGreater(art["count"], 0)
            self.assertGreater(len(art["missing"]), 0)
            quality = project.read_json("quality.json", {})
            self.assertIn("vn", quality)
            self.assertIn("scenes", quality["vn"]["stats"])
            self.assertEqual(quality["vn"]["supervisor"]["verdict"], "pass")
            self.assertGreaterEqual(len(result.voice.get("items", [])), 1)


if __name__ == "__main__":
    unittest.main()
