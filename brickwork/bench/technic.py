"""Reference-blind calibration on published Technic mechanisms and a held-out-of-corpus car."""

import asyncio
import fcntl
import hashlib
import io
import re
import tempfile
import urllib.request
from pathlib import Path

from PIL import Image
from .corpus import OUT, load, save
from .runner import IMAGE, SOLVER, docker, preflight, run_one
from .scoring import score

EDU = "https://education.lego.com/en-us/lessons/advancing-with-spm/gear/"
CDN = "https://assets.education.lego.com/v3/assets/blt293eea581807678a/"
SUITE = OUT / "technic"
TECHNIC_CODEX = dict(max_calls=32, minutes=9, effort="medium")
RUN_NAME = r"[A-Za-z0-9][A-Za-z0-9_-]{0,60}"
GUIDANCE = (
    "Build the moving components first. Run ./lego mechanism candidate.ldr and check the mounted shafts, "
    "mesh geometry or rod joints against the requested motion. Coordinates are raw LDraw units (20 per stud). "
    "Basic spur gear axes are local Z and basic straight axle axes are local X. The one-piece 28T differential "
    "carrier is LDraw 62821 (catalog variants 62821a/b/c). Repair broken links before cladding; "
    "then recheck and keep the complete model."
)
CHECKPOINT = (
    "Your first deliverable is a complete draft including body, chassis, wheels and rough internals when applicable. "
    "Keep it early: write candidate.ldr and model.ldr in the same generator call before inspecting the mesh or rendering. "
    "Aim to save the complete draft within the first two minutes. Work in small edits. "
    "After each mechanical improvement, regenerate the whole assembly and keep the best complete revision."
)
CASES = {
    "compound": (
        "Двухступенчатый редуктор 9:1",
        "blt981675724332ae64/5ebae90eb2507552298a1385/gear-five.jpg",
        "Build a compact hand-cranked Technic teaching rig on two parallel blue studded beams. Show a two-stage 9:1 reduction using two 8-tooth pinions and two 24-tooth spur gears. The input turns a larger gear on an intermediate axle; a small gear keyed to that same axle drives the large output gear in a second plane. The three supported axles are parallel. Use a small red indicator or crank at the output and keep the gears exposed.",
        [
            "Two blue studded frame rails",
            "Two large driven gears and two small pinions visible",
            "Three parallel shafts across a compact frame",
            "Exposed gears and a red output marker",
        ],
    ),
    "differential": (
        "Открытый дифференциал",
        "blt8743f288371e6cd1/5ebae9074643246c23dd95a4/gear-eight.jpg",
        "Build an open Technic differential demonstrator with a long blue twin-rail handle, light-grey liftarm sides and red indicators. A longitudinal hand crank with a 20-tooth bevel pinion drives a transverse 28-tooth differential carrier. Inside it place two opposed 12-tooth bevel side gears on independent left and right half-shafts and a perpendicular 12-tooth spider gear. The carrier must drive both side gears through the spider while leaving the half-shafts free to turn at different speeds. Leave the internals visible.",
        [
            "A long blue handle with parallel rails",
            "Grey side rails around an exposed differential",
            "A crank along the handle and two transverse outputs",
            "Red pointers at the outputs",
        ],
    ),
    "worm": (
        "Червячная передача 24:1",
        "blt938a11195f0dc63d/5ebae913b594a56f303d5fe5/gear-nine.jpg",
        "Build a hand-cranked Technic worm drive on an elongated open frame. A blue double-beam grip extends behind two light-grey side rails with red cross-supports at the front. A single-start worm on the input axle meshes with a 24-tooth wheel on a perpendicular offset axle. Support both shafts in the frame so one full crank revolution advances the wheel by one tooth. Keep the gear and worm exposed, with the wheel prominent above the rails.",
        [
            "Long blue double-beam handle",
            "Light-grey parallel side rails and red cross-supports",
            "An exposed worm and large toothed wheel above the frame",
            "Input crank at the front",
        ],
    ),
    "charger": (
        "Dodge Charger с V8",
        None,
        "Build a black Technic muscle car with a long bonnet, short cabin, silver front grille and supercharger protruding above the bonnet, and four road wheels. Make a working V8 under the blower. Use two banks of four real Technic cylinders set at an angle, eight sliding pistons with eight separate connecting rods engaging eccentric crank throws on a common crankshaft line. Couple the engine to the running gear. Keep the piston and crank geometry inside the engine bay and keep the low black fastback silhouette recognizable.",
        [
            "Low black fastback muscle-car profile",
            "Long bonnet with a protruding silver supercharger",
            "Silver grille and four road wheels",
            "Cabin behind the engine bay",
        ],
    ),
}

# The original Charger brief only said "muscle car" although the case itself is named.
VEHICLE_IDENTITY = "Build Dom's Dodge Charger. Check the proportions of its nose, wheel arches, cabin pillars, roof and rear quarters in your own side and three-quarter views."


def prepare():
    from brickwork.references import extract

    for key, (title, suffix, brief, checks) in CASES.items():
        dest = SUITE / "private" / key
        dest.mkdir(parents=True, exist_ok=True)
        view = dest / "reference.png"
        if not view.exists():
            if suffix:
                with urllib.request.urlopen(CDN + suffix, timeout=30) as response:
                    im = Image.open(io.BytesIO(response.read())).convert("RGB")
                im.thumbnail((1200, 1200))
                im.save(view)
            else:
                with tempfile.TemporaryDirectory() as tmp:
                    pair = Path(tmp) / "pair"
                    meta = extract("7X2RPV49vZY", pair)
                    view.write_bytes((pair / "preview.png").read_bytes())
                    save(dest / "source.json", meta)
        grading = dict(
            brief=brief, objects=1, checks=[dict(criterion=s) for s in checks]
        )
        if suffix:
            grading["look_context"] = (
                "Grade only the LEGO assembly. Ignore the human hands holding the teaching model, including their colour, outline and occupied area. Treat hidden parts as occluded."
            )
        save(dest / "brief.json", grading)
        if suffix:
            save(
                dest / "source.json", dict(title=title, source=EDU, image=CDN + suffix)
            )


async def run(args):
    if not re.fullmatch(RUN_NAME, args.name) or args.name.lower() in {
        "private",
        "controls",
        "repairs",
    }:
        raise ValueError("Use a short alphanumeric run name")
    base = SUITE / args.name
    if args.report_only and not (base / "protocol.json").is_file():
        raise ValueError(f"No saved Technic run named {args.name}")
    base.mkdir(parents=True, exist_ok=True)
    with (base / ".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError(f"Experiment {args.name} is already running") from exc
        if args.report_only:
            from .technic_grade import report

            keys = load(base / "protocol.json").get("tasks", CASES)
            if any(not (base / k / "score.json").is_file() for k in keys):
                raise ValueError("This run is missing scores; resume it first")
            report(base)
            print(SUITE / "gallery.html")
            return
        with (SUITE / ".prepare.lock").open("a") as shared:
            fcntl.flock(shared, fcntl.LOCK_EX)
            prepare()
        await trials(args, base)


async def trials(args, base):
    from .azure import credentials

    path = base / "protocol.json"
    previous = load(path) if path.exists() else {}
    guided = args.guided if args.guided is not None else previous.get("guided", True)
    keys = list(dict.fromkeys(args.task or previous.get("tasks", CASES)))
    seed_name = args.refine_from or previous.get("refine_from")
    public_notes = base / "public-notes.txt"
    notes = (
        Path(args.design_notes).read_text().strip()
        if args.design_notes
        else (
            public_notes.read_text().strip()
            if "design_notes_sha256" in previous
            else ""
        )
    )
    if notes and (len(keys) != 1 or not seed_name):
        raise ValueError("Use --design-notes with --refine-from and a single --task")
    seeds = {}
    if seed_name:
        if (
            not re.fullmatch(RUN_NAME, seed_name)
            or seed_name.lower() == base.name.lower()
        ):
            raise ValueError("Choose a different named solver run to refine")
        source = SUITE / seed_name
        if not (source / "protocol.json").is_file():
            raise ValueError(f"No saved solver run named {seed_name}")
        for key in keys:
            submitted = source / key / "model.ldr"
            if not submitted.is_file():
                raise ValueError(f"No submitted model for {seed_name}/{key}")
            seeds[key] = [submitted, *sorted((source / key / "workspace").glob("*.py"))]
    checkpoint = (
        args.checkpoint_first
        if args.checkpoint_first is not None
        else previous.get("checkpoint_first", False)
    )
    if checkpoint and not guided:
        raise ValueError("Checkpoint-first uses the guided scaffold")
    early_guidance = (
        CHECKPOINT + " " + GUIDANCE.removeprefix("Build the moving components first. ")
    )
    guidance = early_guidance if checkpoint else GUIDANCE
    # Existing named runs always retain their original instructions.
    auto_car = (
        guided
        and args.checkpoint_first is None
        and "charger" in keys
        and (not previous or previous.get("vehicle_guidance_sha256") is not None)
    )
    image = previous.get("image")
    if not image or args.image:
        image = (
            (
                await docker(
                    "image", "inspect", "--format", "{{.Id}}", args.image or IMAGE
                )
            )
            .decode()
            .strip()
        )
    protocol = dict(
        solver=SOLVER,
        judge="gpt-5.5",
        **TECHNIC_CODEX,
        image=image,
        guided=guided,
        briefs={k: hashlib.sha256(v[2].encode()).hexdigest() for k, v in CASES.items()},
    )
    if guided:
        protocol["guidance_sha256"] = hashlib.sha256(guidance.encode()).hexdigest()
    if checkpoint:
        protocol["checkpoint_first"] = True
    if auto_car:
        protocol["vehicle_guidance_sha256"] = hashlib.sha256(
            early_guidance.encode()
        ).hexdigest()
    if keys != list(CASES):
        protocol["tasks"] = keys
    if seed_name:
        protocol["refine_from"] = seed_name
        protocol["seed_sha256"] = {
            k: {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
            for k, files in seeds.items()
        }
    if notes:
        protocol["design_notes_sha256"] = hashlib.sha256(notes.encode()).hexdigest()
    include_identity = (
        "charger" in keys
        and not seed_name
        and (not previous or "vehicle_identity_sha256" in previous)
    )
    if include_identity:
        protocol["vehicle_identity_sha256"] = hashlib.sha256(
            VEHICLE_IDENTITY.encode()
        ).hexdigest()
    if previous and previous != protocol:
        raise ValueError("Settings differ from the saved experiment; choose a new name")
    if any(not (base / k / "result.json").exists() for k in keys):
        credentials()
        await preflight(image)
        await docker(
            "image", "tag", image, "brickwork-sol:pinned-" + image.split(":")[-1][:20]
        )
    if notes:
        public_notes.write_text(notes)
    save(path, protocol)
    sem = asyncio.Semaphore(args.jobs)

    async def trial(key):
        brief = CASES[key][2]
        if include_identity and key == "charger":
            brief = VEHICLE_IDENTITY + "\n\n" + brief
        if guided:
            brief += "\n\n" + (
                early_guidance if auto_car and key == "charger" else guidance
            )
        if seed_name:
            brief += "\n\nThis is a revision of your previous complete submission. Start with cp seed/* . ; your submitted LDraw and editable Python source are there. Retain the verified internal mechanism and spend the available iterations improving the exterior. Compare your own front three-quarter and side previews and inspect the final assembly."
        if notes:
            brief += "\n\nDesign corrections:\n" + notes
        if seed_name:
            archived = base / f"{key}-solver-brief.txt"
            if archived.is_file() and archived.read_text() != brief:
                raise ValueError(
                    "The saved repair brief differs; choose a new run name"
                )
            archived.write_text(brief)
        await run_one(
            key,
            sem,
            base,
            image=image,
            **TECHNIC_CODEX,
            refine=True,
            brief_text=brief,
            seed_files=seeds.get(key, ()),
        )
        await asyncio.to_thread(score, key, base, SUITE / "private" / key)
        if seed_name and notes:
            from .visual_repair import compare, render_charger_pair

            await asyncio.to_thread(render_charger_pair, base, key, seed_name)
            await asyncio.to_thread(compare, base, key, seed_name, notes)
            await asyncio.to_thread(
                compare, base, key, seed_name, notes, against_parent=True
            )
        print(key, load(base / key / "result.json")["reason"], flush=True)

    await asyncio.gather(*(trial(k) for k in keys))
    from .technic_grade import report

    report(base)
    print(SUITE / "gallery.html")
