#!/usr/bin/env python3
"""Generate either physical head cartridge and both feed orientations as a flat LDraw file."""

import argparse
from math import cos, radians, sin
from pathlib import Path
import sys

import numpy as np

# In a checkout, import the workbench next to projects/. An installed workbench
# can also be provided through PYTHONPATH.
HERE = Path(__file__).resolve().parent
for parent in HERE.parents:
    if (parent / "brickwork" / "draft.py").is_file():
        sys.path.insert(0, str(parent))
        break
from brickwork.draft import Draft


def yaw(degrees):
    a = radians(degrees)
    return np.array(((cos(a), 0, sin(a)), (0, 1, 0), (-sin(a), 0, cos(a))))


def spin(degrees):
    a = radians(degrees)
    return np.array(((cos(a), -sin(a), 0), (sin(a), cos(a), 0), (0, 0, 1)))


UP_ARM = np.array(((1, 0, 0), (0, 0, -1), (0, 1, 0)))


def model(tape, head, program, direction):
    if len(tape) != 8 or set(tape) - set("01") or head not in range(8):
        raise ValueError("Use eight binary cells and a head index from 0 to 7")
    side = 1 if program == "erase" else -1
    travel = 1 if direction == "R" else -1
    offset = 9 * travel - 100 * head
    draft = Draft()
    lines = draft.lines
    lines.extend([
        "0 Mechanical Turing machine — travelling binary tape and contact-programmed head",
        "0 Name: mechanical-turing-machine.ldr",
        "0 Author: Mecabricks Workbench",
        f"0 Cartridge {program.upper()}, head direction {direction}, input pose {tape}",
        "0 !TM GROUP FRAME",
    ])

    def brick(part, color, x, height, z, quarter=0):
        # Standard brick/plate local Y=0 is the stud seating plane at the top.
        draft.raw(part, color, x, -height, z, yaw(90 * quarter))

    def step(title):
        lines.extend(["0 STEP", "0 " + title])

    # The stationary bed extends 24 studs to either side of the head, beyond the
    # tape's centre of mass even at the last usable cell. Each tile spans a seam.
    for x in (-320, 0, 320):
        brick("92438", 72, x, 8, -50)
        brick("3027", 72, x, 8, 90)
    step("Polished runners and lateral guide pads")
    for z in (0, 60):
        for x in range(-400, 401, 160):
            lines.append(f"0 !TM SUPPORT {z} {x}")
            brick("4162", 71, x, 16, z)
    for x in (-320, -160, 0, 160, 320):
        # Tie both rows of base plates across their long seam, clear of runners.
        brick("3069b", 72, x + 10, 16, 30, 1)
    for x in (-400, -200, 200, 400):
        for z in (-40, 100):
            brick("3010", 272, x, 32, z)
            brick("2431", 14, x, 40, z)
    for x in (-320, -160, 160, 320):
        for z in (-100, 140):
            brick("4162", 272, x, 16, z)
    brick("3005", 272, 10, 32, -80)
    lines.append("0 !TM ENDSTOP")
    brick("3005", 25, 10, 56, -80)
    step("Handwheel bearing block")
    for z in (100, 120):
        brick("3004", 272, 120, 32, z)
        brick("3023", 14, 120, 40, z)
        brick("3700", 71, 120, 64, z)
    brick("3022", 272, 120, 72, 110)
    step("Replaceable read stop and writing wedge")

    # The gate shelf is half a stud off-grid using a jumper on its outer tower.
    # Its inner edge is |z|=40, between the two cap ends at 30 and 50 LDU.
    gate_x = -10 * travel
    for height in (32, 56):
        brick("3004", 272, gate_x, height, -110 * side, 1)
    brick("3023", 71, gate_x, 64, -110 * side, 1)
    brick("3794b", 14, gate_x, 72, -110 * side, 1)
    lines.append("0 !TM HEAD")
    brick("3023", 4, gate_x, 72, -60 * side, 1)
    brick("3710", 4, gate_x, 80, -80 * side, 1)

    # The roof carries the wedge only along its full rear row. Its leading
    # edge stays outside the one-symbol envelope until the read stop is clear.
    for height in (32, 56):
        brick("3010", 272, -60 * travel, height, 120 * side)
    for height in (64, 72):
        brick("3710", 71 if height == 64 else 14, -60 * travel, height, 120 * side)
    lines.append("0 !TM WRITE")
    transform = np.diag([travel, 1, side]) @ yaw(-90)
    wedge = "43722"
    if travel * side < 0:
        wedge = "43723"
        transform = transform @ np.diag([-1, 1, 1])
    draft.raw(wedge, 14, -50 * travel, -72, 50 * side, transform)
    for x in (30, 50, 70):
        brick("3710", 14, -x * travel, 80, 90 * side, 1)
    brick("3623", 25, -50 * travel, 88, 100 * side)
    step("Two layers of staggered plates form the moving carriage")
    lines.append("0 !TM GROUP TAPE")
    for x in range(-120, 841, 160):
        brick("3036", 71, x + offset, 24, 30)
    brick("3032", 71, -160 + offset, 32, 30, 1)
    # This narrow extension keeps the pinion engaged through the end-stop
    # overrun. Its first four studs clutch the final lower carriage plate.
    brick("3031", 71, 880 + offset, 32, 10)
    brick("3034", 71, 920 + offset, 32, 70)
    for x in (-40, 120, 280, 440, 600, 760):
        brick("3036", 71, x + offset, 32, 30)
    for x, end in ((-120, "LOW"), (840, "HIGH")):
        # The stop tongues cross the lateral guides one plate above them.
        brick("3023", 72, x + offset, 40, -20)
        lines.append(f"0 !TM LIMIT {end}")
        brick("3020", 25, x + offset, 48, -50, 1)
    step("Pinion rack and eight transverse bearings")
    for x in range(-160, 961, 80):
        brick("3743", 0, x + offset, 40, 80)
    for i in range(8):
        x = i * 100 + offset
        brick("3004", 272, x, 56, 0)
        brick("3700", 71, x, 80, 0)
        brick("3069b", 0, x, 88, 0)
    step("Fit the captured two-position bits")
    for i, bit in enumerate(tape):
        x = i * 100 + offset
        z = 10 if bit == "1" else -10
        lines.extend([f"0 !TM GROUP SLIDER {i}", f"0 !TM CELL {i}"])
        draft.raw("3705", 4, x, -70, z, yaw(-90))
        for label, dz, color in (("FRONT", -30, 4), ("BACK", 30, 15)):
            lines.append(f"0 !TM TIP {i} {label}")
            draft.raw("3713", color, x, -70, z + dz)
    step("Seat the drive axle, opposed journals, crank and finger grip")
    lines.extend(["0 !TM GROUP DRIVE", "0 !TM DRIVE"])
    # Gear and crank share one keyed axle. A rack tooth passes every 8 LDU,
    # giving 64 LDU of tape travel per turn of the eight-tooth pinion.
    phase = -offset * 360 / 64
    rotation = spin(phase)
    centre = np.array((120, -54, 80))
    draft.raw("3647", 71, *centre, rotation)
    draft.raw("32073", 14, 120, -54, 120, rotation @ yaw(-90))
    draft.raw("3713", 71, 120, -54, 140, rotation)
    draft.raw("32123b", 14, 120, -54, 155, rotation)
    draft.raw("6632", 4, 120, -54, 165, rotation @ UP_ARM)
    handle = centre + rotation @ np.array((0, -40, 0))
    draft.raw("3749", 19, handle[0], handle[1], 175, rotation @ yaw(90))
    draft.raw("62462", 0, handle[0], handle[1], 195, rotation @ yaw(-90))
    return draft


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--program", choices=("erase", "mark"), default="erase")
    parser.add_argument("--direction", choices=("R", "L"), default="R")
    parser.add_argument("--tape", help="eight bits, left to right")
    parser.add_argument("--head", type=int, help="active cell, 0 to 7 from the left")
    parser.add_argument("--output", type=Path, default=HERE / "revisions" / "candidate.ldr")
    args = parser.parse_args()
    tape = args.tape
    if tape is None:
        tape = "11101010" if args.program == "erase" else "00010101"
        if args.direction == "L":
            tape = tape[::-1]
    head = args.head if args.head is not None else (0 if args.direction == "R" else 7)
    try:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        model(tape, head, args.program, args.direction).write(args.output)
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
