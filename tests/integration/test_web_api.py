from __future__ import annotations

import http.client
import json
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from urllib.parse import quote

from app.server import create_server
from app.settings import Settings


class WebApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.env_path = root / ".env"
        cls.env_path.write_text(
            "MAIN_API_URL=https://api.deepseek.com/anthropic\n"
            "MAIN_API_KEY=sk-web-secret-123456\n"
            "MAIN_MODEL=deepseek-flash\n",
            encoding="utf-8",
        )
        settings = replace(
            Settings.load(cls.env_path, environ={}, mock=True),
            data_root=root / "data",
        )
        cls.server = create_server(settings, host="127.0.0.1", port=0, mock=True)
        cls.port = int(cls.server.server_address[1])
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)
        cls.tmp.cleanup()

    def _request(self, method: str, path: str, body: dict | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        headers = {}
        raw = None
        if body is not None:
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers = {"Content-Type": "application/json", "Content-Length": str(len(raw))}
        conn.request(method, path, body=raw, headers=headers)
        response = conn.getresponse()
        data = response.read()
        status = response.status
        response_headers = {key.lower(): value for key, value in response.getheaders()}
        conn.close()
        return status, response_headers, data

    def _json(self, method: str, path: str, body: dict | None = None):
        status, headers, data = self._request(method, path, body)
        self.assertIn(status, {200, 201}, (path, data[:300]))
        self.assertIn("application/json", headers.get("content-type", ""))
        return json.loads(data.decode("utf-8"))["data"]

    def _wait(self, project_id: str, statuses: set[str], timeout: float = 15.0) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            summary = self._json("GET", f"/api/projects/{project_id}")
            if summary["project"]["status"] in statuses:
                return summary
            time.sleep(0.05)
        self.fail("项目未在超时内完成")

    def test_catalog_and_settings_masking(self) -> None:
        skills = self._json("GET", "/api/skills")
        self.assertEqual(len(skills), 6)
        self.assertTrue(self._json("GET", "/api/styles"))
        self.assertTrue(self._json("GET", "/api/profiles"))
        settings = self._json("GET", "/api/settings")
        fields = {
            item["key"]: item
            for group in settings["groups"]
            for item in group["fields"]
        }
        self.assertTrue(fields["MAIN_API_KEY"]["configured"])
        self.assertNotIn("sk-web-secret-123456", json.dumps(settings))

    def test_create_project_events_and_manuscript(self) -> None:
        project = self._json(
            "POST",
            "/api/projects",
            {"mode": "wish", "brief": "Web API 测试", "title": "Web 测试", "assume_defaults": True},
        )["project"]
        project_id = project["id"]
        summary = self._wait(project_id, {"done", "failed", "needs_user"})
        self.assertEqual(summary["project"]["status"], "done")
        self.assertIsNotNone(summary["quality"])
        events = self._json("GET", f"/api/projects/{project_id}/events")["events"]
        self.assertTrue(any(item.get("type") == "done" for item in events))
        manuscript = self._json("GET", f"/api/projects/{project_id}/manuscript")
        self.assertGreaterEqual(len(manuscript["chapters"]), 3)
        chapter = manuscript["chapters"][0]["name"]
        result = self._json(
            "PUT",
            f"/api/projects/{project_id}/manuscript/{chapter}",
            {"text": "## 编辑\n\n新正文。\n"},
        )
        self.assertEqual(result["chapter"], chapter)
        self.assertTrue(result["stale"])
        bible = self._json("GET", f"/api/projects/{project_id}/bible")["bible"]
        saved = self._json("PUT", f"/api/projects/{project_id}/bible", {"bible": bible})
        self.assertIn("bible", saved)
        reviewed = self._json(
            "POST", f"/api/projects/{project_id}/manuscript/{chapter}/review", {}
        )
        self.assertEqual(reviewed["chapter"], chapter)
        self.assertIn(reviewed["review"]["verdict"], {"pass", "revise", "reject"})
        context = self._json("GET", f"/api/projects/{project_id}/context")
        self.assertGreater(context["count"], 0)
        run_id = context["manifests"][0]["run_id"]
        one = self._json("GET", f"/api/projects/{project_id}/context/{run_id}")
        self.assertEqual(one["run_id"], run_id)

    def test_wish_can_wait_for_user_clarification(self) -> None:
        project = self._json(
            "POST",
            "/api/projects",
            {"mode": "wish", "brief": "需要澄清", "assume_defaults": False},
        )["project"]
        project_id = project["id"]
        summary = self._wait(project_id, {"needs_clarification", "done", "failed"})
        self.assertEqual(summary["project"]["status"], "needs_clarification")
        questions = (summary.get("clarification") or {}).get("questions") or []
        self.assertTrue(questions)
        answer = {questions[0]["id"]: "释然"}
        self._json("POST", f"/api/projects/{project_id}/clarify", {"answers": answer})
        final = self._wait(project_id, {"done", "failed"})
        self.assertEqual(final["project"]["status"], "done")

    def test_clarification_requires_answers_before_restart(self) -> None:
        project = self._json(
            "POST",
            "/api/projects",
            {"mode": "wish", "brief": "澄清轮次隔离", "assume_defaults": False},
        )["project"]
        project_id = project["id"]
        summary = self._wait(project_id, {"needs_clarification", "done", "failed"})
        self.assertEqual(summary["project"]["status"], "needs_clarification")
        clarification = summary.get("clarification") or {}
        self.assertEqual(clarification.get("round"), 1)
        self.assertTrue(clarification.get("questions"))

        status, _, data = self._request(
            "POST", f"/api/projects/{project_id}/start", {}
        )
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(data.decode("utf-8"))["error"]["code"], "CLARIFICATION_REQUIRED")

        first_question = clarification["questions"][0]
        self._json(
            "POST",
            f"/api/projects/{project_id}/clarify",
            {"answers": {first_question["id"]: "反转"}},
        )
        final = self._wait(project_id, {"done", "failed"})
        self.assertEqual(final["project"]["status"], "done")
        resolved = final.get("clarification") or {}
        self.assertEqual(resolved.get("round"), 1)
        self.assertEqual(resolved.get("status"), "resolved")
        decisions = {item["question_id"]: item for item in resolved.get("decisions", [])}
        self.assertEqual(decisions[first_question["id"]]["answer"], "反转")
        self.assertEqual(decisions[first_question["id"]]["source"], "user")

    def test_vn_build_and_play(self) -> None:
        project = self._json(
            "POST", "/api/projects", {"mode": "wish", "brief": "VN Web 测试", "assume_defaults": True}
        )["project"]
        project_id = project["id"]
        self._wait(project_id, {"done"})
        self._json("POST", f"/api/projects/{project_id}/vn/build", {"tier": "preview", "voice": "off"})
        deadline = time.time() + 15
        vn = None
        while time.time() < deadline:
            vn = self._json("GET", f"/api/projects/{project_id}/vn")
            if vn.get("index"):
                break
            time.sleep(0.05)
        self.assertIsNotNone(vn and vn.get("index"))
        status, headers, body = self._request("GET", vn["play_url"])
        self.assertEqual(status, 200)
        self.assertIn(b"window.__STORY__", body)
        self.assertNotIn(b"fetch(", body)
        status, _, _ = self._request("GET", f"/api/projects/{project_id}/files/vn/script.json")
        self.assertEqual(status, 200)
        exported = self._json("POST", f"/api/projects/{project_id}/vn/export", {})
        self.assertTrue(exported["path"].endswith(".zip"))
        asset_id = vn["art"]["assets"][0]["id"]
        retried = self._json(
            "POST", f"/api/projects/{project_id}/vn/assets/{quote(asset_id, safe='')}/retry", {}
        )
        self.assertEqual(retried["id"], asset_id)

    def test_settings_save_import_and_profile(self) -> None:
        result = self._json("PUT", "/api/settings", {"values": {"MAIN_MODEL": "new-model"}})
        self.assertIn("MAIN_MODEL", json.dumps(result))
        self.assertIn("MAIN_MODEL=new-model", self.env_path.read_text(encoding="utf-8"))
        preview = self._json(
            "POST",
            "/api/settings/import-env",
            {"text": "MAIN_MODEL=imported\nUNKNOWN=1\n"},
        )
        self.assertEqual(preview["updates"]["MAIN_MODEL"], "imported")
        self.assertEqual(preview["ignored"], ["UNKNOWN"])
        applied = self._json(
            "POST", "/api/settings/import-env", {"text": "MAIN_MODEL=imported\n", "apply": True}
        )
        self.assertEqual(applied["updated"], ["MAIN_MODEL"])
        self.assertIn("MAIN_MODEL=imported", self.env_path.read_text(encoding="utf-8"))
        profile = self._json(
            "PUT",
            "/api/profiles/custom",
            {"label": "自定义", "preferred_genres": ["悬疑"], "preferred_length": "short"},
        )
        self.assertEqual(profile["id"], "custom")
        loaded = self._json("GET", "/api/profiles/custom")
        self.assertEqual(loaded["label"], "自定义")

    def test_vn_requires_full_novel_and_uses_it(self) -> None:
        status, _, _ = self._request(
            "POST", "/api/projects", {"mode": "vn", "title": "空输入"}
        )
        self.assertEqual(status, 400)
        novel = (
            "雨声像一层薄铁，罩住了整座客栈。\n\n"
            "沈砚说：“谁？”阿棠低声道：“客官，雨大，先把刀放下。”\n\n"
            "沈砚问：“你认得这把剑？”阿棠笑道：“不认得。”\n\n"
            "门外忽然响起铜锣，三长两短。阿棠说：“巡夜司来了。”\n\n"
            "沈砚握住剑柄，指节发白。阿棠把灯芯挑亮，示意他躲到柜台后。\n\n"
            "裴照带着两名弩手进来，玄色官服上全是水。他先看了一圈大堂，才看向阿棠。\n\n"
            "“巡夜司办案。”裴照说，“昨夜城西死了人，剑伤。有人看见一个青衫剑客往这边来。”\n\n"
            "阿棠笑了笑：“官爷，雨夜客栈来来往往，青衫客没有十个也有八个。”\n\n"
            "沈砚在柜台后屏住呼吸。他能听见自己的心跳，也能听见裴照的靴子一步步靠近。\n"
        )
        project = self._json(
            "POST",
            "/api/projects",
            {"mode": "vn", "title": "全文改编", "original": novel},
        )["project"]
        project_id = project["id"]
        self._wait(project_id, {"done", "failed"})
        summary = self._json("GET", f"/api/projects/{project_id}")
        self.assertEqual(summary["project"]["mode"], "vn")
        manuscript = self._json("GET", f"/api/projects/{project_id}/manuscript")
        self.assertIn("雨声像一层薄铁", manuscript["full_text"])
        vn = self._json("GET", f"/api/projects/{project_id}/vn")
        self.assertIsNotNone(vn.get("index"))
        speakers = {step.get("speaker") for scene in vn["script"]["scenes"] for step in scene["steps"]}
        self.assertTrue({"CH-001", "CH-002"} & speakers)
        self.assertGreaterEqual(len(vn["script"]["characters"]), 2)

    def test_upload_and_delete(self) -> None:
        result = self._json("POST", "/api/uploads", {"filename": "a.md", "text": "# 标题\n\n正文"})
        self.assertEqual(result["kind"], "text")
        self.assertIn("正文", result["text"])
        project = self._json("POST", "/api/projects", {"mode": "wish", "brief": "删除测试", "start": False, "assume_defaults": True})["project"]
        project_id = project["id"]
        deleted = self._json("DELETE", f"/api/projects/{project_id}")
        self.assertEqual(deleted["deleted"], project_id)
        status, _, _ = self._request("GET", f"/api/projects/{project_id}")
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
