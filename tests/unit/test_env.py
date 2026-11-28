from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.settings import (
    ConfigError,
    Settings,
    load_env_file,
    mask_secret,
    parse_env_text,
    write_env_file,
)


class ParseEnvTests(unittest.TestCase):
    def test_parse_simple_and_quoted(self) -> None:
        values = parse_env_text(
            "\n".join(
                [
                    "# comment",
                    "FOO=bar",
                    'QUOTED="hello world"',
                    "SINGLE='x=y'",
                    "export EXPORTED=1",
                    "INLINE=value # comment",
                    "HASH_URL=https://example.com/#frag",
                    "EMPTY=",
                    "BAD LINE",
                ]
            )
        )
        self.assertEqual(values["FOO"], "bar")
        self.assertEqual(values["QUOTED"], "hello world")
        self.assertEqual(values["SINGLE"], "x=y")
        self.assertEqual(values["EXPORTED"], "1")
        self.assertEqual(values["INLINE"], "value")
        self.assertEqual(values["HASH_URL"], "https://example.com/#frag")
        self.assertEqual(values["EMPTY"], "")
        self.assertNotIn("BAD LINE", values)

    def test_load_env_file_does_not_override_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text("FOO=from-file\nNEW=added\n", encoding="utf-8")
            env = {"FOO": "existing"}
            loaded = load_env_file(path, environ=env)
            self.assertEqual(env["FOO"], "existing")
            self.assertEqual(env["NEW"], "added")
            self.assertEqual(loaded["FOO"], "from-file")

            load_env_file(path, environ=env, override=True)
            self.assertEqual(env["FOO"], "from-file")

    def test_missing_file_is_empty(self) -> None:
        self.assertEqual(load_env_file(Path("/nonexistent/.env"), environ={}), {})


class SettingsTests(unittest.TestCase):
    def _settings(self, text: str, extra: dict[str, str] | None = None) -> Settings:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text(text, encoding="utf-8")
            env = dict(extra or {})
            return Settings.load(path, environ=env)

    def test_defaults_and_public_masking(self) -> None:
        settings = self._settings(
            "\n".join(
                [
                    "MAIN_API_URL=https://api.deepseek.com/anthropic/",
                    "MAIN_API_KEY=sk-test-secret-123456",
                    "MAIN_MODEL=deepseek-flash",
                    "IMAGE_API_URL=https://image.example/v1",
                    "IMAGE_API_KEY=image-secret-123456",
                    "IMAGE_MODEL=image-model",
                    "VOICE_API_URL=https://voice.example/v1/audio/speech",
                    "VOICE_API_KEY=voice-secret-123456",
                    "VOICE_MODEL_1=tts-model",
                    "SEARCH_API_URL=https://search.example/v1",
                    "SEARCH_API_KEY=search-secret-123456",
                ]
            )
        )
        self.assertEqual(settings.port, 14112)
        self.assertEqual(settings.host, "127.0.0.1")
        self.assertEqual(settings.main_api_url, "https://api.deepseek.com/anthropic")
        self.assertEqual(settings.main_protocol, "auto")
        self.assertEqual(settings.main_thinking, "off")
        self.assertTrue(settings.public()["main"]["configured"])
        self.assertTrue(settings.public()["image"]["configured"])
        self.assertTrue(settings.public()["voice"]["configured"])
        self.assertTrue(settings.public()["search"]["configured"])

        dumped = repr(settings) + str(settings.public())
        self.assertNotIn("sk-test-secret-123456", dumped)
        self.assertNotIn("image-secret-123456", dumped)
        self.assertNotIn("voice-secret-123456", dumped)
        self.assertNotIn("search-secret-123456", dumped)
        self.assertEqual(settings.missing(), [])

    def test_ark_provider_and_fallback_config(self) -> None:
        settings = self._settings(
            "\n".join(
                [
                    "MAIN_API_URL=https://api.deepseek.com/anthropic/",
                    "MAIN_API_KEY=sk-test-secret-123456",
                    "MAIN_MODEL=deepseek-flash",
                    "IMAGE_PROVIDER=ark",
                    "IMAGE_FALLBACK_PROVIDER=gpt",
                    "IMAGE_FALLBACK_POLICY=availability",
                    "IMAGE_API_URL=https://image.example/v1",
                    "IMAGE_API_KEY=image-secret-123456",
                    "IMAGE_MODEL=gpt-image-2",
                    "ARK_API_URL=https://ark.example/api/v3",
                    "ARK_API_KEY=ark-secret-123456",
                    "ARK_MODEL=doubao-seedream-5-5-261028",
                    "ARK_SIZE=2048x1152",
                    "ARK_WATERMARK=false",
                    "ARK_OUTPUT_FORMAT=png",
                    "ARK_BACKGROUND=auto",
                    "VOICE_API_URL=https://voice.example/v1/audio/speech",
                    "VOICE_API_KEY=voice-secret-123456",
                    "VOICE_MODEL_1=tts-model",
                ]
            )
        )
        image = settings.public()["image"]
        self.assertEqual(image["provider"], "ark")
        self.assertTrue(image["configured"])
        self.assertTrue(image["gpt_configured"])
        self.assertTrue(image["ark_configured"])
        self.assertEqual(image["model"], "doubao-seedream-5-5-261028")
        self.assertEqual(image["size"], "2048x1152")
        self.assertEqual(image["fallback_provider"], "gpt")
        self.assertEqual(settings.missing(), [])
        dumped = repr(settings) + str(settings.public())
        self.assertNotIn("ark-secret-123456", dumped)
        self.assertNotIn("image-secret-123456", dumped)

    def test_ark_fallback_without_key_is_reported_missing(self) -> None:
        settings = self._settings(
            "\n".join(
                [
                    "MAIN_API_URL=https://api.deepseek.com/anthropic/",
                    "MAIN_API_KEY=sk-test-secret-123456",
                    "MAIN_MODEL=deepseek-flash",
                    "IMAGE_API_URL=https://image.example/v1",
                    "IMAGE_API_KEY=image-secret-123456",
                    "IMAGE_MODEL=gpt-image-2",
                    "IMAGE_FALLBACK_PROVIDER=ark",
                    "VOICE_API_URL=https://voice.example/v1/audio/speech",
                    "VOICE_API_KEY=voice-secret-123456",
                    "VOICE_MODEL_1=tts-model",
                ]
            )
        )
        self.assertTrue(settings.public()["image"]["configured"])
        self.assertFalse(settings.public()["image"]["ark_configured"])
        self.assertIn("ARK_API_KEY", settings.missing())

    def test_disabled_fallback_does_not_require_key(self) -> None:
        settings = self._settings(
            "\n".join(
                [
                    "MAIN_API_URL=https://api.deepseek.com/anthropic/",
                    "MAIN_API_KEY=sk-test-secret-123456",
                    "MAIN_MODEL=deepseek-flash",
                    "IMAGE_API_URL=https://image.example/v1",
                    "IMAGE_API_KEY=image-secret-123456",
                    "IMAGE_MODEL=gpt-image-2",
                    "IMAGE_FALLBACK_PROVIDER=ark",
                    "IMAGE_FALLBACK_POLICY=none",
                    "VOICE_API_URL=https://voice.example/v1/audio/speech",
                    "VOICE_API_KEY=voice-secret-123456",
                    "VOICE_MODEL_1=tts-model",
                ]
            )
        )
        self.assertNotIn("ARK_API_KEY", settings.missing())
        self.assertTrue(settings.public()["image"]["configured"])

    def test_invalid_image_choice_rejected(self) -> None:
        with self.assertRaises(ConfigError):
            self._settings("IMAGE_PROVIDER=doubao\n")
        with self.assertRaises(ConfigError):
            self._settings("IMAGE_FALLBACK_POLICY=always\n")
        with self.assertRaises(ConfigError):
            self._settings("ARK_WATERMARK=maybe\n")

    def test_invalid_port(self) -> None:
        with self.assertRaises(ConfigError):
            self._settings("APP_PORT=70000\n")

    def test_invalid_protocol(self) -> None:
        with self.assertRaises(ConfigError):
            self._settings("MAIN_PROTOCOL=grpc\n")

    def test_missing_keys(self) -> None:
        settings = self._settings("APP_PORT=14112\n")
        self.assertEqual(settings.port, 14112)
        self.assertIn("MAIN_API_KEY", settings.missing())
        self.assertIn("IMAGE_API_URL", settings.missing())
        self.assertFalse(settings.public()["main"]["configured"])

    def test_placeholder_key_is_missing(self) -> None:
        settings = self._settings(
            "MAIN_API_URL=https://api.example\n"
            "MAIN_API_KEY=*\n"
            "MAIN_MODEL=model\n"
        )
        self.assertFalse(settings.public()["main"]["configured"])
        self.assertIn("MAIN_API_KEY", settings.missing())

    def test_write_env_file_preserves_comments_and_quotes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text("# keep\nIMAGE_MODEL=old-image\nMAIN_MODEL=old\n", encoding="utf-8")
            write_env_file(
                path,
                {"MAIN_MODEL": "new model", "ARK_API_KEY": "secret"},
                clear=("IMAGE_MODEL",),
            )
            text = path.read_text(encoding="utf-8")
            self.assertIn("# keep", text)
            self.assertIn('MAIN_MODEL="new model"', text)
            self.assertIn("ARK_API_KEY=secret", text)
            self.assertNotIn("IMAGE_MODEL=old-image", text)
            parsed = parse_env_text(text)
            self.assertEqual(parsed["MAIN_MODEL"], "new model")
            self.assertEqual(parsed["ARK_API_KEY"], "secret")

    def test_write_env_file_rejects_unknown_and_newline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            with self.assertRaises(ConfigError):
                write_env_file(path, {"UNKNOWN": "x"})
            with self.assertRaises(ConfigError):
                write_env_file(path, {"MAIN_MODEL": "x\ny"})

    def test_public_settings_masks_secret(self) -> None:
        settings = self._settings(
            "MAIN_API_KEY=sk-super-secret-9999\n"
            "MAIN_API_URL=https://api.example\n"
            "MAIN_MODEL=m\n"
        )
        payload = settings.public_settings()
        fields = {
            field["key"]: field
            for group in payload["groups"]
            for field in group["fields"]
        }
        self.assertTrue(fields["MAIN_API_KEY"]["configured"])
        self.assertNotIn("sk-super-secret-9999", repr(payload))
        self.assertTrue(fields["MAIN_API_KEY"]["value"].startswith("****"))

    def test_mask_secret(self) -> None:
        self.assertEqual(mask_secret(""), "")
        self.assertEqual(mask_secret("short"), "****")
        self.assertEqual(mask_secret("sk-1234567890"), "****7890")


if __name__ == "__main__":
    unittest.main()
