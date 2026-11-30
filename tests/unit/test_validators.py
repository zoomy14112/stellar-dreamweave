from __future__ import annotations

import copy
import unittest

from studio.agents.prompts import parse_prose_meta
from studio.contracts import Bible, Issue, Review
from studio.llm.backend import MOCK_BIBLE, MOCK_CHAPTER_TEXT
from studio.validators.rules import (
    is_blocking,
    validate_bible,
    validate_chapter_text,
    validate_review,
)


class BibleValidationTests(unittest.TestCase):
    def test_mock_bible_passes(self) -> None:
        self.assertEqual(validate_bible(Bible.from_dict(MOCK_BIBLE)), [])

    def test_missing_rules_and_characters(self) -> None:
        data = copy.deepcopy(MOCK_BIBLE)
        data["world"]["rules"] = []
        data["characters"] = data["characters"][:1]
        issues = validate_bible(Bible.from_dict(data))
        self.assertTrue(any(issue.category == "world" for issue in issues))
        self.assertTrue(any(issue.category == "character" for issue in issues))
        self.assertTrue(is_blocking(issues))

    def test_character_name_and_appearance_are_checked(self) -> None:
        data = copy.deepcopy(MOCK_BIBLE)
        data["characters"][0]["name"] = "他"
        data["characters"][1]["appearance"] = {}
        issues = validate_bible(Bible.from_dict(data))
        self.assertTrue(any("不像真实人名" in issue.evidence for issue in issues))
        self.assertTrue(any("缺少可见外观特征" in issue.evidence for issue in issues))

    def test_duplicate_ids_and_empty_outline(self) -> None:
        data = copy.deepcopy(MOCK_BIBLE)
        data["characters"][1]["id"] = data["characters"][0]["id"]
        data["outline"]["chapters"] = []
        issues = validate_bible(Bible.from_dict(data))
        self.assertTrue(any("重复" in issue.evidence for issue in issues))
        self.assertTrue(any(issue.category == "outline" for issue in issues))


class ChapterValidationTests(unittest.TestCase):
    def test_mock_chapter_passes(self) -> None:
        text, meta = parse_prose_meta(MOCK_CHAPTER_TEXT["C01"])
        issues = validate_chapter_text(text, meta, Bible.from_dict(MOCK_BIBLE), chapter_id="C01")
        self.assertEqual(issues, [])

    def test_short_and_meta_phrase(self) -> None:
        text = "太短了。作为AI，我不能写。"
        issues = validate_chapter_text(text, {}, Bible.from_dict(MOCK_BIBLE))
        self.assertTrue(any(issue.category == "length" for issue in issues))
        self.assertTrue(any(issue.category == "format" for issue in issues))
        self.assertTrue(any(issue.category == "meta" for issue in issues))


class ReviewValidationTests(unittest.TestCase):
    def test_pass_review(self) -> None:
        review = Review("C01", "pass", 90, [])
        self.assertEqual(validate_review(review, artifact_id="C01"), [])

    def test_revise_without_issues(self) -> None:
        review = Review("C01", "revise", 60, [])
        issues = validate_review(review, artifact_id="C01")
        self.assertTrue(any("没有问题清单" in issue.evidence for issue in issues))

    def test_pass_with_blocker(self) -> None:
        issue = Issue("ISS-1", "blocker", "character", "q", "CH-1", "", "fix")
        review = Review("C01", "pass", 90, [issue])
        issues = validate_review(review, artifact_id="C01")
        self.assertTrue(any("pass" in issue.evidence for issue in issues))
        self.assertTrue(any("blocker" in issue.evidence for issue in issues))

    def test_artifact_mismatch(self) -> None:
        review = Review("C02", "pass", 90, [])
        issues = validate_review(review, artifact_id="C01")
        self.assertTrue(any("artifact_id" in issue.evidence for issue in issues))


if __name__ == "__main__":
    unittest.main()
