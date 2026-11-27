import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import numpy as np
from PIL import Image
from brickwork.bench.runner import delivered_calls, input_images
from brickwork.catalog import connect, palette
from brickwork.draft import Draft
from brickwork.inspection import inspect
from brickwork.preview import keep, preview
from brickwork.relay import Decoder, frames


class RefinementTest(unittest.TestCase):
    def test_plate_grid_and_rotation_roundtrip(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "model.ldr"
            model = Draft()
            model.add(3001, 4)
            model.add(3020, 15, base=3, yaw=90)
            model.write(path)
            report = inspect(path, issues=2)
            self.assertEqual(report["components"], [2])
            self.assertEqual(report["collisions"], 0)
            self.assertEqual(
                report["component_examples"][0]["first"]["xyz_ldu"], [0, -24, 0]
            )
            model.add(3001, 4)
            model.write(path)
            examples = inspect(path, issues=1)["collision_examples"]
            self.assertEqual(len(examples), 1)
            self.assertEqual({p["index"] for p in examples[0]}, {1, 3})

    def test_raw_catalog(self):
        with closing(connect()) as db:
            found = palette(
                db, ["3001", "wedge plate", "unknownpart"], 1, connectors=True
            )
        self.assertEqual(found["unknownpart"], [])
        self.assertEqual(len(found["wedge plate"]), 1)
        brick = found["3001"][0]
        self.assertIn(4, brick["colors"])
        self.assertEqual(brick["bounds_ldu"], [[-40, -4, -20], [40, 24, 20]])
        self.assertEqual(
            {c["xyz"][1] for c in brick["connectors_ldu"] if c["type"] == "antistud"},
            {24},
        )

    def test_depth_and_revisions(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path, shot = root / "model.ldr", root / "out.png"
            draft = Draft()
            draft.raw(3001, 14, 0, 0, -60)
            draft.raw(3001, 4, 0, 0, 60)
            draft.write(path)
            preview(path, shot, [0, 0], "first")
            with Image.open(shot) as image:
                front = np.asarray(image).copy()
            self.assertGreater(int(front[246, 320, 0]), 2 * int(front[246, 320, 1]))
            preview(path, shot, [180, 0])
            with Image.open(shot) as image:
                back = np.asarray(image)
                self.assertGreater(int(back[246, 320, 1]), 2 * int(back[246, 320, 2]))
            stored = (root / "revisions/first.ldr").read_bytes()
            draft.lines.reverse()
            draft.write(path)
            with self.assertRaisesRegex(ValueError, "different model"):
                preview(path, shot, [0, 0], "first")
            self.assertEqual(stored, (root / "revisions/first.ldr").read_bytes())
            preview(path, shot, [0, 0])
            with Image.open(shot) as image:
                np.testing.assert_array_equal(front, np.asarray(image))
            keep("first", path)
            self.assertEqual(path.read_bytes(), stored)
            with self.assertRaises(FileNotFoundError):
                keep("missing", path)
            self.assertEqual(path.read_bytes(), stored)

    def test_relay_reassembles_large_messages_and_rejects_lost_fragments(self):
        message = {"request": {"input": ('"Image\nкубик' * 3300)}}
        lines = [line.encode() for line in frames(message)]
        self.assertLess(max(map(len, lines)), 16384)
        decoder = Decoder()
        received = [
            value for line in lines if (value := decoder.accept(line)) is not None
        ]
        self.assertEqual(received, [message])
        decoder.finish()
        decoder.accept(lines[0])
        with self.assertRaises(ValueError):
            decoder.accept(lines[2])
        with self.assertRaises(ValueError):
            decoder.finish()
        with self.assertRaises(ValueError):
            Decoder().accept(b'{"request":')
        self.assertEqual(Decoder().accept(b'{"event":"legacy"}'), {"event": "legacy"})

    def test_refinement_budgets_and_repeated_images(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            (path / "meter.jsonl").write_text(
                "".join(
                    json.dumps({"cumulative_calls": n}) + "\n" for n in (38, 40, 46, 74)
                )
            )
            self.assertEqual(delivered_calls(path), 40)
            self.assertEqual(delivered_calls(path, 72), 46)
        response = {
            "output": [
                {"type": "input_image", "image_url": "data:image/png;base64,abcd"}
            ]
        }
        self.assertEqual(len(set(input_images([response, response]))), 1)
