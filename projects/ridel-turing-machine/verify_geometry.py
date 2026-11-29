"""Measure the stationary LDraw assembly and selected joint motions from its part meshes."""

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import fcl
import numpy as np
from bricklayer.geometry.collision import MeshBody, build_collider, colliding_pairs
from bricklayer.ldraw.conversion import LDRAW_TO_STUD, LDrawVec
from bricklayer.ldraw.meshes import mesh
from bricklayer.ldraw.partdata import record
from scipy.spatial.transform import Rotation


@cache
def collider(number):
    return build_collider(mesh(number))


@cache
def connectors(number, kind):
    result = []
    part = record(number)
    for conn in part.connectors:
        if conn.type.name != kind:
            continue
        local = conn.transformed(part.ldraw_to_element_pose.inverse)
        result.append(
            (
                LDrawVec.from_position(local.position).array,
                (LDRAW_TO_STUD.transpose @ local.axis).array,
            )
        )
    return result


@dataclass
class Part:
    i: int
    number: str
    role: str
    pos: np.ndarray
    rot: np.ndarray

    def body(self, shift=(0, 0, 0)):
        return MeshBody(collider(self.number), self.rot, self.pos + shift)

    def swung(self, pivot, axis, degrees):
        turn = Rotation.from_rotvec(np.radians(degrees) * np.array(axis)).as_matrix()
        return MeshBody(
            collider(self.number), turn @ self.rot, pivot + turn @ (self.pos - pivot)
        )

    def points(self, kind):
        return [
            (self.pos + self.rot @ p, self.rot @ axis)
            for p, axis in connectors(self.number, kind)
        ]


def touch(a, b):
    return bool(colliding_pairs([a, b]))


def read(path, roles):
    data = path.read_bytes()
    assert hashlib.sha256(data).hexdigest() == roles["ldrawSha256"], "Stale role index"
    parts = []
    for line in data.decode().splitlines():
        cells = line.split()
        if cells[:1] == ["1"]:
            i = len(parts) + 1
            info = roles["parts"][str(i)]
            number = cells[-1][:-4]
            assert number == info["part"], f"Part {i} disagrees with role index"
            parts.append(
                Part(
                    i,
                    number,
                    info["role"],
                    np.array(cells[2:5], float),
                    np.array(cells[5:14], float).reshape(3, 3),
                )
            )
    assert len(parts) == len(roles["parts"])
    return parts


def collision_object(pose):
    return fcl.CollisionObject(
        pose.collider.bvh, fcl.Transform(pose.rotation, pose.translation)
    )


def surface_gap(a, b):
    return max(
        0, float(fcl.distance(a, b, fcl.DistanceRequest(), fcl.DistanceResult()))
    )


def board_geometry(parts, programs, preset):
    rows, cols = programs["rows"], programs["columns"]
    beams = sorted(
        (p for p in parts if p.role.startswith("board.row.")), key=lambda p: p.pos[1]
    )
    pin_types = {p.number for p in parts if p.role.startswith("board.pin.")}
    pins = [(p, p.points("pin")) for p in parts if p.number in pin_types]
    assert len(beams) == len(rows) == 9
    spots, board_pins, masks = {}, {}, {}
    unmatched = []
    for row, beam in zip(rows, beams):
        holes = sorted(beam.points("pin_hole"), key=lambda pair: pair[0][0])
        assert len(holes) == len(cols) == 7, f"Row {row} has {len(holes)} pin holes"
        spots[row] = [pt for pt, _ in holes]
        fitted = []
        for label, (pt, direction) in zip(cols, holes):
            hits = [
                p
                for p, conn in pins
                if any(
                    abs(axis @ direction) > 0.995 and np.linalg.norm(center - pt) < 2.5
                    for center, axis in conn
                )
            ]
            if len(hits) > 1:
                raise ValueError(f"Two pins in {row}, {label}")
            if hits:
                fitted.append(label)
                board_pins[row, label] = hits[0]
        masks[row] = fitted
        write, move, next_state = programs["presets"][preset]["rules"][row]
        expected = {
            q
            for q in (write, next_state, "reverse" if move == "L" else None)
            if q in cols
        }
        if set(fitted) != expected:
            unmatched.append(dict(row=row, actual=fitted, expected=sorted(expected)))
    return (
        dict(
            rows=len(beams),
            holes=sum(map(len, spots.values())),
            seated_pins=len(board_pins),
            row_pitch_ldu=np.diff([p.pos[1] for p in beams]).round(3).tolist(),
            column_pitch_ldu=np.diff(np.array(spots[rows[0]])[:, 0]).round(3).tolist(),
            decoded_pins=masks,
            program_mismatches=unmatched,
        ),
        beams,
        board_pins,
        spots,
    )


def hammer_sweep(parts, beams, pins, spots, programs):
    rows, cols = programs["rows"], programs["columns"]
    levers = sorted(
        (p for p in parts if p.role.startswith("hammers.lever.")),
        key=lambda p: p.pos[0],
    )
    pivot = next(p for p in parts if p.role == "hammers.pivot").pos
    assert len(levers) == 7
    data = []
    for row in rows:
        dy = spots[rows[0]][0][1] - spots[row][0][1]
        offset = (0, dy, 0)
        for col, lever in zip(cols, levers):
            first_pin = first_face = unselected_contact = None
            other_pins = [
                p.body(offset)
                for (which, name), p in pins.items()
                if which != row and name == col
            ]
            band_faces = [
                b.body(offset)
                for b in beams
                if abs(b.pos[1] - beams[rows.index(row)].pos[1]) <= 120
            ]
            selected_pin = pins.get((row, col))
            for a in np.arange(0, 48.1, 0.5):
                arm = lever.swung(pivot, (1, 0, 0), -a)
                if (
                    selected_pin
                    and first_pin is None
                    and touch(arm, selected_pin.body(offset))
                ):
                    first_pin = float(a)
                if unselected_contact is None and any(
                    touch(arm, other) for other in other_pins
                ):
                    unselected_contact = float(a)
                if first_face is None and any(touch(arm, b) for b in band_faces):
                    first_face = float(a)
                if (
                    first_face is not None
                    and unselected_contact is not None
                    and (first_pin is not None or not selected_pin)
                ):
                    break
            data.append(
                dict(
                    row=row,
                    column=col,
                    fitted=bool(selected_pin),
                    pin_deg=first_pin,
                    row_face_deg=first_face,
                    other_row_pin_deg=unselected_contact,
                )
            )
    hit = [r["pin_deg"] for r in data if r["fitted"] and r["pin_deg"] is not None]
    faces = [r["row_face_deg"] for r in data if r["row_face_deg"] is not None]
    intrusions = [
        r["other_row_pin_deg"] for r in data if r["other_row_pin_deg"] is not None
    ]
    upper = min(faces + intrusions, default=None)
    lower = max(hit, default=None)
    return dict(
        window_exists=bool(
            len(hit) == len(pins)
            and upper is not None
            and lower is not None
            and lower < upper
        ),
        earliest_other_row_pin_contact_deg=min(intrusions, default=None),
        assumption="Each board row is externally aligned to the A1 height. Each hammer pivots about the actual common axle.",
        sweep_interval_deg=0.5,
        maximum_deg=48,
        fitted_positions=len(pins),
        fitted_positions_touched=len(hit),
        latest_pin_contact_deg=max(hit, default=None),
        earliest_board_face_deg=min(faces, default=None),
        observations=data,
    )


def read_write(parts, roles, programs):
    tape = roles["geometry"]["tape"]
    cells = tape["cells"]
    houses = [[parts[j - 1] for j in entry["housings"]] for entry in cells]
    axes = [parts[entry["peg"] - 1] for entry in cells]
    base_z = float(np.mean([p.pos[2] for p in houses[tape["headIndex"]]]))
    offsets = {s: float(v) for s, v in tape["symbolOffsets"].items()}
    decoded = []
    for axle in axes:
        lane = min(offsets, key=lambda s: abs(axle.pos[2] - base_z - offsets[s]))
        assert abs(axle.pos[2] - base_z - offsets[lane]) < 0.1
        decoded.append(lane)
    flat = [p for p, entry in zip(axes, cells) if entry["angle"] == 0]
    spacing = np.diff([p.pos[0] for p in flat])
    head = tape["headIndex"]
    axle = axes[head]
    bits = [axle] + [parts[i - 1] for i in cells[head]["tips"]]
    shoes = {
        side: next(p for p in parts if p.role == f"reader.{side}.toe_pin")
        for side in ("front", "rear")
    }
    plungers = {
        side: next(p for p in parts if p.role == f"writer.{side}.plunger")
        for side in shoes
    }
    observations = {}
    for symbol, offset in offsets.items():
        moved = [p.body((0, 0, base_z + offset - axle.pos[2])) for p in bits]
        sense, push = {}, {}
        for side, shoe in shoes.items():
            # A vertical probe establishes contact geometry independently of the linkage.
            sense[side] = next(
                (
                    float(d)
                    for d in np.arange(0, 24.1, 0.25)
                    if any(touch(shoe.body((0, d, 0)), b) for b in moved)
                ),
                None,
            )
            sign = 1 if side == "front" else -1
            push[side] = next(
                (
                    float(d)
                    for d in np.arange(0, 130.1, 0.5)
                    if any(
                        touch(plungers[side].body((0, 0, sign * d)), b) for b in moved
                    )
                ),
                None,
            )
        observations[symbol] = dict(
            reader_first_contact_down_ldu=sense, writer_first_contact_inward_ldu=push
        )
    expected = programs["presets"][roles["preset"]]["input"]
    initial = "".join(decoded)
    return dict(
        cells=len(cells),
        decoded_initial_tape=initial,
        initial_head=head,
        matches_preset=initial
        == "b" * head + expected + "b" * (len(cells) - head - len(expected)),
        indexed_center_spacing_ldu=np.round(spacing, 3).tolist(),
        lane_offsets_ldu=offsets,
        contact_assumption="Translate the measured shoes down and plungers inward independently. These probes do not establish the driving forces or linkage strokes.",
        contacts=observations,
    )


def cam_followers(parts):
    """Seat each gravity follower on its independently driven cam profile."""
    items = {p.role: p for p in parts}
    pivot = items["rockers.pivot_shaft"].pos
    drive_axis = items["drive.cycle_gear"].pos
    bounds = np.arange(24.0, -25.0, -0.25)
    output = {}
    for name in (
        "reader",
        "writer.front",
        "writer.rear",
        "mover.forward",
        "mover.reverse",
    ):
        cam = items["drive.cam." + name]
        lever = items[name + ".rocker"]
        arm = [lever.swung(pivot, (1, 0, 0), angle) for angle in bounds]
        samples = []
        for shaft_angle in range(0, 360, 5):
            profile = cam.swung(drive_axis, (1, 0, 0), shaft_angle)
            contact_angle = next(
                (
                    float(angle)
                    for angle, pose in zip(bounds, arm)
                    if touch(pose, profile)
                ),
                None,
            )
            samples.append(contact_angle)
        valid = [v for v in samples if v is not None]
        output[name] = dict(
            cam=cam.i,
            follower=lever.i,
            shaft_angle_step_deg=5,
            lever_angle_step_deg=0.25,
            samples=len(samples),
            achieved_contacts=len(valid),
            minimum_follower_angle_deg=min(valid, default=None),
            maximum_follower_angle_deg=max(valid, default=None),
            contact_profile_deg=samples,
        )
    return output


def coupled_reader(parts, roles, cams):
    """Lower the carrier along its crank-driven arc while holding the balance beam level."""
    items = {p.role: p for p in parts}
    entry = roles["geometry"]["tape"]["cells"][roles["geometry"]["tape"]["headIndex"]]
    peg = parts[entry["peg"] - 1]
    tips = [parts[i - 1] for i in entry["tips"]]
    zero_z = np.mean([parts[i - 1].pos[2] for i in entry["housings"]])
    pivot = items["rockers.pivot_shaft"].pos
    carrier = items["reader.differential"].pos
    travel_angles = np.arange(
        0, cams["reader"]["maximum_follower_angle_deg"] + 0.001, 0.1
    )
    by_symbol = {}
    for symbol, z in roles["geometry"]["tape"]["symbolOffsets"].items():
        bodies = [p.body((0, 0, zero_z + z - peg.pos[2])) for p in [peg, *tips]]
        hits = {}
        for which in ("front", "rear"):
            shoe = items[f"reader.{which}.toe_pin"]
            hits[which] = None
            for angle in travel_angles:
                turn = Rotation.from_rotvec(
                    np.array((np.radians(angle), 0, 0))
                ).as_matrix()
                shift = (turn - np.eye(3)) @ (carrier - pivot)
                if any(touch(shoe.body(shift), b) for b in bodies):
                    hits[which] = round(float(angle), 3)
                    break
        by_symbol[symbol] = hits
    expected = {"b": (True, False), "0": (True, True), "1": (False, True)}
    return dict(
        assumption="Cam/rocker contact sets available angular travel. Carrier stays level until first contact. Springs, differential motion after contact and the selector linkage are outside this check.",
        peg_contacts_by_follower_angle_deg=by_symbol,
        matches_three_symbols=all(
            tuple(c[k] is not None for k in ("front", "rear")) == expected[s]
            for s, c in by_symbol.items()
        ),
    )


def signal_linkage(parts):
    """Return the planar four-bar and slider solution for the measured input joint."""
    items = {p.role: p for p in parts}
    origin = items["reader.reverser_pivot"].pos[1:]
    inp, out = sorted(
        (p.pos[1:] for p in parts if p.role == "reader.reverser_joint"),
        key=lambda pt: pt[0],
    )
    start = items["reader.signal_joint"].pos[1:]
    end = items["reader.selector_input_axle"].pos[1:]
    length = np.linalg.norm(inp - start)
    radius = np.linalg.norm(inp - origin)
    out_length = np.linalg.norm(out - end)

    def cross(u, v):
        return u[0] * v[1] - u[1] * v[0]

    def angle(u, v):
        return np.arctan2(cross(u, v), u @ v)

    side = np.sign(cross(start - origin, inp - origin))

    def solve(joint3):
        joint = joint3[1:]
        u = joint - origin
        separation = np.linalg.norm(u)
        unit = u / separation
        along = (radius**2 - length**2 + separation**2) / (2 * separation)
        if abs(along) > radius:
            return None
        new_in = (
            origin
            + along * unit
            + side * np.sqrt(radius**2 - along**2) * np.array((-unit[1], unit[0]))
        )
        tilt = angle(inp - origin, new_in - origin)
        planar = np.array(((np.cos(tilt), -np.sin(tilt)), (np.sin(tilt), np.cos(tilt))))
        new_out = origin + planar @ (out - origin)
        reach = out_length**2 - (end[0] - new_out[0]) ** 2
        if reach < 0:
            return None
        new_end = np.array(
            (end[0], new_out[1] + np.sign(end[1] - out[1]) * np.sqrt(reach))
        )
        return {
            "offset": float(new_end[1] - end[1]),
            "rocker": tilt,
            "input_angle": angle(inp - start, new_in - joint),
            "output_angle": angle(end - out, new_end - new_out),
            "output_shift": np.r_[0, new_out - out],
        }

    return solve


def indexed_reader(parts, roles, cams, readout):
    """Prescribe near-contact seating and follow both actual rods to the sliding eye."""
    by = {p.role: p for p in parts}
    tape = roles["geometry"]["tape"]
    entry = tape["cells"][tape["headIndex"]]
    peg = parts[entry["peg"] - 1]
    tips = [parts[n - 1] for n in entry["tips"]]
    neutral = np.mean([parts[n - 1].pos[2] for n in entry["housings"]])
    pivot = by["rockers.pivot_shaft"].pos
    carrier = by["reader.differential"].pos
    source = by["reader.signal_joint"].pos
    fixed = by["reader.reverser_pivot"].pos
    out = min(
        (p for p in parts if p.role == "reader.reverser_joint"), key=lambda p: -p.pos[1]
    ).pos
    toes = [by[f"reader.{side}.toe_pin"] for side in ("front", "rear")]
    solve = signal_linkage(parts)
    peak = cams["reader"]["maximum_follower_angle_deg"]
    stop = min(readout["peg_contacts_by_follower_angle_deg"]["0"].values())
    targets = roles["geometry"]["selector"]["symbolOffsetsZ"]

    def turn(a):
        return Rotation.from_rotvec((a, 0, 0)).as_matrix()

    def placed(p, rotation, at, shift):
        return MeshBody(
            collider(p.number), rotation @ p.rot, at + shift + rotation @ (p.pos - at)
        )

    def group(p):
        role = p.role
        if role == "reader.reverser" or role == "reader.reverser_joint":
            return "reverse lever"
        if role in {"reader.signal_end", "reader.signal_rod"}:
            return "first rod"
        if role in {"reader.selector_end", "reader.selector_rod"}:
            return "second rod"
        if role == "reader.selector_input_axle":
            return "output"
        if role == "reader.floating_carrier":
            return "floating arm"
        if role.startswith(
            (
                "reader.signal_bellcrank",
                "reader.signal_hub",
                "reader.signal_joint",
                "reader.differential",
                "reader.transmission_axle",
                "reader.front.",
                "reader.rear.",
            )
        ):
            return "sensing beam"
        if (
            role.startswith(("reader.spring_", "reader.upper_eye"))
            or role == "reader.rocker"
        ):
            return "driven arm"
        if roles["parts"][str(p.i)]["group"] == "selector.data":
            return "data tray"
        if role in {
            "reader.relief_spring",
            "reader.spring_lower_pin",
        } or role.startswith(
            (
                "board.",
                "hammers.",
                "selector.crank",
                "selector.elevator",
                "selector.guide.rod",
            )
        ):
            return None
        return "frame"

    region = []
    groups = []
    for p in parts:
        g = group(p)
        if (
            g is None
            or p.role.startswith("tape.cell.")
            or roles["parts"][str(p.i)]["group"]
            in {"board.moving", "selector.crank", "selector.latch"}
        ):
            continue
        b = p.body()
        center = b.translation + b.rotation @ ((b.collider.hi + b.collider.lo) / 2)
        ext = abs(b.rotation) @ ((b.collider.hi - b.collider.lo) / 2)
        if np.all(center + ext >= [-265, -330, -225]) and np.all(
            center - ext <= [170, -36, 231]
        ):
            region.append(p)
            groups.append(g)
    pads = [by[f"reader.datum.{side}"].body() for side in ("front", "rear")]
    fingers = [by[f"reader.{side}.finger"] for side in ("front", "rear")]
    spring_eyes = sorted(
        (pt for pt, _ in by["reader.relief_spring"].points("pin_hole")),
        key=lambda v: v[1],
    )
    spring_length = np.linalg.norm(spring_eyes[1] - spring_eyes[0])
    measurements = {}
    for symbol, offset in tape["symbolOffsets"].items():
        pegs = [p.body((0, 0, neutral + offset - peg.pos[2])) for p in [peg, *tips]]
        actual = None
        cap_tilt = None
        faults = {}
        positions = []
        previous_passive = previous_tilt = 0.0

        def clear_test(carrier_angle, differential_angle):
            float_rot = turn(np.radians(carrier_angle))
            shift = (float_rot - np.eye(3)) @ (carrier - pivot)
            rot = turn(np.radians(differential_angle))
            return not any(
                touch(placed(t, rot, carrier, shift), q) for t in toes for q in pegs
            ) and not any(
                touch(placed(p, rot, carrier, shift), datum)
                for p, datum in zip(fingers, pads)
            )

        for drive in np.linspace(0, peak, 51):
            sign = -1 if symbol == "b" else 1
            trial_tilts = [0] if symbol == "0" else [sign * n / 10 for n in range(251)]
            tip_angle = None
            available = min(drive, stop) if symbol == "0" else drive
            for relief in np.arange(0, 3.01, 0.025):
                passive = max(0, available - relief)
                float_rot = turn(np.radians(passive))
                carrier_shift = (float_rot - np.eye(3)) @ (carrier - pivot)
                for trial in trial_tilts:
                    rot = turn(np.radians(trial))
                    shoes = [placed(t, rot, carrier, carrier_shift) for t in toes]
                    bottoms = [placed(p, rot, carrier, carrier_shift) for p in fingers]
                    if any(touch(shoe, target) for shoe in shoes for target in pegs):
                        continue
                    if any(touch(shoe, datum) for shoe, datum in zip(bottoms, pads)):
                        continue
                    # A feasible pose on the other side of a stop cannot be reached
                    # by jumping through the stop. Sweep the continuous approach.
                    subdivisions = max(
                        1,
                        int(
                            np.ceil(
                                max(
                                    abs(trial - previous_tilt),
                                    abs(passive - previous_passive),
                                )
                                / 0.15
                            )
                        ),
                    )
                    if not all(
                        clear_test(
                            previous_passive
                            + (passive - previous_passive) * n / subdivisions,
                            previous_tilt + (trial - previous_tilt) * n / subdivisions,
                        )
                        for n in range(1, subdivisions)
                    ):
                        continue
                    tip_angle = trial
                    tip_rot = rot
                    break
                if tip_angle is not None or passive == 0:
                    break
            if tip_angle is None:
                break
            previous_passive, previous_tilt = passive, tip_angle
            joint = carrier + carrier_shift + tip_rot @ (source - carrier)
            pose = solve(joint)
            if pose is None:
                break
            actual = pose["offset"]
            cap_tilt = tip_angle
            positions.append(actual)
            bodies = []
            for p, g in zip(region, groups):
                if g == "driven arm":
                    b = placed(p, turn(np.radians(drive)), pivot, np.zeros(3))
                elif g == "sensing beam":
                    b = placed(p, tip_rot, carrier, carrier_shift)
                elif g == "floating arm":
                    b = placed(p, float_rot, pivot, np.zeros(3))
                elif g == "reverse lever":
                    b = placed(p, turn(pose["rocker"]), fixed, np.zeros(3))
                elif g == "first rod":
                    b = placed(p, turn(pose["input_angle"]), source, joint - source)
                elif g == "second rod":
                    b = placed(p, turn(pose["output_angle"]), out, pose["output_shift"])
                elif g in ("output", "data tray"):
                    b = p.body((0, 0, actual))
                else:
                    b = p.body()
                bodies.append(b)
            for i, j in colliding_pairs(bodies):
                aa, bb = groups[i], groups[j]
                if (
                    aa == bb
                    or (aa == "frame" and bb == "driven arm")
                    or (aa == "driven arm" and bb == "frame")
                ):
                    continue
                key = " / ".join((region[i].role, region[j].role))
                faults.setdefault(
                    key,
                    {
                        "at_drive_deg": round(float(drive), 3),
                        "parts": [region[i].i, region[j].i],
                    },
                )
        feet = {}
        if len(positions) == 51:
            for side in ("front", "rear"):
                fingers = [
                    by[f"reader.{side}.{role}"] for role in ("finger", "toe_pin")
                ]
                active = [
                    collision_object(placed(p, tip_rot, carrier, carrier_shift))
                    for p in fingers
                ]
                pad = collision_object(by[f"reader.datum.{side}"].body())
                ends = [collision_object(q) for q in pegs]
                feet[side] = {
                    "to_peg_mesh_ldu": round(
                        min(surface_gap(a, b) for a in active for b in ends), 3
                    ),
                    "to_datum_mesh_ldu": round(
                        min(surface_gap(a, pad) for a in active), 3
                    ),
                }
        compression = None
        if len(positions) == 51:
            loaded_lower = pivot + float_rot @ (spring_eyes[1] - pivot)
            loaded_upper = pivot + turn(np.radians(drive)) @ (spring_eyes[0] - pivot)
            compression = round(
                float(spring_length - np.linalg.norm(loaded_lower - loaded_upper)), 3
            )
        measurements[symbol] = {
            "posed_samples": len(positions),
            "crest_feeler_clearance": feet,
            "crest_shock_compression_ldu": compression,
            "carrier_angle_at_crest_deg": round(float(passive), 3),
            "expected_samples": 51,
            "output_z_ldu": round(actual, 3) if actual is not None else None,
            "requested_z_ldu": targets[symbol],
            "error_ldu": round(actual - targets[symbol], 3)
            if actual is not None
            else None,
            "differential_tilt_deg": cap_tilt,
            "interferences": faults,
        }
    return {
        "scope": "Across the measured cam rise, seat the neutral carrier against both feelers. For b/1 find the smallest free differential tilt that avoids both the peg and the two fixed datum stops. Shorten the spring when the two rests prevent further descent. Close the first rod, fixed reversing lever and second rod onto the guided output axle. Move the state-A data tray with that axle. Test against the stationary frame in the linkage envelope. The elevator and the deforming spring body are excluded; force, detents and feedback remain unmeasured.",
        "symbols": measurements,
    }


def reader_transfer(parts, roles, cams):
    """Force the carrier to the sampled cam peak; sweep both actual toes around its pivot."""
    items = {p.role: p for p in parts}
    tape = roles["geometry"]["tape"]
    cell = tape["cells"][tape["headIndex"]]
    peg = parts[cell["peg"] - 1]
    ends = [parts[i - 1] for i in cell["tips"]]
    neutral = np.mean([parts[i - 1].pos[2] for i in cell["housings"]])
    carrier = items["reader.differential"].pos
    pivot = items["rockers.pivot_shaft"].pos
    peak = cams["reader"]["maximum_follower_angle_deg"]
    peak_rotation = Rotation.from_rotvec((np.radians(peak), 0, 0)).as_matrix()
    shift = (peak_rotation - np.eye(3)) @ (carrier - pivot)
    start = items["reader.signal_joint"].pos
    solve = signal_linkage(parts)
    toes = [items[f"reader.{side}.toe_pin"] for side in ("front", "rear")]
    by_symbol = {}
    for symbol, offset in tape["symbolOffsets"].items():
        targets = [p.body((0, 0, neutral + offset - peg.pos[2])) for p in [peg, *ends]]
        allowed = []
        for tenth in range(-250, 251):
            angle = tenth / 10
            rot = Rotation.from_rotvec((np.radians(angle), 0, 0)).as_matrix()
            posed = [
                MeshBody(
                    collider(p.number),
                    rot @ p.rot,
                    carrier + shift + rot @ (p.pos - carrier),
                )
                for p in toes
            ]
            if any(touch(toe, target) for toe in posed for target in targets):
                continue
            joint = carrier + shift + rot @ (start - carrier)
            position = solve(joint)
            if position is not None:
                allowed.append((angle, round(position["offset"], 3)))
        nearest = min(allowed, key=lambda p: abs(p[0]), default=None)
        by_symbol[symbol] = {
            "clear_poses": len(allowed),
            "clear_tilt_range_deg": [allowed[0][0], allowed[-1][0]]
            if allowed
            else None,
            "first_clear_tilt_from_level_deg": nearest[0] if nearest else None,
            "slider_z_at_first_clear_tilt_ldu": nearest[1] if nearest else None,
            "required_selector_offset_ldu": roles["geometry"]["selector"][
                "symbolOffsetsZ"
            ][symbol],
        }
    return {
        "assumption": "Lock the spring at its free length as a rigid-link control and hold the reader follower at its sampled cam crest. The transverse beam can tip in either direction. The two rigid rods and the reversing lever use their measured pivot spacing, while the output axle stays at its measured height. Only toe-to-peg interference is tested.",
        "peak_follower_angle_deg": peak,
        "carrier_shift_ldu": shift.round(3).tolist(),
        "sweep_per_symbol": {
            "tilt_min_deg": -25,
            "tilt_max_deg": 25,
            "step_deg": 0.1,
            "poses": 501,
        },
        "positions": by_symbol,
    }


def catch_probes(parts):
    """Find the first thing both lowered catch teeth can hit in each direction."""
    tooth_parts = [
        p for p in parts if p.role in ("mover.catch_tooth", "mover.catch_tip")
    ]
    x = np.mean([p.pos[0] for p in tooth_parts])
    neighbors = [
        p for p in parts if p.role.startswith("tape.cell.") and abs(p.pos[0] - x) < 140
    ]
    tape_meshes = [p.body() for p in neighbors]
    result = {}
    for sign in (-1, 1):
        first = None
        for step in np.arange(0, 60.1, 0.5):
            teeth = [p.body((sign * step, 0, 0)) for p in tooth_parts]
            n = len(teeth)
            pairs = [
                (i, j - n)
                for i, j in colliding_pairs(teeth + tape_meshes)
                if i < n <= j
            ]
            if pairs:
                first = {
                    "distance_ldu": float(step),
                    "pairs": [[tooth_parts[i].i, neighbors[j].i] for i, j in pairs],
                    "tape_parts": sorted({neighbors[j].role for _, j in pairs}),
                }
                break
        result["negative_x" if sign < 0 else "positive_x"] = first
    return {
        "assumption": "Hold the tape at the delivered pose. Translate the lowered catch along its guide. These are onsets of contact relative to park; release, detenting, and transport under load are untested.",
        "step_ldu": 0.5,
        "first_tape_contact": result,
    }


def bevel_mesh(parts):
    """Measure paired 12-tooth bevels and the same geometry under two timing faults."""
    items = {p.role: p for p in parts}
    drive, out = items["mover.input_bevel"], items["mover.output_bevel"]
    observations = {}
    for name, ratio, phase in (
        ("aligned", 1, 0),
        ("held_output", 0, 0),
        ("half_tooth_error", 1, 15),
    ):
        clashes, gaps = 0, []
        for angle in range(0, 361, 2):
            a = drive.swung(drive.pos, (1, 0, 0), angle)
            b = out.swung(out.pos, (0, 0, 1), ratio * angle + phase)
            clashes += touch(a, b)
            if name == "aligned":
                gaps.append(surface_gap(collision_object(a), collision_object(b)))
        observations[name] = {"samples": 181, "collisions": clashes}
        if gaps:
            observations[name]["surface_clearance_ldu"] = [
                round(min(gaps), 3),
                round(max(gaps), 3),
            ]
    return {
        "input_part": drive.i,
        "output_part": out.i,
        "matched_world_axes": ["+X", "+Z"],
        "step_deg": 2,
        "tests": observations,
    }


def hinge_geometry(parts, roles):
    """Check all clip/bar axes, then fold an adjacent pair of cells from straight."""
    cells = roles["geometry"]["tape"]["cells"]
    axes = []
    joints = []
    for left, right in zip(cells, cells[1:]):
        bar, clip = parts[left["bar"] - 1], parts[right["clip"] - 1]
        clips = clip.points("clip")
        assert len(clips) == 2
        center = np.mean([p for p, _ in clips], axis=0)
        point, direction = min(
            bar.points("bar"), key=lambda entry: np.linalg.norm(entry[0] - center)
        )
        joints.append(point)
        axes.append(
            {
                "center_gap_ldu": round(float(np.linalg.norm(point - center)), 3),
                "absolute_axis_cosine": round(
                    min(abs(direction @ ax) for _, ax in clips), 5
                ),
            }
        )
    idx = next(
        i
        for i in range(len(cells) - 1)
        if cells[i]["angle"] == cells[i + 1]["angle"] == 0
    )
    pivot = joints[idx]
    fixed = [p.body() for p in parts if p.role.startswith(f"tape.cell.{idx}.")]
    following = [p for p in parts if p.role.startswith(f"tape.cell.{idx + 1}.")]
    axis = max(
        parts[cells[idx]["bar"] - 1].points("bar"), key=lambda pair: abs(pair[1][2])
    )[1]
    overlaps = []
    for angle in range(-90, 91, 5):
        moving = [p.swung(pivot, axis, angle) for p in following]
        if any(i < len(fixed) <= j for i, j in colliding_pairs(fixed + moving)):
            overlaps.append(angle)
    return {
        "joints": len(axes),
        "maximum_clip_bar_center_gap_ldu": max(q["center_gap_ldu"] for q in axes),
        "minimum_axis_alignment_cosine": min(q["absolute_axis_cosine"] for q in axes),
        "fold_probe": {
            "fixed_cell": idx,
            "moving_cell": idx + 1,
            "range_deg": [-90, 90],
            "step_deg": 5,
            "clashing_angles_deg": overlaps,
        },
    }


def mover_sweep(parts):
    """Close the slider–crank loop at each angle and sweep its links past the actual frame."""
    items = {p.role: p for p in parts}
    disk, pin = items["mover.shifter_disk"], items["mover.crank_pin"]
    slider = items["mover.catch_pivot"]
    gear = items["mover.input_bevel"]
    crank_roles = {
        "mover.shifter_disk",
        "mover.crank_pin",
        "mover.secondary_axle",
        "mover.output_bevel",
    }
    slider_roles = {
        "mover.catch_pivot",
        "mover.catch_arm",
        "mover.shifter_bushing",
        "mover.shifter_plate",
        "mover.shifter_packing",
        "mover.shifter_spacer",
        "mover.catch_bridge",
        "mover.catch_tooth",
        "mover.catch_tip",
    }
    rod_length = np.linalg.norm((pin.pos - slider.pos)[:2])
    rest_angle = np.arctan2(pin.pos[1] - slider.pos[1], pin.pos[0] - slider.pos[0])
    groups = {}
    region = []
    for p in parts:
        if p.role.startswith("tape.cell."):
            continue
        body = p.body()
        center = body.translation + body.rotation @ (
            (body.collider.hi + body.collider.lo) / 2
        )
        half_size = abs(body.rotation) @ ((body.collider.hi - body.collider.lo) / 2)
        if any(center + half_size < [200, -220, -220]) or any(
            center - half_size > [565, -90, 130]
        ):
            continue
        region.append(p)
        if p.role in crank_roles:
            groups[p.i] = "output shaft"
        elif p.role in slider_roles:
            groups[p.i] = "slider"
        elif p.role == "mover.connecting_rod":
            groups[p.i] = "rod"
        elif (
            p.role == "mover.input_bevel"
            or p.role in ("drive.main_axle", "drive.axle_coupling")
            or p.role.startswith("drive.cam.")
        ):
            groups[p.i] = "input shaft"
        else:
            groups[p.i] = "frame"
    faults = {}
    positions = []
    for degrees in range(0, 361, 2):
        moving_pin = pin.swung(disk.pos, (0, 0, 1), degrees).translation
        dy = moving_pin[1] - slider.pos[1]
        x = moving_pin[0] - np.sqrt(rod_length**2 - dy**2)
        positions.append(x)
        slider_shift = np.array((x - slider.pos[0], 0, 0))
        angle = np.arctan2(dy, moving_pin[0] - x) - rest_angle
        rod_rot = Rotation.from_rotvec((0, 0, angle)).as_matrix()
        poses = []
        for p in region:
            group = groups[p.i]
            if group == "input shaft":
                b = p.swung(gear.pos, (1, 0, 0), degrees)
            elif group == "output shaft":
                b = p.swung(disk.pos, (0, 0, 1), degrees)
            elif group == "slider":
                b = p.body(slider_shift)
            elif group == "rod":
                b = MeshBody(
                    collider(p.number),
                    rod_rot @ p.rot,
                    slider.pos + slider_shift + rod_rot @ (p.pos - slider.pos),
                )
            else:
                b = p.body()
            poses.append(b)
        for i, j in colliding_pairs(poses):
            p, q = region[i], region[j]
            gp, gq = groups[p.i], groups[q.i]
            if gp == gq or set((gp, gq)) == {"frame", "input shaft"}:
                # Cam/follower actuation is measured separately, with its rocker free.
                continue
            key = " / ".join(sorted((p.role, q.role)))
            fault = faults.setdefault(
                key,
                {
                    "first_deg": degrees,
                    "overlap_pose_degrees": set(),
                    "part_pairs": set(),
                },
            )
            fault["overlap_pose_degrees"].add(degrees)
            fault["part_pairs"].add((p.i, q.i))
    for fault in faults.values():
        fault["affected_poses"] = len(fault.pop("overlap_pose_degrees"))
        fault["part_pairs"] = sorted(fault["part_pairs"])
    return {
        "assumption": "Co-rotate the bevel gears at 1:1. Constrain the catch pivot to the horizontal line through its rest position. Preserve the connecting rod pivot spacing. Check the crank, rod and carriage against each other and the occupied stationary frame. Tape and cam/follower engagements are tested separately.",
        "angle_step_deg": 2,
        "samples": len(positions),
        "parts_in_region": len(region),
        "rod_pivot_spacing_ldu": round(float(rod_length), 3),
        "slider_x_range_ldu": [round(min(positions), 3), round(max(positions), 3)],
        "sampled_stroke_ldu": round(max(positions) - min(positions), 3),
        "interferences": faults,
    }


def pulley_path(cells, anchor, travel, chord):
    # Fit the actual displayed left and right polygon segment by their top joints and turning angle.
    flat = [i for i, c in enumerate(cells) if c["angle"] == 0]
    left = cells[flat[0]]["hingeAxes"][0][0]
    right = cells[flat[-1]]["hingeAxes"][1][0]
    y = cells[anchor]["hingeAxes"][0][1]
    nominal = abs(cells[flat[-1] + 2]["angle"] - cells[flat[-1] + 1]["angle"])
    radius = chord / (2 * np.sin(np.radians(nominal) / 2))

    def point(s):
        sign = -1 if s < left else 1
        if left <= s <= right:
            return np.array((s, y))
        edge = left if sign < 0 else right
        beyond = abs(s - edge)
        t = min(np.pi, beyond / radius)
        return np.array(
            (
                edge + sign * (radius * np.sin(t) - max(0, beyond - np.pi * radius)),
                y + radius * (1 - np.cos(t)),
            )
        )

    def advance(s, sign):
        origin = point(s)
        lo, hi = chord, 1.2 * chord
        for _ in range(30):
            mid = (lo + hi) / 2
            if np.linalg.norm(point(s + sign * mid) - origin) < chord:
                lo = mid
            else:
                hi = mid
        return s + sign * (lo + hi) / 2

    n = len(cells)
    s = [0.0] * (n + 1)
    whole = int(np.floor(travel))
    active = anchor + whole
    s[active] = cells[anchor]["hingeAxes"][0][0] - (travel - whole) * chord
    for i in range(active, n):
        s[i + 1] = advance(s[i], 1)
    for i in range(active, 0, -1):
        s[i - 1] = advance(s[i], -1)
    joints = np.array([point(v) for v in s])
    directions = joints[1:] - joints[:-1]
    angles = np.degrees(np.arctan2(directions[:, 1], directions[:, 0]))
    centers = np.vstack(
        (((joints[:-1] + joints[1:]) / 2).T, np.full(n, cells[anchor]["center"][2]))
    ).T
    return angles, centers


def decoded_run(board, tape):
    head = tape["initial_head"]
    symbols = list(tape["decoded_initial_tape"])
    offsets = tape["lane_offsets_ldu"]
    state = "A"
    moves = []
    trace = []
    for _ in range(100):
        row = state + symbols[head]
        pins = board["decoded_pins"][row]
        selected = [p for p in pins if p in offsets]
        if selected:
            symbols[head] = selected[0]
        step = -1 if "reverse" in pins else 1
        next_head = head + step
        if not 0 <= next_head < len(symbols):
            break
        moves.append((head, next_head, symbols.copy()))
        next_states = [p for p in pins if p in "ABC"]
        trace.append(
            {
                "row": row,
                "head": head,
                "next_head": next_head,
                "write": selected[0] if selected else "=",
                "next_state": next_states[0] if next_states else None,
                "tape": "".join(symbols),
            }
        )
        if not next_states or (state == "C" and next_states[0] == "A"):
            break
        head, state = next_head, next_states[0]
    return moves, trace


def tape_run(parts, roles, board, tape, cams, head_path=None):
    """Move the articulated tape through each row of the featured calculation.

    Fit the two circular guide arcs to the displayed hinge vertices. Propagate each
    new hinge at a rigid pitch from its predecessor, including around the return bend.
    """
    geo = roles["geometry"]["tape"]
    cells = geo["cells"]
    original = list(tape["decoded_initial_tape"])
    offsets = geo["symbolOffsets"]
    if head_path is None:
        moves, trace = decoded_run(board, tape)
    else:
        moves = [(a, b, original) for a, b in zip(head_path, head_path[1:])]
        trace = []
    by = {p.role: p for p in parts}
    carrier = by["reader.differential"].pos
    rocker = by["rockers.pivot_shaft"].pos
    trough = cams["reader"]["minimum_follower_angle_deg"]
    raise_reader = (
        Rotation.from_rotvec((np.radians(trough), 0, 0)).as_matrix() - np.eye(3)
    ) @ (carrier - rocker)
    chain = [p for p in parts if p.role.startswith("tape.cell.")]
    segment = [int(p.role.split(".")[2]) for p in chain]
    stationary = []
    surrounding = []
    for p in parts:
        if p.role.startswith(("tape.cell.", "mover.catch_")):
            continue
        b = p.body()
        center = b.translation + b.rotation @ ((b.collider.hi + b.collider.lo) / 2)
        reach = abs(b.rotation) @ ((b.collider.hi - b.collider.lo) / 2)
        if np.any(center + reach < [-555, -180, -220]) or np.any(
            center - reach > [560, 380, -45]
        ):
            continue
        stationary.append(p)
        shift = (
            raise_reader
            if p.role.startswith(
                (
                    "reader.front.",
                    "reader.rear.",
                    "reader.differential",
                    "reader.transmission_axle",
                )
            )
            else (0, 0, 0)
        )
        surrounding.append(p.body(shift))
    floor_y = max(
        p.body().translation[1]
        + (p.rot @ ((p.body().collider.hi + p.body().collider.lo) / 2))[1]
        + (abs(p.rot) @ ((p.body().collider.hi - p.body().collider.lo) / 2))[1]
        for p in parts
        if p.role == "table.leg"
    )
    centers = np.array([q["center"] for q in cells])
    angles = np.array([q["angle"] for q in cells])
    anchor = geo["headIndex"]
    initial_inverse = Rotation.from_euler(
        "z", -angles[:, None], degrees=True
    ).as_matrix()
    drum_parts = [parts[q["tyre"] - 1] for q in geo["drums"]]
    drum_shapes = [collision_object(p.body()) for p in drum_parts]
    gaps = {p.i: [] for p in drum_parts}
    seen_travel = set()
    obstructed_positions = set()
    bottom = -float("inf")
    clashes = {}
    samples = 0
    for cycle, (frm, to, values) in enumerate(moves, 1):
        for fraction in np.linspace(0, 1, 9):
            travel = frm - anchor + fraction * (to - frm)
            tilt, mids = pulley_path(cells, anchor, travel, geo["pitch"])
            orientation = Rotation.from_euler(
                "z", tilt[:, None], degrees=True
            ).as_matrix()
            poses = []
            for p, i in zip(chain, segment):
                rotate = orientation[i] @ initial_inverse[i]
                delta_z = (
                    offsets[values[i]] - offsets[original[i]]
                    if p.role.endswith((".peg", ".tip"))
                    else 0
                )
                b = MeshBody(
                    collider(p.number),
                    rotate @ p.rot,
                    mids[i] + rotate @ (p.pos - centers[i]) + [0, 0, delta_z],
                )
                poses.append(b)
                world_center = b.translation + b.rotation @ (
                    (b.collider.hi + b.collider.lo) / 2
                )
                half_size = abs(b.rotation) @ ((b.collider.hi - b.collider.lo) / 2)
                bottom = max(bottom, float(world_center[1] + half_size[1]))
            if travel not in seen_travel:
                seen_travel.add(travel)
                for drum, shape in zip(drum_parts, drum_shapes):
                    close = [
                        pose
                        for p, i, pose in zip(chain, segment, poses)
                        if p.role.endswith((".hinge_bar", ".hinge_clip"))
                        and np.linalg.norm(mids[i, :2] - drum.pos[:2]) < 108
                    ]
                    if close:
                        gaps[drum.i].append(
                            min(
                                surface_gap(collision_object(pose), shape)
                                for pose in close
                            )
                        )
            n = len(poses)
            for i, j in colliding_pairs(poses + surrounding):
                if i >= n or (j < n and segment[i] == segment[j]):
                    continue
                other = chain[j] if j < n else stationary[j - n]
                obstructed_positions.add(float(frm + fraction * (to - frm)))
                pair = f"{chain[i].i} / {other.i}"
                clashes.setdefault(
                    pair,
                    {
                        "turn": cycle,
                        "fraction": float(fraction),
                        "roles": [chain[i].role, other.role],
                    },
                )
            samples += 1
    return {
        "scope": "Use the decoded physical board for each turn. After the prescribed write, move all 21 cells on the measured straight sections and circular returns, with clip/bar joints coincident at every fraction. Lift the reader to its measured cam trough and remove the catch from the tape path during this clearance test. The test prescribes the tape position and does not measure feeding force.",
        "turns": len(moves),
        "samples": samples,
        "poses_per_turn": 9,
        "reader_raised_deg": trough,
        "head_indices": [moves[0][0]] + [b for _, b, _ in moves] if moves else [],
        "final_tape": trace[-1]["tape"] if trace else tape["decoded_initial_tape"],
        "frame_parts_in_envelope": len(stationary),
        "interferences": clashes,
        "obstructed_head_positions": sorted(obstructed_positions),
        "lowest_tape_y_ldu": round(bottom, 3),
        "feet_y_ldu": round(float(floor_y), 3),
        "nearest_hinge_to_tyre_mesh_ldu": {
            p.i: {
                "part": p.number,
                "poses": len(gaps[p.i]),
                "minimum": round(min(gaps[p.i]), 3),
                "maximum": round(max(gaps[p.i]), 3),
            }
            for p in drum_parts
            if gaps[p.i]
        },
        "clearance_below_feet_mm": round(max(0, bottom - floor_y) * 0.4, 2),
        "tape_to_flat_floor_clearance_mm": round(float(floor_y - bottom) * 0.4, 2),
    }


def full_strip(parts, roles, board, tape, cams):
    head = tape["initial_head"]
    cells = tape["cells"]
    route = (
        list(range(head, cells))
        + list(range(cells - 2, -1, -1))
        + list(range(1, head + 1))
    )
    measured = tape_run(parts, roles, board, tape, cams, route)
    return {
        "scope": "Translate the delivered tape from its start to the last cell, back to the first, then home. All pegs retain their initial positions. The prescribed path uses the same guides and parked head as the increment clearance check.",
        "cells": cells,
        "turns": measured["turns"],
        "samples": measured["samples"],
        "obstructed_head_positions": measured["obstructed_head_positions"],
        "interferences": measured["interferences"],
        "tape_to_flat_floor_clearance_mm": measured["tape_to_flat_floor_clearance_mm"],
    }


def manual_writes(parts, roles, cams):
    """Drive either axial plunger by hand through every permitted source/target pair."""
    tape = roles["geometry"]["tape"]
    entry = tape["cells"][tape["headIndex"]]
    items = {p.role: p for p in parts}
    peg = parts[entry["peg"] - 1]
    peg_parts = [peg] + [parts[i - 1] for i in entry["tips"]]
    housings = [parts[i - 1] for i in entry["housings"]]
    neutral = np.mean([p.pos[2] for p in housings])
    offsets = tape["symbolOffsets"]
    plungers = {
        side: items["writer." + side + ".plunger"] for side in ("front", "rear")
    }
    reader_lift = (
        Rotation.from_rotvec(
            (np.radians(cams["reader"]["minimum_follower_angle_deg"]), 0, 0)
        ).as_matrix()
        - np.eye(3)
    ) @ (items["reader.differential"].pos - items["rockers.pivot_shaft"].pos)
    moving_ids = {q.i for q in [*peg_parts, *plungers.values()]}
    nears = []
    for p in parts:
        if p.i in moving_ids:
            continue
        b = p.body()
        center = b.translation + b.rotation @ ((b.collider.hi + b.collider.lo) / 2)
        reach = abs(b.rotation) @ ((b.collider.hi - b.collider.lo) / 2)
        if np.any(center + reach < [106, -123, -312]) or np.any(
            center - reach > [134, -87, 60]
        ):
            continue
        dy = (
            reader_lift
            if p.role.startswith(("reader.front.", "reader.rear."))
            else (0, 0, 0)
        )
        nears.append((p, p.body(dy)))
    results = {}
    for src, z0 in offsets.items():
        for dst, z1 in offsets.items():
            dz = z1 - z0
            side = "front" if dz >= 0 else "rear"
            sign = 1 if side == "front" else -1
            pusher = plungers[side]
            opposing = plungers["rear" if side == "front" else "front"]
            at_start = np.array((0, 0, neutral + z0 - peg.pos[2]))
            start_meshes = [p.body(at_start) for p in peg_parts]
            first = 0.0
            if dz:
                hi = next(
                    float(v)
                    for v in np.arange(0, 125.1, 0.5)
                    if any(
                        touch(pusher.body((0, 0, sign * v)), b) for b in start_meshes
                    )
                )
                lo = max(0, hi - 0.5)
                for _ in range(10):
                    mid = (lo + hi) / 2
                    if any(
                        touch(pusher.body((0, 0, sign * mid)), b) for b in start_meshes
                    ):
                        hi = mid
                    else:
                        lo = mid
                # Stay immediately outside the contact surface for the clearance test.
                first = lo
            end = first + abs(dz)
            defects = {}
            for distance in np.linspace(0, end, max(1, int(np.ceil(end)) + 1)):
                pusher_pose = pusher.body((0, 0, sign * distance))
                symbol_pose = np.array((0, 0, sign * max(0, distance - first)))
                moving = [p.body(at_start + symbol_pose) for p in peg_parts]
                group = [pusher_pose, *moving, opposing.body(), *(b for _, b in nears)]
                group_parts = [pusher, *peg_parts, opposing, *(p for p, _ in nears)]
                for a, b in colliding_pairs(group):
                    # The peg and its two keyed collars are a single sliding assembly.
                    if a > len(moving) or (
                        1 <= a <= len(moving) and 1 <= b <= len(moving)
                    ):
                        continue
                    key = f"{group_parts[a].i} / {group_parts[b].i}"
                    defects.setdefault(key, round(float(distance), 3))
            results[src + "→" + dst] = {
                "plunger": side if dz else None,
                "take_up_ldu": round(first, 3),
                "commanded_stroke_ldu": round(end, 3),
                "peg_travel_ldu": dz,
                "interferences": defects,
            }
    return {
        "scope": "Externally push the required rod, then translate the peg and collars with the rod after first mesh contact. The other rod remains retracted and the reader lifted. The commanded travel tests carrier/collar clearance for all three locations; force, retention and automatic channel selection are untested.",
        "cases": results,
        "clear_cases": sum(not row["interferences"] for row in results.values()),
    }


def compliant_reader(parts, roles, cams, readout):
    """Compute the telescoping link's required length when both neutral feelers stop."""
    items = {p.role: p for p in parts}
    spring = items["reader.relief_spring"]
    eyes = sorted((pt for pt, _ in spring.points("pin_hole")), key=lambda p: p[1])
    assert len(eyes) == 2
    upper, lower = eyes
    pivot = items["rockers.pivot_shaft"].pos
    read_zero = readout["peg_contacts_by_follower_angle_deg"]["0"]
    if None in read_zero.values():
        return {"neutral_contacts_both_feelers": False, "spring_part": spring.number}
    neutral_stop = min(read_zero.values())
    rigid_length = np.linalg.norm(lower - upper)
    peak = cams["reader"]["maximum_follower_angle_deg"]

    def around(point, angle):
        r = Rotation.from_rotvec((np.radians(angle), 0, 0)).as_matrix()
        return pivot + r @ (point - pivot)

    required = []
    for angle in np.linspace(0, peak, 101):
        # The floating arm follows until the neutral peg prevents further descent.
        a = around(upper, angle)
        b = around(lower, min(angle, neutral_stop))
        required.append(float(np.linalg.norm(b - a)))
    return {
        "scope": "Use the coordinates of the two real shock eye sockets. At neutral, cap the passive carrier angle at first peg contact while the driving rocker continues to cam crest. The result is required eye compression. Spring rate, load sharing, preload and automatic data-slide indexing are unmeasured.",
        "spring_part": spring.number,
        "spring_index": spring.i,
        "rest_eye_spacing_ldu": round(float(rigid_length), 3),
        "neutral_carrier_stop_deg": neutral_stop,
        "drive_crest_deg": peak,
        "minimum_required_eye_spacing_ldu": round(min(required), 3),
        "maximum_required_compression_ldu": round(
            float(rigid_length) - min(required), 3
        ),
        "maximum_required_extension_ldu": round(max(required) - float(rigid_length), 3),
        "neutral_contacts_both_feelers": True,
    }


def command_pin(parts, cams):
    """Check which free rocker is pinned to the common keyed hub at each setting."""
    items = {p.role: p for p in parts}
    pin, hub = items["mover.command_pin"], items["mover.command_hub"]
    arms = [items["mover." + name + ".rocker"] for name in ("forward", "reverse")]
    axis = pin.points("pin")[0][1]

    def axial_extent(body):
        mid = body.translation + body.rotation @ (
            (body.collider.hi + body.collider.lo) / 2
        )
        half = abs(axis @ body.rotation) @ ((body.collider.hi - body.collider.lo) / 2)
        return mid @ axis - half, mid @ axis + half

    outcomes = {}
    for selected, arrangement in zip(("forward", "reverse"), (arms[0], arms[1])):
        # The removable pin is reinserted between this arm and the hub.
        x = (arrangement.pos[0] + hub.pos[0]) / 2
        offset = np.array((x - pin.pos[0], 0, 0))
        pin_shape = pin.body(offset)
        lo, hi = axial_extent(pin_shape)
        fits = {}
        for p in [hub, *arms]:
            hlo, hhi = axial_extent(p.body())
            overlap = max(0.0, float(min(hi, hhi) - max(lo, hlo)))
            hole_axes = [
                (point, normal)
                for point, normal in p.points("pin_hole")
                if abs(normal @ axis) > 0.999
            ]
            radial = min(
                np.linalg.norm(
                    (point - pin.pos - offset)
                    - axis * ((point - pin.pos - offset) @ axis)
                )
                for point, _ in hole_axes
            )
            fits[p.role] = {
                "axis_gap_ldu": round(float(radial), 3),
                "axial_overlap_ldu": round(overlap, 3),
                "mesh_overlap": touch(pin_shape, p.body()),
            }
        outcomes[selected] = fits
    front = np.array(cams["mover.forward"]["contact_profile_deg"])
    rear = np.array(cams["mover.reverse"]["contact_profile_deg"])
    errors = [np.max(abs(np.roll(front, i) - rear)) for i in range(len(front))]
    return {
        "scope": "Reinsert the physical command pin from the selected side with the machine stationary. Its offset from the common shaft couples exactly one rocker to the keyed hub. The test covers selection and phase; it does not connect the hub to the catch lifter.",
        "pin_index": pin.i,
        "keyed_hub_index": hub.i,
        "positions": outcomes,
        "matched_follower_phase_deg": int(np.argmin(errors))
        * cams["mover.forward"]["shaft_angle_step_deg"],
        "maximum_error_after_phase_shift_deg": float(min(errors)),
    }


def mover_geometry(parts, tape):
    byrole = {p.role: p for p in parts}
    disk = byrole["mover.shifter_disk"]
    pin = byrole["mover.crank_pin"]
    rod = byrole["mover.connecting_rod"]
    catch = byrole["mover.catch_pivot"]
    shaft = disk.rot[:, 2]
    delta = pin.pos - disk.pos
    radius = np.linalg.norm(delta - shaft * (delta @ shaft))
    pitch = tape["indexed_center_spacing_ldu"][0]
    # Test that the exact ends of the modelled rod meet the two actual pins.
    hole_points = [a for a, _ in rod.points("pin_hole")]
    gaps = {}
    for name, part in [("crank_pin", pin), ("catch_pivot", catch)]:
        cap = part.points("pin")
        gaps[name] = round(
            min(np.linalg.norm(pt - p) for pt in hole_points for p, _ in cap), 3
        )
    return dict(
        crank_radius_ldu=round(float(radius), 3),
        projected_full_stroke_ldu=round(float(2 * radius), 3),
        tape_pitch_ldu=pitch,
        matches_one_pitch=bool(abs(2 * radius - pitch) < 0.1),
        nearest_rod_hole_to_pin_connector_ldu=gaps,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    project = Path(__file__).resolve().parent
    parser.add_argument("model", nargs="?", type=Path, default=project / "model.ldr")
    parser.add_argument("--roles", type=Path, default=project / "roles.json")
    parser.add_argument("--programs", type=Path, default=project / "programs.json")
    parser.add_argument("--out", type=Path)
    parser.add_argument(
        "--board-only",
        action="store_true",
        help="Decode the physical pins, read the initial tape and replay this finite preset",
    )
    args = parser.parse_args()
    roles = json.loads(args.roles.read_text())
    programs = json.loads(args.programs.read_text())
    parts = read(args.model, roles)
    board, beams, pins, spots = board_geometry(parts, programs, roles["preset"])
    tape = read_write(parts, roles, programs)
    if args.board_only:
        _, trace = decoded_run(board, tape)
        report = {
            "model_sha256": roles["ldrawSha256"],
            "preset": roles["preset"],
            "pieces": len(parts),
            "board": board,
            "tape_matches_preset": tape["matches_preset"],
            "initial_tape": tape["decoded_initial_tape"],
            "turns": len(trace),
            "trace": trace,
        }
        encoded = json.dumps(report, indent=2) + "\n"
        if args.out:
            args.out.write_text(encoded)
        else:
            print(encoded, end="")
        if board["program_mismatches"] or not tape["matches_preset"]:
            raise SystemExit(1)
        return
    cams = cam_followers(parts)
    readout = coupled_reader(parts, roles, cams)
    report = dict(
        cam_followers=cams,
        compliant_reader=compliant_reader(parts, roles, cams, readout),
        indexed_reader=indexed_reader(parts, roles, cams, readout),
        bevel_mesh=bevel_mesh(parts),
        tape_hinges=hinge_geometry(parts, roles),
        reader_transfer=reader_transfer(parts, roles, cams),
        catch_contact=catch_probes(parts),
        reader_cam_probe=readout,
        model_sha256=roles["ldrawSha256"],
        parts=len(parts),
        board=board,
        tape=tape,
        hammers=hammer_sweep(parts, beams, pins, spots, programs),
        mover=mover_geometry(parts, tape),
        direction_setting=command_pin(parts, cams),
        mover_sweep=mover_sweep(parts),
        manual_writer=manual_writes(parts, roles, cams),
        demonstration_tape_motion=tape_run(parts, roles, board, tape, cams),
        full_strip_clearance=full_strip(parts, roles, board, tape, cams),
    )
    bevel_tests = report["bevel_mesh"]["tests"]
    hinges = report["tape_hinges"]
    report["regression_checks"] = {
        "physical_board_decodes_to_program": not board["program_mismatches"],
        "registered_hammers_distinguish_fitted_and_empty_holes": report["hammers"][
            "window_exists"
        ],
        "physical_tape_matches_input": tape["matches_preset"],
        "every_flat_cell_on_60_ldu_pitch": all(
            abs(p - 60) < 0.1 for p in tape["indexed_center_spacing_ldu"]
        ),
        "all_clip_bar_axes_align": hinges["maximum_clip_bar_center_gap_ldu"] < 0.1
        and hinges["minimum_axis_alignment_cosine"] > 0.999,
        "read_contacts_distinguish_three_symbols": report["reader_cam_probe"][
            "matches_three_symbols"
        ],
        "all_five_cam_profiles_meet_followers": all(
            c["achieved_contacts"] == c["samples"] for c in cams.values()
        ),
        "paired_bevel_rotation_clears_and_fault_controls_hit": (
            bevel_tests["aligned"]["collisions"] == 0
            and all(
                bevel_tests[key]["collisions"] > 0
                for key in ("held_output", "half_tooth_error")
            )
        ),
        "crank_throw_equals_one_cell": report["mover"]["matches_one_pitch"],
    }
    report["regression_checks"] = {
        name: bool(passed) for name, passed in report["regression_checks"].items()
    }
    result = json.dumps(report, indent=2) + "\n"
    if args.out:
        args.out.write_text(result)
    else:
        print(result)
    if not all(report["regression_checks"].values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
