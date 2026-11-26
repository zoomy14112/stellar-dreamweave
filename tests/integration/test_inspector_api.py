from __future__ import annotations

import http.client
import json
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path

from app.server import create_server
from app.settings import Settings
from studio.agents.producer import Producer
from studio.llm.backend import MockBackend
from studio.memory.project import Project
from studio.params import ProjectParams
from studio.pipeline.text_mode import WishPipeline


class InspectorApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.data_root = Path(cls.tmp.name) / "data"
        cls.projects_root = cls.data_root / "projects"
        cls.project = Project.create(
            mode="wish",
            brief="测试检查器",
            params=ProjectParams(),
            base_root=cls.projects_root,
        )
        WishPipeline(cls.project, MockBackend()).run()
        Producer(cls.project, MockBackend()).respond("第2章为什么被打回？")

        env = {
            "MAIN_API_URL": "https://api.deepseek.com/anthropic",
            "MAIN_API_KEY": "sk-inspector-secret-123456",
            "MAIN_MODEL": "deepseek-flash",
        }
        settings = Settings.load(Path("/nonexistent/.env"), environ=env, mock=True)
        cls.settings = replace(settings, data_root=cls.data_root)
        cls.server = create_server(cls.settings, host="127.0.0.1", port=0, mock=True)
        cls.port = int(cls.server.server_address[1])
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)
        cls.tmp.cleanup()

    @property
    def project_id(self) -> str:
        return self.project.data["id"]

    def _request(self, path: str):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", path)
        response = conn.getresponse()
        body = response.read()
        headers = {key.lower(): value for key, value in response.getheaders()}
        status = response.status
        conn.close()
        return status, headers, body

    def _json(self, path: str):
        status, headers, body = self._request(path)
        self.assertEqual(status, 200, path)
        return json.loads(body.decode("utf-8"))["data"]

    def test_project_list_and_summary(self) -> None:
        projects = self._json("/api/projects")
        self.assertEqual(len(projects), 1)
        self.assertEqual(projects[0]["id"], self.project_id)
        summary = self._json(f"/api/projects/{self.project_id}")
        self.assertEqual(summary["project"]["title"], "雨夜客栈")
        self.assertEqual(summary["quality"]["verdict"], "pass")
        self.assertGreaterEqual(len(summary["decisions"]), 1)
        self.assertEqual(summary["clarification"]["status"], "resolved")
        self.assertEqual(len(summary["canon_updates"]), 1)
        self.assertGreaterEqual(summary["chat_count"], 2)

    def test_context_quality_manuscript(self) -> None:
        context = self._json(f"/api/projects/{self.project_id}/context")
        self.assertGreater(context["count"], 0)
        self.assertIn("blocks", context["manifests"][0]["manifest"])

        quality = self._json(f"/api/projects/{self.project_id}/quality")
        self.assertEqual(quality["quality"]["verdict"], "pass")
        self.assertIn("质量报告", quality["markdown"])

        manuscript = self._json(f"/api/projects/{self.project_id}/manuscript")
        self.assertIn("# 雨夜客栈", manuscript["full_text"])
        self.assertEqual(len(manuscript["chapters"]), 3)

    def test_chat_and_decisions(self) -> None:
        chat = self._json(f"/api/projects/{self.project_id}/chat")
        self.assertGreaterEqual(len(chat["messages"]), 2)
        roles = [message["role"] for message in chat["messages"]]
        self.assertIn("user", roles)
        self.assertIn("assistant", roles)

        decisions = self._json(f"/api/projects/{self.project_id}/decisions")
        self.assertGreaterEqual(len(decisions["decisions"]), 1)
        self.assertEqual(len(decisions["canon_updates"]), 1)
        self.assertEqual(decisions["clarification"]["status"], "resolved")

    def test_inspector_page_and_errors(self) -> None:
        status, headers, body = self._request("/inspect.html")
        self.assertEqual(status, 200)
        self.assertIn("项目检查器", body.decode("utf-8"))
        self.assertIn("content-security-policy", headers)
        status, _, _ = self._request("/api/projects/does-not-exist")
        self.assertEqual(status, 404)
        status, _, _ = self._request(f"/api/projects/{self.project_id}/bogus")
        self.assertEqual(status, 404)
        status, _, _ = self._request(f"/api/projects/{self.project_id}/../x")
        self.assertEqual(status, 404)

    def test_no_secret_leak(self) -> None:
        for path in (
            "/api/projects",
            f"/api/projects/{self.project_id}",
            f"/api/projects/{self.project_id}/context",
            f"/api/projects/{self.project_id}/quality",
        ):
            _, _, body = self._request(path)
            self.assertNotIn("sk-inspector-secret-123456", body.decode("utf-8"), path)


if __name__ == "__main__":
    unittest.main()
