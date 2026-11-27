"""Find a connected exact cover of a colored voxel shape using available bricks."""

import math
import re
import time
from collections import Counter
from dataclasses import dataclass

import bricklayer as bl
import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_matrix


@dataclass(frozen=True)
class Placement:
    lot: tuple
    xyz: tuple
    turn: int
    cells: frozenset


def read_cells(design):
    palette = design.get("palette")
    layers = design.get("layers")
    if not isinstance(palette, dict) or not isinstance(layers, list) or not layers:
        raise ValueError("Layer design needs a palette and a nonempty list of layers")
    if any(len(k) != 1 or k == "." or type(c) is not int for k, c in palette.items()):
        raise ValueError(
            "Palette keys must be single characters other than '.', values integer color IDs"
        )
    cells = {}
    for z, layer in enumerate(layers):
        if not isinstance(layer, list) or not all(
            isinstance(row, str) for row in layer
        ):
            raise ValueError(f"Layer {z} must be a list of strings")
        for y, line in enumerate(layer):
            for x, char in enumerate(line):
                if char != ".":
                    if char not in palette:
                        raise ValueError(
                            f"Undefined palette character {char!r} at ({x},{y},{z})"
                        )
                    cells[x, y, z] = palette[char]
    if not cells:
        raise ValueError("Layer design is empty")
    return cells


def time_left(deadline):
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise ValueError(
            "Brick allocation timed out. Simplify the shape, change stock or increase --solve-seconds."
        )
    return seconds


def candidates(stock, cells, deadline=None):
    colors = set(cells.values())
    for r in stock.rows():
        if r["color_id"] not in colors or not r["ldraw_id"] or not r["sdk_color"]:
            continue
        # Plain rectangular System bricks only. Other shapes are available in Python designs.
        if not re.fullmatch(r"Brick \d+ x \d+", r["name"]):
            continue
        lot = r["part_num"], r["color_id"]
        e = stock.element(*lot)
        w, d = e.alignment_width, e.alignment_depth
        if e.alignment_height != 1 or min(w, d) < 1:
            continue
        orientations = [(0, w, d)] if w == d else [(0, w, d), (1, d, w)]
        for i, ((x, y, z), color) in enumerate(cells.items()):
            if deadline is not None and i % 256 == 0:
                time_left(deadline)
            if color != lot[1]:
                continue
            for turn, width, depth in orientations:
                area = frozenset(
                    (x + i, y + j, z) for i in range(width) for j in range(depth)
                )
                if all(cells.get(cell) == color for cell in area):
                    yield Placement(lot, (x, y, z), turn, area)


def assemble(stock, selected):
    model = bl.LegoBuild()
    placed = {}
    last_z = min(candidate.xyz[2] for candidate in selected)
    for candidate in sorted(selected, key=lambda c: (c.xyz[2], c.xyz[1], c.xyz[0])):
        z = candidate.xyz[2]
        if z != last_z:
            model.add_step()
        p = model.add(
            stock.element(*candidate.lot), candidate.xyz, bl.Rotation(candidate.turn)
        )
        placed[id(p)] = candidate
        last_z = z
    return model, placed


def solve(design, stock, seconds=30):
    if not isinstance(design, dict):
        raise ValueError("Layer design must be a JSON object")
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("Solve time must be positive and finite")
    deadline = time.monotonic() + seconds
    cells = read_cells(design)
    # Separate islands cannot be joined by any rectangular brick inside the requested shape.
    unseen = set(cells)
    pending = [unseen.pop()]
    while pending:
        x, y, z = pending.pop()
        for p in (
            (x + 1, y, z),
            (x - 1, y, z),
            (x, y + 1, z),
            (x, y - 1, z),
            (x, y, z + 1),
            (x, y, z - 1),
        ):
            if p in unseen:
                unseen.remove(p)
                pending.append(p)
    if unseen:
        raise ValueError(
            f"Shape has disconnected cells near {min(unseen)}. Add a bridge to the shape."
        )
    options = candidates(stock, cells, deadline)
    if len({z for _, _, z in cells}) == 1:
        for option in options:
            if len(option.cells) == len(cells):
                return assemble(stock, [option])[0]
        raise ValueError(
            "A one-layer shape needs one brick covering the entire shape, or a second layer to join the seams."
        )
    options = list(options)
    by_cell = {cell: [] for cell in cells}
    by_lot = {}
    for i, opt in enumerate(options):
        by_lot.setdefault(opt.lot, []).append(i)
        for cell in opt.cells:
            by_cell[cell].append(i)
    for cell, ids in by_cell.items():
        if not ids:
            raise ValueError(
                f"No available rectangular brick can cover {cell} in color {cells[cell]}"
            )
    capacity = Counter()
    for lot, ids in by_lot.items():
        copies = min(stock.quantities[lot], len(ids))
        capacity[lot[1]] += copies * len(options[ids[0]].cells)
    for color, required in Counter(cells.values()).items():
        if capacity[color] < required:
            raise ValueError(
                f"Not enough stock in color {color}: {required} cells needed, "
                f"the available bricks that fit can cover at most {capacity[color]}."
            )
    # Every colored cell exactly once; each lot is bounded by the selected stock.
    constraints = [(ids, 1, 1) for ids in by_cell.values()]
    constraints.extend((ids, 0, stock.quantities[lot]) for lot, ids in by_lot.items())
    n = len(options)
    cuts = set()
    while True:
        time_left(deadline)
        row, col = [], []
        for i, (ids, _, _) in enumerate(constraints):
            row.extend([i] * len(ids))
            col.extend(ids)
        matrix = coo_matrix(
            (np.ones(len(col)), (row, col)), shape=(len(constraints), n)
        ).tocsc()
        lo = [c[1] for c in constraints]
        hi = [c[2] for c in constraints]
        result = milp(
            np.ones(n),
            integrality=np.ones(n),
            bounds=Bounds(0, 1),
            constraints=LinearConstraint(matrix, lo, hi),
            options={"time_limit": time_left(deadline)},
        )
        if result.status == 2:
            raise ValueError(
                "No connected exact cover of this shape fits the selected stock and colors"
            )
        if result.x is None:
            if result.status == 1:
                raise ValueError(
                    "Brick allocation hit its time limit. Simplify the shape, change stock or increase --solve-seconds."
                )
            raise ValueError(
                f"No solution returned by the brick allocator: {result.message}"
            )
        chosen = [opt for opt, x in zip(options, result.x) if x > 0.5]
        model, placed = assemble(stock, chosen)
        if model.is_connected():
            return model
        # Every vertical neighbor joins by studs in this restricted family. A disconnected
        # region therefore needs a different horizontal brick crossing its cell boundary.
        previous_cuts = len(cuts)
        for component in model.connected_components:
            time_left(deadline)
            region = frozenset().union(*(placed[id(p)].cells for p in component))
            touching = {i for cell in region for i in by_cell[cell]}
            crossing = tuple(
                sorted(i for i in touching if not options[i].cells <= region)
            )
            if not crossing:
                raise ValueError(
                    "Shape has an isolated region that no available brick can bridge"
                )
            if crossing not in cuts:
                constraints.append((crossing, 1, math.inf))
                cuts.add(crossing)
        if len(cuts) == previous_cuts:
            raise ValueError(
                "Brick allocator repeated a disconnected layout with no new constraint. Inspect the shape and stock."
            )
