"""Measure tooth engagement on the actual wheel and rack throughout a tape traversal."""

import argparse
import json
import math
from pathlib import Path

import numpy as np
from bricklayer.geometry.collision import MeshBody, colliding_pairs

from verify import collider, markers


def wheel_pose(gear, angle):
    c, s = math.cos(angle), math.sin(angle)
    rotation = np.array(((c, -s, 0), (s, c, 0), (0, 0, 1)))
    return MeshBody(collider(gear.number), rotation @ gear.rotation, gear.xyz)


def check(path):
    tagged, groups = markers(path)
    gear = tagged["DRIVE",]
    racks = [part for part in groups["TAPE",] if part.number == "3743"]
    if gear.number != "3647" or not racks:
        raise ValueError("Expected the 8-tooth wheel 3647 and at least one rack 3743")
    cells = sorted(
        (int(role[1]), part) for role, part in tagged.items() if role[0] == "CELL"
    )
    pitch = cells[1][1].xyz[0] - cells[0][1].xyz[0]
    reader = tagged["HEAD",].xyz[0]
    direction = 1 if tagged["WRITE",].xyz[0] < reader else -1
    first = min(cells, key=lambda item: abs(item[1].xyz[0] - reader))[0]
    remaining = len(cells) - first if direction == 1 else first + 1
    stroke = pitch * remaining
    if not np.isclose(stroke, round(stroke)) or pitch <= 0:
        raise ValueError("Expected a positive integer travel in LDraw units")
    misses = []
    clashing = []
    blocked_angles = []
    # One LDU of travel is 1/8 of a rack tooth. Park the rack at each sample
    # and turn the pinion slightly farther. Engaged teeth must then interfere.
    for travel in range(round(stroke) + 1):
        dx = -direction * travel
        nearby = [
            rack.body(dx, 0)
            for rack in racks
            if abs(rack.xyz[0] + dx - gear.xyz[0]) < 65
        ]
        base_angle = math.radians(-dx * 45 / 8)

        def touches(extra_degrees):
            pose = wheel_pose(
                gear, base_angle + direction * math.radians(extra_degrees)
            )
            return any(colliding_pairs((pose, rack)) for rack in nearby)

        if touches(0):
            clashing.append(travel)
        blocked = next((angle for angle in range(2, 46, 2) if touches(angle)), None)
        if blocked is None:
            misses.append(travel)
        else:
            blocked_angles.append(blocked)
    return {
        "file": path.name,
        "samples": round(stroke) + 1,
        "distance_step_ldu": 1,
        "rack_travel_ldu": round(stroke),
        "rack_parts": len(racks),
        "coupled_interference_samples": len(clashing),
        "first_coupled_interference_ldu": clashing[:6],
        "lost_engagement_samples": len(misses),
        "first_lost_engagement_ldu": misses[:6],
        "locked_rack_block_angle_range_deg": [min(blocked_angles), max(blocked_angles)]
        if blocked_angles
        else [],
        "locked_rack_angle_step_deg": 2,
        "passed": not clashing and not misses,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "model", nargs="?", type=Path, default=Path(__file__).with_name("model.ldr")
    )
    args = parser.parse_args()
    result = check(args.model)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["passed"] else 1)
