from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from studio.memory.clarification import (
    ClarificationQuestion,
    build_submission,
    normalize_questions,
    questions_fingerprint,
    record_decisions,
    resolve_questions,
    write_clarification,
)
from studio.memory.project import Project
from studio.params import ProjectParams


class ClarificationResolveTests(unittest.TestCase):
    def test_defaults_and_user_answers(self) -> None:
        questions = [
            ClarificationQuestion("q1", "结局？", ["释然", "反转"], "释然", "影响结尾"),
            ClarificationQuestion("q2", "篇幅？", ["短", "中"], "短", ""),
        ]
        decisions, pending = resolve_questions(questions, {"q2": "中"}, assume_defaults=True)
        self.assertEqual(pending, [])
        self.assertEqual(decisions[0]["answer"], "释然")
        self.assertEqual(decisions[0]["source"], "default")
        self.assertEqual(decisions[1]["answer"], "中")
        self.assertEqual(decisions[1]["source"], "user")

    def test_no_default_pauses(self) -> None:
        questions = [ClarificationQuestion("q1", "结局？", ["释然"], "", "")]
        decisions, pending = resolve_questions(questions, {}, assume_defaults=False)
        self.assertEqual(len(pending), 1)
        self.assertEqual(decisions[0]["status"], "pending")
        self.assertIsNone(decisions[0]["answer"])

    def test_normalize(self) -> None:
        questions = normalize_questions(
            [
                {"question": "A？", "options": "x"},
                {"id": "q2", "question": "B？", "default": "y"},
                {"id": "q2", "question": "C？"},
                "not-an-object",
            ]
        )
        self.assertEqual(len(questions), 3)
        self.assertEqual(questions[0].id, "q1")
        self.assertEqual(questions[0].options, ["x"])
        self.assertEqual(questions[2].id, "q2_3")


class ClarificationRoundTests(unittest.TestCase):
    def test_new_question_with_same_id_does_not_reuse_answer(self) -> None:
        scope = [
            ClarificationQuestion("q1", "结局更偏释然还是反转？", ["释然", "反转"], "", "")
        ]
        current = [
            ClarificationQuestion("q1", "主角的年龄是多大？", ["二十", "三十"], "", "")
        ]
        decisions, pending = resolve_questions(
            current, {"q1": "释然"}, assume_defaults=False, answer_scope=scope
        )
        self.assertEqual(len(pending), 1)
        self.assertIsNone(decisions[0]["answer"])
        self.assertEqual(decisions[0]["status"], "pending")
        self.assertEqual(decisions[0]["source"], "pending")

    def test_same_question_with_new_id_reuses_answer(self) -> None:
        scope = [
            ClarificationQuestion("q1", "结局更偏释然还是反转？", ["释然", "反转"], "", "")
        ]
        current = [
            ClarificationQuestion("x9", "结局更偏释然还是反转？", ["反转", "释然"], "", "")
        ]
        decisions, pending = resolve_questions(
            current, {"q1": "反转"}, assume_defaults=False, answer_scope=scope
        )
        self.assertFalse(pending)
        self.assertEqual(decisions[0]["answer"], "反转")
        self.assertEqual(decisions[0]["source"], "user")

    def test_fingerprint_ignores_question_order(self) -> None:
        first = [
            ClarificationQuestion("q1", "A？", ["x"], "", ""),
            ClarificationQuestion("q2", "B？", ["y"], "", ""),
        ]
        second = [
            ClarificationQuestion("q2", "B？", ["y"], "", ""),
            ClarificationQuestion("q1", "A？", ["x"], "", ""),
        ]
        self.assertEqual(questions_fingerprint(first), questions_fingerprint(second))

    def test_build_submission_merges_resolved_user_answers(self) -> None:
        clarification = {
            "round": 2,
            "questions": [
                {"id": "q1", "question": "A？"},
                {"id": "q2", "question": "B？"},
            ],
            "decisions": [
                {
                    "question_id": "q1",
                    "question": "A？",
                    "answer": "甲",
                    "source": "user",
                    "status": "resolved",
                },
                {
                    "question_id": "q2",
                    "question": "B？",
                    "answer": None,
                    "source": "pending",
                    "status": "pending",
                },
            ],
        }
        submission = build_submission(clarification, {"q2": "乙"})
        self.assertEqual(submission["round"], 2)
        self.assertEqual(submission["questions"], clarification["questions"])
        self.assertEqual(submission["answers"], {"q1": "甲", "q2": "乙"})

    def test_build_submission_ignores_unknown_question_ids(self) -> None:
        clarification = {
            "round": 1,
            "questions": [{"id": "q1", "question": "A？"}],
            "decisions": [],
        }
        submission = build_submission(clarification, {"q9": "旧答案", "q1": "新答案"})
        self.assertEqual(submission["answers"], {"q1": "新答案"})


class ClarificationPersistenceTests(unittest.TestCase):
    def test_write_and_record(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Project.create(
                mode="wish",
                brief="测试",
                params=ProjectParams(),
                base_root=Path(tmp) / "projects",
            )
            questions = [ClarificationQuestion("q1", "结局？", ["释然", "反转"], "释然", "影响结尾")]
            decisions, _ = resolve_questions(questions, {"q1": "反转"}, assume_defaults=True)
            write_clarification(project, questions, decisions, status="resolved")
            record_decisions(project, decisions)

            clarification = project.read_json("state/clarification.json")
            self.assertEqual(clarification["status"], "resolved")
            self.assertEqual(clarification["decisions"][0]["answer"], "反转")
            saved = project.load_decisions()
            self.assertEqual(len(saved), 1)
            self.assertEqual(saved[0]["kind"], "clarification")
            self.assertEqual(saved[0]["source"], "user")


if __name__ == "__main__":
    unittest.main()
