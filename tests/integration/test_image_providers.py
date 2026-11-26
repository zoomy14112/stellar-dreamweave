from __future__ import annotations

import base64
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import urlparse

from studio.tools.image import GeneratedImage, ImageClient, ImageError
from studio.tools.image_ark import ArkImageClient
from studio.tools.image_placeholder import PlaceholderImageProvider
from studio.tools.image_router import ImageRouter, build_image_router

FAKE_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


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
        self._send(
            status,
            json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            "application/json; charset=utf-8",
        )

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

        if path.endswith("/images/generations"):
            if path.startswith("/v1/") and self.server.gpt_fail:
                self._json(404, {"error": {"code": "ModelNotFound", "message": "gpt down"}})
                return
            if path.startswith("/api/v3/") and self.server.ark_fail:
                self._json(404, {"error": {"code": "ModelNotFound", "message": "ark down"}})
                return
            if self.server.fail_times > 0:
                self.server.fail_times -= 1
                self._json(
                    self.server.fail_status,
                    {"error": {"code": "ServiceUnavailable", "message": "try later"}},
                )
                return
            if self.server.mode == "error":
                self._json(
                    self.server.error_status,
                    {
                        "error": {
                            "code": self.server.error_code,
                            "message": self.server.error_message,
                        }
                    },
                )
                return
            if self.server.mode == "bad_b64":
                self._json(
                    200,
                    {"data": [{"b64_json": "not-base64!!"}]},
                )
                return
            if self.server.mode == "not_image":
                self._json(
                    200,
                    {"data": [{"b64_json": base64.b64encode(b"hello").decode("ascii")}]},
                )
                return
            if self.server.mode == "url":
                port = self.server.server_address[1]
                self._json(
                    200,
                    {
                        "model": payload.get("model", "mock"),
                        "output_format": "png",
                        "data": [{"url": f"http://127.0.0.1:{port}/asset.png"}],
                    },
                )
                return
            self._json(
                200,
                {
                    "model": payload.get("model", "mock"),
                    "output_format": "png",
                    "data": [{"b64_json": base64.b64encode(FAKE_PNG).decode("ascii")}],
                    "usage": {"generated_images": 1},
                },
            )
            return

        self._json(404, {"error": {"message": "not found"}})

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        self.server.gets.append(path)
        if path == "/asset.png":
            self._send(200, FAKE_PNG, "image/png")
            return
        self._send(404, b"not found", "text/plain")


def _configure(server: ThreadingHTTPServer) -> None:
    server.requests = []
    server.gets = []
    server.mode = "b64"
    server.gpt_fail = False
    server.ark_fail = False
    server.fail_times = 0
    server.fail_status = 503
    server.error_status = 400
    server.error_code = "OutputImageSensitiveContentDetected"
    server.error_message = "sensitive content"


class ArkContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
        cls.server.daemon_threads = True
        _configure(cls.server)
        cls.port = int(cls.server.server_address[1])
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def setUp(self) -> None:
        _configure(self.server)

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def _client(self, **overrides) -> ArkImageClient:
        options = {
            "api_url": self.base + "/api/v3",
            "api_key": "ark-test-key",
            "model": "doubao-seedream-5-5-261028",
            "size": "2048x1152",
            "timeout": 5,
            "max_attempts": 1,
            "watermark": False,
            "output_format": "png",
            "background": "auto",
        }
        options.update(overrides)
        return ArkImageClient(**options)

    def test_ark_payload_has_no_quality_or_n(self) -> None:
        result = self._client().generate(
            "a star",
            size="1536x2048",
            background="transparent",
            output_format="png",
            watermark=False,
        )
        self.assertEqual(result.provider, "ark")
        self.assertEqual(result.extension, ".png")
        self.assertTrue(result.data.startswith(b"\x89PNG"))
        sent = self.server.requests[-1]
        self.assertEqual(sent["path"], "/api/v3/images/generations")
        payload = sent["payload"]
        self.assertEqual(payload["model"], "doubao-seedream-5-5-261028")
        self.assertEqual(payload["prompt"], "a star")
        self.assertEqual(payload["size"], "1536x2048")
        self.assertEqual(payload["response_format"], "url")
        self.assertEqual(payload["output_format"], "png")
        self.assertEqual(payload["background"], "transparent")
        self.assertIs(payload["watermark"], False)
        self.assertNotIn("quality", payload)
        self.assertNotIn("n", payload)
        self.assertNotIn("sequential_image_generation", payload)
        self.assertNotIn("stream", payload)
        headers = {key.lower(): value for key, value in sent["headers"].items()}
        self.assertEqual(headers["authorization"], "Bearer ark-test-key")
        self.assertIn("json", headers["content-type"])

    def test_ark_bad_image_errors_are_labeled_ark(self) -> None:
        self.server.mode = "bad_b64"
        with self.assertRaises(ImageError) as caught:
            self._client().generate("a star")
        self.assertEqual(caught.exception.provider, "ark")
        self.assertEqual(caught.exception.code, "BAD_IMAGE")

        self.server.mode = "not_image"
        with self.assertRaises(ImageError) as caught:
            self._client().generate("a star")
        self.assertEqual(caught.exception.provider, "ark")
        self.assertEqual(caught.exception.code, "BAD_IMAGE")

    def test_ark_rejects_invalid_per_call_parameters(self) -> None:
        client = self._client()
        with self.assertRaises(ImageError) as caught:
            client.generate("a star", output_format="gif")
        self.assertEqual(caught.exception.provider, "ark")
        self.assertFalse(caught.exception.fallback_eligible)
        with self.assertRaises(ImageError):
            client.generate("a star", background="black")
        with self.assertRaises(ImageError):
            client.generate("a star", background="transparent", output_format="jpeg")
        self.assertEqual(self.server.requests, [])

    def test_ark_url_response_is_downloaded(self) -> None:
        self.server.mode = "url"
        result = self._client().generate("a star")
        self.assertEqual(result.data, FAKE_PNG)
        self.assertIn("/asset.png", self.server.gets)

    def test_ark_error_code_and_no_retry_on_400(self) -> None:
        self.server.mode = "error"
        self.server.error_message = "sensitive content; key=ark-test-key"
        with self.assertRaises(ImageError) as caught:
            self._client(max_attempts=3).generate("blocked")
        exc = caught.exception
        self.assertEqual(exc.provider, "ark")
        self.assertEqual(exc.status, 400)
        self.assertEqual(exc.provider_code, "OutputImageSensitiveContentDetected")
        self.assertFalse(exc.fallback_eligible)
        self.assertEqual(len(self.server.requests), 1)
        self.assertNotIn("ark-test-key", exc.message)

    def test_ark_auth_error_hint_and_fallback_eligible(self) -> None:
        self.server.mode = "error"
        self.server.error_status = 401
        self.server.error_code = "AuthenticationError"
        self.server.error_message = "The API key format is incorrect"
        with self.assertRaises(ImageError) as caught:
            self._client(max_attempts=3).generate("a star")
        exc = caught.exception
        self.assertEqual(exc.status, 401)
        self.assertTrue(exc.fallback_eligible)
        self.assertIn("ARK_API_KEY", exc.hint or "")
        self.assertEqual(len(self.server.requests), 1)

    def test_ark_retries_503_then_succeeds(self) -> None:
        self.server.fail_times = 1
        result = self._client(max_attempts=2).generate("a star")
        self.assertTrue(result.data.startswith(b"\x89PNG"))
        self.assertEqual(len(self.server.requests), 2)

    def test_gpt_payload_still_uses_legacy_shape(self) -> None:
        client = ImageClient(
            api_url=self.base + "/v1",
            api_key="gpt-test-key",
            model="gpt-image-2",
            size="1024x1024",
            quality="medium",
            timeout=5,
            max_attempts=1,
        )
        client.generate("a star")
        payload = self.server.requests[-1]["payload"]
        self.assertEqual(
            set(payload), {"model", "prompt", "n", "size", "quality"}
        )
        self.assertEqual(payload["n"], 1)
        self.assertEqual(payload["quality"], "medium")


class StubProvider:
    def __init__(self, name: str, *, result=None, error: ImageError | None = None) -> None:
        self.name = name
        self.result = result
        self.error = error
        self.calls: list[dict] = []

    def generate(self, prompt: str, **kwargs):
        self.calls.append({"prompt": prompt, **kwargs})
        if self.error is not None:
            raise self.error
        assert self.result is not None
        return self.result


def _image(provider: str) -> GeneratedImage:
    return GeneratedImage(
        data=FAKE_PNG,
        extension=".png",
        model=f"{provider}-model",
        revised_prompt=None,
        latency_ms=12,
        endpoint=f"https://{provider}.example/v1",
        provider=provider,
    )


class RouterTests(unittest.TestCase):
    def _router(
        self,
        primary: StubProvider,
        fallback: StubProvider | None = None,
        *,
        policy: str = "availability",
        placeholder: bool = True,
    ) -> ImageRouter:
        return ImageRouter(
            primary_name=primary.name,
            primary=primary,
            fallback_name=fallback.name if fallback else None,
            fallback=fallback,
            fallback_policy=policy,
            placeholder=PlaceholderImageProvider() if placeholder else None,
        )

    def test_gpt_503_falls_back_to_ark(self) -> None:
        primary = StubProvider(
            "gpt", error=ImageError("UPSTREAM", "no account", status=503)
        )
        fallback = StubProvider("ark", result=_image("ark"))
        result = self._router(primary, fallback).generate(
            "a star", background="transparent", reference_images=["x.png"]
        )
        self.assertEqual(result.provider, "ark")
        self.assertEqual(result.fallback_from, "gpt")
        # 方舟支持透明背景与参考图，回退到方舟不需要降级。
        self.assertEqual(result.degraded, ())
        self.assertEqual([item["provider"] for item in result.attempts], ["gpt", "ark"])
        self.assertEqual(len(fallback.calls), 1)

    def test_ark_503_falls_back_to_gpt(self) -> None:
        primary = StubProvider(
            "ark", error=ImageError("UPSTREAM", "down", status=503, provider="ark")
        )
        fallback = StubProvider("gpt", result=_image("gpt"))
        result = self._router(primary, fallback).generate(
            "a star", background="transparent", reference_images=["x.png"]
        )
        self.assertEqual(result.provider, "gpt")
        self.assertEqual(result.fallback_from, "ark")
        self.assertIn("transparent_background", result.degraded)
        self.assertIn("reference_images", result.degraded)

    def test_content_400_does_not_fall_back_or_mask(self) -> None:
        primary = StubProvider(
            "gpt",
            error=ImageError(
                "BAD_REQUEST",
                "sensitive content",
                status=400,
                fallback_eligible=False,
            ),
        )
        fallback = StubProvider("ark", result=_image("ark"))
        with self.assertRaises(ImageError) as caught:
            self._router(primary, fallback).generate("blocked")
        self.assertEqual(caught.exception.status, 400)
        self.assertEqual(fallback.calls, [])

    def test_policy_none_disables_fallback(self) -> None:
        primary = StubProvider(
            "gpt", error=ImageError("UPSTREAM", "no account", status=503)
        )
        fallback = StubProvider("ark", result=_image("ark"))
        with self.assertRaises(ImageError):
            self._router(primary, fallback, policy="none", placeholder=False).generate(
                "a star"
            )
        self.assertEqual(fallback.calls, [])

    def test_both_fail_returns_placeholder(self) -> None:
        primary = StubProvider(
            "gpt", error=ImageError("UPSTREAM", "no account", status=503)
        )
        fallback = StubProvider(
            "ark", error=ImageError("UPSTREAM", "down", status=503, provider="ark")
        )
        result = self._router(primary, fallback).generate("a star", size="1024x1024")
        self.assertEqual(result.provider, "placeholder")
        self.assertEqual(result.status, "placeholder")
        self.assertEqual(result.extension, ".svg")
        self.assertEqual(result.fallback_from, "gpt")
        self.assertIn("placeholder", result.degraded)
        self.assertIn("fallback_failed", result.degraded)
        self.assertEqual([item["provider"] for item in result.attempts], ["gpt", "ark"])

    def test_both_fail_without_placeholder_raises_last_error(self) -> None:
        primary = StubProvider(
            "gpt", error=ImageError("UPSTREAM", "no account", status=503)
        )
        fallback = StubProvider(
            "ark",
            error=ImageError(
                "AUTH_ERROR", "bad key", status=401, provider="ark"
            ),
        )
        with self.assertRaises(ImageError) as caught:
            self._router(primary, fallback, placeholder=False).generate("a star")
        self.assertEqual(caught.exception.provider, "ark")
        self.assertEqual(caught.exception.status, 401)

    def test_build_router_respects_policy_and_same_provider(self) -> None:
        settings = SimpleNamespace(
            image_provider="gpt",
            image_fallback_provider="ark",
            image_fallback_policy="none",
            image_placeholder_on_failure=False,
            image_api_url="https://gpt.example/v1",
            image_api_key="gpt-key",
            image_model="gpt-image-2",
            image_size="1024x1024",
            image_quality="medium",
            image_timeout=10,
            ark_api_url="https://ark.example/api/v3",
            ark_api_key="ark-key",
            ark_model="doubao-seedream-5-5-261028",
            ark_size="2048x1152",
            ark_timeout=10,
            ark_watermark=False,
            ark_output_format="png",
            ark_background="auto",
        )
        router = build_image_router(settings)
        self.assertEqual(router.primary_name, "gpt")
        self.assertIsNone(router.fallback)
        self.assertIsNone(router.placeholder)

        same = SimpleNamespace(**{**vars(settings), "image_fallback_provider": "gpt"})
        self.assertIsNone(build_image_router(same).fallback)

        enabled = SimpleNamespace(
            **{
                **vars(settings),
                "image_fallback_policy": "availability",
                "image_placeholder_on_failure": True,
            }
        )
        router = build_image_router(enabled)
        self.assertEqual(router.fallback_name, "ark")
        self.assertIsNotNone(router.placeholder)


class RouterWiringTests(unittest.TestCase):
    """通过 build_image_router 走真实 HTTP 客户端，验证主备接线。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
        cls.server.daemon_threads = True
        _configure(cls.server)
        cls.port = int(cls.server.server_address[1])
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def setUp(self) -> None:
        _configure(self.server)

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def _settings(self, primary: str, fallback: str) -> SimpleNamespace:
        return SimpleNamespace(
            image_provider=primary,
            image_fallback_provider=fallback,
            image_fallback_policy="availability",
            image_placeholder_on_failure=False,
            image_api_url=self.base + "/v1",
            image_api_key="gpt-key",
            image_model="gpt-image-2",
            image_size="1024x1024",
            image_quality="medium",
            image_timeout=5,
            ark_api_url=self.base + "/api/v3",
            ark_api_key="ark-key",
            ark_model="doubao-seedream-5-5-261028",
            ark_size="2048x1152",
            ark_timeout=5,
            ark_watermark=False,
            ark_output_format="png",
            ark_background="auto",
        )

    def test_gpt_404_falls_back_to_ark_over_http(self) -> None:
        self.server.gpt_fail = True
        router = build_image_router(self._settings("gpt", "ark"))
        result = router.generate("a star")
        self.assertEqual(result.provider, "ark")
        self.assertEqual(result.fallback_from, "gpt")
        self.assertEqual([item["provider"] for item in result.attempts], ["gpt", "ark"])
        self.assertTrue(result.data.startswith(b"\x89PNG"))
        paths = [item["path"] for item in self.server.requests]
        self.assertEqual(paths, ["/v1/images/generations", "/api/v3/images/generations"])

    def test_ark_404_falls_back_to_gpt_over_http(self) -> None:
        self.server.ark_fail = True
        router = build_image_router(self._settings("ark", "gpt"))
        result = router.generate("a star")
        self.assertEqual(result.provider, "gpt")
        self.assertEqual(result.fallback_from, "ark")
        self.assertEqual([item["provider"] for item in result.attempts], ["ark", "gpt"])
        paths = [item["path"] for item in self.server.requests]
        self.assertEqual(paths, ["/api/v3/images/generations", "/v1/images/generations"])


if __name__ == "__main__":
    unittest.main()
