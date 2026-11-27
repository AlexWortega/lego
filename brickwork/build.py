"""Validate geometry and stock as independent conditions on every placed leaf."""

import csv
import errno
import hashlib
import json
import runpy
import shutil
import subprocess
import tempfile
import warnings
from collections import Counter, defaultdict
from pathlib import Path

import bricklayer as bl
from bricklayer.ldraw.conversion import pose_to_ldraw
from bricklayer.ldraw.meshes import mesh
from bricklayer.ldraw.partdata import record

RENDER_SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "render_blender.py"


def project_model(path):
    """Open a saved export or a project containing one unambiguous LDraw model."""
    if not path.is_dir():
        return path
    models = sorted(
        p
        for p in path.iterdir()
        if p.is_file() and p.suffix.lower() in {".ldr", ".mpd"}
    )
    if not models and (path / "model/model.ldr").is_file():
        return path / "model/model.ldr"
    if len(models) != 1:
        choices = ", ".join(p.name for p in models) or "none found"
        raise ValueError(f"Pass the model file in {path} explicitly ({choices})")
    return models[0]


def saved_stock(path):
    report = path.parent / "report.json"
    if not report.is_file():
        raise ValueError(
            f"Pass --set SET or open a project with a saved report.json ({path.parent})"
        )
    try:
        data = json.loads(report.read_text())
        sets = [
            f"{r['set_num']}@{r['inventory_version']}*{r['copies']}"
            for r in data["sets"]
        ]
        spares = data["include_spares"]
        if not sets or type(spares) is not bool:
            raise ValueError("invalid stock selection")
    except (KeyError, ValueError, TypeError) as exc:
        raise ValueError(
            f"Cannot read stock selection from {report}. Pass --set SET. {exc}"
        ) from exc
    return sets, spares


def load_model(path, stock, solve_seconds=30):
    if path.suffix == ".py":
        fn = runpy.run_path(str(path)).get("build")
        if not callable(fn):
            raise ValueError("Design must define build(stock) -> bricklayer.LegoBuild")
        model = fn(stock)
    elif path.suffix.lower() == ".json":
        from .layers import solve

        model = solve(json.loads(path.read_text()), stock, seconds=solve_seconds)
    elif path.suffix.lower() in {".ldr", ".mpd"}:
        text = path.read_text(encoding="utf-8-sig")
        if any(
            line.split() and line.split()[0] not in {"0", "1"}
            for line in text.splitlines()
        ):
            raise ValueError(
                "Inventory validation accepts part references and MPD submodels only"
            )
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            model = bl.from_ldraw(text)
    else:
        raise ValueError("Expected a .json layer design, .py, .ldr or .mpd")
    if not isinstance(model, bl.LegoBuild) or not model.brick_count:
        raise ValueError("Design returned no LEGO pieces")
    return model


def step_numbers(model):
    """One top-level assembly step per flattened part, including repeated submodels."""
    return [
        step
        for step, placements in enumerate(model.steps, 1)
        for p in placements
        for _ in range(
            p.content.brick_count if isinstance(p.content, bl.LegoBuild) else 1
        )
    ]


def audit(model, stock, check_order=False):
    leaves = model.flattened_placements
    indices = {id(leaf): i for i, leaf in enumerate(leaves, 1)}
    # Only exact part IDs and mapped SDK colors, never charge a lookalike mold/color.
    eligible = {}
    for row in stock.rows():
        if row["ldraw_id"] and row["sdk_color"]:
            key = row["ldraw_id"], bl.Color[row["sdk_color"]].ldraw_id
            if key in eligible:
                raise ValueError(f"Ambiguous inventory mapping for {key}")
            eligible[key] = row
    if any(not isinstance(p.content.color, bl.Color) for p in leaves):
        raise ValueError("The design contains custom or unmapped LDraw colors")
    used = Counter((p.content.ldraw_id, p.content.color.ldraw_id) for p in leaves)
    colors = {
        bl.Color[sdk].ldraw_id: (code, name)
        for code, (name, sdk) in stock.colors.items()
        if sdk
    }
    bom = []
    for (part, code), qty in sorted(used.items()):
        row = eligible.get((part, code))
        available = row["quantity"] if row else 0
        if row:
            part_num, color_id, color = row["part_num"], row["color_id"], row["color"]
        else:
            # The exact mapped part and color may exist in the catalog but not in these boxes.
            mapped = stock.db.execute(
                "SELECT part_num FROM parts WHERE ldraw_id=? ORDER BY part_num=? DESC,part_num LIMIT 1",
                (part, part),
            ).fetchone()
            part_num = mapped[0] if mapped else None
            color_id, color = colors.get(code, (None, None))
        bom.append(
            dict(
                ldraw_id=part,
                ldraw_color=code,
                part_num=part_num,
                name=bl.PartSpec(part).name,
                color_id=color_id,
                color=color,
                used=qty,
                available=available,
                missing=max(0, qty - available),
            )
        )
    collisions = [
        [indices[id(a)], indices[id(b)]] for a, b in model.colliding_placements
    ]
    floating = [indices[id(p)] for p in model.floating_placements]
    components = [[indices[id(p)] for p in comp] for comp in model.connected_components]
    steps = step_numbers(model)
    unjoined = []
    if check_order:
        # SDK 0.1.0 uses this cached mating graph for connected_components, too.
        joined = {max(a, b) for a, b in model._mating.pairs}
        unjoined = [i + 1 for i in range(1, len(leaves)) if i not in joined]
    problems = set(floating) | set(unjoined)
    problems.update(i for pair in collisions for i in pair)
    if len(components) > 1:
        problems.update(comp[0] for comp in components)
    shortage = sum(r["missing"] for r in bom)
    report = dict(
        valid=not (collisions or floating or shortage or unjoined)
        and len(components) == 1,
        pieces=len(leaves),
        steps=len(model.steps),
        lots=len(bom),
        missing=shortage,
        collisions=collisions,
        floating=floating,
        components=len(components),
        component_members=components if len(components) > 1 else [],
        sets=[
            dict(set_num=p, inventory_version=v, copies=q)
            for (p, v), q in stock.selected.items()
        ],
        include_spares=stock.spares,
        bom=bom,
    )
    if problems:
        report["locations"] = {
            str(i): dict(
                step=steps[i - 1],
                part=leaves[i - 1].content.ldraw_id,
                ldraw_color=leaves[i - 1].content.color.ldraw_id,
                origin_xyz=[round(v, 6) for v in leaves[i - 1].pose.translation],
            )
            for i in sorted(problems)
        }
    if check_order:
        report["unattached_in_order"] = unjoined
    return report


def summary(report):
    status = "OK" if report["valid"] else "FAIL"
    lines = [
        f"{status} | {report['pieces']} pieces | {report['steps']} steps | "
        f"components: {report['components']} | {len(report['collisions'])} collisions | "
        f"{len(report['floating'])} floating | {report['missing']} missing"
    ]

    def part(i):
        p = report["locations"][str(i)]
        return f"#{i} {p['part']} (step {p['step']}, origin {p['origin_xyz']})"

    for a, b in report["collisions"][:4]:
        lines.append(f"Collision: {part(a)} / {part(b)}")
    for i in report["floating"][:4]:
        lines.append(f"Floating: {part(i)}")
    if report["components"] > 1:
        for group in report["component_members"][:4]:
            lines.append(f"Component of {len(group)}: {part(group[0])}")
    if "unattached_in_order" in report:
        ids = report["unattached_in_order"]
        lines.append(f"Placed before a connection to earlier parts: {len(ids)}")
        lines.extend(part(i) for i in ids[:4])
    missing = [r for r in report["bom"] if r["missing"]]
    for r in missing[:6]:
        lines.append(
            f"Missing {r['missing']} x {r['part_num'] or r['ldraw_id']} "
            f"({r['color'] or 'LDraw ' + str(r['ldraw_color'])}, have {r['available']})"
        )
    if (
        len(report["collisions"]) > 4
        or len(report["floating"]) > 4
        or report["components"] > 4
        or len(report.get("unattached_in_order", [])) > 4
        or len(missing) > 6
    ):
        lines.append(
            "Showing the first issues in each group. Use --format json for all positions and quantities."
        )
    return "\n".join(lines)


def render(model, target, timeout=600, *, camera_direction=None):
    blender = (
        shutil.which("blender") or "/Applications/Blender.app/Contents/MacOS/Blender"
    )
    if not Path(blender).is_file():
        raise ValueError(
            "Install Blender or add its executable to PATH to render a PNG"
        )
    scene = {"meshes": {}, "instances": [], "steps": len(model.steps)}
    if camera_direction is not None:
        scene["camera_direction"] = list(camera_direction)
    for step, p in zip(step_numbers(model), model.flattened_placements, strict=True):
        e = p.content
        if e.ldraw_id not in scene["meshes"]:
            geo = mesh(e.ldraw_id)
            scene["meshes"][e.ldraw_id] = [geo.vertices.tolist(), geo.faces.tolist()]
        rotation, translation = pose_to_ldraw(record(e.ldraw_id).ldraw_pose(p.pose))
        scene["instances"].append(
            [
                e.ldraw_id,
                e.color.rgb,
                rotation.tolist(),
                translation.tolist(),
                getattr(getattr(e.color, "finish", None), "name", None)
                == "TRANSPARENT",
                step,
            ]
        )
    with tempfile.TemporaryDirectory() as tmp:
        payload = Path(tmp) / "geometry.json"
        payload.write_text(json.dumps(scene))
        command = [
            blender,
            "-b",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "-P",
            str(RENDER_SCRIPT),
            "--",
            str(payload),
            str(target.resolve()),
        ]
        try:
            result = subprocess.run(
                command, capture_output=True, text=True, timeout=timeout
            )
        except subprocess.TimeoutExpired as exc:
            raise ValueError(
                f"Blender exceeded {timeout}s. Adjust --timeout or build without --render."
            ) from exc
        if (
            result.returncode
            or not target.is_file()
            or not target.with_name("model.blend").is_file()
        ):
            raise ValueError(
                "Blender render failed\n" + (result.stdout + result.stderr)[-3000:]
            )


def write_donors(path, bom, stock):
    columns = [f"{number}@{version}" for number, version in stock.by_set]
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["part_num", "color_id", "color", "name", "needed", *columns])
        for r in bom:
            key = r["part_num"], r["color_id"]
            remaining = r["used"]
            allocation = []
            for counts in stock.by_set.values():
                take = min(remaining, counts[key])
                allocation.append(take)
                remaining -= take
            if remaining:
                raise ValueError(
                    f"Inconsistent donor stock for {key}: {remaining} missing"
                )
            writer.writerow([*key, r["color"], r["name"], r["used"], *allocation])


def write_steps(path, model, bom):
    rows = {(r["ldraw_id"], r["ldraw_color"]): r for r in bom}
    groups = defaultdict(list)
    for i, (step, placement) in enumerate(
        zip(step_numbers(model), model.flattened_placements, strict=True), 1
    ):
        e = placement.content
        groups[step, e.ldraw_id, e.color.ldraw_id].append(i)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(
            ["step", "part_num", "color_id", "color", "name", "needed", "placements"]
        )
        for (step, part, color), indices in groups.items():
            r = rows[part, color]
            writer.writerow(
                [
                    step,
                    r["part_num"],
                    r["color_id"],
                    r["color"],
                    r["name"],
                    len(indices),
                    " ".join(map(str, indices)),
                ]
            )


def file_hash(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def verified_output(out, request, filenames):
    try:
        manifest = json.loads((out / ".build.json").read_text())
        if (
            manifest["request"] == request
            and set(manifest["files"]) == set(filenames)
            and all(
                file_hash(out / name) == manifest["files"][name] for name in filenames
            )
        ):
            return out
    except (KeyError, TypeError, ValueError, OSError):
        pass
    raise ValueError(
        f"Output {out} contains a different, edited or incomplete build. Choose a new --out directory."
    )


def export(
    model, report, out, preview, *, stock=None, name="model", render_timeout=600
):
    if not report["valid"]:
        raise ValueError("Only a validated model can be exported")
    parent = (
        out.parent
        if out is not None
        else Path(__file__).resolve().parents[1] / "builds"
    )
    parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        stage = Path(tmp) / "build"
        stage.mkdir()
        bl.write_ldraw(model, stage / "model.ldr")
        with (stage / "bom.csv").open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=report["bom"][0].keys())
            writer.writeheader()
            writer.writerows(report["bom"])
        (stage / "report.json").write_text(json.dumps(report, indent=2) + "\n")
        write_steps(stage / "steps.csv", model, report["bom"])
        if stock is not None:
            write_donors(stage / "donor-parts.csv", report["bom"], stock)
        inputs = {p.name: file_hash(p) for p in sorted(stage.iterdir())}
        filenames = list(inputs)
        if preview:
            inputs["renderer"] = file_hash(RENDER_SCRIPT)
            filenames.extend(("preview.png", "model.blend"))
        request = hashlib.sha256(
            json.dumps(inputs, sort_keys=True).encode()
        ).hexdigest()
        if out is None:
            out = parent / f"{name}-{request[:12]}"
        if out.exists():
            return verified_output(out, request, filenames)
        if preview:
            render(model, stage / "preview.png", render_timeout)
        hashes = {name: file_hash(stage / name) for name in filenames}
        (stage / ".build.json").write_text(
            json.dumps({"request": request, "files": hashes})
        )
        try:
            stage.rename(out)
        except OSError as exc:
            if exc.errno not in (errno.EEXIST, errno.ENOTEMPTY):
                raise
            return verified_output(out, request, filenames)
    return out
