"""Static Technic linkage diagnostics in raw LDraw units. Indices are flattened placements."""

from dataclasses import dataclass
from itertools import combinations, permutations
from functools import cached_property

import numpy as np
from bricklayer.ldraw.partdata import record
from bricklayer.ldraw.conversion import LDrawVec, LDRAW_TO_STUD, pose_to_ldraw
from .inspection import read_model

SPUR = {
    "3647": 8,
    "10928": 8,
    "4019": 16,
    "94925": 16,
    "3648": 24,
    "3648a": 24,
    "3648b": 24,
    "3649": 40,
}
BEVEL20 = {"18575", "32269"}
WORMS = {"4716", "32905"}
AXLES = set(
    "3704 32062 11214 4519 87994 17715 24316 3705 32073 3706 3707 44294 3708 3737 60485 55013 15462 32209 59426 50450 50451 87083 99008 613000 23948".split()
)
CYLINDERS = {"2850", "2850a", "2850b", "6608"}
CRANKS = {"2853", "2853a", "2853b", "2854"}
TOL = 2.0
PAR = 0.998


@dataclass(eq=False)
class Part:
    index: int
    num: str
    pos: np.ndarray
    rot: np.ndarray

    def point(self, xyz):
        return self.pos + self.rot @ xyz

    @property
    def axis(self):
        return self.rot[:, 2]

    @cached_property
    def shaft(self):
        # Ask the SDK for the centre, direction and occupied length of the cross axle.
        shape = record(self.num)
        for conn in shape.connectors:
            if conn.type.name == "axle":
                c = conn.transformed(shape.ldraw_to_element_pose.inverse)
                axis = self.rot @ (LDRAW_TO_STUD.transpose @ c.axis).array
                center = self.point(LDrawVec.from_position(c.position).array)
                return center, axis, float(c.length) * 20
        return None


def radial(delta, axis):
    return np.linalg.norm(delta - (delta @ axis) * axis)


def on_shaft(shaft, point, axis, margin=0):
    if shaft.shaft is None:
        return False
    center, direction, half = shaft.shaft
    delta = point - center
    return (
        abs(direction @ axis) >= PAR
        and radial(delta, direction) <= 1.25
        and abs(delta @ direction) + margin <= half + 0.8
    )


def bearing_points(parts, shafts):
    bearings = {s: [] for s in shafts}
    for p in parts:
        # Only through holes in a structural element qualify as free-running bearings.
        if (
            p.num in SPUR
            or p.num in CRANKS
            or p.num in CYLINDERS
            or p.num in {"2852", "62821", "6573", "73071", "65414"}
        ):
            continue
        shape = record(p.num)
        for c in shape.connectors:
            if c.type.name != "pin_hole":
                continue
            raw = c.transformed(shape.ldraw_to_element_pose.inverse)
            center = p.point(LDrawVec.from_position(raw.position).array)
            direction = p.rot @ (LDRAW_TO_STUD.transpose @ raw.axis).array
            for s in shafts:
                if on_shaft(s, center, direction, 3):
                    bearings[s].append(p.index)
    return bearings


def gears(parts, shafts):
    wheels = [
        p
        for p in parts
        if p.num in SPUR or p.num in BEVEL20 or p.num in WORMS or p.num == "6589"
    ]
    mounts = {
        p: [
            s
            for s in shafts
            if on_shaft(
                s,
                p.point([0, 0, 3.5]) if p.num == "6589" else p.pos,
                p.axis,
                1 if p.num == "6589" else 3,
            )
        ]
        for p in wheels
    }
    bearings = bearing_points(parts, shafts) if wheels else {}
    meshes = []
    for a, b in combinations([p for p in wheels if p.num in SPUR], 2):
        delta = b.pos - a.pos
        if (
            abs(a.axis @ b.axis) >= PAR
            and abs(delta @ a.axis) <= 3
            and abs(radial(delta, a.axis) - 1.25 * (SPUR[a.num] + SPUR[b.num])) <= 1
        ):
            meshes.append((a, b))
    stages = [
        (a, b) if SPUR[a.num] == 8 else (b, a)
        for a, b in meshes
        if {SPUR[a.num], SPUR[b.num]} == {8, 24}
    ]
    trains = []
    for (a, b), (c, d) in permutations(stages, 2):
        if len({a, b, c, d}) < 4 or abs((b.pos - c.pos) @ b.axis) < 17:
            continue
        for middle in set(mounts[b]) & set(mounts[c]):
            for first in mounts[a]:
                for last in mounts[d]:
                    if len({first, middle, last}) == 3:
                        trains.append(
                            dict(
                                gears=[x.index for x in (a, b, c, d)],
                                shafts=[x.index for x in (first, middle, last)],
                                supported=all(
                                    bearings[x] for x in (first, middle, last)
                                ),
                                output_turns_per_input=1 / 9,
                            )
                        )
    worm_pairs = []
    for w in (p for p in wheels if p.num in WORMS):
        for g in (p for p in wheels if p.num in SPUR):
            delta = g.pos - w.pos
            if abs(w.axis @ g.axis) > 0.04:
                continue
            # Shortest distance between the skew axes and overlap of both working faces.
            gap = abs(delta @ np.cross(w.axis, g.axis))
            if (
                abs(gap - (10 + 1.25 * SPUR[g.num])) <= 1.5
                and abs(delta @ w.axis) <= 12
                and abs(delta @ g.axis) <= 3
            ):
                worm_pairs.append(
                    dict(
                        worm=w.index,
                        wheel=g.index,
                        teeth=SPUR[g.num],
                        keyed=bool(mounts[w] and mounts[g]),
                        supported=any(bearings[s] for s in mounts[w])
                        and any(bearings[s] for s in mounts[g]),
                    )
                )
    diffs = []
    for housing in (p for p in parts if p.num in {"62821", "65414"}):
        # The two-piece carrier's file origin is on its back face (LDraw 65414c01).
        split = housing.num == "65414"
        h = (
            Part(housing.index, housing.num, housing.point([0, 0, 20]), housing.rot)
            if split
            else housing
        )
        ring_seated = not split or any(
            p.num == "65413"
            and p.axis @ h.axis >= PAR
            and np.linalg.norm(p.pos - h.point([0, 0, 20])) <= TOL
            for p in parts
        )

        def face_at(offset, direction):
            target = h.point(offset)
            axis = h.rot @ direction
            return [
                g
                for g in wheels
                if g.num == "6589"
                and np.linalg.norm(g.pos - target) <= TOL
                and g.axis @ axis >= PAR
            ]

        left = face_at([0, 0, -17], [0, 0, 1])
        right = face_at([0, 0, 17], [0, 0, -1])
        spider = face_at([0, -17, 0], [0, 1, 0])
        if split:
            for x in (-14.7224, 14.7224):
                spider += face_at([x, 8.5, 0], [-x / 17, -0.5, 0])

        def half_shafts(group, sign):
            eligible = set()
            for g in group:
                for s in mounts[g]:
                    center, axis, half = s.shaft
                    endpoints = sorted(
                        sign * ((center + i * half * axis - h.pos) @ h.axis)
                        for i in (-1, 1)
                    )
                    if endpoints[0] >= -1 and endpoints[1] >= 30:
                        eligible.add(s.index)
            return eligible

        independent = bool(half_shafts(left, -1) and half_shafts(right, 1)) and not any(
            on_shaft(s, h.pos, h.axis, 17) for s in shafts
        )
        pinions = [
            p
            for p in wheels
            if p.num in BEVEL20
            and not split
            and abs(p.axis @ h.axis) < 0.04
            and abs((p.pos - h.pos) @ h.axis) <= 2
            and radial(p.pos - h.pos, p.axis) <= 2
            and abs(np.linalg.norm(p.pos - h.pos) - 40) <= 2
        ]
        diffs.append(
            dict(
                carrier=h.index,
                housing=h.num,
                ring_seated=ring_seated,
                pinion_check_supported=not split,
                side_gears=[g.index for g in left + right],
                both_sides=bool(left and right),
                spider=[g.index for g in spider],
                independent_outputs=independent,
                input_pinions=[p.index for p in pinions if mounts[p]],
            )
        )
    return dict(
        spur_meshes=[[p.index, q.index] for p, q in meshes],
        compound_trains=trains,
        worm_pairs=worm_pairs,
        differentials=diffs,
        gears=[
            dict(
                index=p.index,
                part=p.num,
                xyz=p.pos.round(1).tolist(),
                axis=p.axis.round(3).tolist(),
                axles=[s.index for s in mounts[p]],
            )
            for p in wheels
        ],
        shafts=[
            dict(
                index=s.index,
                part=s.num,
                center=s.shaft[0].round(1).tolist(),
                axis=s.shaft[1].round(3).tolist(),
                half_length_ldu=round(s.shaft[2], 1),
            )
            for s in shafts
            if s.shaft
        ],
        shaft_bearings={s.index: sorted(set(v)) for s, v in bearings.items()},
    )


def engine(parts, shafts):
    rods = [p for p in parts if p.num == "2852"]
    pistons = [p for p in parts if p.num == "2851"]
    bores = [p for p in parts if p.num in CYLINDERS]
    webs = [p for p in parts if p.num in CRANKS]
    candidates = []
    for rod in rods:
        for piston in pistons:
            error = np.linalg.norm(rod.point([0, -40, 0]) - piston.point([0, 0.5, 0]))
            if error > TOL:
                continue
            for bore in bores:
                up = bore.rot[:, 1]
                delta = piston.pos - bore.pos
                # 6608 uses the side-hole centre as origin, 26 LDU below the older datum.
                depth = delta @ up + (26 if bore.num == "6608" else 0)
                if (
                    piston.rot[:, 1] @ up >= PAR
                    and radial(delta, up) <= 1.5
                    and -4 <= depth <= 49
                ):
                    candidates.append((error + radial(delta, up), rod, piston, bore))
    triples = []
    used = set()
    for _, r, p, c in sorted(candidates, key=lambda t: t[0]):
        if not ({r, p, c} & used):
            triples.append((r, p, c))
            used.update((r, p, c))
    best = []
    best_webs = set()
    for root in webs:
        axis = root.axis
        line = [
            w
            for w in webs
            if abs(w.axis @ axis) >= PAR and radial(w.pos - root.pos, axis) <= 1.5
        ]
        # End webs have an integral offset journal. Centre webs receive a separate axle.
        journals = []
        for w in line:
            if w.num != "2854":
                journals.append((w.point([-10, 0, 0]), w.axis, -8, 19, {w.index}))
        for s in shafts:
            if not s.shaft:
                continue
            center, direction, half = s.shaft
            if (
                abs(direction @ axis) >= PAR
                and abs(radial(center - root.pos, axis) - 10) <= 1.5
            ):
                journals.append((center, direction, -half, half, set()))
        # A journal connects only the webs whose actual off-axis ports it reaches.
        for center, direction, low, high, nodes in journals:
            for w in line:
                ports = (
                    ([-10, 0, -5], [10, 0, 5]) if w.num == "2854" else ([-10, 0, 5],)
                )
                for local in ports:
                    delta = w.point(local) - center
                    if (
                        radial(delta, direction) <= 1.5
                        and low - 1 <= delta @ direction <= high + 1
                    ):
                        nodes.add(w.index)
        connected = {root.index}
        for _ in line:
            for *_, nodes in journals:
                if connected & nodes:
                    connected |= nodes
        linked = []
        for rod, piston, bore in triples:
            if abs(rod.axis @ axis) < PAR or abs(bore.rot[:, 1] @ axis) > 0.04:
                continue
            eye = rod.point([0, 0, -5])
            if not any(
                connected & nodes
                and radial(eye - center, direction) <= 1.5
                and low - 1 <= (eye - center) @ direction <= high + 1
                for center, direction, low, high, nodes in journals
            ):
                continue
            # Solve the rod-length constraint in the slider plane through a whole turn.
            origin = root.pos + (rod.pos - root.pos) @ axis * axis
            throw = rod.pos - origin
            if abs(np.linalg.norm(throw) - 10) > 1.5:
                continue
            angles = np.linspace(0, 2 * np.pi, 73)
            pins = (
                origin
                + np.cos(angles)[:, None] * throw
                + np.sin(angles)[:, None] * np.cross(axis, throw)
            )
            along = bore.rot[:, 1]
            delta = pins - bore.pos
            longitudinal = delta @ along
            discriminant = 40**2 - np.sum(
                (delta - longitudinal[:, None] * along) ** 2, axis=1
            )
            if discriminant.min() < 0:
                continue
            roots = [longitudinal + sign * np.sqrt(discriminant) for sign in (-1, 1)]
            depth = (piston.pos - bore.pos) @ along
            travel = min(roots, key=lambda v: abs(v[0] - depth))
            normalized = travel + (26 if bore.num == "6608" else 0)
            if (
                abs(travel[0] - depth) <= 2
                and np.ptp(travel) >= 16
                and normalized.min() >= -4
                and normalized.max() <= 49
            ):
                linked.append((rod, piston, bore, float(np.ptp(travel))))
        if len(linked) > len(best):
            best = linked
            best_webs = connected.copy()
    banks = []
    for _, _, bore, _ in best:
        axis = bore.rot[:, 1]
        for group in banks:
            if group[0] @ axis >= PAR:
                group.append(axis)
                break
        else:
            banks.append([axis])
    two_banks = any(
        len(a) >= 4 and len(b) >= 4 and abs(a[0] @ b[0]) < 0.8
        for a, b in combinations(banks, 2)
    )
    return dict(
        cylinders=len(bores),
        pistons=len(pistons),
        rods=len(rods),
        crank_webs=len(webs),
        linked_webs=sorted(best_webs),
        seated_rod_piston_cylinders=len(triples),
        crank_linked_sliders=[
            dict(
                rod=r.index,
                piston=p.index,
                cylinder=c.index,
                stroke_ldu=round(stroke, 2),
            )
            for r, p, c, stroke in best
        ],
        bank_counts=sorted(map(len, banks), reverse=True),
        two_banks_of_four=two_banks,
    )


def tooth_sweep(parts, gear_data):
    """Check pitched gear pairs for tooth contact flags over one mesh period."""
    from scipy.spatial.transform import Rotation

    def pose(gear, degrees):
        turn = Rotation.from_rotvec(gear.axis * np.radians(degrees)).as_matrix()
        matrix = (turn @ gear.rot).flatten()
        fields = " ".join(f"{v:.7f}" for v in (*gear.pos, *matrix))
        return f"1 71 {fields} {gear.num}.dat"

    def flagged(driver, follower, driver_step, follower_step):
        clashes = []
        for fraction in np.linspace(0, 1, 25):
            model, _ = read_model(
                pose(driver, driver_step * fraction)
                + "\n"
                + pose(follower, follower_step * fraction)
            )
            if model.colliding_placements:
                clashes.append(round(float(driver_step * fraction), 3))
        return clashes

    by_id = {p.index: p for p in parts}
    tests = []
    for i, j in gear_data["spur_meshes"]:
        a, b = by_id[i], by_id[j]
        first = 360 / SPUR[a.num]
        second = -np.sign(a.axis @ b.axis) * 360 / SPUR[b.num]
        hits = flagged(a, b, first, second)
        tests.append(
            dict(
                pair=[i, j],
                kind="spur",
                driver_degrees=first,
                follower_degrees=float(second),
                flagged_degrees=hits,
            )
        )
    for pair in gear_data["worm_pairs"]:
        a, b = by_id[pair["worm"]], by_id[pair["wheel"]]
        # Try both helix directions; report both counts so ambiguity is visible.
        directions = {sign * 360 / pair["teeth"]: None for sign in (-1, 1)}
        for angle in directions:
            directions[angle] = flagged(a, b, 360, angle)
        angle, hits = min(directions.items(), key=lambda entry: len(entry[1]))
        tests.append(
            dict(
                pair=[a.index, b.index],
                kind="worm",
                driver_degrees=360,
                follower_degrees=angle,
                flagged_degrees=hits,
                flags_by_follower_degrees={k: len(v) for k, v in directions.items()},
            )
        )
    return dict(samples_per_pair=25, pairs=tests)


def inspect_mechanism(path, sweep=False):
    model, warnings = read_model(path.read_text(encoding="utf-8-sig"))
    return analyze_mechanism(model, warnings, sweep)


def analyze_mechanism(model, warnings, sweep=False):
    parts = []
    for i, p in enumerate(model.flattened_placements, 1):
        num = p.content.ldraw_id
        rot, pos = pose_to_ldraw(record(num).ldraw_pose(p.pose))
        parts.append(Part(i, num, pos, rot))
    shafts = [p for p in parts if p.num in AXLES]
    gear_data = gears(parts, shafts)
    if sweep:
        gear_data["tooth_sweep"] = tooth_sweep(parts, gear_data)
    return dict(
        parts=len(parts),
        warnings=warnings,
        **gear_data,
        engine=engine(parts, shafts),
    )


def compact(result):
    e = result["engine"]
    return dict(
        parts=result["parts"],
        warnings=result["warnings"],
        **({"tooth_sweep": result["tooth_sweep"]} if "tooth_sweep" in result else {}),
        gears=len(result["gears"]),
        shafts=len(result["shafts"]),
        unmounted_gears=[
            g["index"]
            for g in result["gears"]
            if not g["axles"] and g["part"] != "6589"
        ],
        spur_meshes=result["spur_meshes"],
        compound_trains=result["compound_trains"],
        worm_pairs=result["worm_pairs"],
        differentials=result["differentials"],
        engine=dict(
            cylinders=e["cylinders"],
            pistons=e["pistons"],
            rods=e["rods"],
            seated=e["seated_rod_piston_cylinders"],
            on_common_crank=len(e["crank_linked_sliders"]),
            banks=e["bank_counts"],
            stroke_ldu=[p["stroke_ldu"] for p in e["crank_linked_sliders"]],
        ),
    )
