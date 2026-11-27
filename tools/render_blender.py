"""Offline studio render of the exact BrickLayer meshes and LDraw transforms."""

import json
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

payload, target = sys.argv[sys.argv.index("--") + 1 :]
data = json.loads(Path(payload).read_text())
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.engine = "CYCLES"
scene.cycles.samples = 24
scene.cycles.use_denoising = True
scene.render.resolution_x, scene.render.resolution_y = 1000, 800
scene.render.resolution_percentage = 100
scene.world = bpy.data.worlds.new("Studio")
scene.world.use_nodes = True
scene.world.node_tree.nodes["Background"].inputs[0].default_value = (
    0.72,
    0.81,
    0.94,
    1,
)
scene.world.node_tree.nodes["Background"].inputs[1].default_value = 0.45
# LDraw (X right, Y down, Z depth) to upright Blender coordinates, one unit per stud.
axes = Matrix(((1, 0, 0), (0, 0, 1), (0, -1, 0)))
meshes = {}
for part, (verts, faces) in data["meshes"].items():
    m = bpy.data.meshes.new(part)
    m.from_pydata([axes @ Vector(v) / 20 for v in verts], [], faces)
    m.materials.append(None)
    m.update()
    meshes[part] = m
materials = {}
corners = []
steps = []
for i in range(1, data["steps"] + 1):
    group = bpy.data.collections.new(f"Step {i:03}")
    scene.collection.children.link(group)
    steps.append(group)
for i, (part, rgb, rot, pos, transparent, step) in enumerate(data["instances"], 1):
    obj = bpy.data.objects.new(f"{i:04} {part}", meshes[part])
    steps[step - 1].objects.link(obj)
    if step > 1:
        for prop in ("hide_render", "hide_viewport"):
            setattr(obj, prop, True)
            obj.keyframe_insert(data_path=prop, frame=step - 1)
            setattr(obj, prop, False)
            obj.keyframe_insert(data_path=prop, frame=step)
    matrix = (axes @ Matrix(rot) @ axes.transposed()).to_4x4()
    matrix.translation = axes @ Vector(pos) / 20
    obj.matrix_world = matrix
    key = rgb, transparent
    if key not in materials:
        mat = bpy.data.materials.new(rgb)
        mat.use_nodes = True
        shader = mat.node_tree.nodes["Principled BSDF"]
        channels = [int(rgb[i : i + 2], 16) / 255 for i in (0, 2, 4)]
        linear = [
            v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
            for v in channels
        ]
        shader.inputs["Base Color"].default_value = (*linear, 1)
        shader.inputs["Roughness"].default_value = 0.23
        shader.inputs["Transmission Weight"].default_value = 0.48 if transparent else 0
        shader.inputs["IOR"].default_value = 1.46
        mat.diffuse_color = (*linear, 1)
        if transparent:
            # Let the interior remain visible through both walls of a thick canopy.
            nodes = mat.node_tree.nodes
            clear = nodes.new("ShaderNodeBsdfTransparent")
            clear.inputs[0].default_value = (*linear, 1)
            mix = nodes.new("ShaderNodeMixShader")
            mix.inputs[0].default_value = 0.20
            shader.inputs["Transmission Weight"].default_value = 1.0
            mat.node_tree.links.new(clear.outputs[0], mix.inputs[1])
            mat.node_tree.links.new(shader.outputs[0], mix.inputs[2])
            mat.node_tree.links.new(
                mix.outputs[0], nodes["Material Output"].inputs["Surface"]
            )
        materials[key] = mat
    obj.material_slots[0].link = "OBJECT"
    obj.material_slots[0].material = materials[key]
    corners.extend(matrix @ Vector(p) for p in obj.bound_box)

lo = Vector([min(v[a] for v in corners) for a in range(3)])
hi = Vector([max(v[a] for v in corners) for a in range(3)])
center = (hi + lo) / 2
size = max(hi - lo)
bpy.ops.mesh.primitive_plane_add(
    size=size * 200, location=(center.x, center.y, lo.z - 0.01)
)
ground = bpy.data.materials.new("Warm porcelain")
ground.diffuse_color = (0.30, 0.39, 0.45, 1)
bpy.context.object.data.materials.append(ground)


def aim(obj, point):
    obj.rotation_euler = (point - obj.location).to_track_quat("-Z", "Y").to_euler()


def light(name, offset, power, width):
    light_data = bpy.data.lights.new(name, "AREA")
    light_data.energy = power * size**2
    light_data.shape = "DISK"
    light_data.size = width * size
    obj = bpy.data.objects.new(name, light_data)
    scene.collection.objects.link(obj)
    obj.location = center + Vector(offset) * size
    aim(obj, center)


light("Softbox", (-0.7, -1.1, 1.8), 85, 1.3)
light("Fill", (1.6, -0.5, 1.1), 40, 1.1)
light("Rim", (0.4, 1.5, 1.7), 90, 1.0)
cam_data = bpy.data.cameras.new("Camera")
cam = bpy.data.objects.new("Camera", cam_data)
scene.collection.objects.link(cam)
cam.location = center + Vector(data.get("camera_direction", (0.82, -1.6, 0.90))) * size * 2
aim(cam, center)
cam_data.type = "ORTHO"
cam_data.clip_end = max(1000, size * 10)
camera_basis = cam.rotation_euler.to_matrix().transposed()
view = [camera_basis @ (v - center) for v in corners]
mid = [(max(v[i] for v in view) + min(v[i] for v in view)) / 2 for i in (0, 1)]
cam.location += camera_basis.transposed() @ Vector((*mid, 0))
width, height = [max(v[i] for v in view) - min(v[i] for v in view) for i in (0, 1)]
cam_data.ortho_scale = max(width, height * 1.25) * 1.14
scene.camera = cam
scene.frame_end = max(1, data["steps"])
scene.frame_set(scene.frame_end)
for area in bpy.context.screen.areas:
    if area.type == "VIEW_3D":
        view = area.spaces.active
        view.shading.color_type = "MATERIAL"
        view.overlay.show_overlays = False
        view.region_3d.view_rotation = cam.rotation_euler.to_quaternion()
        view.region_3d.view_location = center
        view.region_3d.view_distance = size * 1.6
scene.render.filepath = "//preview.png"
bpy.ops.wm.save_as_mainfile(filepath=str(Path(target).with_name("model.blend")))
scene.render.filepath = target
bpy.ops.render.render(write_still=True)
