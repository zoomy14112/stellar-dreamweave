from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from studio.memory.context import (
    ContextBlock,
    ContextPackage,
    build_package,
    estimate_tokens,
)
from studio.memory.profile import Profile


class TokenEstimateTests(unittest.TestCase):
    def test_cjk_and_latin(self) -> None:
        self.assertGreaterEqual(estimate_tokens("雨夜客栈"), 4)
        self.assertGreaterEqual(estimate_tokens("hello world"), 2)
        self.assertEqual(estimate_tokens(""), 1)


class ContextPackageTests(unittest.TestCase):
    def test_trim_and_manifest(self) -> None:
        blocks = [
            ContextBlock("CORE", "bible", "核心" * 100, priority=0),
            ContextBlock("STATE", "state", "状态" * 100, priority=1),
            ContextBlock("RESEARCH", "research", "资料" * 100, priority=3),
        ]
        package = build_package(blocks, budget=260)
        self.assertLessEqual(package.manifest()["total_tokens"], 260)
        self.assertTrue(any(item["id"] == "RESEARCH" for item in package.dropped))
        rendered = package.render()
        self.assertIn('id="CORE"', rendered)
        self.assertIn("核心", rendered)

    def test_core_truncated_when_budget_tight(self) -> None:
        package = build_package(
            [ContextBlock("CORE", "bible", "核心" * 200, priority=0)],
            budget=50,
        )
        self.assertEqual(len(package.blocks), 1)
        self.assertIn("[上下文已截断]", package.blocks[0].content)
        self.assertEqual(package.dropped, [])

    def test_untrusted_marker(self) -> None:
        package = ContextPackage(
            [ContextBlock("WEB", "research", "外部内容", priority=2, untrusted=True)],
            budget=100,
        ).trim()
        self.assertIn('untrusted="true"', package.render())
        self.assertTrue(package.manifest()["blocks"][0]["untrusted"])


class ProfileTests(unittest.TestCase):
    def test_default_profile(self) -> None:
        profile = Profile.load()
        self.assertEqual(profile.id, "default")
        self.assertIn("默认创作者", profile.summary())
        self.assertTrue(profile.preferred_genres)

    def test_custom_profile(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "profile.json"
            path.write_text(
                '{"id":"p1","label":"测试","preferred_genres":["科幻"],'
                '"preferred_length":"short","rating":"general","taboos":["口水话"]}',
                encoding="utf-8",
            )
            profile = Profile.load(path)
            self.assertEqual(profile.id, "p1")
            self.assertIn("科幻", profile.summary())
            self.assertIn("口水话", profile.summary())

    def test_missing_profile_falls_back(self) -> None:
        profile = Profile.load(Path("/nonexistent/profile.json"))
        self.assertEqual(profile.id, "default")

    def test_presets(self) -> None:
        presets = Profile.presets()
        self.assertEqual({item.id for item in presets}, {"webnovel", "literary", "vngamer"})
        self.assertEqual(Profile.from_preset("webnovel").label, "网文读者")
        self.assertEqual(Profile.from_preset("视觉小说玩家").id, "vngamer")
        with self.assertRaises(ValueError):
            Profile.from_preset("不存在")


if __name__ == "__main__":
    unittest.main()
