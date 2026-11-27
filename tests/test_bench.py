import unittest
from brickwork.bench.corpus import visible_parts
from brickwork.inspection import inspect
from tempfile import TemporaryDirectory
from pathlib import Path


class CorpusTest(unittest.TestCase):
    def test_parent_visibility_and_used_library(self):
        data = {
            "library": {
                "official": [
                    {"id": 7, "extra": {"reference": "3001"}},
                    {"id": 8, "extra": {"reference": "3002"}},
                ]
            },
            "file": {
                "objects": {
                    "keys": ["type", "parent", "id", "visible"],
                    "list": [
                        {"0": "scene"},
                        {"0": "group", "1": 0, "3": False},
                        {"0": "part", "1": 1, "2": 7},
                        {"0": "part", "1": 0, "2": 8},
                    ],
                }
            },
        }
        self.assertEqual([x[0] for x in visible_parts(data)], ["3002"])

    def test_no_parts_is_invalid(self):
        with TemporaryDirectory() as d:
            p = Path(d) / "empty.ldr"
            p.write_text("0 empty\n")
            with self.assertRaises(ValueError):
                inspect(p)

    def test_separate_assemblies(self):
        with TemporaryDirectory() as d:
            p = Path(d) / "model.ldr"
            p.write_text(
                "\n".join(f"1 4 {x} 0 0 1 0 0 0 1 0 0 0 1 3001.dat" for x in [0, 400])
            )
            result = inspect(p, Path(d) / "views.png")
            self.assertEqual(result["components"], [1, 1])
            self.assertEqual(result["collisions"], 0)
