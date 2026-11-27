import tempfile
import unittest
from pathlib import Path

from brickwork.connections import connection_report, summary
from brickwork.draft import Draft

DRIVE = (
    Path(__file__).resolve().parents[1]
    / "tools/bench/technic-controls/charger-drive.ldr"
)


class ConnectionsTest(unittest.TestCase):
    def test_supported_brick_and_displaced_brick(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bricks.ldr"
            for height, expected in ((3, 1), (4, 0)):
                model = Draft()
                model.add("3001", 4)
                model.add("3001", 4, base=height)
                model.write(path)
                report = connection_report(path)
                self.assertEqual(report["connector_pair_count"], expected)
                self.assertEqual(len(summary(report, 2)["mates"]), expected)
                self.assertEqual(report["component_count"], 2 - expected)
                self.assertEqual(report["isolated"], [] if expected else [1, 2])

    def test_measured_chain_and_breaks(self):
        model = DRIVE.read_text()
        report = connection_report(DRIVE)
        d = report["differentials"][0]
        self.assertTrue(d["crank_to_both_tyres"])
        self.assertEqual(report["verified_sliders"], 8)
        coupler = next(i for i, n in report["part_numbers"].items() if n == "59443")
        self.assertEqual(len(summary(report, coupler)["mates"]), 2)
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "mutant.ldr"
            for name in ("59443", "32269", "41896", "41897", "6589"):
                with self.subTest(part=name):
                    lines = model.splitlines()
                    idx = next(
                        i
                        for i, line in enumerate(lines)
                        if line.endswith(" " + name + ".dat")
                    )
                    tokens = lines[idx].split()
                    tokens[2] = str(float(tokens[2]) + 100)
                    lines[idx] = " ".join(tokens)
                    dest.write_text("\n".join(lines))
                    broken = connection_report(dest)
                    self.assertEqual(broken["verified_sliders"], 8)
                    self.assertFalse(broken["differentials"][0]["crank_to_both_tyres"])
            # A free-running round bearing in place of the spline cannot carry torque.
            dest.write_text(model.replace("59443.dat", "62462.dat"))
            self.assertFalse(
                connection_report(dest)["differentials"][0]["crank_to_both_tyres"]
            )
