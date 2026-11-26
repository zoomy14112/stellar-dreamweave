from __future__ import annotations

import http.client
import json
import threading
import unittest
from pathlib import Path

from app.server import create_server
from app.settings import Settings


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        env = {
            "MAIN_API_URL": "https://api.deepseek.com/anthropic",
            "MAIN_API_KEY": "sk-test-secret-123456",
            "MAIN_MODEL": "deepseek-flash",
        }
        cls.settings = Settings.load(Path("/nonexistent/.env"), environ=env, mock=True)
        cls.server = create_server(
            cls.settings,
            host="127.0.0.1",
            port=0,
            mock=True,
        )
        cls.port = int(cls.server.server_address[1])
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def _request(self, path: str, method: str = "GET"):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request(method, path)
        response = conn.getresponse()
        body = response.read()
        headers = {key.lower(): value for key, value in response.getheaders()}
        status = response.status
        conn.close()
        return status, headers, body

    def test_health_does_not_leak_secret(self) -> None:
        status, headers, body = self._request("/api/health")
        self.assertEqual(status, 200)
        payload = json.loads(body.decode("utf-8"))
        self.assertTrue(payload["ok"])
        data = payload["data"]
        self.assertEqual(data["name"], "星辰织影")
        self.assertEqual(data["name_en"], "Stellar Dreamweave")
        self.assertEqual(data["phase"], "P0")
        self.assertTrue(data["mock"])
        self.assertTrue(data["config"]["main"]["configured"])
        self.assertIn("IMAGE_API_KEY", data["missing_keys"])
        self.assertNotIn("sk-test-secret-123456", body.decode("utf-8"))
        self.assertNotIn('"api_key"', body.decode("utf-8"))
        self.assertIn("application/json", headers["content-type"])

    def test_index_page(self) -> None:
        status, headers, body = self._request("/")
        self.assertEqual(status, 200)
        text = body.decode("utf-8")
        self.assertIn("星辰织影", text)
        self.assertIn("/js/app.js", text)
        self.assertIn("text/html", headers["content-type"])
        self.assertIn("content-security-policy", headers)

    def test_css_static(self) -> None:
        status, headers, body = self._request("/css/app.css")
        self.assertEqual(status, 200)
        self.assertIn("text/css", headers["content-type"])
        self.assertIn(b".hero", body)

    def test_unknown_api_is_json_404(self) -> None:
        status, _, body = self._request("/api/nope")
        self.assertEqual(status, 404)
        payload = json.loads(body.decode("utf-8"))
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"]["code"], "NOT_FOUND")

    def test_missing_static_is_404(self) -> None:
        status, _, _ = self._request("/css/nope.css")
        self.assertEqual(status, 404)

    def test_path_traversal_is_404(self) -> None:
        for path in ("/css/../../.env", "/css/%2e%2e/%2e%2e/.env"):
            status, _, _ = self._request(path)
            self.assertEqual(status, 404, path)

    def test_favicon_no_content(self) -> None:
        status, _, body = self._request("/favicon.ico")
        self.assertEqual(status, 204)
        self.assertEqual(body, b"")

    def test_head_has_headers_no_body(self) -> None:
        status, headers, body = self._request("/api/health", method="HEAD")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"")
        self.assertGreater(int(headers["content-length"]), 0)


if __name__ == "__main__":
    unittest.main()
