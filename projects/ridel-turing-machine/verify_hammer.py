"""Sweep the common hammer return bail and the nine addressed rows on the same shaft clock."""

import argparse
import json
from functools import cache
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

from check_selector import sweep
from verify_geometry import (
    MeshBody,
    board_geometry,
    collider,
    colliding_pairs,
    read,
    touch,
)


def oriented_angle(u, v):
    return np.degrees(np.arctan2(u[0] * v[1] - u[1] * v[0], u @ v))


def crank_engagement(parts):
    by = {p.role: p for p in parts}
    pin = by["hammers.crank_pin"]
    cheeks = [
        by[name] for name in ("hammers.drive_crank_cheek", "hammers.drive_eccentric")
    ]
    rod = by["hammers.connecting_rod"]
    shafts = [p for p in parts if p.role == "drive.main_axle"]
    axis = pin.points("pin")[0][1]

    def span(p):
        b = p.body()
        ctr = b.translation + b.rotation @ ((b.collider.hi + b.collider.lo) / 2)
        half = abs(axis @ b.rotation) @ ((b.collider.hi - b.collider.lo) / 2)
        return ctr @ axis - half, ctr @ axis + half

    def overlap(a, b):
        lo, hi = span(a)
        other_lo, other_hi = span(b)
        return round(max(0.0, float(min(hi, other_hi) - max(lo, other_lo))), 3)

    def radial(v):
        return np.linalg.norm(v - (v @ axis) * axis)

    fitted = {}
    for p in [*cheeks, rod]:
        sockets = [c for c, n in p.points("pin_hole") if abs(n @ axis) > 0.999]
        fitted[p.role] = {
            "socket_axis_gap_ldu": round(
                float(min(radial(c - pin.pos) for c in sockets)), 3
            ),
            "axial_overlap_with_crank_pin_ldu": overlap(pin, p),
        }
    keyed = {}
    for cheek in cheeks:
        hole = cheek.points("axle_hole")[0][0]
        matches = [
            (overlap(cheek, shaft), shaft.i)
            for shaft in shafts
            if radial(hole - shaft.pos) < 0.1 and overlap(cheek, shaft) > 0
        ]
        keyed[cheek.role] = [
            {"shaft": i, "axial_overlap_ldu": length} for length, i in matches
        ]
    return {
        "crank_pin": pin.i,
        "pin_through_two_cheeks_and_rod": fitted,
        "keyed_shafts": keyed,
    }


def audit(model, role_path, program_path, selector=None, step=4):
    roles = json.loads(role_path.read_text())
    programs = json.loads(program_path.read_text())
    parts = read(model, roles)
    output = (
        json.loads(selector.read_text()) if selector else sweep(model, role_path, step)
    )
    assert output["ldrawSha256"] == roles["ldrawSha256"]
    by = {p.role: p for p in parts}
    cols, rows = programs["columns"], programs["rows"]
    _, _, pins, seats = board_geometry(parts, programs, roles["preset"])
    shaft = by["hammers.drive_eccentric"].pos
    ground = by["hammers.pivot"].pos
    bar = by["hammers.return_bar"]
    crank = by["hammers.crank_pin"]
    joint = by["hammers.bail_pin"]
    origin, crank_at_rest, bail_at_rest = ground[1:], crank.pos[1:], joint.pos[1:]
    link_len, rocker_len = (
        np.linalg.norm(bail_at_rest - crank_at_rest),
        np.linalg.norm(bail_at_rest - origin),
    )
    side = np.sign(oriented_angle(crank_at_rest - origin, bail_at_rest - origin))
    hammers = [by["hammers.lever." + col] for col in cols]
    lever = hammers[0]
    # One congruent probe suffices for the seven equally spaced hammer lanes.
    for h in hammers:
        assert (
            h.number == lever.number
            and np.allclose(h.rot, lever.rot)
            and np.allclose(h.pos[1:], lever.pos[1:])
        )
    ((source_row, source_col), pin) = next(iter(pins.items()))
    pin_in_seat = pin.pos - seats[source_row][cols.index(source_col)]
    for (row, col), p in pins.items():
        assert p.number == pin.number and np.allclose(p.rot, pin.rot)
        assert np.allclose(p.pos - seats[row][cols.index(col)], pin_in_seat)
    step_angle = 0.125
    deflection = np.arange(-12.0, 32 + step_angle, step_angle)
    probes = [lever.swung(ground, (1, 0, 0), -v) for v in deflection]

    @cache
    def first_pin(y):
        target_pos = np.array((lever.pos[0], y, seats[rows[0]][0][2])) + pin_in_seat
        target = MeshBody(collider(pin.number), pin.rot, target_pos)
        return next(
            (float(v) for v, p in zip(deflection, probes) if touch(p, target)), None
        )

    crank_roles = {
        "hammers.drive_eccentric",
        "hammers.drive_crank_cheek",
        "hammers.crank_pin",
        "drive.main_axle",
        "drive.axle_coupling",
    }
    rocker_roles = {
        "hammers.bail_pin",
        "hammers.bail_arm",
        "hammers.bail_hub",
        "hammers.bail_hub_pin",
        "hammers.return_arm",
        "hammers.return_hub",
        "hammers.return_hub_pin",
        "hammers.return_bar",
        "hammers.pivot",
    }
    region = []
    for p in parts:
        # Compare four-bar links with the nearby fixed support frame. The
        # contacts between the freely swinging hammers and bail are measured below.
        if p.role in crank_roles | rocker_roles or p.role == "hammers.connecting_rod":
            region.append(p)
        elif p.role in {
            "hammers.journal",
            "drive.main_journal",
            "drive.crank_journal",
        } or p.role.startswith("table."):
            b = p.body()
            ctr = b.translation + b.rotation @ ((b.collider.hi + b.collider.lo) / 2)
            extent = abs(b.rotation) @ ((b.collider.hi - b.collider.lo) / 2)
            if np.all(ctr + extent >= [-470, -360, -85]) and np.all(
                ctr - extent <= [-118, -70, 215]
            ):
                region.append(p)
    faults = {}
    rows_data = {r: {"best": None, "unintended": {}} for r in rows}
    bail_profile = []
    for degrees, wheel in zip(output["angles"], output["measuredWheelLiftLdu"]):
        crank_pin = crank.swung(shaft, (1, 0, 0), degrees).translation[1:]
        baseline = crank_pin - origin
        length = np.linalg.norm(baseline)
        u = baseline / length
        along = (rocker_len**2 - link_len**2 + length**2) / (2 * length)
        height_sq = rocker_len**2 - along**2
        if height_sq < 0:
            raise ValueError(f"Four-bar cannot close at {degrees:g} degrees")
        bail_pin = (
            origin + along * u + side * np.sqrt(height_sq) * np.array((-u[1], u[0]))
        )
        rocker_angle = oriented_angle(bail_at_rest - origin, bail_pin - origin)
        tie_angle = oriented_angle(bail_at_rest - crank_at_rest, bail_pin - crank_pin)
        tie_rot = Rotation.from_rotvec((np.radians(tie_angle), 0, 0)).as_matrix()
        poses, groups = [], []
        for p in region:
            if p.role in crank_roles:
                b, group = p.swung(shaft, (1, 0, 0), degrees), "crank"
            elif p.role in rocker_roles:
                b, group = p.swung(ground, (1, 0, 0), rocker_angle), "bail"
            elif p.role == "hammers.connecting_rod":
                b = MeshBody(
                    collider(p.number),
                    tie_rot @ p.rot,
                    np.r_[crank.pos[0], crank_pin] + tie_rot @ (p.pos - crank.pos),
                )
                group = "rod"
            else:
                b, group = p.body(), "support"
            poses.append(b)
            groups.append(group)
        for i, j in colliding_pairs(poses):
            if groups[i] != groups[j]:
                key = f"{region[i].role} / {region[j].role}"
                faults.setdefault(
                    key,
                    {"first_shaft_deg": degrees, "parts": [region[i].i, region[j].i]},
                )
        bail = bar.swung(ground, (1, 0, 0), rocker_angle)
        limit = next(
            (float(v) for v, p in zip(deflection, probes) if touch(p, bail)), None
        )
        if limit is None:
            raise ValueError(f"Return bar misses the lever at {degrees:g} degrees")
        bail_profile.append(round(limit, 3))
        for row in rows:
            stop = output["landingLiftLdu"][row]
            lift = max(wheel, stop)
            fired = {}
            for which in rows:
                # Pin angle depends only on vertical separation from the hammer.
                contact = first_pin(round(float(seats[which][0][1] - lift), 4))
                if contact is None or contact >= limit:
                    continue
                for col in cols:
                    if (which, col) in pins and (
                        col not in fired or contact < fired[col][1]
                    ):
                        fired[col] = (which, contact)
            wanted = {col for col in cols if (row, col) in pins}
            matching = {c for c, (which, _) in fired.items() if which == row}
            settled = wheel <= stop
            if settled and matching == wanted and len(fired) == len(wanted):
                clearance = round(
                    min((limit - a for _, a in fired.values()), default=0), 3
                )
                old = rows_data[row]["best"]
                if old is None or clearance > old["hammer_margin_deg"]:
                    rows_data[row]["best"] = {
                        "shaft_deg": degrees,
                        "hammer_margin_deg": clearance,
                    }
            for c, (which, _) in fired.items():
                if which != row:
                    key = f"{which} / {c}"
                    rows_data[row]["unintended"].setdefault(key, degrees)
    return {
        "model_sha256": roles["ldrawSha256"],
        "shaft_step_deg": output["angleStep"],
        "hammer_step_deg": step_angle,
        "shaft_angles_deg": output["angles"],
        "hammer_limit_from_return_bar_deg": bail_profile,
        "four_bar_poses": len(bail_profile),
        "common_crank_engagement": crank_engagement(parts),
        "grounded_frame_parts_in_envelope": len(region),
        "crank_radius_ldu": round(float(np.linalg.norm(crank_at_rest - shaft[1:])), 3),
        "rod_length_ldu": round(float(link_len), 3),
        "bail_arm_radius_ldu": round(float(rocker_len), 3),
        "four_bar_interferences": faults,
        "rows_with_all_expected_contacts_while_settled": sum(
            q["best"] is not None for q in rows_data.values()
        ),
        "rows_with_possible_off_address_contacts": sum(
            bool(q["unintended"]) for q in rows_data.values()
        ),
        "row_measurements": rows_data,
        "scope": "The shaft sets the board elevation and four-bar position on a shared clock. Each congruent hammer is allowed to fall to first contact with the return rod or a program pin. Equal sampled angles are treated as indeterminate. Inter-row grazing, operator-controlled indexing, loads, output toggles and dynamic settling require separate interpretation.",
    }


if __name__ == "__main__":
    base = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=base / "model.ldr")
    parser.add_argument("--roles", type=Path, default=base / "roles.json")
    parser.add_argument("--programs", type=Path, default=base / "programs.json")
    parser.add_argument(
        "--selector", type=Path, help="Saved selector sweep for the same exact model"
    )
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    result = audit(args.model, args.roles, args.programs, args.selector)
    data = json.dumps(result, indent=2) + "\n"
    if args.out:
        args.out.write_text(data)
    else:
        print(data)
