from __future__ import annotations

import unittest

from studio.llm.protocols import (
    Protocol,
    anthropic_headers,
    build_anthropic_payload,
    build_openai_payload,
    classify_http_error,
    detect_protocol,
    images_endpoint,
    openai_headers,
    parse_anthropic_payload,
    parse_openai_payload,
    parse_text_payload,
    search_endpoint,
    speech_endpoint,
    text_endpoint,
)


class ProtocolDetectionTests(unittest.TestCase):
    def test_detect_anthropic_from_url(self) -> None:
        self.assertIs(
            detect_protocol("https://api.deepseek.com/anthropic"),
            Protocol.ANTHROPIC,
        )
        self.assertIs(
            detect_protocol("https://api.anthropic.com"),
            Protocol.ANTHROPIC,
        )

    def test_detect_openai_from_url(self) -> None:
        self.assertIs(detect_protocol("https://api.deepseek.com"), Protocol.OPENAI)
        self.assertIs(
            detect_protocol("https://api.openai.com/v1"),
            Protocol.OPENAI,
        )
        self.assertIs(
            detect_protocol("https://example.com/v1/chat/completions"),
            Protocol.OPENAI,
        )

    def test_override(self) -> None:
        self.assertIs(
            detect_protocol("https://api.deepseek.com/anthropic", "openai"),
            Protocol.OPENAI,
        )
        self.assertIs(
            detect_protocol("https://api.deepseek.com", "anthropic"),
            Protocol.ANTHROPIC,
        )

    def test_invalid_override(self) -> None:
        with self.assertRaises(ValueError):
            detect_protocol("https://example.com", "grpc")

    def test_empty_url(self) -> None:
        with self.assertRaises(ValueError):
            detect_protocol("")


class EndpointTests(unittest.TestCase):
    def test_anthropic_endpoints(self) -> None:
        self.assertEqual(
            text_endpoint("https://api.deepseek.com/anthropic", Protocol.ANTHROPIC),
            "https://api.deepseek.com/anthropic/v1/messages",
        )
        self.assertEqual(
            text_endpoint("https://api.deepseek.com/anthropic/v1", Protocol.ANTHROPIC),
            "https://api.deepseek.com/anthropic/v1/messages",
        )
        self.assertEqual(
            text_endpoint("https://api.example/v1/messages", Protocol.ANTHROPIC),
            "https://api.example/v1/messages",
        )

    def test_openai_endpoints(self) -> None:
        self.assertEqual(
            text_endpoint("https://api.deepseek.com", Protocol.OPENAI),
            "https://api.deepseek.com/chat/completions",
        )
        self.assertEqual(
            text_endpoint("https://api.deepseek.com/v1", Protocol.OPENAI),
            "https://api.deepseek.com/v1/chat/completions",
        )
        self.assertEqual(
            text_endpoint("https://api.openai.com", Protocol.OPENAI),
            "https://api.openai.com/v1/chat/completions",
        )
        self.assertEqual(
            text_endpoint("https://api.example/chat/completions", Protocol.OPENAI),
            "https://api.example/chat/completions",
        )

    def test_tool_endpoints(self) -> None:
        self.assertEqual(
            images_endpoint("https://canvas.example/v1"),
            "https://canvas.example/v1/images/generations",
        )
        self.assertEqual(
            images_endpoint("https://canvas.example/v1/images/generations"),
            "https://canvas.example/v1/images/generations",
        )
        self.assertEqual(
            speech_endpoint("https://voice.example/v1"),
            "https://voice.example/v1/audio/speech",
        )
        self.assertEqual(
            speech_endpoint("https://voice.example/v1/audio/speech"),
            "https://voice.example/v1/audio/speech",
        )
        self.assertEqual(
            search_endpoint("https://api.bochaai.com/v1"),
            "https://api.bochaai.com/v1/web-search",
        )


class HeaderAndPayloadTests(unittest.TestCase):
    def test_headers(self) -> None:
        headers = anthropic_headers("secret", "x-api-key")
        self.assertEqual(headers["x-api-key"], "secret")
        self.assertEqual(headers["anthropic-version"], "2023-06-01")
        self.assertNotIn("Authorization", headers)

        headers = anthropic_headers("secret", "bearer")
        self.assertEqual(headers["Authorization"], "Bearer secret")
        self.assertNotIn("x-api-key", headers)

        self.assertEqual(openai_headers("secret")["Authorization"], "Bearer secret")

    def test_anthropic_payload_keeps_system_top_level(self) -> None:
        payload = build_anthropic_payload(
            model="m",
            messages=[{"role": "user", "content": "hi"}],
            system="be terse",
            temperature=0.2,
            max_tokens=64,
            thinking="off",
        )
        self.assertEqual(payload["system"], "be terse")
        self.assertEqual(payload["messages"], [{"role": "user", "content": "hi"}])
        self.assertEqual(payload["thinking"], {"type": "disabled"})
        self.assertEqual(payload["temperature"], 0.2)

    def test_openai_payload_prepends_system(self) -> None:
        payload = build_openai_payload(
            model="m",
            messages=[{"role": "user", "content": "hi"}],
            system="be terse",
            temperature=0.2,
            max_tokens=64,
            thinking="auto",
        )
        self.assertEqual(payload["messages"][0], {"role": "system", "content": "be terse"})
        self.assertEqual(payload["messages"][1], {"role": "user", "content": "hi"})
        self.assertNotIn("thinking", payload)


class ParseTests(unittest.TestCase):
    def test_parse_anthropic(self) -> None:
        parsed = parse_anthropic_payload(
            {
                "model": "deepseek-flash",
                "content": [
                    {"type": "thinking", "thinking": "..."},
                    {"type": "text", "text": "pong"},
                ],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 10, "output_tokens": 2},
            }
        )
        self.assertEqual(parsed.text, "pong")
        self.assertEqual(parsed.input_tokens, 10)
        self.assertEqual(parsed.output_tokens, 2)
        self.assertEqual(parsed.finish_reason, "end_turn")

    def test_parse_openai(self) -> None:
        parsed = parse_openai_payload(
            {
                "model": "m",
                "choices": [
                    {
                        "message": {"role": "assistant", "content": "pong"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 8, "completion_tokens": 1},
            }
        )
        self.assertEqual(parsed.text, "pong")
        self.assertEqual(parsed.input_tokens, 8)
        self.assertEqual(parsed.finish_reason, "stop")

    def test_parse_dispatch(self) -> None:
        payload = {"content": [{"type": "text", "text": "a"}]}
        self.assertEqual(parse_text_payload(Protocol.ANTHROPIC, payload).text, "a")

    def test_empty_content(self) -> None:
        parsed = parse_anthropic_payload({"content": []})
        self.assertEqual(parsed.text, "")


class ErrorClassificationTests(unittest.TestCase):
    def test_codes(self) -> None:
        self.assertEqual(classify_http_error(0)[0], "NETWORK_ERROR")
        self.assertEqual(classify_http_error(401)[0], "AUTH_ERROR")
        self.assertEqual(classify_http_error(404)[0], "ENDPOINT_NOT_FOUND")
        self.assertEqual(classify_http_error(429)[0], "RATE_LIMIT")
        self.assertEqual(classify_http_error(500)[0], "SERVER_ERROR")
        self.assertEqual(classify_http_error(400)[0], "BAD_REQUEST")


if __name__ == "__main__":
    unittest.main()
