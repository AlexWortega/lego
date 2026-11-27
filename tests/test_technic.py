import tempfile
import unittest
from pathlib import Path
import numpy as np
from brickwork.bench.technic_grade import controls, evaluate, FIXTURES
from brickwork.mechanism import inspect_mechanism


class MechanismCalibrationTest(unittest.TestCase):
    def test_rotating_teeth_and_incorrect_assembly_phase(self):
        for key in ("compound", "worm"):
            result = inspect_mechanism(FIXTURES / f"{key}.ldr", sweep=True)
            pairs = result["tooth_sweep"]["pairs"]
            self.assertTrue(pairs)
            self.assertTrue(all(not p["flagged_degrees"] for p in pairs))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "wrong-phase.ldr"
            lines = (FIXTURES / "compound.ldr").read_text().splitlines()
            fields = lines[-1].split()
            fields[5:14] = "1 0 0 0 1 0 0 0 1".split()
            lines[-1] = " ".join(fields)
            path.write_text("\n".join(lines))
            wrong = inspect_mechanism(path, sweep=True)
        self.assertTrue(wrong["compound_trains"])
        self.assertTrue(wrong["tooth_sweep"]["pairs"][1]["flagged_degrees"])

    def test_known_links_and_broken_links(self):
        rows = controls()
        self.assertEqual(sum(r["expected"] for r in rows), 4)
        self.assertEqual(sum(not r["expected"] for r in rows), 16)
        for row in rows:
            with self.subTest(case=row["case"], fault=row["name"]):
                self.assertEqual(row["actual"], row["expected"])

    def test_studless_cylinder_has_a_shifted_origin_and_preserves_stroke(self):
        source = FIXTURES / "charger.ldr"
        expected = evaluate("charger", source)["diagnostics"]["engine"]
        # Pin-hole centres at y=26 on 2850b and y=0 on 6608 are the same joint.
        lines = source.read_text().splitlines()
        for i, line in enumerate(lines):
            fields = line.split()
            if fields[-1] == "2850b.dat":
                pos = np.array(fields[2:5], dtype=float)
                rot = np.array(fields[5:14], dtype=float).reshape(3, 3)
                fields[2:5] = map(str, pos + 26 * rot[:, 1])
                fields[-1] = "6608.dat"
                lines[i] = " ".join(fields)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "studless.ldr"
            path.write_text("\n".join(lines))
            actual = evaluate("charger", path)
        self.assertTrue(actual["verified"])
        self.assertEqual(
            actual["diagnostics"]["engine"]["crank_linked_sliders"],
            expected["crank_linked_sliders"],
        )

    def test_single_axle_locks_both_halves(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "locked.ldr"
            path.write_text(
                (FIXTURES / "differential.ldr").read_text()
                + "1 0 0 0 100 1 0 0 0 1 0 0 0 1 3707.dat\n"
            )
            actual = evaluate("differential", path)
        self.assertFalse(actual["verified"])
        self.assertFalse(
            actual["diagnostics"]["differentials"][0]["independent_outputs"]
        )
