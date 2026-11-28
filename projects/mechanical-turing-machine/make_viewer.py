"""Bake a portable WebGL inspection of the measured LDraw mechanism."""

import argparse
import base64
import json
from hashlib import sha256
from html import escape
from pathlib import Path

import numpy as np
from bricklayer import Color
from bricklayer.ldraw.meshes import mesh


HERE = Path(__file__).resolve().parent


def encode(array, dtype):
    return base64.b64encode(np.ascontiguousarray(array, dtype=dtype).tobytes()).decode("ascii")


def geometry(number):
    shape = mesh(number)
    # 1/32 LDU precision (0.0125 mm). Reuse indices across the repeated placements.
    vertices, inverse = np.unique(np.rint(shape.vertices * 32).astype(np.int32), axis=0, return_inverse=True)
    if np.abs(vertices).max() > 32767 or len(vertices) > 65535:
        raise ValueError(f"Part {number} exceeds the compact mesh format")
    return {
        "v": encode(vertices, "<i2"),
        "f": encode(inverse[shape.faces], "<u2"),
        "bounds": [shape.vertices.min(axis=0).round(2).tolist(), shape.vertices.max(axis=0).round(2).tolist()],
    }


def scene(model, report, meshes):
    digest = sha256(model.read_bytes()).hexdigest()
    if report.get("model_sha256") and digest != report["model_sha256"]:
        raise ValueError(f"{model} has changed since its trajectory report")
    colors = {c.ldraw_id: c.rgb for c in Color}
    parts = []
    cells = {}
    drive = None
    fixtures = {}
    group = None
    pending = []
    for line in model.read_text().splitlines():
        row = line.split()
        if row[:3] == ["0", "!TM", "GROUP"]:
            group = row[3:]
        elif row[:2] == ["0", "!TM"]:
            pending.append(row[2:])
        elif row[:1] == ["1"]:
            if len(row) != 15 or not row[-1].endswith(".dat"):
                raise ValueError("The viewer needs the flattened LDraw build")
            number = row[-1][:-4]
            location = list(map(float, row[2:5]))
            rotation = list(map(float, row[5:14]))
            for tag in pending:
                if tag[0] == "CELL":
                    cells[int(tag[1])] = location
                if tag[0] in {"HEAD", "WRITE"}:
                    fixtures[tag[0]] = location
                if tag[0] == "DRIVE":
                    drive = location
            if number not in meshes:
                meshes[number] = geometry(number)
            if not group or group[0] not in {"FRAME", "TAPE", "SLIDER", "DRIVE"}:
                raise ValueError(f"Missing or unsupported !TM GROUP on {line}")
            key = str(int(group[1])) if group[0] == "SLIDER" else group[0]
            parts.append([number, colors[int(row[1])], key, location, rotation])
            pending.clear()
    if sorted(cells) != list(range(len(report["initial_tape"]))) or drive is None or len(fixtures) != 2:
        raise ValueError("Model annotations disagree with the verification report")
    if not report["contact"].get("end_stop"):
        raise ValueError("A measured carriage end stop is required")
    if not report["contact_path"]:
        raise ValueError("A measured writer trajectory is required")
    # Strip consecutive samples with constant slope. Exact breakpoints are preserved.
    path = []
    for t, s in report["contact_path"]:
        point = [round(t, 7), round(s, 7)]
        if len(path) >= 2:
            x, y = path[-2]
            u, v = path[-1]
            if abs((u - x) * (s - v) - (t - u) * (v - y)) < 1e-8:
                path.pop()
        path.append(point)
    return dict(sha256=digest, parts=parts, cells=[cells[i] for i in range(len(cells))],
                drive=drive, fixtures=fixtures, initial=report["initial_tape"], direction=report["direction"],
                start=report.get("start_cell", 0 if report["direction"] == "R" else len(cells)-1),
                pitch=report["pitch_ldu"], contact=report["contact"], path=path)


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--variant", nargs=2, type=Path, metavar=("LDRAW", "REPORT"), action="append",
                      help="Bake this validated cartridge and feed orientation; repeat for each assembly")
    args.add_argument("--out", type=Path, default=HERE / "machine.html")
    config = args.parse_args()
    geometry_files = config.variant or [
        (HERE / ("model.ldr" if key == "erase-R" else f"variants/{key}.ldr"), HERE / f"verification/{key}.json")
        for key in ("erase-R", "erase-L", "mark-R", "mark-L")
    ]
    meshes = {}
    variants = [scene(model, json.loads(report.read_text()), meshes) for model, report in geometry_files]
    data = dict(meshes=meshes, variants=variants)
    template = (HERE / "viewer.template.html").read_text()
    output = template.replace("__SCENE_DATA__", json.dumps(data, separators=(",", ":")))
    notices = (HERE / "THIRD_PARTY_NOTICES.txt").read_text(encoding="utf-8")
    output = output.replace("__PART_CREDITS__", escape(notices))
    config.out.write_text(output)
    print(f"{config.out}: {len(variants)} assemblies, {len(meshes)} distinct meshes, {len(output.encode()):,} bytes")


if __name__ == "__main__":
    main()
