from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.security import SecurityError, require_file, safe_join


class SafeJoinTests(unittest.TestCase):
    def test_normal_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "css").mkdir()
            (root / "css" / "app.css").write_text("body{}", encoding="utf-8")
            self.assertEqual(
                safe_join(root, "css/app.css"),
                (root / "css" / "app.css").resolve(),
            )
            self.assertEqual(
                require_file(root, "css/app.css"),
                (root / "css" / "app.css").resolve(),
            )

    def test_reject_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for value in ("..", "../x", "css/../../x", "css/..\\..\\x"):
                with self.assertRaises(SecurityError):
                    safe_join(root, value)

    def test_reject_absolute_and_null(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for value in ("/etc/passwd", "\\windows\\system32", "a\x00b", ""):
                with self.assertRaises(SecurityError):
                    safe_join(root, value)

    def test_missing_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SecurityError):
                require_file(Path(tmp), "nope.txt")


if __name__ == "__main__":
    unittest.main()
