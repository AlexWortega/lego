"""Integration checks using the downloaded Rebrickable catalog (./lego sync)."""

import unittest
from pathlib import Path

import bricklayer as bl

from brickwork.build import audit, load_model
from brickwork.catalog import Stock, connect
from brickwork.layers import solve

ROOT = Path(__file__).resolve().parents[1]


class InventoryBuilds(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = connect()

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def test_pool_preserves_duplicates_colors_and_quantities(self):
        first = Stock(self.db, ["10696-1@1"])
        second = Stock(self.db, ["11001-1@1"])
        combined = Stock(self.db, ["10696", "11001-1", "11001-1"])
        self.assertEqual(
            combined.quantities,
            first.quantities + second.quantities + second.quantities,
        )
        self.assertEqual(
            combined.quantities, Stock(self.db, ["10696", "11001-1*2"]).quantities
        )
        self.assertGreater(
            Stock(self.db, ["10696"], True).quantities.total(), first.quantities.total()
        )
        self.assertEqual(Stock(self.db, ["71012-11"]).quantities.total(), 6)

    def test_inventory_is_checked_after_flattening_reused_submodels(self):
        stock = Stock(self.db, ["10696"])
        self.assertEqual(stock.quantities["3001", 4], 2)
        sub = bl.LegoBuild()
        sub.add(stock.element("3001", 4))
        model = bl.LegoBuild()
        for z in range(3):
            model.add(sub, (0, 0, z))
        report = audit(model, stock)
        self.assertFalse(report["valid"])
        self.assertEqual(report["missing"], 1)
        self.assertEqual(report["components"], 1)

    def test_colliding_and_floating_placements_are_identified(self):
        stock = Stock(self.db, ["10696"])
        model = bl.LegoBuild()
        for z in [0, 0, 3]:
            model.add(stock.element("3004", 15), (0, 0, z))
        report = audit(model, stock)
        self.assertFalse(report["valid"])
        self.assertEqual(report["collisions"], [[1, 2]])
        self.assertEqual(report["floating"], [3])

    def test_allocator_uses_set_selection(self):
        shape = {"palette": {"R": 4}, "layers": [["RRRR", "RRRR"]]}
        first = Stock(self.db, ["10696"])
        second = Stock(self.db, ["11001"])
        self.assertEqual(audit(solve(shape, first), first)["pieces"], 1)
        # 11001 has no red 2x4 brick. A single course of smaller adjacent bricks
        # cannot form a connected assembly, even when there are enough red studs.
        with self.assertRaises(ValueError):
            solve(shape, second)
        with self.assertRaises(ValueError):
            solve({"palette": {"R": 4}, "layers": [["R.R"]]}, Stock(self.db, ["11030"]))

    def test_same_shape_gets_different_bricks_from_two_sets(self):
        shape = {
            "palette": {"R": 4, "Y": 14},
            "layers": [["RRRR", "RRRR"], ["YYYY", "YYYY"]],
        }
        reports = []
        for number in ["10696", "11001"]:
            stock = Stock(self.db, [number])
            reports.append(audit(solve(shape, stock), stock))
        self.assertTrue(all(r["valid"] for r in reports))
        self.assertEqual([r["pieces"] for r in reports], [3, 5])

    def test_mixed_colors_must_be_available_as_real_lots(self):
        stock = Stock(self.db, ["10696"])
        model = bl.LegoBuild()
        model.add(bl.Element("3001", bl.Color.BLACK))
        report = audit(model, stock)
        self.assertEqual(report["missing"], 1)
        self.assertFalse(report["valid"])

    def test_lighthouse_ldraw_roundtrip(self):
        stock = Stock(self.db, ["10696"])
        model = load_model(ROOT / "examples/lighthouse.py", stock)
        exported = bl.to_ldraw(model)
        report = audit(bl.from_ldraw(exported), stock)
        self.assertEqual(
            (report["valid"], report["pieces"], report["components"]), (True, 51, 1)
        )
        self.assertEqual(len(model.step_markers), exported.count("0 STEP"))


if __name__ == "__main__":
    unittest.main()
