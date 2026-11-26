from __future__ import annotations

import unittest

from studio.params import ParamsError, ProjectParams, dial_temperature


class TemperatureTests(unittest.TestCase):
    def test_mapping_points(self) -> None:
        self.assertEqual(dial_temperature("preprocess", 0), 0.1)
        self.assertEqual(dial_temperature("preprocess", 50), 0.3)
        self.assertEqual(dial_temperature("preprocess", 100), 0.5)
        self.assertEqual(dial_temperature("screenwrite", 0), 0.2)
        self.assertEqual(dial_temperature("screenwrite", 50), 0.6)
        self.assertEqual(dial_temperature("screenwrite", 100), 1.0)
        self.assertEqual(dial_temperature("supervise", 0), 0.1)
        self.assertEqual(dial_temperature("supervise", 100), 0.1)

    def test_model_cap(self) -> None:
        self.assertEqual(dial_temperature("screenwrite", 100, model_max=0.8), 0.8)
        self.assertEqual(dial_temperature("screenwrite", 50, model_max=0.8), 0.6)

    def test_invalid(self) -> None:
        with self.assertRaises(ParamsError):
            dial_temperature("unknown", 50)
        with self.assertRaises(ParamsError):
            dial_temperature("screenwrite", -1)
        with self.assertRaises(ParamsError):
            dial_temperature("screenwrite", 101)


class ProjectParamsTests(unittest.TestCase):
    def test_defaults(self) -> None:
        params = ProjectParams()
        self.assertEqual(params.dial, 50)
        self.assertEqual(params.chapters, 3)
        self.assertEqual(params.length, "short")
        self.assertEqual(params.temperature("screenwrite"), 0.6)

    def test_from_dict_and_roundtrip(self) -> None:
        params = ProjectParams.from_dict(
            {"dial": 80, "chapters": 4, "length": "medium", "style": "古风", "extra": 1}
        )
        self.assertEqual(params.dial, 80)
        self.assertEqual(params.chapters, 4)
        self.assertEqual(params.extras["extra"], 1)
        restored = ProjectParams.from_dict(params.to_dict())
        self.assertEqual(restored.dial, 80)
        self.assertEqual(restored.style, "古风")

    def test_invalid(self) -> None:
        with self.assertRaises(ParamsError):
            ProjectParams(dial=101)
        with self.assertRaises(ParamsError):
            ProjectParams(chapters=0)
        with self.assertRaises(ParamsError):
            ProjectParams(length="epic")
        with self.assertRaises(ParamsError):
            ProjectParams(rating="adult")
        with self.assertRaises(ParamsError):
            ProjectParams.from_dict({"dial": -1})


if __name__ == "__main__":
    unittest.main()
