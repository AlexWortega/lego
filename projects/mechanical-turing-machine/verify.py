"""Sample the carriage through the actual read stop and writer collision meshes."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from dataclasses import dataclass
from functools import cache
from itertools import product
from pathlib import Path

import numpy as np
from bricklayer.geometry.collision import MeshBody, build_collider, colliding_pairs
from bricklayer.ldraw.meshes import mesh


@cache
def collider(number):
    return build_collider(mesh(number))


@dataclass(frozen=True)
class Part:
    number: str
    xyz: np.ndarray
    rotation: np.ndarray

    def body(self, dx=0.0, dz=0.0):
        return MeshBody(collider(self.number), self.rotation, self.xyz + (dx, 0, dz))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def markers(path):
    """Read physical placements; a role applies to its following Type 1 line."""
    tagged = {}
    pending = []
    current_group = None
    groups = {}
    for line_no, line in enumerate(path.read_text().splitlines(), 1):
        fields = line.split()
        if fields[:2] == ["0", "!TM"]:
            role = tuple(fields[2:])
            if role[:1] == ("GROUP",):
                current_group = role[1:]
            else:
                pending.append(role)
        if fields[:1] != ["1"]:
            continue
        require(
            len(fields) == 15 and fields[14].lower().endswith(".dat"),
            f"Expected a flattened part at line {line_no}",
        )
        values = np.array(fields[2:14], dtype=float)
        part = Part(fields[14][:-4], values[:3], values[3:].reshape(3, 3))
        for role in pending:
            require(role not in tagged, f"Duplicate marker {role}")
            tagged[role] = part
        if current_group:
            groups.setdefault(current_group, []).append(part)
        pending.clear()
    require(not pending, f"Marker without a part: {pending}")
    return tagged, groups


def collide(moving, static):
    return bool(colliding_pairs([moving, static]))


def bits_to_string(bits):
    return "".join(str(bit) for bit in bits)


def replay(initial, stop_bit, direction, head):
    """Run the single-state eraser on a finite tape. An edge is a distinct outcome."""
    tape = list(initial)
    trace = []
    while 0 <= head < len(tape):
        bit = tape[head]
        trace.append(
            dict(
                cell=head,
                read=bit,
                write=stop_bit,
                move=0 if bit == stop_bit else direction,
                state="HALT" if bit == stop_bit else "RUN",
            )
        )
        if bit == stop_bit:
            return dict(
                final_tape=bits_to_string(tape), head=head, status="HALT", trace=trace
            )
        tape[head] = stop_bit
        head += direction
    return dict(
        final_tape=bits_to_string(tape), head=None, status="END_OF_TAPE", trace=trace
    )


def check_logic(size, stop_bit, direction, head):
    # Independent specification: fill the maximal prefix before the first stop symbol.
    for tape in product((0, 1), repeat=size):
        indices = list(range(head, size if direction == 1 else -1, direction))
        expected_head = next((i for i in indices if tape[i] == stop_bit), None)
        expected = list(tape)
        for i in indices:
            if i == expected_head:
                break
            expected[i] = stop_bit
        result = replay(tape, stop_bit, direction, head)
        require(
            result["final_tape"] == bits_to_string(expected), "Incorrect final tape"
        )
        require(result["head"] == expected_head, "Incorrect head")
        require(
            result["status"]
            == ("HALT" if expected_head is not None else "END_OF_TAPE"),
            "Incorrect stop",
        )
    return 2**size


def slider_parts(tagged, i):
    return [
        tagged["CELL", str(i)],
        tagged["TIP", str(i), "FRONT"],
        tagged["TIP", str(i), "BACK"],
    ]


def slider_touches(parts, dx, dz, fixture):
    return any(collide(p.body(dx, dz), fixture) for p in parts)


def sweep_contact(tagged, cells, head_index, pitch, direction, step):
    """Find quasi-static writer travel by resolving *only* cam contact.

    A free slider stays put. When it touches the writer, shift it the smallest
    amount that clears the mesh, towards its other end stop. A reader contact
    blocks the drive. This is a sampled kinematic test, without force dynamics.
    """
    tip = slider_parts(tagged, head_index)
    head = tagged["HEAD",].body()
    writer = tagged["WRITE",].body()
    parked_z = cells[head_index].xyz[2]
    lanes = (-10.0, 10.0)
    samples = np.arange(0, pitch + step * 0.5, step)
    stop_contacts = {}
    for bit, z in enumerate(lanes):
        for travel in samples:
            if slider_touches(tip, -direction * travel, z - parked_z, head):
                stop_contacts[bit] = float(travel)
                break
    require(
        len(stop_contacts) == 1,
        f"Reader should block exactly one symbol: {stop_contacts}",
    )
    stop_bit, stop_distance = next(iter(stop_contacts.items()))
    require(stop_distance < pitch, "Reader does not stop the cell within one pitch")
    pass_bit = 1 - stop_bit
    target_z = lanes[stop_bit]
    source_z = lanes[pass_bit]
    stroke = abs(target_z - source_z)
    sign = math.copysign(1, target_z - source_z)
    # Moves from the initial phase to the next cell's stop. On a ...10 input,
    # this later stop is the hard deadline for completing the preceding write.
    next_stop = pitch + stop_distance
    slide_step = min(step / 2, 0.25)
    slide = 0.0
    started = None
    finished = None
    history = []
    finish_tolerance = 1.0  # Two inset meshes leave clearance at a nominal contact.
    for travel in np.arange(0, next_stop + step * 0.5, step):
        dx = -direction * travel
        if travel < stop_distance:
            require(
                not slider_touches(tip, dx, target_z - parked_z, writer),
                f"Writer acts on the halt symbol before it reaches the reader at {travel:g} LDU",
            )
        previous_frame_slide = slide
        last_slide = slide
        while slider_touches(tip, dx, source_z + sign * slide - parked_z, writer):
            slide = min(stroke, slide + slide_step)
            require(
                slide > last_slide, f"Writer jams at carriage travel {travel:g} LDU"
            )
            last_slide = slide
            if started is None:
                started = float(travel)
        require(
            slide - previous_frame_slide <= step + slide_step + 1e-8,
            f"Discontinuous transverse motion at travel {travel:g} LDU",
        )
        dz = source_z + sign * slide - parked_z
        require(
            not slider_touches(tip, dx, dz, head),
            f"Reader obstructs the passing symbol at carriage travel {travel:g} LDU",
        )
        if finished is None and slide >= stroke - finish_tolerance:
            finished = float(travel)
        history.append((float(travel), float(sign * slide)))
    require(
        finished is not None,
        f"Writer transferred {slide:g} of {stroke:g} LDU before the next cell stopped",
    )
    require(
        started is not None and finished < next_stop,
        "Writing never cleared the deadline set by the following stopping cell",
    )
    final_z = source_z + sign * slide
    require(
        any(
            slider_touches(tip, -direction * travel, final_z - parked_z, head)
            for travel in samples
        ),
        "Re-reading the written slider fails to operate the stop",
    )
    result = dict(
        stop_symbol=stop_bit,
        passing_symbol=pass_bit,
        reader_blocks_at_ldu=stop_distance,
        writer_starts_at_ldu=started,
        within_1_ldu_of_target_at=finished,
        next_cell_blocks_at_ldu=next_stop,
        write_margin_ldu=round(next_stop - finished, 4),
        initial_z_ldu=source_z,
        achieved_z_ldu=final_z,
        target_z_ldu=target_z,
        sampled_linear_interval_ldu=step,
        sampled_transverse_interval_ldu=slide_step,
    )
    return result, history


@cache
def volume_and_center(number):
    """Integrate signed tetrahedra for an equal-density estimate from the inset mesh."""
    geom = mesh(number)
    a, b, c = geom.vertices[geom.faces].transpose(1, 0, 2)
    volumes = np.einsum("ij,ij->i", a, np.cross(b, c)) / 6
    return abs(float(volumes.sum())), np.average(
        (a + b + c) / 4, axis=0, weights=volumes
    )


def runner_support(tagged, groups):
    # Pick vertices on the true underside of the carriage and the flat top of each
    # support tile. Inset the top rectangles by another LDU to omit their bevels.
    supports = [p for key, p in tagged.items() if key[0] == "SUPPORT"]
    require(
        supports and all(p.number == "4162" for p in supports),
        "Missing marked 1 x 8 runners",
    )
    tops = []
    for p in supports:
        vertices = mesh(p.number).vertices @ p.rotation.T + p.xyz
        top = vertices[vertices[:, 1] <= vertices[:, 1].min() + 0.05]
        tops.append((top[:, (0, 2)].min(0) + 1, top[:, (0, 2)].max(0) - 1))
    underside = []
    support_y = min(collider(p.number).lo[1] + p.xyz[1] for p in supports)
    for p in groups["TAPE",]:
        vertices = mesh(p.number).vertices @ p.rotation.T + p.xyz
        if abs(vertices[:, 1].max() - support_y) < 1:
            floor = vertices[vertices[:, 1] >= vertices[:, 1].max() - 0.05]
            underside.extend(floor[:, (0, 2)])
    require(
        bool(underside), "The moving carrier does not rest at the height of the runners"
    )
    return tops, np.unique(np.round(underside, 2), axis=0)


def support_margin(tops, underside, center):
    # Convex hull of actual underside vertices above the flat part of a runner.
    from scipy.spatial import ConvexHull

    points = [
        underside[((underside >= lo) & (underside <= hi)).all(axis=1)]
        for lo, hi in tops
    ]
    points = np.concatenate(points)
    if len(points) < 3:
        return None
    hull = ConvexHull(points)
    return -float(np.max(hull.equations[:, :2] @ center + hull.equations[:, 2]))


def z_rotation(degrees):
    angle = math.radians(degrees)
    c, s = math.cos(angle), math.sin(angle)
    return np.array(((c, -s, 0), (s, c, 0), (0, 0, 1)))


def tape_end(tagged, direction, pitch, remaining_cells):
    """Measure the first intersection of the travelling tab with the fixed end stop."""
    key = ("LIMIT", "HIGH" if direction == 1 else "LOW")
    tab, stop = tagged[key], tagged["ENDSTOP",]
    # Compute the earliest possible intersection from actual transformed mesh bounds.
    moving_x = (mesh(tab.number).vertices @ tab.rotation.T + tab.xyz)[:, 0]
    fixed_x = (mesh(stop.number).vertices @ stop.rotation.T + stop.xyz)[:, 0]
    first = (
        moving_x.min() - fixed_x.max()
        if direction == 1
        else fixed_x.min() - moving_x.max()
    )
    interval = 0.1
    sample = math.floor(max(0.0, first - interval) / interval) * interval
    for d in np.arange(sample, (remaining_cells + 1) * pitch, interval):
        if collide(tab.body(dx=-direction * d), stop.body()):
            distance = round(float(d), 5)
            require(
                distance >= remaining_cells * pitch,
                f"End stop blocks the tape before its last full cell at {distance:g} LDU",
            )
            return dict(
                tab=key[1], blocks_at_ldu=distance, sample_interval_ldu=interval
            )
    raise ValueError(f"Moving {key[1]} limit tab does not meet the fixed end stop")


def assembly_sweep(
    tagged,
    groups,
    bits,
    parked,
    direction,
    start_cell,
    contact,
    history,
    sample_interval,
):
    """Sweep all tagged bodies and report collisions across independently moving groups."""
    drive = tagged["DRIVE",]
    stop = contact["stop_symbol"]
    trace = replay(bits, stop, direction, start_cell)
    written = sum(1 for row in trace["trace"] if row["move"])
    if trace["status"] == "HALT":
        blocked_at = written * contact["pitch_ldu"] + contact["reader_blocks_at_ldu"]
        last = max(0, blocked_at - contact["sampled_linear_interval_ldu"])
    else:
        end = contact["end_stop"]
        last = end["blocks_at_ldu"] - end["sample_interval_ldu"]
    samples = np.unique(np.append(np.arange(0.0, last, sample_interval), last))
    terminal_rack_engaged = None
    if trace["status"] == "END_OF_TAPE":
        dx = -direction * contact["end_stop"]["blocks_at_ldu"]
        locked = MeshBody(
            collider(drive.number),
            z_rotation(22.5 - dx * 45 / 8) @ drive.rotation,
            drive.xyz,
        )
        terminal_rack_engaged = any(
            collide(locked, r.body(dx=dx))
            for r in groups["TAPE",]
            if r.number == "3743"
        )
    tx, tz = np.array(history).T
    frame = [p.body() for p in groups["FRAME",]]
    addresses = list(groups)
    problems = []
    collision_samples = 0
    tops, underside = runner_support(tagged, groups)
    volumes, weighted_centers = {}, {}
    for key, parts in groups.items():
        if key[0] not in ("TAPE", "SLIDER"):
            continue
        masses = [volume_and_center(p.number)[0] for p in parts]
        centers = [p.xyz + p.rotation @ volume_and_center(p.number)[1] for p in parts]
        volumes[key] = sum(masses)
        weighted_centers[key] = np.sum(np.array(masses)[:, None] * centers, axis=0)
    total_volume = sum(volumes.values())
    racks = [part for part in groups["TAPE",] if part.number == "3743"]
    rack_lo = min(r.xyz[0] - 40 for r in racks)
    rack_hi = max(r.xyz[0] + 40 for r in racks)
    worst_support = None
    smallest_rack_margin = float("inf")
    gear_disengaged = 0
    for travel in samples:
        dx = -direction * travel
        weighted = sum(weighted_centers.values()) + np.array(
            (dx * total_volume, 0.0, 0.0)
        )
        nominal_turn = z_rotation(-dx * 45 / 8)
        # A half-tooth phase error with the rack fixed should intersect real teeth.
        # Combined with a clear nominal motion this distinguishes meshing from a gap.
        misphased = MeshBody(
            collider(drive.number),
            z_rotation(22.5) @ nominal_turn @ drive.rotation,
            drive.xyz,
        )
        if not any(
            collide(misphased, r.body(dx=dx))
            for r in racks
            if abs(r.xyz[0] + dx - drive.xyz[0]) <= 55
        ):
            gear_disengaged += 1
        smallest_rack_margin = min(
            smallest_rack_margin,
            drive.xyz[0] - (rack_lo + dx),
            rack_hi + dx - drive.xyz[0],
        )
        bodies = frame.copy()
        roles = [("FRAME",)] * len(frame)
        for key in addresses:
            if key == ("FRAME",):
                continue
            if key == ("DRIVE",):
                # 3743 rack pitch = 8 LDU; 3647 advances one tooth per 45 degrees.
                turn = nominal_turn
                for part in groups[key]:
                    center = drive.xyz + turn @ (part.xyz - drive.xyz)
                    bodies.append(
                        MeshBody(collider(part.number), turn @ part.rotation, center)
                    )
                    roles.append(key)
                continue
            dz = 0.0
            if key[0] == "SLIDER":
                i = int(key[1])
                start = (i - start_cell) * direction * contact["pitch_ldu"]
                dz = (bits[i] - parked[i]) * 20
                if bits[i] != stop and start >= 0:
                    dz += np.interp(travel - start, tx, tz, left=0.0)
                weighted[2] += volumes[key] * dz
            bodies.extend(p.body(dx, dz) for p in groups[key])
            roles.extend([key] * len(groups[key]))
        center_xz = (weighted / total_volume)[[0, 2]]
        margin = support_margin(tops, underside + (dx, 0), center_xz)
        require(margin is not None, f"No support area at travel {travel:g} LDU")
        if worst_support is None or margin < worst_support["margin_ldu"]:
            worst_support = dict(
                margin_ldu=round(margin, 3),
                travel_ldu=float(travel),
                estimated_center_xz_ldu=np.round(center_xz, 3).tolist(),
            )
        active = [(i, j) for i, j in colliding_pairs(bodies) if roles[i] != roles[j]]
        if active:
            collision_samples += 1
            if len(problems) < 3:

                def describe(i):
                    key = roles[i]
                    group_index = sum(1 for r in roles[:i] if r == key)
                    part = groups[key][group_index]
                    return dict(
                        group=" ".join(key),
                        part=part.number,
                        initial_xyz_ldu=part.xyz.tolist(),
                    )

                problems.append(
                    dict(
                        travel_ldu=float(travel),
                        collisions=[[describe(i), describe(j)] for i, j in active[:3]],
                    )
                )
    return dict(
        samples=len(samples),
        sample_interval_ldu=sample_interval,
        tested_through_ldu=last,
        samples_with_collisions=collision_samples,
        first_collision_examples=problems,
        pinion_half_tooth_control_misses=gear_disengaged,
        pinion_engaged_at_endstop=terminal_rack_engaged,
        minimum_rack_end_reserve_ldu=round(float(smallest_rack_margin), 3),
        minimum_static_support_margin=worst_support,
    )


def verify(path, word, step, frame_step):
    tagged, groups = markers(path)
    indices = sorted(int(role[1]) for role in tagged if role[0] == "CELL")
    require(
        indices == list(range(len(indices))) and len(indices) >= 2,
        "Cell numbers must start at zero and increase without gaps",
    )
    for role in ("HEAD", "WRITE", "DRIVE"):
        require((role,) in tagged, f"Missing {role} hardware")
    cells = [tagged["CELL", str(i)] for i in indices]
    reference = cells[0]
    xs = [cell.xyz[0] for cell in cells]
    pitch = float(xs[1] - xs[0])
    require(
        pitch > 0 and np.allclose(np.diff(xs), pitch), "The tape pitch is inconsistent"
    )
    require(
        all(
            np.allclose(cell.rotation, reference.rotation)
            and np.isclose(cell.xyz[1], reference.xyz[1])
            for cell in cells
        ),
        "Cell axles do not share the same orientation and height",
    )
    parked = []
    template = slider_parts(tagged, 0)
    for i, cell in enumerate(cells):
        require(
            min(abs(cell.xyz[2] - z) for z in (-10, 10)) < 0.01,
            f"Cell {i} does not sit at either encoded position",
        )
        parked.append(int(cell.xyz[2] > 0))
        for part, original in zip(slider_parts(tagged, i), template):
            require(
                part.number == original.number
                and np.allclose(part.rotation, original.rotation)
                and np.allclose(part.xyz - cell.xyz, original.xyz - reference.xyz),
                f"Cell {i} has a displaced or different slider part",
            )
        require(("SLIDER", str(i)) in groups, f"Missing moving group for slider {i}")
    require(("TAPE",) in groups and ("FRAME",) in groups, "Missing frame or tape group")
    require(
        all(
            role in {("TAPE",), ("FRAME",), ("DRIVE",)}
            or (len(role) == 2 and role[0] == "SLIDER" and int(role[1]) in indices)
            for role in groups
        ),
        "Unexpected moving group",
    )
    start = min(indices, key=lambda i: abs(xs[i] - tagged["HEAD",].xyz[0]))
    direction = 1 if tagged["WRITE",].xyz[0] < tagged["HEAD",].xyz[0] else -1
    contact, history = sweep_contact(tagged, cells, start, pitch, direction, step)
    contact["pitch_ldu"] = pitch
    remaining = len(cells) - start if direction == 1 else start + 1
    contact["end_stop"] = tape_end(tagged, direction, pitch, remaining)
    stop_bit = contact["stop_symbol"]
    require(
        tagged["DRIVE",].number == "3647"
        and any(p.number == "3743" for p in groups["TAPE",]),
        "Expected an 8-tooth pinion and a 3743 rack for the drive motion law",
    )
    bits = parked
    if word is not None:
        require(
            len(word) == len(cells) and set(word) <= {"0", "1"},
            f"Supply exactly {len(cells)} binary digits",
        )
        bits = [int(bit) for bit in word]
    execution = replay(bits, stop_bit, direction, start)
    full = assembly_sweep(
        tagged, groups, bits, parked, direction, start, contact, history, frame_step
    )
    return dict(
        model=path.name,
        model_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        cells=len(cells),
        pitch_ldu=pitch,
        direction="R" if direction == 1 else "L",
        start_cell=start,
        initial_tape=bits_to_string(bits),
        modeled_tape=bits_to_string(parked),
        contact=contact,
        contact_path=history,
        execution=execution,
        software_inputs_checked=check_logic(len(cells), stop_bit, direction, start),
        assembly_sweep=full,
        sampled_geometry_pass=not full["samples_with_collisions"]
        and not full["pinion_half_tooth_control_misses"]
        and full["pinion_engaged_at_endstop"] is not False
        and full["minimum_static_support_margin"]["margin_ldu"] > 0,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "model", nargs="?", type=Path, default=Path(__file__).with_name("model.ldr")
    )
    parser.add_argument("--input", help="Override the initial bits, left to right")
    parser.add_argument(
        "--step",
        type=float,
        default=0.5,
        help="Reader/writer travel sample interval in LDraw units",
    )
    parser.add_argument(
        "--frame-step",
        type=float,
        default=5,
        help="Full-assembly travel sample interval in LDraw units",
    )
    parser.add_argument("--out", type=Path, help="Save JSON instead of printing it")
    args = parser.parse_args()
    if not 0.05 <= args.step <= 1 or not 0.05 <= args.frame_step <= 10:
        parser.error("Use a contact step in 0.05..1 and a frame step in 0.05..10 LDU")
    try:
        result = verify(args.model, args.input, args.step, args.frame_step)
    except (ValueError, KeyError, OSError) as exc:
        parser.exit(1, f"{args.model}: {exc}\n")
    data = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        args.out.write_text(data + "\n")
    else:
        print(data)
    return 0 if result["sampled_geometry_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
