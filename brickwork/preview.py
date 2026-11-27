"""Interactive, indexed-mesh LDraw preview. The benchmark grader has its own renderer."""

import ctypes
import hashlib
import os
import re
import subprocess
import tempfile
from functools import cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from bricklayer.ldraw.conversion import pose_to_ldraw
from bricklayer.ldraw.meshes import mesh
from bricklayer.ldraw.partdata import record

from .inspection import read_model


@cache
def rasterizer():
    source = Path(__file__).with_name("preview_raster.c")
    lib = source.with_suffix(".so")
    if not lib.is_file():
        import platform

        version = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
        folder = Path.home() / ".cache" / "brickwork" / platform.machine() / version
        folder.mkdir(parents=True, exist_ok=True)
        lib = folder / "preview.so"
        if not lib.exists():
            with tempfile.TemporaryDirectory(dir=folder) as tmp:
                target = Path(tmp) / lib.name
                try:
                    subprocess.run(
                        [
                            "cc",
                            "-O3",
                            "-shared",
                            "-fPIC",
                            str(source),
                            "-o",
                            str(target),
                            "-lm",
                        ],
                        check=True,
                        capture_output=True,
                    )
                except FileNotFoundError as exc:
                    raise ValueError(
                        "Fast preview needs a C compiler (cc) on first use. Four views are also available via ./lego inspect --views."
                    ) from exc
                except subprocess.CalledProcessError as exc:
                    raise ValueError(
                        exc.stderr.decode(errors="replace")[-500:]
                    ) from exc
                os.replace(target, lib)
    draw = ctypes.CDLL(str(lib)).draw_mesh
    pointer = np.ctypeslib.ndpointer
    ints = pointer(np.int32, flags="C_CONTIGUOUS")
    floats = pointer(np.float32, flags="C_CONTIGUOUS")
    bytes_ = pointer(np.uint8, flags="C_CONTIGUOUS")
    draw.argtypes = [
        ctypes.c_int,
        ctypes.c_int,
        bytes_,
        floats,
        floats,
        ints,
        ctypes.c_int,
        bytes_,
        floats,
        ctypes.c_float,
    ]
    draw.restype = None
    return draw


def render(leaves, cameras):
    draw = rasterizer()
    width, height = (640, 480) if len(cameras) == 1 else (416, 300)
    columns = min(2, len(cameras))
    sheet = Image.new(
        "RGB", (width * columns, height * ((len(cameras) + columns - 1) // columns))
    )
    instances = []
    shapes = {}
    palettes = {}
    for part in leaves:
        number = part.content.ldraw_id
        rotation, location = pose_to_ldraw(record(number).ldraw_pose(part.pose))
        shape = (number, rotation.tobytes())
        if shape not in shapes:
            geo = mesh(number)
            vertices = (geo.vertices @ rotation.T).astype("f")
            faces = np.ascontiguousarray(geo.faces, dtype=np.int32)
            tri = vertices[faces]
            normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
            normals /= np.linalg.norm(normals, axis=1)[:, None].clip(0.001)
            facing = abs(normals @ np.array([0.38, -0.81, 0.44], dtype="f")).clip(0, 1)
            shade = 0.58 + 0.40 * facing
            # Neutral light reflected by the ABS surface makes dark panel curvature visible.
            reflection = 48 * facing**4
            shapes[shape] = vertices, faces, (shade, reflection)
        color = part.content.color.rgb
        if (shape, color) not in palettes:
            rgb = np.array(list(bytes.fromhex(color)), dtype="f")
            shade, reflection = shapes[shape][2]
            palettes[shape, color] = (
                shade[:, None] * rgb + reflection[:, None] * (1 - rgb / 255)
            ).clip(0, 255).astype("B")
        instances.append((shape, location, palettes[shape, color]))
    locations = np.asarray([location for _, location, _ in instances], dtype="f")
    for index, (yaw, elevation, label) in enumerate(cameras):
        yaw, elevation = np.radians((yaw, elevation))
        side = [np.cos(yaw), 0, -np.sin(yaw)]
        near = np.array(
            [
                np.sin(yaw) * np.cos(elevation),
                -np.sin(elevation),
                np.cos(yaw) * np.cos(elevation),
            ]
        )
        basis = np.array([side, np.cross(near, side), near], dtype="f").T
        origins = locations @ basis
        projected = {
            key: np.ascontiguousarray(v @ basis) for key, (v, _, _) in shapes.items()
        }
        bounds = {
            key: (v[:, :2].min(0), v[:, :2].max(0)) for key, v in projected.items()
        }
        low = np.min(
            [o[:2] + bounds[key][0] for o, (key, _, _) in zip(origins, instances)],
            axis=0,
        )
        high = np.max(
            [o[:2] + bounds[key][1] for o, (key, _, _) in zip(origins, instances)],
            axis=0,
        )
        scale = min(np.array([width - 32, height - 40]) / (high - low).clip(1))
        origins[:, :2] = (origins[:, :2] - (high + low) / 2) * scale + [
            width / 2,
            height / 2 + 4,
        ]
        pixels = np.full((height, width, 3), [238, 240, 241], dtype="B")
        z = np.full((height, width), -np.inf, dtype="f")
        for origin, (key, _, colors) in zip(origins, instances):
            faces = shapes[key][1]
            draw(
                width,
                height,
                pixels,
                z,
                projected[key],
                faces,
                len(faces),
                colors,
                origin,
                scale,
            )
        view = Image.fromarray(pixels)
        ImageDraw.Draw(view).text((5, 3), label, fill="#526069")
        sheet.paste(view, (index % columns * width, index // columns * height))
    return sheet


def revision_path(folder, name):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name):
        raise ValueError(
            "Use up to 64 letters, digits, underscores or hyphens for the revision"
        )
    return folder / "revisions" / (name + ".ldr")


def keep(name, model):
    revision = revision_path(model.parent, name)
    data = revision.read_bytes()
    with tempfile.TemporaryDirectory(dir=model.parent) as tmp:
        stage = Path(tmp) / "accepted.ldr"
        stage.write_bytes(data)
        stage.replace(model)
    return dict(model=str(model), revision=str(revision))


def preview(path, output, angle=None, save_as=None):
    revision = revision_path(path.parent, save_as) if save_as is not None else None
    if output.resolve() == path.resolve():
        raise ValueError("Use a separate preview image path")
    cameras = [(35, 27, "3/4"), (0, 0, "Front +Z"), (90, 0, "Side +X"), (0, 90, "Top")]
    if angle:
        if not np.isfinite(angle).all():
            raise ValueError("Camera angles must be finite")
        cameras = [(*angle, f"Yaw {angle[0]:g}   elevation {angle[1]:g}")]
    data = path.read_bytes()
    model, warnings = read_model(data.decode("utf-8-sig"))
    image = render(model.flattened_placements, cameras)
    result = dict(
        image=str(output), pieces=len(model.flattened_placements), warnings=warnings
    )
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        png = Path(tmp) / "view.png"
        image.save(png)
        if revision is not None:
            revisions = revision.parent
            revisions.mkdir(exist_ok=True)
            if output.resolve() == revision.resolve():
                raise ValueError("Use a separate preview image path")
            with tempfile.TemporaryDirectory(dir=revisions) as stage:
                copy = Path(stage) / "model.ldr"
                copy.write_bytes(data)
                try:
                    os.link(copy, revision)
                except FileExistsError:
                    if revision.read_bytes() != data:
                        raise ValueError(
                            f"Revision {save_as} already holds a different model; choose a new name"
                        )
                image_copy = Path(stage) / "view.png"
                image_copy.write_bytes(png.read_bytes())
                os.replace(image_copy, revisions / (save_as + ".png"))
            result["revision"] = str(revision)
        os.replace(png, output)
    return result
