---
name: lego-workbench
description: Design, render, revise and validate LEGO models with the Mecabricks workbench. Use for LDraw assemblies, box inventories, connector placement, Technic gearing and mechanical prototypes, including checks on eva01.
---

# LEGO Workbench

Use `scripts/lego` beside this SKILL.md as the entry point. Set `LEGO` to its absolute path when running the examples. Local commands use the checkout's CLI, catalog and environment. Paths to models and output files are relative to your working directory. The launcher finds the checkout in its source tree or via the registered `mecabricks-local` marketplace. Set `MECABRICKS_ROOT` to select another checkout. Read its `AGENTS.md` for project-specific instructions. `"$LEGO" --repo` prints the checkout location.

## Choose parts and place them

- For specified donor sets, start with `"$LEGO" parts 'Technic Brick'`, `"$LEGO" inventory --set '7052,76901*2' --usable` and `"$LEGO" sources 3001`. Keep the user's inventory/version selection for verification. For a free palette, use `"$LEGO" palette 'gear rack' 'technic axle' 'technic brick' --connectors` and report the actual BOM.
- Inspect `"$LEGO" part NUMBER --connectors` before positioning a wheel, axle or hinge. Raw LDraw uses 20 units per stud and 8 per plate, with Y down. `brickwork.draft.Draft.add(part, color, x, z, base, yaw)` takes stud centers, base in plates and yaw in degrees. `stock.place(model, part, color, x, y, z_plates, turn)` uses quarter turns. Look at `examples/lighthouse.py` or `examples/penguin.json` in the checkout for inventory-limited models.
- For set builds, run `"$LEGO" check DESIGN --set SETS --format summary`. Fix reported collisions and shortages. Add `--order` to check an intended one-part-at-a-time sequence. Deliver `"$LEGO" build DESIGN --set SETS --render --format summary`, including the actual inventory check and the rendered PNG. For an existing project directory with `report.json`, the CLI restores the inventory automatically.

## Review geometry and demonstrate motion

1. Save a free-palette draft as `candidate.ldr`. Run `"$LEGO" preview candidate.ldr --save draft --out draft.png`, open the four views, and refine under a fresh revision name. Promote the reviewed pose with `"$LEGO" keep draft --model model.ldr` in the project directory.
2. For Technic, run `"$LEGO" mechanism candidate.ldr --compact` on the transmission, then repeat on `model.ldr` after adding the frame. Use `--sweep` for supported gear-pair sweeps. Run `"$LEGO" connections model.ldr` and `"$LEGO" inspect model.ldr --issues 4`. Investigate collisions and groups. Identify free-moving bodies and unsupported contacts by part number if they explain any findings.
3. For a sequenced mechanism, list its physical inputs, state storage and outputs. Exercise representative transitions and boundaries. Check the actual indexed positions, contacts and clearance over travel where possible. A transition-table replay checks the program. Report linkage, actuation, tolerances and prototype tests separately as their evidence becomes available.

## Run LDraw checks on eva01

```sh
"$LEGO" --eva01 mechanism model.ldr --compact
"$LEGO" --eva01 connections model.ldr
"$LEGO" --eva01 inspect model.ldr --issues 4
```

These commands stream one self-contained LDraw/MPD file over the `eva01` SSH alias to the checkout's dedicated Docker socket. Each check runs in an isolated CPU container from `brickwork-sol:2` and prints the CLI report to stdout. Save reports locally using shell redirection. Use local mode for authoring, inventory, previews and output files. The client needs the `eva01` SSH alias. The server needs the LEGO Docker socket and solver image. For local setup use `uv sync --frozen --python 3.11` and `./lego sync` in the checkout.
