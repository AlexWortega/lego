"""Inspect unrestricted LDraw submissions using BrickLayer and the local colour inventory."""

from collections import Counter
from pathlib import Path
import os
import warnings
import re
import numpy as np
import bricklayer as bl
from PIL import Image, ImageDraw
from bricklayer.ldraw.meshes import mesh
from bricklayer.ldraw.partdata import record
from bricklayer.ldraw.conversion import pose_to_ldraw
from .catalog import connect


def rasterize(xy, depth, rgb, width=450, height=340):
    """Depth test each covered pixel. Group similar projected triangle sizes for bounded batches."""
    mins = (
        np.floor(xy.min(axis=1)).astype(np.int32).clip([0, 0], [width - 1, height - 1])
    )
    maxs = (
        np.ceil(xy.max(axis=1)).astype(np.int32).clip([0, 0], [width - 1, height - 1])
    )
    dims = maxs - mins + 1
    bins = np.ceil(np.log2(dims)).astype(np.int32)
    keys = bins[:, 0] * 16 + bins[:, 1]
    indices = np.argsort(keys)
    groups = np.split(indices, np.flatnonzero(np.diff(keys[indices])) + 1)
    surface = np.zeros(width * height, np.uint64)
    depth = (depth - depth.min() + 1).astype("f")
    for ids in groups:
        w, h = dims[ids].max(axis=0)
        dy, dx = np.indices((h, w), dtype=np.int32).reshape(2, -1)
        batch = max(1, 120000 // (w * h))
        for start in range(0, len(ids), batch):
            tri = ids[start : start + batch]
            a, b, c = xy[tri].transpose(1, 0, 2)
            bx, by = (b - a).T
            cx, cy = (c - a).T
            den = bx * cy - by * cx
            x = mins[tri, 0, None] + dx
            y = mins[tri, 1, None] + dy
            px = x + 0.5 - a[:, 0, None]
            py = y + 0.5 - a[:, 1, None]
            safe = np.where(abs(den) > 1e-7, den, 1)[:, None]
            u = (px * cy[:, None] - py * cx[:, None]) / safe
            v = (bx[:, None] * py - by[:, None] * px) / safe
            selected = (
                (abs(den[:, None]) > 1e-7)
                & (u >= 0)
                & (v >= 0)
                & (u + v <= 1)
                & (x < width)
                & (y < height)
            )
            ids0, px0 = np.nonzero(selected)
            face = tri[ids0]
            z = (
                depth[face, 0]
                + u[ids0, px0] * (depth[face, 1] - depth[face, 0])
                + v[ids0, px0] * (depth[face, 2] - depth[face, 0])
            )
            # Positive float bits sort by depth. The low word records the winning colour.
            encoded = (z.astype("f").view(np.uint32).astype(np.uint64) << 32) | (
                face.astype(np.uint64) + 1
            )
            np.maximum.at(surface, y[ids0, px0] * width + x[ids0, px0], encoded)
    palette = np.vstack((np.array([[238, 240, 241]], dtype=np.uint8), rgb))
    return Image.fromarray(palette[(surface & 0xFFFFFFFF).reshape(height, width)])


def pictures(leaves, path):
    points = []
    colors = []
    for p in leaves:
        n = p.content.ldraw_id
        geo = mesh(n)
        r, t = pose_to_ldraw(record(n).ldraw_pose(p.pose))
        tri = (geo.vertices @ r.T + t)[geo.faces].astype("f")
        points.append(tri)
        colors.append(
            np.tile(list(bytes.fromhex(p.content.color.rgb)), (len(tri), 1)).astype("B")
        )
    pts = np.concatenate(points)
    col = np.concatenate(colors)
    norm = np.cross(pts[:, 1] - pts[:, 0], pts[:, 2] - pts[:, 0])
    norm /= np.linalg.norm(norm, axis=1)[:, None].clip(0.001)
    shade = np.clip(
        0.66 + 0.32 * abs(norm @ np.array([0.38, -0.81, 0.44], dtype="f")), 0.5, 1
    )
    rgb = (col * shade[:, None]).astype("B")
    out = Image.new("RGB", (900, 680), "white")
    for j, angle in enumerate((0.62, 2.19, 3.76, 5.33)):
        side = np.array([np.cos(angle), 0, -np.sin(angle)])
        depth = np.array([np.sin(angle) * 0.89, -0.456, np.cos(angle) * 0.89])
        up = np.cross(depth, side)
        xy = pts @ np.asarray([side, up], dtype="f").T
        low = xy.min(axis=(0, 1))
        high = xy.max(axis=(0, 1))
        scale = min(424 / max(1, high[0] - low[0]), 310 / max(1, high[1] - low[1]))
        xy = ((xy - (low + high) / 2) * scale + [225, 170]).astype("f")
        if os.environ.get("LEGO_FAST_PREVIEW") == "1":
            im = Image.new("RGB", (450, 340), "#eef0f1")
            draw = ImageDraw.Draw(im)
            screen = xy.astype("i")
            for idx in np.argsort(pts.mean(1) @ depth):
                draw.polygon(screen[idx].ravel().tolist(), tuple(rgb[idx].tolist()))
        else:
            im = rasterize(xy, pts @ depth.astype("f"), rgb)
        out.paste(im, ((j % 2) * 450, (j // 2) * 340))
    out.save(path)


def read_model(data):
    if not data.strip() or any(
        s.split()[0] not in ("0", "1") for s in data.splitlines() if s.strip()
    ):
        raise ValueError("Submit LDraw part references or MPD submodels")
    with warnings.catch_warnings(record=True) as ws:
        warnings.simplefilter("always")
        model = bl.from_ldraw(data)
    leaves = model.flattened_placements
    if not leaves:
        raise ValueError("Empty LDraw model")
    return model, [str(w.message) for w in ws]


def inspect(path, views=None, issues=0):
    model, messages = read_model(Path(path).read_text(encoding="utf-8-sig"))
    leaves = model.flattened_placements
    counts = Counter((x.content.ldraw_id, x.content.color.ldraw_id) for x in leaves)
    with connect() as db:
        colors = {
            bl.Color[r[1]].ldraw_id: r[0]
            for r in db.execute(
                "select id,sdk_color from colors where sdk_color is not null"
            )
        }
        invalid = [
            (n, c, q)
            for (n, c), q in counts.items()
            if not db.execute(
                "select 1 from parts p join inventory_parts i on p.part_num=i.part_num where p.ldraw_id=? and i.color_id=? limit 1",
                (n, colors.get(c, -1)),
            ).fetchone()
        ]
    if views:
        pictures(leaves, views)
    collisions = len(model.colliding_placements)
    result = dict(
        pieces=len(leaves),
        skipped_reference_lines=sum(
            int(match[1])
            for message in messages
            if (match := re.search(r"skipped (\d+) lines?", message))
        ),
        unverified_part_color_instances=sum(q for _, _, q in invalid),
        unique_types=len({n for n, c in counts}),
        unknown_part_colors=invalid,
        collisions=collisions,
        contacts_per_100=round(100 * collisions / len(leaves), 2),
        components=sorted([len(c) for c in model.connected_components], reverse=True),
        warnings=sorted(set(messages)),
    )

    if issues:
        indices = {id(p): i for i, p in enumerate(leaves, 1)}

        def placement(p):
            _, location = pose_to_ldraw(record(p.content.ldraw_id).ldraw_pose(p.pose))
            return dict(
                index=indices[id(p)],
                part=p.content.ldraw_id,
                xyz_ldu=location.round(2).tolist(),
            )

        result["collision_examples"] = [
            [placement(a), placement(b)] for a, b in model.colliding_placements[:issues]
        ]
        groups = sorted(model.connected_components, key=len, reverse=True)
        result["component_examples"] = [
            dict(size=len(group), first=placement(group[0]))
            for group in groups[:issues]
        ]
    return result
