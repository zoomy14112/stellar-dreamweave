from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from studio.llm.backend import MOCK_BIBLE, MockBackend
from studio.memory.clarification import build_submission
from studio.memory.project import Project
from studio.params import ProjectParams
from studio.pipeline.text_mode import PipelineError, WishPipeline


class AlwaysReviseBackend(MockBackend):
    def complete(
        self,
        *,
        role: str,
        task_id: str,
        messages,
        system,
        temperature: float,
        max_tokens: int,
    ):
        if role == "supervise" and task_id.startswith("chapter_review"):
            issue = {
                "id": "ISS-X",
                "severity": "major",
                "category": "logic",
                "quote": "测试引用",
                "rule_id": "WB-RULE-001",
                "evidence": "测试用：总是打回",
                "fix": "测试用：重写",
            }
            return self._result(
                self._review(
                    "C01", verdict="revise", score=50, issues=[issue],
                    summary="测试：总是打回",
                ),
                role,
                task_id,
            )
        return super().complete(
            role=role,
            task_id=task_id,
            messages=messages,
            system=system,
            temperature=temperature,
            max_tokens=max_tokens,
        )


class MockPipelineTests(unittest.TestCase):
    def test_wish_pipeline_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Project.create(
                mode="wish",
                brief="写一个失忆剑客在雨夜客栈醒来的仙侠故事。",
                params=ProjectParams(dial=50),
                base_root=Path(tmp),
            )
            backend = MockBackend()
            events: list[tuple[str, str]] = []
            pipeline = WishPipeline(
                project,
                backend,
                on_event=lambda stage, message, _data: events.append((stage, message)),
            )
            result = pipeline.run()

            self.assertEqual(result.status, "done")
            self.assertEqual(result.quality["verdict"], "pass")
            self.assertEqual([chapter["id"] for chapter in result.chapters], ["C01", "C02", "C03"])
            c02 = next(chapter for chapter in result.chapters if chapter["id"] == "C02")
            self.assertEqual(c02["rounds"], 2)
            self.assertTrue(
                any(issue["id"] == "ISS-001" and issue["status"] == "fixed"
                    for issue in result.quality["issues"])
            )
            self.assertGreaterEqual(len(result.quality["decisions"]), 1)
            self.assertEqual(result.quality["decisions"][0]["question_id"], "q1")
            self.assertEqual(len(result.quality["canon_updates"]), 1)
            self.assertEqual(result.quality["canon_updates"][0]["status"], "approved")
            self.assertEqual(result.quality["stats"]["canon_updates"], 1)

            root = project.root
            for relative in (
                "bible/bible.json",
                "outline.json",
                "manuscript/chapter_01.md",
                "manuscript/chapter_02.md",
                "manuscript/chapter_03.md",
                "manuscript/full.md",
                "quality.json",
                "quality.md",
                "review/issues.jsonl",
                "drafts/rejected/C02_round1.md",
                "state/decisions.json",
                "state/clarification.json",
                "bible/canon_updates.jsonl",
            ):
                self.assertTrue((root / relative).is_file(), relative)

            full = project.read_text("manuscript/full.md")
            self.assertIn("# 雨夜客栈", full)
            self.assertIn("## 第1章 雨夜醒客", full)
            self.assertIn("## 第3章 井底剑鸣", full)

            issue_log = project.read_text("review/issues.jsonl")
            self.assertIn('"artifact_id": "C02"', issue_log)
            self.assertIn('"verdict": "revise"', issue_log)
            self.assertIn('"verdict": "pass"', issue_log)
            decisions = json.loads((root / "state" / "decisions.json").read_text(encoding="utf-8"))
            self.assertTrue(any(item["kind"] == "clarification" for item in decisions["decisions"]))
            loaded_bible = project.load_bible()
            pei = next(item for item in loaded_bible.characters if item["id"] == "CH-003")
            self.assertTrue(any("剑穗" in note["statement"] for note in pei.get("notes", [])))

            log_text = "\n".join(
                path.read_text(encoding="utf-8")
                for path in sorted((root / "logs").glob("agent-*.jsonl"))
            )
            self.assertIn('"event": "model_call"', log_text)
            self.assertIn('"event": "agent_run"', log_text)
            self.assertGreater(len(list((root / "logs").glob("context_*.json"))), 0)
            self.assertGreater(project.data["cost"]["text_calls"], 0)
            self.assertEqual(project.data["status"], "done")
            self.assertTrue(any("被打回" in message for _, message in events))

            temperatures = {
                call["role"]: call["temperature"]
                for call in backend.calls
            }
            self.assertEqual(temperatures["preprocess"], 0.3)
            self.assertEqual(temperatures["screenwrite"], 0.6)
            self.assertEqual(temperatures["supervise"], 0.1)

    def test_pipeline_pauses_when_revisions_exhausted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Project.create(
                mode="wish",
                brief="测试打回",
                params=ProjectParams(),
                base_root=Path(tmp),
            )
            pipeline = WishPipeline(
                project,
                AlwaysReviseBackend(),
                max_revision_rounds=1,
            )
            with self.assertRaises(PipelineError) as ctx:
                pipeline.run()
            self.assertEqual(ctx.exception.stage, "chapter_01")
            self.assertEqual(project.data["status"], "needs_user")
            quality = json.loads((project.root / "quality.json").read_text(encoding="utf-8"))
            self.assertEqual(quality["verdict"], "needs_user")
            self.assertTrue(any(issue["status"] == "open" for issue in quality["issues"]))
            self.assertTrue((project.root / "quality.md").is_file())
            decisions = json.loads(
                (project.root / "state" / "decisions.json").read_text(encoding="utf-8")
            )
            self.assertTrue(any(item["kind"] == "needs_user" for item in decisions["decisions"]))

    def test_clarification_pause_and_answer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Project.create(
                mode="wish",
                brief="测试澄清",
                params=ProjectParams(),
                base_root=Path(tmp),
            )
            pipeline = WishPipeline(
                project,
                MockBackend(),
                assume_defaults=False,
            )
            with self.assertRaises(PipelineError) as ctx:
                pipeline.run()
            self.assertEqual(ctx.exception.stage, "clarify")
            self.assertEqual(project.data["status"], "needs_clarification")
            clarification = json.loads(
                (project.root / "state" / "clarification.json").read_text(encoding="utf-8")
            )
            self.assertEqual(clarification["status"], "pending")
            self.assertEqual(clarification["decisions"][0]["source"], "pending")

        with tempfile.TemporaryDirectory() as tmp:
            project = Project.create(
                mode="wish",
                brief="测试澄清回答",
                params=ProjectParams(),
                base_root=Path(tmp),
            )
            pipeline = WishPipeline(
                project,
                MockBackend(),
                assume_defaults=False,
                clarification_answers={"q1": "反转"},
            )
            result = pipeline.run()
            self.assertEqual(result.status, "done")
            decisions = json.loads(
                (project.root / "state" / "decisions.json").read_text(encoding="utf-8")
            )
            self.assertTrue(
                any(
                    item["kind"] == "clarification" and item["source"] == "user"
                    for item in decisions["decisions"]
                )
            )


class ScriptedClarificationBackend(MockBackend):
    """按顺序返回不同的澄清问题，用于验证轮次隔离。"""

    def __init__(self, question_sets: list[list[dict]]) -> None:
        super().__init__()
        self.question_sets = [
            json.loads(json.dumps(items, ensure_ascii=False)) for items in question_sets
        ]
        self.preprocess_calls = 0
        self.preprocess_prompts: list[str] = []

    def complete(self, *, role: str, task_id: str, messages, system, temperature: float, max_tokens: int):
        if role == "preprocess" and task_id == "preprocess":
            self.preprocess_prompts.append(json.dumps(messages, ensure_ascii=False))
            index = min(self.preprocess_calls, len(self.question_sets) - 1)
            self.preprocess_calls += 1
            value = json.loads(json.dumps(MOCK_BIBLE, ensure_ascii=False))
            value["questions"] = self.question_sets[index]
            return self._result(
                json.dumps(value, ensure_ascii=False), role, task_id
            )
        return super().complete(
            role=role,
            task_id=task_id,
            messages=messages,
            system=system,
            temperature=temperature,
            max_tokens=max_tokens,
        )


class ClarificationRoundTests(unittest.TestCase):
    def test_new_round_questions_do_not_inherit_answers(self) -> None:
        first_questions = [
            {
                "id": "q1",
                "question": "主角是否叫沈砚？",
                "options": ["是", "否"],
                "default": "",
                "impact": "姓名",
            },
            {
                "id": "q2",
                "question": "结局要释然吗？",
                "options": ["释然", "反转"],
                "default": "",
                "impact": "结局",
            },
        ]
        second_questions = [
            {
                "id": "q1",
                "question": "主角是否叫沈砚？",
                "options": ["是", "否"],
                "default": "",
                "impact": "姓名",
            },
            {
                "id": "q2",
                "question": "是否加入感情线？",
                "options": ["加入", "不加入"],
                "default": "",
                "impact": "感情",
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            project = Project.create(
                mode="wish",
                brief="测试澄清轮次",
                params=ProjectParams(),
                base_root=Path(tmp),
            )
            backend = ScriptedClarificationBackend([first_questions, second_questions])
            with self.assertRaises(PipelineError):
                WishPipeline(project, backend, assume_defaults=False).run()
            first = project.read_json("state/clarification.json")
            self.assertEqual(first["round"], 1)
            submission = build_submission(first, {"q1": "是"})
            self.assertEqual(submission["answers"], {"q1": "是"})

            with self.assertRaises(PipelineError):
                WishPipeline(
                    project,
                    backend,
                    assume_defaults=False,
                    clarification_answers=submission["answers"],
                    clarification_scope=submission["questions"],
                ).run()

            second = project.read_json("state/clarification.json")
            self.assertEqual(second["round"], 2)
            decisions = {item["question_id"]: item for item in second["decisions"]}
            self.assertEqual(decisions["q1"]["status"], "pending")
            self.assertIsNone(decisions["q1"]["answer"])
            self.assertEqual(decisions["q2"]["status"], "pending")
            history = project.read_json("state/clarification_history.json")
            self.assertEqual(history["rounds"][0]["round"], 1)
            self.assertEqual(
                [item["question"] for item in history["rounds"][0]["questions"]],
                ["主角是否叫沈砚？", "结局要释然吗？"],
            )
            # 上一轮回答仍作为前置上下文交给预处理，避免用户决定丢失。
            self.assertTrue(
                any("主角是否叫沈砚" in prompt for prompt in backend.preprocess_prompts)
            )

    def test_partial_answers_accumulate_within_same_round(self) -> None:
        questions = [
            {
                "id": "q1",
                "question": "主角是否叫沈砚？",
                "options": ["是", "否"],
                "default": "",
                "impact": "姓名",
            },
            {
                "id": "q2",
                "question": "结局要释然吗？",
                "options": ["释然", "反转"],
                "default": "",
                "impact": "结局",
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            project = Project.create(
                mode="wish",
                brief="测试部分回答",
                params=ProjectParams(),
                base_root=Path(tmp),
            )
            backend = ScriptedClarificationBackend([questions])
            with self.assertRaises(PipelineError):
                WishPipeline(project, backend, assume_defaults=False).run()

            first = project.read_json("state/clarification.json")
            submission = build_submission(first, {"q1": "是"})
            with self.assertRaises(PipelineError):
                WishPipeline(
                    project,
                    backend,
                    assume_defaults=False,
                    clarification_answers=submission["answers"],
                    clarification_scope=submission["questions"],
                ).run()
            second = project.read_json("state/clarification.json")
            self.assertEqual(second["round"], 1)
            decisions = {item["question_id"]: item for item in second["decisions"]}
            self.assertEqual(decisions["q1"]["answer"], "是")
            self.assertEqual(decisions["q1"]["source"], "user")
            self.assertEqual(decisions["q2"]["status"], "pending")

            # 只提交第二个问题；同一轮里第一个问题的用户回答必须保留。
            result = WishPipeline(
                project,
                backend,
                assume_defaults=False,
                clarification_answers={"q2": "反转"},
                clarification_scope=second["questions"],
            ).run()
            self.assertEqual(result.status, "done")
            final = project.read_json("state/clarification.json")
            self.assertEqual(final["round"], 1)
            final_decisions = {
                item["question_id"]: item for item in final["decisions"]
            }
            self.assertEqual(final_decisions["q1"]["answer"], "是")
            self.assertEqual(final_decisions["q2"]["answer"], "反转")
            self.assertEqual(final_decisions["q1"]["source"], "user")
            self.assertEqual(final_decisions["q2"]["source"], "user")
            self.assertEqual(final["status"], "resolved")


if __name__ == "__main__":
    unittest.main()
