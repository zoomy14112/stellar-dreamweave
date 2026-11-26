from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

from studio.contracts import Bible
from studio.llm.backend import MOCK_BIBLE
from studio.memory.canon import apply_updates
from studio.memory.project import Project
from studio.params import ProjectParams


class CanonTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name) / "projects"
        self.project = Project.create(
            mode="wish",
            brief="测试",
            params=ProjectParams(),
            base_root=self.base,
        )
        self.bible = Bible.from_dict(copy.deepcopy(MOCK_BIBLE))
        self.project.save_bible(self.bible)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_fact_and_duplicate(self) -> None:
        result = apply_updates(
            self.bible,
            [{"kind": "fact", "statement": "沈砚的剑是父亲遗物", "source": "C01"}],
            chapter_id="C01",
            project=self.project,
        )
        self.assertEqual(len(result.applied), 1)
        self.assertEqual(result.rejected, [])
        loaded = self.project.load_bible()
        self.assertTrue(any(fact["statement"] == "沈砚的剑是父亲遗物" for fact in loaded.world["canon_facts"]))
        self.assertTrue((self.project.root / "bible" / "canon_updates.jsonl").is_file())

        again = apply_updates(
            self.bible,
            [{"kind": "fact", "statement": "沈砚的剑是父亲遗物"}],
            chapter_id="C02",
            project=self.project,
        )
        self.assertEqual(again.applied, [])
        self.assertEqual(len(again.rejected), 1)
        self.assertIn("重复", again.rejected[0]["reason"])

    def test_rule_glossary_character_note(self) -> None:
        result = apply_updates(
            self.bible,
            [
                {"kind": "rule", "id": "WB-RULE-010", "statement": "剑穗可辨主", "source": "C03"},
                {"kind": "glossary", "term": "剑穗", "statement": "剑柄所系之穗"},
                {"kind": "character_note", "character_id": "CH-003", "statement": "开始怀疑真凶"},
            ],
            chapter_id="C03",
            project=self.project,
        )
        self.assertEqual(len(result.applied), 3)
        loaded = self.project.load_bible()
        self.assertTrue(any(rule["id"] == "WB-RULE-010" for rule in loaded.world["rules"]))
        self.assertTrue(any(item.get("term") == "剑穗" for item in loaded.world["glossary"]))
        pei = next(item for item in loaded.characters if item["id"] == "CH-003")
        self.assertTrue(any("真凶" in note["statement"] for note in pei["notes"]))

    def test_rejects_bad_updates(self) -> None:
        result = apply_updates(
            self.bible,
            [
                {"kind": "fact", "statement": ""},
                {"kind": "character_note", "character_id": "CH-999", "statement": "不存在的人"},
                {"kind": "rule", "id": "WB-RULE-001", "statement": "重复规则"},
                "not-an-object",
            ],
            chapter_id="C01",
            project=self.project,
        )
        self.assertEqual(result.applied, [])
        self.assertEqual(len(result.rejected), 4)

    def test_persisted_log(self) -> None:
        apply_updates(
            self.bible,
            [{"kind": "fact", "statement": "一条新事实"}],
            chapter_id="C01",
            project=self.project,
        )
        lines = (self.project.root / "bible" / "canon_updates.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn('"status": "approved"', lines[0])


if __name__ == "__main__":
    unittest.main()
