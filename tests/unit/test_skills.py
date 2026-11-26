from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from studio.skills_loader import (
    REQUIRED_SKILLS,
    SkillError,
    load_all_skills,
    load_skill,
    parse_frontmatter,
)


class FrontmatterTests(unittest.TestCase):
    def test_parse_scalars_and_lists(self) -> None:
        header, body = parse_frontmatter(
            "---\n"
            "name: demo\n"
            "description: \"带引号: 的描述\"\n"
            "role: 测试\n"
            "version: \"1.0\"\n"
            "triggers: [a, b]\n"
            "tools: [search.web]\n"
            "temperature: 0.3\n"
            "max_tokens: 100\n"
            "schema: schema.json\n"
            "---\n\n正文\n"
        )
        self.assertEqual(header["name"], "demo")
        self.assertEqual(header["description"], "带引号: 的描述")
        self.assertEqual(header["version"], "1.0")
        self.assertEqual(header["triggers"], ["a", "b"])
        self.assertEqual(header["temperature"], 0.3)
        self.assertEqual(header["max_tokens"], 100)
        self.assertEqual(body, "正文")

    def test_missing_frontmatter(self) -> None:
        with self.assertRaises(SkillError):
            parse_frontmatter("没有 frontmatter")


class LoaderTests(unittest.TestCase):
    def test_load_six_skills(self) -> None:
        skills = load_all_skills()
        self.assertEqual(set(skills), set(REQUIRED_SKILLS))
        for name, skill in skills.items():
            self.assertEqual(skill.name, name)
            self.assertTrue(skill.body.strip())
            self.assertIsInstance(skill.schema, dict)
            self.assertTrue(skill.tools)
            self.assertGreater(skill.max_tokens, 0)
            self.assertGreaterEqual(skill.temperature, 0.0)
        self.assertEqual(skills["preprocess"].role, "预处理")
        self.assertIn("world", skills["preprocess"].schema.get("required", []))
        self.assertEqual(skills["supervise"].tools, ("search.web",))

    def test_missing_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SkillError) as ctx:
                load_all_skills(Path(tmp))
            self.assertIn("缺少 Skill", str(ctx.exception))

    def test_load_invalid_frontmatter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill_dir = root / "demo"
            skill_dir.mkdir()
            (skill_dir / "SKILL.md").write_text("---\nname: demo\n---\n正文\n", encoding="utf-8")
            (skill_dir / "schema.json").write_text("{}", encoding="utf-8")
            with self.assertRaises(SkillError):
                load_skill(skill_dir)

    def test_schema_must_be_json_object(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill_dir = root / "demo"
            skill_dir.mkdir()
            (skill_dir / "SKILL.md").write_text(
                "---\n"
                "name: demo\n"
                "description: d\n"
                "role: r\n"
                "version: \"1\"\n"
                "schema: schema.json\n"
                "---\n正文\n",
                encoding="utf-8",
            )
            (skill_dir / "schema.json").write_text("[]", encoding="utf-8")
            with self.assertRaises(SkillError):
                load_skill(skill_dir)


if __name__ == "__main__":
    unittest.main()
