"""Regression cases from designing, debugging and rebuilding the two cruisers."""

import csv
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import bricklayer as bl
import numpy as np

from brickwork.build import audit, export, load_model, project_model, saved_stock
from brickwork.catalog import Stock, connect, inspect_part
from brickwork.layers import candidates, read_cells, solve

ROOT = Path(__file__).resolve().parents[1]


class Workflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = connect()

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def test_inspection_distinguishes_mount_from_envelope(self):
        dish = inspect_part(self.db, "3960", True)
        self.assertEqual(dish["alignment_xyz"][:2], [1, 1])
        self.assertEqual([p[:2] for p in dish["bounds_xyz"]], [[-2, -2], [2, 2]])
        self.assertEqual(
            sum(dish["connector_counts"].values()), len(dish["connectors"])
        )

    def test_stock_override_identifies_absent_catalog_lot(self):
        path = project_model(ROOT / "projects/space-cruiser")
        full, spares = saved_stock(path)
        self.assertEqual(full, ["7052-1@1*1", "76901-1@1*1"])
        self.assertFalse(spares)
        s = Stock(self.db, ["76901"])
        report = audit(load_model(path, s), s)
        self.assertEqual(report["missing"], 49)
        dome = next(r for r in report["bom"] if r["ldraw_id"] == "95198")
        self.assertEqual(
            (dome["part_num"], dome["color_id"], dome["missing"]), ("95198", 47, 1)
        )

    def test_optional_order_finds_part_held_only_by_a_later_bridge(self):
        stock = Stock(self.db, ["11030"])
        m = bl.LegoBuild()
        stock.place(m, 3004, 4, 0, 0, 0)
        m.add_step()
        stock.place(m, 3004, 4, 2, 0, 0)
        stock.place(m, 3001, 4, 0, 0, 3)
        self.assertTrue(audit(m, stock)["valid"])
        report = audit(m, stock, check_order=True)
        self.assertFalse(report["valid"])
        self.assertEqual(report["unattached_in_order"], [2])
        self.assertEqual(report["locations"]["2"]["step"], 2)

    def test_one_layer_and_islands_short_circuit_milp(self):
        stock = Stock(self.db, ["11030"])
        with patch(
            "brickwork.layers.milp",
            side_effect=AssertionError("unnecessary solver call"),
        ):
            self.assertEqual(
                solve({"layers": [["XX"]], "palette": {"X": 4}}, stock).brick_count, 1
            )
            with self.assertRaisesRegex(ValueError, "disconnected cells"):
                solve({"layers": [["X.X"], ["..X"]], "palette": {"X": 4}}, stock)
            with self.assertRaisesRegex(ValueError, "one-layer"):
                solve({"layers": [["XY"]], "palette": {"X": 4, "Y": 14}}, stock)

    def test_disconnected_solver_incumbent_cannot_cycle(self):
        stock = Stock(self.db, ["11030"])
        shape = {"layers": [["XX"], ["XX"]], "palette": {"X": 4}}
        options = list(candidates(stock, read_cells(shape)))
        vertical_columns = np.array([int(len(c.cells) == 1) for c in options])
        with patch(
            "brickwork.layers.milp",
            return_value=SimpleNamespace(x=vertical_columns, status=0),
        ) as call:
            with self.assertRaisesRegex(ValueError, "no new constraint"):
                solve(shape, stock)
            self.assertEqual(call.call_count, 2)

    def test_short_stock_is_reported_before_search(self):
        stock = Stock(self.db, ["11030"])
        shape = {"layers": [["X"]] * 17, "palette": {"X": 4}}
        with patch(
            "brickwork.layers.milp",
            side_effect=AssertionError("unnecessary solver call"),
        ):
            with self.assertRaisesRegex(ValueError, "17 cells needed.*at most 16"):
                solve(shape, stock)

    def test_donor_totals_retry_and_edited_output(self):
        path = project_model(ROOT / "projects/space-cruiser")
        specs, spares = saved_stock(path)
        stock = Stock(self.db, specs, spares)
        m = load_model(path, stock)
        report = audit(m, stock)
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "new"

            def fake_render(model, target, timeout):
                target.write_bytes(b"png")
                target.with_name("model.blend").write_bytes(b"blend")

            with patch("brickwork.build.render", side_effect=fake_render) as render:
                export(m, report, out, True, stock=stock)
                export(m, report, out, True, stock=stock)
                render.assert_called_once()
                (out / "preview.png").write_bytes(b"user edit")
                with self.assertRaisesRegex(ValueError, "edited"):
                    export(m, report, out, True, stock=stock)
                self.assertEqual((out / "preview.png").read_bytes(), b"user edit")
            with (out / "donor-parts.csv").open() as f:
                rows = list(csv.DictReader(f))
            for r in rows:
                self.assertEqual(
                    int(r["needed"]), int(r["7052-1@1"]) + int(r["76901-1@1"])
                )
            self.assertEqual(sum(int(r["7052-1@1"]) for r in rows), 49)
            self.assertEqual(sum(int(r["76901-1@1"]) for r in rows), 50)

    def test_failed_render_never_publishes_partial_build(self):
        stock = Stock(self.db, ["11030"])
        m = bl.LegoBuild()
        stock.place(m, 3004, 4, 0, 0, 0)
        with tempfile.TemporaryDirectory() as folder:
            with patch(
                "brickwork.build.render", side_effect=ValueError("failed render")
            ):
                with self.assertRaisesRegex(ValueError, "failed render"):
                    export(m, audit(m, stock), Path(folder) / "new", True, stock=stock)
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_step_sheet_counts_repeated_submodels_in_their_host_step(self):
        stock = Stock(self.db, ["11030"])
        unit, model = bl.LegoBuild(), bl.LegoBuild()
        for z in (0, 3):
            stock.place(unit, 3004, 4, 0, 0, z)
        model.add(unit)
        model.add_step()
        model.add(unit, (0, 0, 2))
        with tempfile.TemporaryDirectory() as tmp:
            out = export(
                model, audit(model, stock), Path(tmp) / "model", False, stock=stock
            )
            with (out / "steps.csv").open() as f:
                rows = list(csv.DictReader(f))
        self.assertEqual(
            [(r["step"], r["needed"], r["placements"]) for r in rows],
            [("1", "2", "1 2"), ("2", "2", "3 4")],
        )

    def test_xl_saved_project_with_order(self):
        p = subprocess.run(
            [
                str(ROOT / "lego"),
                "check",
                str(ROOT / "projects/space-cruiser-xl"),
                "--order",
                "--format",
                "json",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        r = json.loads(p.stdout)
        self.assertEqual(
            (r["valid"], r["pieces"], r["steps"], r["unattached_in_order"]),
            (True, 1470, 237, []),
        )

    def test_timeout_stops_a_stuck_python_design(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "loop.py"
            path.write_text("def build(stock):\n    while True:\n        pass\n")
            p = subprocess.run(
                [
                    str(ROOT / "lego"),
                    "build",
                    "--set",
                    "10696",
                    str(path),
                    "--out",
                    str(Path(folder) / "new"),
                    "--timeout",
                    "2",
                ],
                capture_output=True,
                text=True,
                timeout=12,
            )
            self.assertEqual(p.returncode, 124, p.stderr)
            self.assertIn("--timeout 2s", p.stderr)
            self.assertFalse((Path(folder) / "new").exists())
