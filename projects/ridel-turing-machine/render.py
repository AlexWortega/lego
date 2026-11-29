#!/usr/bin/env python3
"""Build the editable Blender studio and render the two publication views.

With bricklayer-sdk 0.1.0 installed and Blender 5.x available, run
    python render.py

Use --proof --out /tmp/ridel-proof for low-resolution lighting checks.
The scene contains real LDraw part meshes, solid-colour ABS materials, two
named cameras, and one animation frame per LDraw build step. One scene unit
corresponds to an 8 mm LEGO stud.
"""

import argparse
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def prepare(model, destination):
    from bricklayer import Color
    from bricklayer.ldraw.meshes import mesh

    palette = {c.ldraw_id: (c.name.replace("_", " ").title(), c.rgb) for c in Color}
    meshes = {}
    placements = []
    step = 1
    for line_no, line in enumerate(
        model.read_text(encoding="utf-8-sig").splitlines(), 1
    ):
        fields = line.split()
        if fields == ["0", "STEP"]:
            step += 1
        if not fields or fields[0] == "0":
            continue
        if (
            len(fields) != 15
            or fields[0] != "1"
            or not fields[-1].lower().endswith(".dat")
        ):
            raise ValueError(
                f"{model}:{line_no}: expected a flattened LDraw part reference"
            )
        number = fields[-1][:-4]
        color = int(fields[1])
        if number not in meshes:
            part = mesh(number)
            meshes[number] = [part.vertices.tolist(), part.faces.tolist()]
        placements.append([number, color, step, *map(float, fields[2:14])])
    if not placements:
        raise ValueError(f"No parts in {model}")
    colors = {color: palette[color] for _, color, *_ in placements}
    digest = sha256(model.read_bytes()).hexdigest()
    roles = {}
    step_labels = {}
    role_file = model.with_name("roles.json")
    if role_file.is_file():
        metadata = json.loads(role_file.read_text())
        if metadata["ldrawSha256"] == digest:
            roles = {index: row["role"] for index, row in metadata["parts"].items()}
            step_labels = dict(enumerate(metadata["steps"], 1))
    destination.write_text(
        json.dumps(
            dict(
                source=model.name,
                sha256=digest,
                roles=roles,
                steps=step_labels,
                parts=placements,
                meshes=meshes,
                colors=colors,
            ),
            separators=(",", ":"),
        )
    )


def blender_binary(value):
    candidates = [
        value,
        os.environ.get("BLENDER"),
        shutil.which("blender"),
        "/Applications/Blender.app/Contents/MacOS/Blender",
    ]
    for binary in filter(None, candidates):
        if Path(binary).is_file():
            return binary
    raise SystemExit(
        "Set BLENDER to the Blender executable or pass --blender /path/to/blender"
    )


def linear_rgb(rgb):
    def channel(raw):
        c = int(raw, 16) / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return tuple(channel(rgb[i : i + 2]) for i in (0, 2, 4))


def build_scene(data, out, proof):
    import bpy
    from mathutils import Matrix, Vector

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.preferences.filepaths.save_version = 0
    scene = bpy.context.scene
    scene.name = "Ridel mechanical Turing machine"
    scene["Source LDraw"] = data["source"]
    scene["Source SHA-256"] = data["sha256"]
    scene["LDraw placements"] = len(data["parts"])
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 8 if proof else 48
    scene.cycles.adaptive_threshold = 0.08 if proof else 0.025
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 8
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 0.008
    scene.render.resolution_x, scene.render.resolution_y = 1980, 1320
    scene.render.resolution_percentage = 35 if proof else 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.view_settings.exposure = -0.38

    def collection(name, parent):
        group = bpy.data.collections.new(name)
        parent.children.link(group)
        return group

    model_group = collection("Machine • LDraw parts", scene.collection)
    studio = collection("Studio • lighting and cameras", scene.collection)
    steps = {}
    materials = {}
    shapes = {}
    corners = []
    # A proper rotation: X remains horizontal, depth is +Y, vertical is +Z.
    axes = Matrix(((1, 0, 0), (0, 0, 1), (0, -1, 0)))

    def material(name, rgb, roughness, coat):
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes["Principled BSDF"]
        rgba = (*linear_rgb(rgb), 1)
        mat.diffuse_color = rgba
        bsdf.inputs["Base Color"].default_value = rgba
        bsdf.inputs["Roughness"].default_value = roughness
        bsdf.inputs["Coat Weight"].default_value = coat
        bsdf.inputs["Coat Roughness"].default_value = 0.23
        bsdf.inputs["IOR"].default_value = 1.48
        return mat

    for number, (vertices, faces) in data["meshes"].items():
        m = bpy.data.meshes.new("LDraw " + number)
        m.from_pydata([axes @ Vector(v) / 20 for v in vertices], [], faces)
        m.materials.append(None)
        m.update()
        m.shade_smooth()
        m.set_sharp_from_angle(angle=math.radians(35))
        shapes[number] = m
    for key, (name, rgb) in data["colors"].items():
        materials[int(key)] = material(f"ABS • {name} ({key})", rgb, 0.28, 0.19)
    for index, (part, color, step, x, y, z, *rotation) in enumerate(data["parts"], 1):
        if step not in steps:
            title = data["steps"].get(str(step), "")
            steps[step] = collection(
                f"{step:02} • {title}" if title else f"Step {step:02}", model_group
            )
        obj = bpy.data.objects.new(f"{index:04} • {part}", shapes[part])
        steps[step].objects.link(obj)
        role = data["roles"].get(str(index))
        if role:
            obj["Mechanical role"] = role
            obj.name = f"{index:04} • {role} • {part}"
        obj["LDraw part"] = part
        obj["LDraw color"] = color
        obj["Assembly step"] = step
        obj.material_slots[0].link = "OBJECT"
        obj.material_slots[0].material = materials[color]
        raw = Matrix([rotation[:3], rotation[3:6], rotation[6:]])
        transform = (axes @ raw @ axes.transposed()).to_4x4()
        transform.translation = axes @ Vector((x, y, z)) / 20
        obj.matrix_world = transform
        corners.extend(transform @ Vector(p) for p in obj.bound_box)
        if step > 1:
            for prop in ("hide_render", "hide_viewport"):
                setattr(obj, prop, True)
                obj.keyframe_insert(data_path=prop, frame=step - 1)
                setattr(obj, prop, False)
                obj.keyframe_insert(data_path=prop, frame=step)
    lo = Vector([min(v[i] for v in corners) for i in range(3)])
    hi = Vector([max(v[i] for v in corners) for i in range(3)])
    center = (lo + hi) / 2
    span = max(hi - lo)
    print(f"Studio bounds, studs: {tuple(lo)} to {tuple(hi)}")

    # Continuous neutral background. Shadows and edge reflections come from the lights.
    world = bpy.data.worlds.new("Cool studio bounce")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes["Background"]
    bg.inputs[0].default_value = (0.83, 0.89, 1.0, 1)
    bg.inputs[1].default_value = 0.32
    ground = bpy.data.meshes.new("Seamless floor")
    r = span * 40
    ground.from_pydata(
        [(-r, -r, 0), (r, -r, 0), (r, r, 0), (-r, r, 0)], [], [[0, 1, 2, 3]]
    )
    ground.update()
    floor = bpy.data.objects.new("Backdrop", ground)
    studio.objects.link(floor)
    floor.location = (center.x, center.y, lo.z - 0.005)
    backdrop = material("Backdrop • slate", "293B46", 0.73, 0)
    floor.data.materials.append(backdrop)
    shader = backdrop.node_tree.nodes["Principled BSDF"]
    shader.inputs["IOR"].default_value = 1.2
    nodes, links = backdrop.node_tree.nodes, backdrop.node_tree.links
    position = nodes.new("ShaderNodeNewGeometry")
    falloff = nodes.new("ShaderNodeVectorMath")
    falloff.operation = "DISTANCE"
    falloff.inputs[1].default_value = (
        center.x - 0.16 * span,
        center.y + 0.12 * span,
        floor.location.z,
    )
    links.new(position.outputs["Position"], falloff.inputs[0])
    radius = nodes.new("ShaderNodeMapRange")
    radius.inputs["From Max"].default_value = span * 0.90
    links.new(falloff.outputs["Value"], radius.inputs["Value"])
    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "EASE"
    ramp.color_ramp.elements[0].color = (*linear_rgb("364953"), 1)
    ramp.color_ramp.elements[1].color = (*linear_rgb("17252F"), 1)
    links.new(radius.outputs["Result"], ramp.inputs[0])
    links.new(ramp.outputs[0], shader.inputs["Base Color"])

    def aim(obj, point):
        obj.rotation_euler = (point - obj.location).to_track_quat("-Z", "Y").to_euler()

    def softbox(name, source, power, width, height, color):
        lamp = bpy.data.lights.new(name, "AREA")
        lamp.shape = "RECTANGLE"
        lamp.size, lamp.size_y = width * span, height * span
        lamp.energy = power * span * span
        lamp.color = color
        obj = bpy.data.objects.new(name, lamp)
        studio.objects.link(obj)
        obj.location = center + Vector(source) * span
        aim(obj, center)

    softbox("Key • upper left", (-0.70, -0.75, 1.40), 56, 0.88, 0.82, (1.0, 0.92, 0.82))
    softbox(
        "Fill • camera right", (0.75, -0.85, 0.68), 17, 0.84, 1.12, (0.79, 0.89, 1.0)
    )
    softbox("Strip • rim", (0.36, 0.80, 1.25), 54, 1.14, 0.36, (1.0, 0.95, 0.88))

    def camera(name, target, direction, width=None):
        lens = bpy.data.cameras.new(name)
        lens.type = "ORTHO"
        lens.clip_end = max(1000, span * 10)
        obj = bpy.data.objects.new(name, lens)
        studio.objects.link(obj)
        obj.location = target + Vector(direction).normalized() * span * 2.5
        aim(obj, target)
        if width is None:
            # A long-lens perspective keeps the front tape readable without
            # exaggerating the near end of the chassis. Fit the actual assembly.
            lens.type = "PERSP"
            lens.sensor_fit = "HORIZONTAL"
            distance = (obj.location - target).length
            inverse = obj.rotation_euler.to_matrix().transposed()
            view = [inverse @ (p - target) for p in corners]
            projected = [p * (distance / (distance - p.z)) for p in view]
            x0, x1 = min(p.x for p in projected), max(p.x for p in projected)
            y0, y1 = min(p.y for p in projected), max(p.y for p in projected)
            ratio = scene.render.resolution_x / scene.render.resolution_y
            width = max(x1 - x0, (y1 - y0) * ratio) * 1.13
            lens.lens = lens.sensor_width * distance / width
            lens.shift_x = (x0 + x1) / (2 * width)
            lens.shift_y = (y0 + y1) / (2 * width)
        else:
            lens.ortho_scale = width
        return obj

    hero = camera("01 • Complete machine", center, (0.42, -1.0, 0.62))
    # The two read fingers and the writing guides meet the tape at X=120 LDU.
    # Include the transverse shaft, both rocker pairs and the shifter wheel.
    detail_focus = axes @ Vector((215, -138, -42)) / 20
    detail = camera("02 • Reader and tape", detail_focus, (0.28, -1.0, 0.87), 32.0)
    scene.frame_start, scene.frame_end = 1, max(steps)
    for step in steps:
        scene.timeline_markers.new(steps[step].name, frame=step)
    scene.frame_set(scene.frame_end)
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == "VIEW_3D":
                view = area.spaces.active
                view.shading.color_type = "MATERIAL"
                view.overlay.show_overlays = False
                view.region_3d.view_perspective = "CAMERA"
    scene.camera = hero
    scene.render.filepath = "//preview.png"
    if not proof:
        bpy.ops.wm.save_as_mainfile(filepath=str(out / "model.blend"), compress=True)
    # Keep the saved scene portable across CPU workstations and use Metal when available.
    if sys.platform == "darwin":
        prefs = bpy.context.preferences.addons["cycles"].preferences
        try:
            prefs.compute_device_type = "METAL"
            prefs.refresh_devices()
            has_metal = any(d.type == "METAL" for d in prefs.devices)
            if has_metal:
                for d in prefs.devices:
                    d.use = d.type == "METAL"
                scene.cycles.device = "GPU"
        except TypeError:
            pass
    for filename, camera_obj in (("preview.png", hero), ("detail.png", detail)):
        scene.camera = camera_obj
        scene.render.filepath = str(out / filename)
        bpy.ops.render.render(write_still=True)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--model", type=Path, default=HERE / "model.ldr")
    parser.add_argument("--out", type=Path, default=HERE)
    parser.add_argument("--blender")
    parser.add_argument("--proof", action="store_true")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(exist_ok=True, parents=True)
    if args.proof and any(
        (out / n).exists() for n in ("preview.png", "detail.png", "model.blend")
    ):
        if out == HERE:
            parser.error("Choose a separate --out directory for proof renders")
    with tempfile.TemporaryDirectory() as workspace:
        source = Path(workspace) / "geometry.json"
        prepare(args.model, source)
        cmd = [
            blender_binary(args.blender),
            "--background",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python",
            str(Path(__file__).resolve()),
            "--",
            str(source),
            str(out),
        ]
        if args.proof:
            cmd.append("--proof")
        subprocess.run(cmd, check=True)


if __name__ == "__main__":
    if "--" in sys.argv:
        args = sys.argv[sys.argv.index("--") + 1 :]
        build_scene(
            json.loads(Path(args[0]).read_text()), Path(args[1]), "--proof" in args[2:]
        )
    else:
        main()
