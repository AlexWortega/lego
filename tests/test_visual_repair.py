import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from brickwork.bench.corpus import save
from brickwork.bench.visual_repair import compare, original_run


class VisualRepairTest(unittest.TestCase):
    def test_initial_submission_and_counterbalanced_positions(self):
        with tempfile.TemporaryDirectory() as tmp:
            suite = Path(tmp)
            for name, protocol in (("first", {}), ("second", {"refine_from": "first"})):
                save(suite / name / "protocol.json", protocol)
            base = suite / "third"
            for name, file, color in (
                ("private", "reference.png", "red"),
                ("first", "views.png", "blue"),
                ("second", "views.png", "yellow"),
                ("third", "views.png", "green"),
            ):
                path = suite / name / "charger" / file
                path.parent.mkdir(parents=True)
                Image.new("RGB", (3, 3), color).save(path)
            (base / "charger" / "model.ldr").write_text("0 fixture")
            vote = {"winner": "A", "evidence": "first image", "remaining_gap": "roof"}
            with patch(
                "brickwork.bench.visual_repair.structured", return_value=(vote, {})
            ) as judge:
                out = compare(base, "charger", "second", "Change the roof")
                self.assertEqual(out["seed"], "first")
                self.assertEqual(
                    [v["preference"] for v in out["votes"]], ["seed", "revised"]
                )
                self.assertEqual(
                    compare(base, "charger", "second", "Change the roof"), out
                )
                self.assertEqual(judge.call_count, 2)
                parent = compare(
                    base, "charger", "second", "Change the roof", against_parent=True
                )
                self.assertEqual(parent["seed"], "second")
                self.assertNotEqual(parent["hash"], out["hash"])
                self.assertEqual(judge.call_count, 4)
                self.assertIsNone(
                    compare(
                        base, "charger", "first", "Change the roof", against_parent=True
                    )
                )
                self.assertEqual(judge.call_count, 4)
            save(suite / "first/protocol.json", {"refine_from": "second"})
            with self.assertRaisesRegex(ValueError, "Cycle"):
                original_run(suite, "second")
