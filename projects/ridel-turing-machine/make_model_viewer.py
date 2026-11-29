"""Pack the accepted LDraw meshes and measured elevator sweep into an offline viewer."""

import argparse
import base64
import hashlib
import json
from html import escape
from pathlib import Path

import numpy as np
from bricklayer import Color
from bricklayer.ldraw.meshes import mesh

HERE = Path(__file__).resolve().parent


def pack(array, dtype):
    return base64.b64encode(np.ascontiguousarray(array, dtype=dtype)).decode("ascii")


def geometry(number):
    shape = mesh(number)
    vertices, index = np.unique(
        np.rint(shape.vertices * 32).astype(np.int32), axis=0, return_inverse=True
    )
    if np.abs(vertices).max() > 32767 or len(vertices) > 65535:
        raise ValueError(f"Part {number} exceeds the viewer's mesh format")
    return dict(v=pack(vertices, "<i2"), f=pack(index[shape.faces], "<u2"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=HERE / "model.ldr")
    parser.add_argument("--roles", type=Path, default=HERE / "roles.json")
    parser.add_argument(
        "--sweep", type=Path, default=HERE / "verification" / "selector.json"
    )
    parser.add_argument("--out", type=Path, default=HERE / "model.html")
    parser.add_argument(
        "--contacts", type=Path, default=HERE / "verification" / "geometry.json"
    )
    args = parser.parse_args()
    roles = json.loads(args.roles.read_text())
    sweep = json.loads(args.sweep.read_text())
    digest = hashlib.sha256(args.model.read_bytes()).hexdigest()
    if digest != roles["ldrawSha256"] or digest != sweep["ldrawSha256"]:
        raise ValueError(
            "The model, role index and elevator measurements must share one revision"
        )
    colors = {c.ldraw_id: c.rgb for c in Color}
    parts = []
    meshes = {}
    for line in args.model.read_text().splitlines():
        f = line.split()
        if f[:1] != ["1"]:
            continue
        i = len(parts) + 1
        n = f[-1][:-4]
        if n not in meshes:
            meshes[n] = geometry(n)
        meta = roles["parts"][str(i)]
        parts.append(
            [
                n,
                colors[int(f[1])],
                meta["group"],
                meta["role"],
                list(map(float, f[2:5])),
                list(map(float, f[5:14])),
            ]
        )
    measurements = json.loads(args.contacts.read_text())
    if measurements["model_sha256"] != digest:
        raise ValueError("Contact data refers to a different model revision")
    machine = roles["geometry"]
    data = dict(
        writer=measurements["manual_writer"]["cases"],
        hammerContact=measurements["hammers"]["latest_pin_contact_deg"],
        pickup=machine["selector"]["memory"]["pickupHeight"],
        tape=machine["tape"],
        board=machine["program"],
        hammers=machine["hammers"],
        parts=parts,
        meshes=meshes,
        shaft=roles["geometry"]["selector"]["shaft"],
        step=sweep["angleStep"],
        lift=sweep["measuredWheelLiftLdu"],
        rows=sweep["landingLiftLdu"],
    )
    template = (HERE / "model.template.html").read_text()
    credits = (HERE / "THIRD_PARTY_NOTICES.txt").read_text()
    args.out.write_text(
        template.replace("__ENGINE__", (HERE / "engine.js").read_text())
        .replace("__SCENE__", json.dumps(data, separators=(",", ":")))
        .replace("__CREDITS__", escape(credits))
    )


if __name__ == "__main__":
    main()
