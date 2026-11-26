from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from studio.agents.producer import Producer
from studio.llm.backend import MockBackend
from studio.memory.chat import ChatSession
from studio.memory.project import Project
from studio.params import ProjectParams


class ChatTests(unittest.TestCase):
    def test_session_history_and_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Project.create(
                mode="wish",
                brief="测试",
                params=ProjectParams(),
                base_root=Path(tmp) / "projects",
            )
            session = ChatSession(project)
            session.append("user", "第一问")
            session.append("assistant", "第一答")
            session.append("user", "第二问")
            session.append("assistant", "第二答")
            self.assertEqual(len(session.history()), 4)
            self.assertEqual([m.content for m in session.history(limit=2)], ["第二问", "第二答"])
            self.assertIn("用户：第一问", session.render_history())
            self.assertTrue((project.root / "chat.jsonl").is_file())

    def test_producer_multiturn_and_context(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Project.create(
                mode="wish",
                brief="测试",
                params=ProjectParams(),
                base_root=Path(tmp) / "projects",
            )
            backend = MockBackend()
            producer = Producer(project, backend)
            first = producer.respond("第2章为什么被打回？")
            second = producer.respond("下一步做什么？")
            self.assertIn("Mock 制作人", first)
            self.assertIn("Mock 制作人", second)
            self.assertEqual(len(ChatSession(project).history()), 4)
            self.assertGreaterEqual(project.data["cost"]["text_calls"], 2)
            contexts = list((project.root / "logs").glob("context_run_*_producer_*.json"))
            self.assertGreaterEqual(len(contexts), 2)
            self.assertEqual(len(backend.calls), 2)
            self.assertTrue(all(call["role"] == "producer" for call in backend.calls))


if __name__ == "__main__":
    unittest.main()
