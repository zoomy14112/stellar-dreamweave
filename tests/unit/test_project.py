from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from studio.contracts import Bible, ChapterDraft, Review
from studio.llm.backend import MOCK_BIBLE
from studio.memory.project import Project, ProjectError
from studio.params import ProjectParams


class ProjectTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name) / "projects"
        self.project = Project.create(
            mode="wish",
            brief="一句愿望",
            params=ProjectParams(),
            base_root=self.base,
        )
        self.bible = Bible.from_dict(MOCK_BIBLE)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_create_layout_and_load(self) -> None:
        self.assertTrue((self.project.root / "project.json").is_file())
        self.assertTrue((self.project.root / "input" / "brief.md").is_file())
        self.assertTrue((self.project.root / "state" / "story_state.json").is_file())
        self.assertEqual(self.project.data["status"], "created")
        loaded = Project.load(self.project.data["id"], base_root=self.base)
        self.assertEqual(loaded.data["id"], self.project.data["id"])
        self.assertEqual(loaded.data["params"]["dial"], 50)
        summaries = Project.list_projects(base_root=self.base)
        self.assertEqual(len(summaries), 1)
        self.assertEqual(summaries[0]["id"], self.project.data["id"])

    def test_bible_and_outline(self) -> None:
        self.project.save_bible(self.bible)
        loaded = self.project.load_bible()
        self.assertEqual(loaded.title, "雨夜客栈")
        self.assertEqual(loaded.outline["chapters"][0]["id"], "C01")
        self.assertTrue((self.project.root / "bible" / "rules.json").is_file())
        self.assertTrue((self.project.root / "outline.json").is_file())
        self.assertEqual(self.project.data["title"], "雨夜客栈")

    def test_user_title_wins_over_generated_bible_title(self) -> None:
        project = Project.create(
            mode="wish",
            brief="一句愿望",
            params=ProjectParams(),
            title="用户命名的项目",
            base_root=self.base,
        )
        project.save_bible(self.bible)
        self.assertEqual(project.data["title"], "用户命名的项目")
        self.assertEqual(project.data["title_source"], "user")
        auto = Project.create(
            mode="wish",
            brief="一句愿望",
            params=ProjectParams(),
            base_root=self.base,
        )
        auto.save_bible(self.bible)
        self.assertEqual(auto.data["title"], "雨夜客栈")

    def test_chapters_and_manuscript(self) -> None:
        plan = self.bible.chapter_plans()[0]
        draft = ChapterDraft(text="正文" * 100, meta={"summary": "摘要"})
        self.project.save_chapter(1, plan, draft)
        self.assertTrue((self.project.root / "manuscript" / "chapter_01.md").is_file())
        self.project.assemble_manuscript(self.bible, [(plan, draft)])
        full = self.project.read_text("manuscript/full.md")
        self.assertIn("# 雨夜客栈", full)
        self.assertIn("第1章", full)
        self.assertIn("正文", full)
        self.project.save_rejected(1, plan.id, 1, "被拒草稿")
        self.assertTrue((self.project.root / "drafts" / "rejected" / "C01_round1.md").is_file())

    def test_state_review_quality(self) -> None:
        state = self.project.update_story_state(
            chapter_id="C01",
            summary="摘要",
            tail="结尾" * 1000,
            meta={"facts": [{"statement": "事实"}], "open_threads": ["线索"]},
        )
        self.assertEqual(state["chapter"], "C01")
        self.assertEqual(len(state["facts"]), 1)
        self.assertEqual(len(state["threads"]), 1)
        self.assertTrue(len(state["chapters"][0]["tail"]) <= 1200)

        review = Review(artifact_id="C01", verdict="pass", score=88, issues=[])
        self.project.save_review("C01", review, round_no=1)
        self.assertTrue((self.project.root / "review" / "C01.json").is_file())
        self.assertTrue((self.project.root / "review" / "issues.jsonl").is_file())

        self.project.save_quality({"verdict": "pass", "score": 88}, "# 质量\n")
        self.assertTrue((self.project.root / "quality.json").is_file())
        self.assertTrue((self.project.root / "quality.md").is_file())
        self.assertEqual(self.project.data["quality"]["score"], 88)
        self.assertEqual(Project.list_projects(base_root=self.base)[0]["score"], 88)

    def test_misc_files_and_paths(self) -> None:
        self.project.write_json("logs/x.json", {"a": 1})
        self.assertEqual(self.project.read_json("logs/x.json")["a"], 1)
        self.project.append_jsonl("logs/e.jsonl", {"a": 1})
        self.assertIn('"a": 1', self.project.read_text("logs/e.jsonl"))
        self.project.save_context_manifest("run_x", {"blocks": []})
        self.assertTrue((self.project.root / "logs" / "context_run_x.json").is_file())
        self.project.update_stage("preprocess", "done", message="ok")
        self.assertEqual(self.project.data["stages"]["preprocess"]["status"], "done")
        self.project.add_cost("text_calls", 2)
        self.assertEqual(self.project.data["cost"]["text_calls"], 2)
        self.assertIn("project", json.dumps(self.project.snapshot()))
        with self.assertRaises(ProjectError):
            self.project.path("../outside.txt")
        with self.assertRaises(ProjectError):
            self.project.path("/abs.txt")


if __name__ == "__main__":
    unittest.main()
