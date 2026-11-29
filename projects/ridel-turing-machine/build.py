"""A stud-scale reconstruction of Richard J. Ridel's four-stage machine.

Coordinates in LDraw units. Front is -Z. Shaft and hinge axes in roles.json
are world coordinates. Individual modules can be inspected by assembly step.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from brickwork.draft import Draft


def rot(axis, angle):
    a = np.radians(angle)
    c, s = np.cos(a), np.sin(a)
    if axis == "X":
        return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
    if axis == "Y":
        return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


I = np.eye(3)
Y90 = rot("Y", 90)
Z90 = rot("Z", 90)
# Local beam Z points upward, hole axis Y points along world X.
VERT = np.array([[0, 1, 0], [0, 0, -1], [-1, 0, 0]])
BEAM_Z = rot("Z", -90)
Z_AXIS = rot("Y", -90)
TAPE_Z = -130
INITIAL_HEAD = 12


class Machine:
    def __init__(self):
        self.draft = Draft()
        self.draft.lines.extend(
            [
                "0 Ridel mechanical Turing machine — LEGO study of a wooden computer",
                "0 Name: ridel-turing-machine.ldr",
                "0 Author: LEGO Workbench",
            ]
        )
        self.placements = {}
        self.metadata = {}
        self.current_step = ""
        self.steps = []

    def step(self, name):
        if self.steps:
            self.draft.lines.append("0 STEP")
        self.draft.lines.append("0 " + name)
        self.steps.append(name)
        self.current_step = name

    def add(self, part, color, xyz, rotation=None, *, role, group=None):
        index = len(self.placements) + 1
        self.draft.raw(part, color, *xyz, I if rotation is None else rotation)
        self.placements[str(index)] = dict(
            part=str(part), role=role, group=group or self.current_step
        )
        return index

    def block(self, part, color, x, h, z, turn=0, role="frame", group=None):
        return self.add(part, color, (x, -h, z), rot("Y", turn), role=role, group=group)

    def bearing(self, x, z, h, label, axis="X", base=0):
        # The axis of a standard Technic brick lies 14 LDU above its bottom.
        y = base
        if (h - 14 - base) % 8:
            raise ValueError(f"Off-grid journal height {h}: {label}")
        longitudinal = z if axis == "X" else x
        if longitudinal % 20 == 0:
            self.block("34103", 70, x, base + 8, z, 90 if axis == "X" else 0, label)
            y += 8
        while h - 14 - y >= 24:
            y += 24
            self.block("3004", 70, x, y, z, 90 if axis == "X" else 0, label)
        while y < h - 14:
            y += 8
            self.block("3023", 19, x, y, z, 90 if axis == "X" else 0, label)
        return self.block("3700", 19, x, h + 10, z, 90 if axis == "X" else 0, label)


def table(m):
    m.step("Turned feet and timber apron")
    # Feet overlap the lower braces and top by studs. The apron hides the
    # two tape slots from the front while leaving room for the end blocks.
    for x in (-580, 0, 580):
        for z in (-190, 210):
            for part, color, h in [
                ("4032a", 70, -152),
                ("3941", 70, -128),
                ("3942c", 70, -80),
                ("3941", 70, -56),
                ("4032a", 70, -48),
                ("3941", 70, -24),
                ("3022", 70, -16),
                ("3022", 70, -8),
            ]:
                if x == 0 and z == -190 and h >= -24:
                    continue
                m.block(
                    part,
                    color,
                    x + 10,
                    h,
                    -230 if x == 0 and z == -190 else z,
                    role="table.leg",
                )
            if x == 0 and z == -190:
                for h in (-40, -32):
                    m.block("3022", 70, 10, h, -230, role="table.leg")
    for x in range(-550, 571, 160):
        for z in (-220, 240):
            m.block("3008", 70, x, -8, z, role="table.apron")
    m.step("Slotted tabletop")
    tiles = set()
    for i in range(16):
        for j in range(6):
            if i in (1, 2, 3, 11, 12, 13, 14) and j < 3:
                continue
            x, z = -590 + 80 * i, -190 + 80 * j
            tiles.add((i, j))
            m.block("3031", 70, x, 0, z, role="table.deck")

    def drum_bridge_tie(x, z):
        return 100 <= abs(x) <= 480 and (abs(z + 210) <= 30 or abs(z + 50) <= 30)

    for i, j in sorted(tiles):
        x, z = -590 + 80 * i, -190 + 80 * j
        if (
            (i + 1, j) in tiles
            and not drum_bridge_tie(x + 40, z + 10)
            and not (z + 10 in (-180, 220) and x + 40 in (-550, 10, 570))
        ):
            m.block("3023", 70, x + 40, -8, z + 10, role="table.tie")
        if (
            (i, j + 1) in tiles
            and not drum_bridge_tie(x - 10, z + 40)
            and not (x - 10 == 10 and z + 40 in (-180, 220))
        ):
            m.block("3023", 70, x - 10, -8, z + 40, 90, "table.tie")
    for x in (-430, 450):
        m.block("60479", 70, x, 0, -220, role="table.slot_lip")


def drive(m):
    m.step("Crank, meshed reduction gears and the common camshaft")
    for x in (-520, -460, -100, 240, 520):
        m.bearing(x, 100, 134, "drive.main_journal")
    for x in (-520, -420):
        m.bearing(x, 20, 134, "drive.crank_journal")
    # Four 12L shafts and a short extension are coupled over their abutting ends.
    m.add("60485", 71, (-510, -134, 100), role="drive.main_axle")
    m.add("3706", 0, (-340, -134, 100), role="drive.main_axle")
    for part, x in (("3708", -160), ("50451", 120), ("3706", 340), ("3737", 500)):
        m.add(part, 0, (x, -134, 100), role="drive.main_axle")
    for x in (-280, -40, 280, 400):
        m.add("6538b", 19, (x, -134, 100), Y90, role="drive.axle_coupling")
    m.add("3737", 0, (-505, -134, 20), rot("X", 7.5), role="drive.hand_axle")
    m.add("3649", 71, (-550, -134, 100), Y90, role="drive.cycle_gear")
    m.add("3648b", 14, (-550, -134, 20), rot("X", 7.5) @ Y90, role="drive.crank_gear")
    m.add(
        "3713", 15, (-575, -134, 20), rot("X", 7.5) @ Y90, role="drive.retaining_bush"
    )
    m.add("6632", 19, (-591, -134, 20), rot("X", 7.5) @ VERT, role="drive.crank_arm")
    m.add(
        "3749",
        19,
        (-601, -134 - 40 * np.cos(np.radians(7.5)), 20 - 40 * np.sin(np.radians(7.5))),
        rot("X", 7.5),
        role="drive.grip_pin",
    )
    m.add(
        "62462",
        70,
        (-621, -134 - 40 * np.cos(np.radians(7.5)), 20 - 40 * np.sin(np.radians(7.5))),
        rot("X", 7.5),
        role="drive.grip",
    )
    m.add("32123b", 14, (538, -134, 100), Y90, role="drive.retaining_bush")
    m.metadata["drive"] = {
        "pivot": [-550, -134, 100],
        "axis": [1, 0, 0],
        "inputTeeth": 24,
        "cycleTeeth": 40,
        "shaftHeight": 134,
    }

    def cam(x, ang, label):
        # The shaft goes through the eccentric bore, 20 LDU from the cam centre.
        orient = rot("X", ang) @ Y90
        bore = np.array([0, 20, 0])
        return m.add(
            "6575", 19, np.array([x, -134, 100]) - orient @ bore, orient, role=label
        )

    for name, x, ang in [
        ("reader", 100, 90),
        ("writer.front", 160, -90),
        ("writer.rear", 190, 90),
        ("mover.forward", 310, 90),
        ("mover.reverse", 350, -90),
        ("reset", 495, 180),
    ]:
        cam(x, ang, "drive.cam." + name)


def control_board(m, preset, cols):
    m.step("Nine-row removable program board and its pins")
    rows = {}
    for row_i, row in enumerate(("A1", "A0", "Ab", "B1", "B0", "Bb", "C1", "C0", "Cb")):
        h = 374 - 24 * row_i
        holes = m.block(
            "3702",
            19 if row_i // 3 != 1 else 71,
            -280,
            h + 10,
            40,
            role="board.row." + row,
            group="board.moving",
        )
        write, direction, next_state = preset["rules"][row]
        active = {write, next_state}
        if direction == "L":
            active.add("reverse")
        pins = {}
        for c, col in enumerate(cols):
            if col in active:
                pins[col] = m.add(
                    "3673",
                    71,
                    (-340 + c * 20, -h, 30),
                    Z_AXIS,
                    role=f"board.pin.{row}.{col}",
                    group="board.moving",
                )
        rows[row] = {"beam": holes, "pinIndices": pins}
    m.block("4162", 70, -280, 392, 40, role="board.cap", group="board.moving")
    m.metadata["program"] = {
        "rows": rows,
        "columns": cols,
        "x0": -340,
        "columnPitch": 20,
        "rowPitch": 24,
        "selectedHammerHeight": 374,
        "boardZ": 40,
        "initialState": "A",
        "initialRow": "A1",
    }
    m.step("Seven independent hammer levers on a shared pivot")
    for x in (-400, -160):
        m.bearing(x, -10, 310, "hammers.journal")
    hammers = []
    for i, col in enumerate(cols):
        x = -340 + 20 * i
        # Each lever swings independently on a round centre hole.
        lean = rot("X", -1.5)
        centroid = np.array((x, -310.0, -10.0)) + lean @ np.array((0, -10.0, 0))
        idx = m.add("32063", 19, centroid, lean @ VERT, role="hammers.lever." + col)
        # The thin beams leave an exact half-bush between adjoining outputs.
        if i < 6:
            m.add("32123b", 14, (x + 10, -310, -10), Y90, role="hammers.spacer")
        hammers.append(idx)
    m.metadata["hammers"] = {
        "indices": hammers,
        "pivot": [-280, -310, -10],
        "axis": [1, 0, 0],
        "tipHeight": 370,
        "freeTravelFacesZ": [10, 30],
    }


def hammer_return(m):
    # The fixed hammer pivot also carries two keyed arms supporting a common
    # return rail. The seven hammer holes turn freely on that same axle.
    m.step("Hammer return bail and four-bar input")
    o = np.array([-10.0, 310.0])  # Z and height
    g = np.array([100.0, 134.0])
    k = g + (-10, -np.sqrt(300))
    # Intersect circles about the bail pivot (180) and crank pin (200).
    u = (k - o) / np.linalg.norm(k - o)
    t = (180**2 - 200**2 + np.linalg.norm(k - o) ** 2) / (2 * np.linalg.norm(k - o))
    v = np.array([-u[1], u[0]])
    a = o + t * u + np.sqrt(180**2 - t * t) * v
    angle = np.degrees(np.arctan2((a - o)[1], (a - o)[0]))
    tie_angle = np.degrees(np.arctan2((a - k)[1], (a - k)[0]))
    outer_x = -430
    for x in (-425, -395):
        m.add(
            "4185",
            71,
            (x, -134, 100),
            rot("X", 270) @ Y90,
            role="hammers.drive_crank_cheek"
            if x == -425
            else "hammers.drive_eccentric",
        )
    m.add("32556", 19, (-410, -k[1], k[0]), I, role="hammers.crank_pin")
    m.add(
        "32525",
        71,
        (-410, -(k + a)[1] / 2, (k + a)[0] / 2),
        rot("X", tie_angle) @ BEAM_Z,
        role="hammers.connecting_rod",
    )
    m.add("3673", 71, (-420, -a[1], a[0]), I, role="hammers.bail_pin")
    m.add(
        "32525",
        19,
        (
            outer_x,
            -(o[1] + 100 * np.sin(np.radians(angle))),
            o[0] + 100 * np.cos(np.radians(angle)),
        ),
        rot("X", angle) @ BEAM_Z,
        role="hammers.bail_arm",
    )
    m.add(
        "60483",
        71,
        (-450, -310, -10),
        rot("X", angle) @ BEAM_Z,
        role="hammers.bail_hub",
    )
    near = o + (a - o) / 9
    m.add("3673", 71, (-440, -near[1], near[0]), I, role="hammers.bail_hub_pin")
    # The axle cross-section is common to the crank, bail and return arms.
    # Set its phase to the measured four-bar rest angle.
    m.add("50451", 0, (-305, -310, -10), rot("X", angle), role="hammers.pivot")
    lower = VERT @ rot("X", 180)
    r = rot("X", angle)
    pivot = np.array([0.0, -310.0, -10.0])
    root = pivot + r @ np.array([0, -20, 0])
    rail = pivot + r @ np.array([0, 40, -20])
    for x in (-360, -200):
        m.add("32140", 19, (x, *root[1:]), r @ lower, role="hammers.return_arm")
        m.add(
            "60483",
            71,
            (x + (-20 if x == -360 else 20), -310, -10),
            r @ lower,
            role="hammers.return_hub",
        )
        joint = pivot + r @ np.array([0, 20, 0])
        m.add(
            "3673",
            71,
            (x + (-10 if x == -360 else 10), *joint[1:]),
            I,
            role="hammers.return_hub_pin",
        )
    m.add("3737", 0, (-280, *rail[1:]), I, role="hammers.return_bar")
    m.metadata["hammerDrive"] = {
        "groundPivot": [outer_x, -o[1], o[0]],
        "driverPivot": [-395, -134, 100],
        "crankPin": [-410, -k[1], k[0]],
        "rockerPin": [-420, -a[1], a[0]],
        "rodLength": 200,
        "crankRadius": 20,
        "rockerRadius": 180,
        "restAngleDegrees": angle,
        "limits": "The return bail is crank driven. Free hammer fall, output latches and their feedback are untested.",
    }


def tape(m, symbols):
    m.step("Linked tape blocks, slide rails and captive ternary pegs")
    # Each virtual cell extends between two physical clip/bar hinge axes.
    angles = [-157.5, -112.5, -67.5, -22.5] + [0] * 13 + [22.5, 67.5, 112.5, 157.5]
    pitch = 60
    basis = [rot("Z", a) for a in angles]
    joints = [np.zeros(3)]
    for r in basis:
        joints.append(joints[-1] + r @ np.array([pitch, 0, 0]))
    shift = np.array([120, -79.5, TAPE_Z]) - (joints[12] + joints[13]) / 2
    joints = [j + shift for j in joints]
    cells = []
    for i, (angle, r, symbol) in enumerate(zip(angles, basis, symbols)):
        mid = (joints[i] + joints[i + 1]) / 2
        group = f"tape.cell.{i}"

        def put(part, color, local, rotation, role):
            return m.add(
                part,
                color,
                mid + r @ np.array(local),
                r @ rotation,
                role=f"{group}.{role}",
                group=group,
            )

        clip = put("60470b", 72, (-10, -2, 0), Y90, "hinge_clip")
        bar = put("48336", 19, (10, -2, 0), rot("Y", -90), "hinge_bar")
        put("3022", 19, (0, -10, 0), I, "bridge")
        housings = [put("3700", 19, (0, -34, z), I, "bearing") for z in (-10, 10)]
        put("3068b", 19, (0, -42, 0), I, "tile")
        offset = {"b": -20, "0": 0, "1": 20}[symbol]
        peg = put("3706", 19, (0, -24, offset), Z_AXIS, "peg")
        caps = [put("3713", 15, (0, -24, offset + end), I, "tip") for end in (-50, 50)]
        cells.append(
            {
                "cell": i,
                "symbol": symbol,
                "angle": angle,
                "center": mid.tolist(),
                "clip": clip,
                "bar": bar,
                "housings": housings,
                "peg": peg,
                "tips": caps,
                "hingeAxes": [joints[i].tolist(), joints[i + 1].tolist()],
            }
        )
    # The bodies glide on tiles. A gap at the outer edge lets the ends hang.
    for x in (-240, -80, 80, 240):
        short = x == 240
        centre = x - 10 if short else x + 10
        for z in (-140, -120):
            for h in (24, 48):
                m.block(
                    "3009" if short else "3008", 70, centre, h, z, role="tape.rail_base"
                )
            for h in (56, 64):
                m.block(
                    "3666" if short else "3460", 70, centre, h, z, role="tape.rail_base"
                )
            m.block(
                "6636" if short else "4162", 19, centre, 72, z, role="tape.glide_rail"
            )
    drums = []
    for sign in (-1, 1):
        x = 390 * sign
        for z in (-200, -60):
            m.block(
                "60479" if z == -200 else "4282",
                70,
                290 * sign,
                -8,
                -200 if z == -200 else -50,
                role="tape.drum_crossmember",
            )
            m.block("3700", 19, x, 16, z, role="tape.drum_journal")
        axle = m.add("3708", 0, (x, -6, -150), Z_AXIS, role="tape.drum_axle")
        rim = m.add("56145", 71, (x, -6, TAPE_Z), I, role="tape.drum_rim")
        tread = m.add("15413", 0, (x, -6, TAPE_Z), I, role="tape.drum_tyre")
        for z, rotation in ((-180, rot("Y", 180)), (-80, I)):
            m.add("33212", 70, (x, -6, z), rotation, role="tape.drum_flange")
        for z in (-240, -40):
            m.add("3713", 71, (x, -6, z), I, role="tape.drum_collar")
        drums.append(
            {
                "axis": [0, 0, 1],
                "centre": [x, -6, TAPE_Z],
                "axle": axle,
                "rim": rim,
                "tyre": tread,
            }
        )
    m.metadata["tape"] = {
        "endAngles": [-180, 180],
        "drums": drums,
        "cells": cells,
        "count": len(cells),
        "headIndex": INITIAL_HEAD,
        "pitch": pitch,
        "direction": "increasing cell index is head-right; tape feeds left",
        "symbolAxis": [0, 0, 1],
        "zeroZ": TAPE_Z,
        "symbolOffsets": {"b": -20, "0": 0, "1": 20},
    }


def reader_writer(m):
    m.step("Opposed reader fingers, transverse rocker and writer guides")
    # High forward arms are lever followers on the common timing axle.
    for x, label in (
        (100, "reader"),
        (160, "writer.front"),
        (190, "writer.rear"),
        (310, "mover.forward"),
        (350, "mover.reverse"),
    ):
        m.add(
            "32278",
            19,
            (x, -174, 30 if label == "reader" else -10),
            BEAM_Z,
            role=label + ".rocker",
        )
    # One cross-shaft carries all five independent followers as free journals.
    for x in (60, 220, 500):
        m.bearing(x, -10, 174, "rockers.journal")
    m.add("50451", 0, (120, -174, -10), I, role="rockers.pivot_shaft")
    m.add("50451", 0, (440, -174, -10), I, role="rockers.pivot_shaft")
    m.add("6538b", 19, (280, -174, -10), Y90, role="rockers.coupling")
    # Give the cam and the read head separate arms on the fixed X axle. A
    # captive soft shock between them can shorten when both sensor toes seat.
    # The 80-LDU-high tower carries the adjustable upper eye on a cross axle.
    m.add("32524", 71, (20, -174, -70), BEAM_Z, role="reader.floating_carrier")
    m.add("64179", 71, (80, -214, -30), BEAM_Z, role="reader.spring_tower")
    for z in (-90, -50):
        m.add("3673", 71, (90, -174, z), I, role="reader.spring_tower_pin")
    approach = np.sqrt(110**2 - 80**2)
    upper_z = TAPE_Z + approach
    for z in (-90, -10, upper_z):
        m.add(
            "6536",
            71,
            (60, -274, z),
            Y90,
            role="reader.upper_eye" if z == upper_z else "reader.spring_axle_clamp",
        )
        if z != upper_z:
            m.add("3673", 71, (70, -254, z), I, role="reader.spring_axle_clamp_pin")
    m.add("3706", 0, (60, -274, -50), Z_AXIS, role="reader.spring_crossaxle")
    m.add("3673", 71, (50, -254, upper_z), I, role="reader.spring_upper_pin")
    spring_angle = -np.degrees(np.arctan2(approach, 80))
    spring_index = m.add(
        "76138",
        71,
        (40, -254, upper_z),
        rot("X", spring_angle) @ Y90,
        role="reader.relief_spring",
    )
    # The carrier can tip about its central round hole. The two smaller shoes
    # touch opposite ends of a peg before the frame reaches the datum plate.
    m.add("32524", 71, (120, -174, -130), BEAM_Z, role="reader.differential")
    m.add("50451", 0, (-10, -174, -130), I, role="reader.transmission_axle")
    m.add("60483", 71, (140, -174, -130), BEAM_Z, role="reader.differential_hub")
    m.add("3673", 71, (130, -174, -110), I, role="reader.differential_hub_pin")
    for z, kind, side in ((-190, "front", -1), (-70, "rear", 1)):
        # Two pins fix each L-shaped finger to the differential. Its lower
        # tip can land on a fixed pad when the selected peg end is absent.
        finger = np.array([[0, side, 0], [0, 0, -1], [-side, 0, 0]])
        m.add("32140", 19, (140, -114, z), finger, role=f"reader.{kind}.finger")
        for joint in (z, z - side * 20):
            m.add("3673", 71, (130, -174, joint), I, role=f"reader.{kind}.carrier_pin")
        m.add("3673", 71, (125, -134, z), I, role=f"reader.{kind}.toe_pin")
        for part, h in (
            ("15573", 8),
            ("3062b", 32),
            ("3062b", 56),
            ("85861", 64),
            ("85861", 72),
        ):
            m.block(
                part,
                19,
                140,
                h,
                z,
                90 if part == "15573" else 0,
                role=f"reader.datum.{kind}",
            )
        m.add("87994", 71, (140, -82.0, z), I, role=f"reader.datum.{kind}")
    # Three-position command is carried sideways to the table's input eye.
    # Its X bore slides over this axle when the state index shifts sideways.
    m.add("32065", 19, (-150, -234, -130), VERT, role="reader.signal_bellcrank")
    m.add("60483", 71, (-165, -174, -130), VERT, role="reader.signal_hub")
    m.add("3673", 71, (-155, -194, -130), I, role="reader.signal_hub_pin")
    m.add("3673", 71, (-140, -294, -130), I, role="reader.signal_joint")
    m.add("3706", 19, (-180, -190, 140), I, role="reader.selector_input_axle")
    # The short input arm and longer opposite arm reverse the symbol order
    # and amplify the two small read angles to a one-stud address pitch.
    m.bearing(-80, 10, 190, "reader.reverser_journal")
    m.add("3705", 0, (-90, -190, 10), I, role="reader.reverser_pivot")
    m.add("40490", 71, (-110, -150, 10), VERT, role="reader.reverser")
    for h in (230, 70):
        m.add("3673", 71, (-120, -h, 10), I, role="reader.reverser_joint")

    def linkage(start, end, axle, label):
        start, end = np.array(start), np.array(end)
        delta = end - start
        r = rot("X", -np.degrees(np.arctan2(delta[1], delta[2])))
        for pos in (start, end):
            m.add("32034", 19, pos, r, role="reader." + label + "_end")
        m.add(axle, 0, (start + end) / 2, r @ Z_AXIS, role="reader." + label + "_rod")

    linkage((-130.0, -294, -130), (-130.0, -230, 10), "3706", "signal")
    linkage((-130.0, -70, 10), (-130.0, -190, 140), "44294", "selector")
    # Two opposing horizontal writers are guided on the same line as the peg.
    for z, sign in ((-220, -1), (-40, 1)):
        m.bearing(120, z, 102, "writer.journal", "Z")
        m.add(
            "32073",
            14,
            (120, -102, z + sign * 40),
            Z_AXIS,
            role="writer." + ("front" if sign < 0 else "rear") + ".plunger",
        )
    m.metadata["reader"] = {
        "headCell": INITIAL_HEAD,
        "sensingZ": [-190, -70],
        "sensorContactHeight": 110,
        "camX": 100,
        "datumTopHeight": 82,
        "datumPart": "87994",
        "transmissionAxis": [1, 0, 0],
        "reverser": {
            "pivot": [-110, -190, 10],
            "input": [-120, -230, 10],
            "output": [-120, -70, 10],
            "inputArm": 40,
            "outputArm": 120,
        },
        "compliance": {
            "part": spring_index,
            "top": [40, -254, upper_z],
            "bottom": [40, -174, TAPE_Z],
            "freeLength": 110,
            "floatingPivot": [20, -174, -10],
        },
    }
    m.metadata["writer"] = {
        "center": [120, -102, TAPE_Z],
        "axis": [0, 0, 1],
        "targetsZ": {"b": -150, "0": -130, "1": -110},
        "camX": [160, 190],
        "actuation": "The opposing plungers are operated externally. Their selectable clutches and hammer connections are absent.",
    }


def mover(m):
    m.step("Shifter crank, connecting rod and lifting catch")
    # A 30-LDU throw is half the pitch between consecutive tape cells.
    # Two bevel gears turn the crank plane through 90 degrees.
    m.add("6589", 19, (465, -134, 100), Y90, role="mover.input_bevel")
    phase = rot("Z", 15)
    m.add("6589", 19, (450, -134, 85), phase @ rot("Y", 180), role="mover.output_bevel")
    for z in (20, 60):
        m.bearing(450, z, 134, "mover.secondary_journal", "Z")
    m.add("44294", 71, (450, -134, 17), phase @ Z_AXIS, role="mover.secondary_axle")
    m.add("3736", 71, (450, -134, -40), phase, role="mover.shifter_disk")
    pin = np.array([450.0, -134.0, -50.0]) + phase @ np.array([-30.0, 0, 0])
    m.add("32556", 19, pin, Z_AXIS, role="mover.crank_pin")
    # 6 stud centre distance between the two big-end pivots.
    orient = np.array([[0, 0, 1], [1, 0, 0], [0, 1, 0]])
    tip_x = pin[0] - np.sqrt(120**2 - (pin[1] + 134) ** 2)
    tilt = np.degrees(np.arcsin((pin[1] + 134) / 120))
    m.add(
        "32524",
        71,
        ((tip_x + pin[0]) / 2, (-134 + pin[1]) / 2, -70),
        rot("Z", tilt) @ orient,
        role="mover.connecting_rod",
    )
    m.add("3673", 71, (tip_x, -134, -80), Z_AXIS, role="mover.catch_pivot")
    m.block("3700", 19, tip_x, 144, -90, role="mover.catch_arm")
    m.block("3700", 71, tip_x - 10, 144, 20, 90, role="mover.shifter_bushing")
    m.block("3023", 19, tip_x, 152, -90, role="mover.shifter_packing")
    m.block("3023", 19, tip_x - 10, 152, 20, 90, role="mover.shifter_packing")
    m.block("3832", 19, tip_x, 160, -60, 90, role="mover.shifter_plate")
    m.block("3020", 19, tip_x, 152, -160, role="mover.catch_bridge")
    m.add("60485", 71, (310, -134, 20), I, role="mover.guide_rail")
    for x in (240, 380):
        m.bearing(x, 20, 134, "mover.guide_support")
    for off in (-30, 30):
        m.block("3005", 19, tip_x + off, 144, -170, role="mover.catch_tooth")
        m.block("3024", 19, tip_x + off, 120, -170, role="mover.catch_tip")
    m.add("60483", 71, (330, -174, -10), BEAM_Z, role="mover.command_hub")
    m.add("3673", 71, (320, -174, 10), I, role="mover.command_pin")
    m.metadata["mover"] = {
        "crankAxis": [0, 0, 1],
        "centre": [450, -134, -40],
        "phaseClutch": {"forwardPin": [320, -174, 10], "reversePin": [340, -174, 10]},
        "offsetPin": pin.tolist(),
        "crankRadius": 30,
        "nominalTravel": 60,
        "actuation": "The shifter is crank-driven. A removable pin selects the forward or reverse rocker. The catch requires external engagement and release.",
    }


def assemble(preset_name, selector=True):
    m = Machine()
    programs = json.loads((HERE / "programs.json").read_text())
    preset = programs["presets"][preset_name]
    symbols = list("b" * 21)
    symbols[INITIAL_HEAD : INITIAL_HEAD + len(preset["input"])] = preset["input"]
    table(m)
    drive(m)
    control_board(m, preset, programs["columns"])
    hammer_return(m)
    tape(m, symbols)
    reader_writer(m)
    mover(m)
    if selector:
        from selector import install

        m.step("Address elevator and state/symbol stops")
        install(m)
    return m


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--preset",
        choices=tuple(json.loads((HERE / "programs.json").read_text())["presets"]),
        default="increment",
    )
    parser.add_argument("--output", type=Path, default=HERE / "candidate.ldr")
    parser.add_argument("--roles", type=Path, default=HERE / "roles.json")
    parser.add_argument("--without-selector", action="store_true")
    args = parser.parse_args()
    m = assemble(args.preset, not args.without_selector)
    m.draft.write(args.output)
    report = {
        "schema": 1,
        "indexBase": 1,
        "ldrawSha256": hashlib.sha256(args.output.read_bytes()).hexdigest(),
        "preset": args.preset,
        "steps": m.steps,
        "parts": m.placements,
        "geometry": m.metadata,
    }
    args.roles.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
