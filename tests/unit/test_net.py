from __future__ import annotations

import unittest

from studio.net import (
    HttpError,
    error_message_from_body,
    is_retryable,
    redact,
    retry_delay,
)


class RedactTests(unittest.TestCase):
    def test_exact_secret(self) -> None:
        text = "key=sk-test-secret-123456 and more"
        cleaned = redact(text, ["sk-test-secret-123456"])
        self.assertNotIn("sk-test-secret-123456", cleaned)
        self.assertIn("[REDACTED]", cleaned)

    def test_sk_pattern_and_auth_header(self) -> None:
        cleaned = redact(
            "Authorization: Bearer sk-live-abcdef123456\nx-api-key: another-secret",
            [],
        )
        self.assertNotIn("sk-live-abcdef123456", cleaned)
        self.assertNotIn("another-secret", cleaned)

    def test_short_secret_untouched(self) -> None:
        self.assertEqual(redact("abc", ["abc"]), "abc")


class ErrorBodyTests(unittest.TestCase):
    def test_error_message(self) -> None:
        self.assertEqual(
            error_message_from_body('{"error": {"message": "bad key"}}'),
            "bad key",
        )
        self.assertEqual(
            error_message_from_body('{"message": "quota"}'),
            "quota",
        )
        self.assertEqual(error_message_from_body("plain text"), "plain text")
        self.assertEqual(error_message_from_body(""), "未知错误")


class RetryTests(unittest.TestCase):
    def test_retryable(self) -> None:
        self.assertTrue(is_retryable(HttpError(0, "u", "network")))
        self.assertTrue(is_retryable(HttpError(429, "u", "rate")))
        self.assertTrue(is_retryable(HttpError(503, "u", "server")))
        self.assertFalse(is_retryable(HttpError(401, "u", "auth")))
        self.assertFalse(is_retryable(ValueError("x")))

    def test_retry_delay_honors_header(self) -> None:
        self.assertEqual(retry_delay(1, {"retry-after": "0"}), 0.0)
        delay = retry_delay(1)
        self.assertGreaterEqual(delay, 0.6)
        self.assertLessEqual(delay, 1.0)


if __name__ == "__main__":
    unittest.main()
