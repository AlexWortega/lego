"""Build an offline exploded viewer from the repair's submitted LDraw placements."""

import base64
import gzip
import hashlib
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from bricklayer.ldraw.meshes import mesh
from brickwork.bench.technic import SUITE
from brickwork.build import render
from brickwork.connections import connection_report
from brickwork.inspection import read_model
from brickwork.draft import Draft

HERE = Path(__file__).resolve().parent
DEST = SUITE / "repairs" / "charger"


def original_sections():
    spec = importlib.util.spec_from_file_location("charger_design", DEST / "car.py")
    design = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(design)
    sections = []
    for name in (
        "chassis",
        "engine",
        "shoulders",
        "top_skin",
        "fascia",
        "greenhouse",
        "intake",
    ):
        getattr(design, name)()
        sections.extend([name] * (len(design.model.lines) - len(sections)))
    return design.model.lines, sections


def group_and_offset(section, num, p, i, drive):
    x, y, z = p
    side = 1 if x >= 0 else -1
    if section == "engine":
        if num in {"2850a", "2850b", "2850"}:
            return "cylinder", [side * 68, -122, 0]
        if num == "2851":
            return "piston", [side * 43, -77, 0]
        if num == "2852":
            return "rod", [side * 23, -36, 0]
        if num == "2780":
            return "enginepin", [side * 85, -100, 0]
        return "crank", [0, 0, 0]
    if section == "chassis":
        if i == drive["carrier"]:
            return "carrier", [0, -58, -48]
        if i in drive["spiders"]:
            return "spider", [0, -64, 0]
        if i in drive["input_pinions"]:
            return "pinion", [0, 0, 38]
        if any(i == o["side_gear"] for o in drive["side_outputs"]):
            return "sidegear", [side * 39, 0, 0]
        if num in {"41896", "41897"}:
            return "wheel", [side * (140 if num == "41897" else 98), 0, 0]
        if i in drive["crank_to_pinion"]:
            return "shaft", [0, 0, 0]
        if any(i in o["keyed_path"] for o in drive["side_outputs"]):
            return "halfshaft", [side * 83, 0, 0]
        return "frame", [0, 48, 0]
    if section == "shoulders":
        return section, [side * 150, -42, 0]
    if section == "top_skin":
        return section, [0, -205, 0]
    if section == "fascia":
        return section, [0, -65, 128 if z > 0 else -128]
    if section == "greenhouse":
        return section, [0, -300, 0]
    return section, [0, -183, 62]


def encode(arr):
    return base64.b64encode(arr.tobytes()).decode()


def build():
    src = DEST / "model.ldr"
    lines, sections = original_sections()
    assert lines == src.read_text().splitlines(), (
        "Generator and submitted LDraw diverged"
    )
    links = connection_report(src)
    drive = links["differentials"][0]
    text = src.read_text()
    model, _ = read_model(text)
    data = dict(
        meshes={},
        parts=[],
        links=links,
        model_sha256=hashlib.sha256(src.read_bytes()).hexdigest(),
    )
    preview = Draft()
    for i, (line, section, placement) in enumerate(
        zip(lines, sections, model.flattened_placements, strict=True), 1
    ):
        fields = line.split()
        number = fields[-1][:-4]
        pos = [float(n) for n in fields[2:5]]
        rot = np.array(fields[5:14], dtype=float).reshape(3, 3)
        group, delta = group_and_offset(section, number, pos, i, drive)
        if number not in data["meshes"]:
            shape = mesh(number)
            assert np.abs(shape.vertices).max() * 32 < 32767
            data["meshes"][number] = [
                encode(np.rint(shape.vertices * 32).astype("<i2")),
                encode(shape.faces.astype("<u4")),
            ]
        data["parts"].append(
            [
                number,
                placement.content.color.rgb,
                pos,
                rot.T.ravel().tolist(),
                group,
                delta,
            ]
        )
        if group not in {"fascia", "top_skin", "greenhouse", "shoulders", "intake"}:
            preview.raw(
                number,
                int(fields[1]),
                *(np.asarray(pos) + 0.7 * np.asarray(delta)),
                rot,
            )
    page = HERE.joinpath("charger-exploded.html").read_text()
    encoded = base64.b64encode(
        gzip.compress(json.dumps(data, separators=(",", ":")).encode(), mtime=0)
    ).decode()
    (DEST / "exploded.html").write_text(page.replace("__PAYLOAD__", encoded))
    (DEST / "connections.json").write_text(
        json.dumps(links, ensure_ascii=False, indent=2)
    )
    with TemporaryDirectory(dir=DEST) as tmp:
        image = Path(tmp) / "preview.png"
        exploded, _ = read_model("\n".join(preview.lines))
        render(exploded, image, camera_direction=(-1.2, 1.15, 1.05))
        image.replace(DEST / "exploded-preview.png")


if __name__ == "__main__":
    build()
