from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from studio.llm.backend import MockBackend
from studio.memory.project import Project
from studio.params import ProjectParams
from studio.pipeline.continuation import ContinuationPipeline, fingerprint, text_hash

ORIGINAL = """雨声像一层薄铁，罩住了整座客栈。

沈砚醒来时，左肩先疼了一下。他伸手去摸，摸到一圈湿透的布，布下是箭伤。

门外忽然响起铜锣，三长两短。
"""


class ContinuationTests(unittest.TestCase):
    def test_fingerprint(self) -> None:
        value = fingerprint(ORIGINAL)
        self.assertEqual(value["sha256"], text_hash(ORIGINAL))
        self.assertEqual(value["pov"], "third")
        self.assertIn("铜锣", value["last_line"])

    def test_mock_continuation_preserves_original(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "projects"
            project = Project.create(
                mode="continue",
                brief="续写",
                params=ProjectParams(chapters=2),
                base_root=root,
                original_text=ORIGINAL,
            )
            result = ContinuationPipeline(
                project,
                MockBackend(),
                direction="他决定去后院查看枯井",
            ).run()
            self.assertEqual(result.status, "done")
            self.assertEqual(project.read_text("manuscript/original.md"), ORIGINAL)
            merged = project.read_text("continuation/full.md")
            self.assertTrue(merged.startswith(ORIGINAL.rstrip()))
            self.assertIn("续写 1", merged)
            self.assertEqual(result.analysis["sha256"], text_hash(ORIGINAL))
            self.assertEqual(result.quality["verdict"], "pass")
            self.assertGreaterEqual(result.quality["score"], 80)
            self.assertTrue(project.path("continuation/contract.md").is_file())

    def test_low_temperature_blockers_do_not_abort_continuation(self) -> None:
        class BlockingBackend(MockBackend):
            def complete(self, **kwargs):
                if kwargs.get("role") == "supervise" and str(kwargs.get("task_id", "")).startswith("chapter_review"):
                    return self._result(
                        json.dumps(
                            {
                                "artifact_id": "C01",
                                "verdict": "revise",
                                "score": 60,
                                "issues": [
                                    {
                                        "id": "ISS-BLOCK",
                                        "severity": "blocker",
                                        "category": "style",
                                        "quote": "测试",
                                        "rule_id": "ST-001",
                                        "evidence": "低温度测试注入的阻断问题",
                                        "fix": "升温重写或人工处理",
                                    }
                                ],
                                "summary": "测试用：持续阻断",
                                "sources": [],
                            },
                            ensure_ascii=False,
                        ),
                        kwargs["role"],
                        kwargs["task_id"],
                    )
                return super().complete(**kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            project = Project.create(
                mode="continue",
                brief="续写",
                params=ProjectParams(chapters=1, dial=0),
                base_root=Path(tmp) / "projects",
                original_text=ORIGINAL,
            )
            result = ContinuationPipeline(
                project,
                BlockingBackend(),
                params=ProjectParams(chapters=1, dial=0),
                accept_warnings=True,
            ).run()
            self.assertEqual(result.status, "done")
            self.assertEqual(result.quality["verdict"], "needs_user")
            self.assertTrue(
                any(
                    decision.get("blockers")
                    for decision in project.load_decisions()
                    if decision.get("kind") == "accept_warnings"
                )
            )

    def test_contract_contains_frozen_hash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Project.create(
                mode="continue",
                brief="续写",
                params=ProjectParams(chapters=1),
                base_root=Path(tmp) / "projects",
                original_text=ORIGINAL,
            )
            pipeline = ContinuationPipeline(project, MockBackend())
            analysis = pipeline.analyze()
            contract = project.read_json("continuation/contract.json")
            self.assertEqual(contract["original_sha256"], analysis["sha256"])
            self.assertIn("逐字保留", " ".join(contract["rules"]))


if __name__ == "__main__":
    unittest.main()
