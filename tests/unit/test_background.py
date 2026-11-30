from __future__ import annotations

import io
import unittest

from studio.tools.background import has_transparency, remove_background_png


class BackgroundRemovalTests(unittest.TestCase):
    def test_remove_flat_background(self) -> None:
        try:
            from PIL import Image, ImageDraw
        except Exception:  # pragma: no cover
            self.skipTest("Pillow 未安装")
        image = Image.new("RGB", (120, 120), (235, 235, 235))
        draw = ImageDraw.Draw(image)
        draw.ellipse((25, 20, 95, 110), fill=(30, 60, 90))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        cleaned, ok = remove_background_png(buffer.getvalue())
        self.assertTrue(ok)
        result = Image.open(io.BytesIO(cleaned)).convert("RGBA")
        self.assertLess(result.getpixel((2, 2))[3], 20)
        self.assertGreater(result.getpixel((60, 60))[3], 230)
        self.assertTrue(has_transparency(cleaned))

    def test_light_face_is_not_treated_as_background(self) -> None:
        try:
            from PIL import Image, ImageDraw
        except Exception:  # pragma: no cover
            self.skipTest("Pillow 未安装")
        image = Image.new("RGB", (160, 160), (238, 238, 238))
        draw = ImageDraw.Draw(image)
        draw.ellipse((30, 20, 130, 150), fill=(40, 55, 70))
        # 人物内部接近背景色的浅色皮肤
        draw.ellipse((65, 45, 100, 85), fill=(236, 232, 226))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        cleaned, ok = remove_background_png(buffer.getvalue())
        self.assertTrue(ok)
        result = Image.open(io.BytesIO(cleaned)).convert("RGBA")
        self.assertLess(result.getpixel((2, 2))[3], 20)
        self.assertGreater(result.getpixel((82, 62))[3], 230)

    def test_bad_data_is_returned_unchanged(self) -> None:
        data = b"not an image"
        cleaned, ok = remove_background_png(data)
        self.assertFalse(ok)
        self.assertEqual(cleaned, data)


if __name__ == "__main__":
    unittest.main()
