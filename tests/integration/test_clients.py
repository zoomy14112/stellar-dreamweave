from __future__ import annotations

import base64
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from studio.llm.client import TextClient
from studio.tools.image import ImageClient
from studio.tools.search import SearchClient
from studio.tools.tts import TTSClient

FAKE_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
FAKE_MP3 = b"ID3" + b"\x00" * 1024


class MockHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        pass

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except json.JSONDecodeError:
            payload = {}
        path = urlparse(self.path).path
        self.server.requests.append(
            {"path": path, "headers": dict(self.headers), "payload": payload}
        )

        if path.endswith("/v1/messages"):
            if getattr(self.server, "require_bearer", False):
                if not self.headers.get("Authorization"):
                    self._json(401, {"error": {"message": "use bearer"}})
                    return
            if getattr(self.server, "reject_thinking", False) and "thinking" in payload:
                self._json(400, {"error": {"message": "unknown field: thinking"}})
                return
            self._json(
                200,
                {
                    "model": payload.get("model", "mock"),
                    "content": [{"type": "text", "text": "pong"}],
                    "stop_reason": "end_turn",
                    "usage": {"input_tokens": 3, "output_tokens": 1},
                },
            )
            return

        if path.endswith("/chat/completions"):
            self._json(
                200,
                {
                    "model": payload.get("model", "mock"),
                    "choices": [
                        {
                            "message": {"role": "assistant", "content": "pong"},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 1},
                },
            )
            return

        if path.endswith("/images/generations"):
            self._json(
                200,
                {
                    "model": payload.get("model", "mock"),
                    "output_format": "png",
                    "data": [{"b64_json": base64.b64encode(FAKE_PNG).decode("ascii")}],
                },
            )
            return

        if path.endswith("/audio/speech"):
            self.send_response(200)
            self.send_header("Content-Type", "audio/mpeg")
            self.send_header("Content-Length", str(len(FAKE_MP3)))
            self.send_header("x-siliconcloud-trace-id", "trace-mock")
            self.end_headers()
            self.wfile.write(FAKE_MP3)
            return

        if path.endswith("/web-search"):
            self._json(
                200,
                {
                    "data": {
                        "webPages": {
                            "value": [
                                {
                                    "name": "视觉小说",
                                    "url": "https://example.com/vn",
                                    "snippet": "互动叙事",
                                    "summary": "更长的摘要",
                                    "siteName": "示例站",
                                    "datePublished": "2026-01-01",
                                }
                            ]
                        }
                    }
                },
            )
            return

        self._json(404, {"error": {"message": "not found"}})


class ClientIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
        cls.server.daemon_threads = True
        cls.server.requests = []
        cls.port = int(cls.server.server_address[1])
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def setUp(self) -> None:
        self.server.requests.clear()
        self.server.require_bearer = False
        self.server.reject_thinking = False

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def test_text_anthropic(self) -> None:
        client = TextClient(
            api_url=self.base,
            api_key="test-key",
            model="mock-model",
            protocol="anthropic",
            thinking="off",
            timeout=5,
        )
        result = client.complete(
            [{"role": "user", "content": "hi"}],
            system="be terse",
            temperature=0.2,
            max_tokens=16,
        )
        self.assertEqual(result.text, "pong")
        self.assertEqual(result.protocol, "anthropic")
        self.assertEqual(result.auth_style, "x-api-key")
        sent = self.server.requests[-1]
        self.assertEqual(sent["path"], "/v1/messages")
        self.assertEqual(sent["payload"]["system"], "be terse")
        self.assertEqual(sent["payload"]["thinking"], {"type": "disabled"})
        self.assertIn("x-api-key", {k.lower() for k in sent["headers"]})

    def test_text_auth_fallback(self) -> None:
        self.server.require_bearer = True
        client = TextClient(
            api_url=self.base,
            api_key="test-key",
            model="mock-model",
            protocol="anthropic",
            thinking="off",
            timeout=5,
        )
        result = client.complete([{"role": "user", "content": "hi"}], max_tokens=16)
        self.assertEqual(result.text, "pong")
        self.assertEqual(result.auth_style, "bearer")
        self.assertTrue(any("Bearer" in warning for warning in result.warnings))
        self.assertEqual(len(self.server.requests), 2)

    def test_text_thinking_fallback(self) -> None:
        self.server.reject_thinking = True
        client = TextClient(
            api_url=self.base,
            api_key="test-key",
            model="mock-model",
            protocol="anthropic",
            thinking="off",
            timeout=5,
        )
        result = client.complete([{"role": "user", "content": "hi"}], max_tokens=16)
        self.assertEqual(result.text, "pong")
        self.assertFalse(result.thinking_supported)
        self.assertTrue(any("thinking" in warning for warning in result.warnings))
        self.assertNotIn("thinking", self.server.requests[-1]["payload"])

    def test_image_client(self) -> None:
        client = ImageClient(
            api_url=self.base + "/v1",
            api_key="test-key",
            model="image-model",
            size="1024x1024",
            quality="medium",
            timeout=5,
        )
        result = client.generate("a star")
        self.assertEqual(result.extension, ".png")
        self.assertTrue(result.data.startswith(b"\x89PNG"))
        sent = self.server.requests[-1]
        self.assertEqual(sent["path"], "/v1/images/generations")
        self.assertEqual(sent["payload"]["model"], "image-model")
        self.assertEqual(sent["payload"]["prompt"], "a star")

    def test_tts_client(self) -> None:
        client = TTSClient(
            api_url=self.base + "/v1",
            api_key="test-key",
            model_1="cosy-model",
            timeout=5,
        )
        result = client.synthesize("你好")
        self.assertEqual(result.data, FAKE_MP3)
        self.assertEqual(result.voice, "cosy-model:claire")
        self.assertEqual(result.trace_id, "trace-mock")
        sent = self.server.requests[-1]
        self.assertEqual(sent["path"], "/v1/audio/speech")
        self.assertEqual(sent["payload"]["model"], "cosy-model")

    def test_search_client(self) -> None:
        client = SearchClient(
            api_url=self.base + "/v1",
            api_key="test-key",
            count=2,
            timeout=5,
        )
        results = client.search("视觉小说")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].title, "视觉小说")
        self.assertEqual(results[0].url, "https://example.com/vn")
        sent = self.server.requests[-1]
        self.assertEqual(sent["path"], "/v1/web-search")
        self.assertEqual(sent["payload"]["count"], 2)


if __name__ == "__main__":
    unittest.main()
