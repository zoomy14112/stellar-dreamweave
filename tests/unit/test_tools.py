from __future__ import annotations

import unittest

from studio.tools.image import ImageError, image_extension
from studio.tools.search import parse_web_results
from studio.tools.tts import TTSClient, TTSError, is_mp3

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
WEBP = b"RIFF" + b"\x00\x00\x00\x00" + b"WEBP" + b"\x00" * 32
GIF = b"GIF89a" + b"\x00" * 32


class ImageFormatTests(unittest.TestCase):
    def test_magic_bytes(self) -> None:
        self.assertEqual(image_extension(PNG), ".png")
        self.assertEqual(image_extension(JPEG), ".jpg")
        self.assertEqual(image_extension(WEBP), ".webp")
        self.assertEqual(image_extension(GIF), ".gif")

    def test_declared_format(self) -> None:
        self.assertEqual(image_extension(b"not-an-image", "jpeg"), ".jpg")
        self.assertEqual(image_extension(b"not-an-image", "png"), ".png")

    def test_unknown(self) -> None:
        with self.assertRaises(ImageError):
            image_extension(b"<html>not image</html>")


class AudioFormatTests(unittest.TestCase):
    def test_mp3_headers(self) -> None:
        self.assertTrue(is_mp3(b"ID3" + b"0" * 600))
        self.assertTrue(is_mp3(b"\xff\xfb" + b"0" * 600))
        self.assertFalse(is_mp3(b"ID3" + b"0" * 10))
        self.assertFalse(is_mp3(b"not audio" + b"0" * 600))


class SearchParseTests(unittest.TestCase):
    def test_nested_data_envelope(self) -> None:
        payload = {
            "data": {
                "webPages": {
                    "value": [
                        {
                            "name": "标题",
                            "url": "https://example.com/a",
                            "snippet": "摘要",
                            "summary": "更长摘要",
                            "siteName": "站点",
                            "datePublished": "2026-01-01",
                        }
                    ]
                }
            }
        }
        results = parse_web_results(payload)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].title, "标题")
        self.assertEqual(results[0].url, "https://example.com/a")
        self.assertEqual(results[0].site, "站点")

    def test_empty(self) -> None:
        self.assertEqual(parse_web_results({}), [])
        self.assertEqual(parse_web_results({"data": {}}), [])


class TTSSelectionTests(unittest.TestCase):
    def _client(self, model_2: str = "moss-model") -> TTSClient:
        return TTSClient(
            api_url="https://voice.example/v1",
            api_key="secret",
            model_1="cosy-model",
            model_2=model_2,
        )

    def test_resolve_model(self) -> None:
        client = self._client()
        self.assertEqual(client.resolve_model("1"), "cosy-model")
        self.assertEqual(client.resolve_model("2"), "moss-model")
        self.assertEqual(client.resolve_model("custom-model"), "custom-model")

        no_backup = TTSClient(
            api_url="https://voice.example/v1",
            api_key="secret",
            model_1="cosy-model",
            model_2="",
        )
        with self.assertRaises(TTSError):
            no_backup.resolve_model("2")

    def test_default_voice(self) -> None:
        self.assertEqual(TTSClient.default_voice("cosy-model"), "claire")
        self.assertEqual(TTSClient.default_voice("fnlp/MOSS-TTSD-v0.5"), "alex")

    def test_missing_config(self) -> None:
        with self.assertRaises(TTSError):
            TTSClient(api_url="", api_key="x", model_1="m")
        with self.assertRaises(TTSError):
            TTSClient(api_url="https://x", api_key="", model_1="m")
        with self.assertRaises(TTSError):
            TTSClient(api_url="https://x", api_key="k", model_1="")


if __name__ == "__main__":
    unittest.main()
