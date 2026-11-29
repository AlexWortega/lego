"""Measure the nine-landed elevator with the actual LDraw pulley, rails and stops."""

import argparse
import json
from collections import Counter
from pathlib import Path

import numpy as np
from bricklayer.geometry.collision import colliding_pairs
from verify_geometry import read, touch

HERE = Path(__file__).resolve().parent


def sweep(model, roles_path, step):
    roles = json.loads(roles_path.read_text())
    parts = read(model, roles)
    by_index = {p.i: p for p in parts}
    geo = roles["geometry"]["selector"]
    groups = {p.i: roles["parts"][str(p.i)]["group"] for p in parts}
    pivot = np.array(geo["shaft"])
    wheel = by_index[geo["wheel"]]
    shoe = by_index[geo["shoe"]]
    followers = [p for p in parts if p.role == "selector.elevator.follower"]
    row_names = list(geo["landings"])
    angles = np.arange(0, 360 + step / 2, step)
    region = []
    for p in parts:
        b = p.body()
        ctr = b.translation + b.rotation @ ((b.collider.hi + b.collider.lo) / 2)
        reach = abs(b.rotation) @ ((b.collider.hi - b.collider.lo) / 2)
        if np.all(ctr + reach >= [-370, -630, -45]) and np.all(
            ctr - reach <= [-150, 10, 250]
        ):
            region.append(p)

    def tag(p):
        g = groups[p.i]
        if p.role in {"drive.main_axle", "drive.axle_coupling"}:
            return "selector.crank"
        if p.role == "reader.selector_input_axle":
            return "signal"
        return (
            g
            if g
            in {
                "board.moving",
                "selector.data",
                "selector.state",
                "selector.crank",
                "selector.latch",
            }
            else "fixed"
        )

    home = {p.i: tag(p) for p in region}

    wheel_track = []
    for a in angles:
        roller = wheel.swung(pivot, (1, 0, 0), a)
        h, z = -roller.translation[1], roller.translation[2]
        # The split in the runner cuts a chord through the contact circle.
        gap = max(0, min(z - 90, 110 - z))
        expected = h + np.sqrt(30**2 - gap**2) - geo["landingHeightA1"]

        def contacts(at):
            return any(touch(roller, p.body((0, -at, 0))) for p in followers)

        high = expected + 2
        low = high
        # Find first contact on descent, including the underside of hollow plates.
        while low >= expected - 20 and not contacts(low):
            low -= 0.5
        if low < expected - 20 or contacts(high):
            raise ValueError(f"Wheel misses the follower at {a:g} degrees")
        hi = low + 0.5
        for _ in range(6):
            mid = (hi + low) / 2
            if contacts(mid):
                low = mid
            else:
                hi = mid
        wheel_track.append(round(hi + 0.06, 3))

    faults = Counter()
    examples = {}
    registrations = {}
    latch_load = {}
    mem = geo["memory"]
    tongue = by_index[mem["tongue"]]
    bolt = by_index[mem["bolt"]]

    def check_pose(a, lift, dx, dz, label):
        offsets = {
            "board.moving": (0, -lift, 0),
            "selector.state": (dx, 0, 0),
            "selector.latch": (0, -max(0, lift - geo["memory"]["pickupHeight"]), 0),
            "selector.data": (dx, 0, dz),
            "signal": (0, 0, dz),
            "fixed": (0, 0, 0),
        }
        bodies = [
            p.swung(pivot, (1, 0, 0), a)
            if home[p.i] == "selector.crank"
            else p.body(offsets[home[p.i]])
            for p in region
        ]
        for i, j in colliding_pairs(bodies):
            p, q = region[i], region[j]
            if home[p.i] == home[q.i]:
                continue
            key = " / ".join(sorted((p.role, q.role)))
            faults[key] += 1
            examples.setdefault(key, [label, float(a)])

    for k, row in enumerate(row_names):
        dx = geo["stateOffsetsX"][k // 3]
        dz = geo["symbolOffsetsZ"][row[1]]
        stop = by_index[geo["landings"][row]]
        shoe_bottom = round(shoe.body().collider.hi[1]) + shoe.pos[1]
        landed = float(shoe_bottom - stop.pos[1])
        assert abs(landed - 24 * k) < 1e-5
        pushed = shoe.body((0, 1 - landed, 0))
        assert touch(pushed, stop.body((dx, 0, dz))), f"Contact shoe missed {row}"
        # The reader reaches a neighborhood of each nominal symbol. Sweep both
        # sides to include measured gain, centering error and 0.08 LDU extra.
        # At every offset the shoe must land on the intended step exclusively.
        teeth = [
            p
            for p in parts
            if p.role.startswith(("selector.stair.", "selector.landing."))
        ]
        leg = [p for p in parts if p.role == "selector.shoe"]
        for error in np.arange(-2.0, 2.01, 0.25):
            selected = (dx, 0, dz + error)
            if not touch(pushed, stop.body(selected)):
                raise ValueError(f"Shoe missed {row} at symbol offset {error}")
            for p in leg:
                if any(
                    touch(p.body((0, -landed, 0)), t.body(selected))
                    for t in teeth
                    if t.i != stop.i
                ):
                    raise ValueError(
                        f"Shoe interferes with another stair at {row}, symbol offset {error}"
                    )
        registrations[row] = landed
        bolt_shift = (0, -max(0, landed - mem["pickupHeight"]), 0)
        mid_tongue = tongue.body((dx + 8, 0, 0))
        latch_load[row] = touch(bolt.body(bolt_shift), mid_tongue)
        if not latch_load[row]:
            raise ValueError(f"State bolt does not lock {row}")
        for a, w in zip(angles, wheel_track):
            lift = max(landed, w)
            check_pose(a, lift, dx, dz, row)
    # Sweep both sliding inputs with the lifting wheel at the crest. Every
    # directed pair of rows is exercised, including diagonal state/symbol changes.
    crest_index = int(np.argmax(wheel_track))
    interpolated = set()
    slide_positions = {
        row: np.array(
            [geo["stateOffsetsX"]["ABC".index(row[0])], geo["symbolOffsetsZ"][row[1]]]
        )
        for row in row_names
    }
    for source, start in slide_positions.items():
        for dest, end in slide_positions.items():
            for fraction in np.linspace(0, 1, 9):
                dx, dz = start + fraction * (end - start)
                if (dx, dz) not in interpolated:
                    check_pose(
                        angles[crest_index],
                        wheel_track[crest_index],
                        dx,
                        dz,
                        source + "→" + dest,
                    )
                    interpolated.add((dx, dz))
    return {
        "ldrawSha256": roles["ldrawSha256"],
        "angleStep": step,
        "angles": angles.tolist(),
        "measuredWheelLiftLdu": wheel_track,
        "landingLiftLdu": registrations,
        "testedSymbolOffsetLdu": [-2, 2],
        "landingOffsetSamples": 9 * 17,
        "clearanceAboveTopLandingLdu": round(
            max(wheel_track) - max(registrations.values()), 3
        ),
        "poses": len(angles) * len(row_names),
        "addressChanges": len(row_names) ** 2,
        "distinctTransitPoses": len(interpolated),
        "partsInEnvelope": len(region),
        "latchBlocksIntermediatePosition": latch_load,
        "unintendedMeshContacts": dict(faults),
        "firstContacts": examples,
        "scope": "Crank/elevator and nine settled stops. State and symbol slides are indexed externally. Other moving mechanisms stay in their displayed pose.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=HERE / "model.ldr")
    parser.add_argument("--roles", type=Path, default=HERE / "roles.json")
    parser.add_argument(
        "--step", type=int, default=4, choices=[1, 2, 3, 4, 5, 6, 10, 15]
    )
    parser.add_argument(
        "--out", type=Path, default=HERE / "verification" / "selector.json"
    )
    args = parser.parse_args()
    result = sweep(args.model, args.roles, args.step)
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    print(
        json.dumps(
            {
                k: v
                for k, v in result.items()
                if k not in {"angles", "measuredWheelLiftLdu"}
            }
        )
    )
    raise SystemExit(int(bool(result["unintendedMeshContacts"])))
