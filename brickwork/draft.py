"""Small free-palette writer for procedural models. Grid placements use the SDK seating pose."""

from functools import cache
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from bricklayer.ldraw.conversion import format_ldu, pose_to_ldraw
from bricklayer.ldraw.partdata import record


@cache
def seated(part, yaw):
    angle = np.radians(yaw)
    c, s = np.cos(angle), np.sin(angle)
    turn = np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    rotation, offset = pose_to_ldraw(record(part).ldraw_to_element_pose)
    return turn @ rotation, turn @ offset


class Draft:
    def __init__(self):
        self.lines = []

    def add(self, part, color, x=0, z=0, base=0, yaw=0):
        """Center on (x,z) in studs, seat the alignment box at base plates above ground."""
        rotation, offset = seated(str(part), yaw)
        self.raw(part, color, *([20 * x, -8 * base, 20 * z] + offset), rotation)

    def raw(self, part, color, x, y, z, matrix=np.eye(3)):
        """Type-1 LDraw placement in LDU with an optional 3x3 rotation."""
        transform = " ".join(map(format_ldu, (x, y, z, *np.asarray(matrix).reshape(9))))
        self.lines.append(f"1 {int(color)} {transform} {part}.dat")

    def write(self, path="model.ldr"):
        path = Path(path)
        with TemporaryDirectory(dir=path.parent) as tmp:
            temporary = Path(tmp) / path.name
            temporary.write_text("\n".join(self.lines) + "\n")
            temporary.replace(path)
