# Build LEGO models from the sets you own

## [Ridel’s mechanical Turing machine in LEGO](projects/ridel-turing-machine/README.md)

A hinged tape carries three-position pegs past two feelers. Seven hammers read a removable program board with nine rows, one per state and symbol. Explore the lift, change the program pins and watch a binary increment. The project includes the CAD reconstruction, a working program simulator and measurements of which motions the LEGO mechanism can transmit.

[![LEGO interpretation of Richard Ridel’s machine with an upright program board and hinged tape](projects/ridel-turing-machine/preview.png)](projects/ridel-turing-machine/README.md)

[Download the model, renders and offline viewers](https://raw.githubusercontent.com/AlexWortega/lego/main/projects/ridel-turing-machine.zip) · [Earlier single-state machine](projects/mechanical-turing-machine/README.md) · [Install the Mecabricks Workbench plugin](plugins/mecabricks-workbench/README.md)

This repository gives Codex a local parts catalog, builder and checker. Try “Build a harbor crane from one 10696 and two 11001 sets, save the model and show me the render.” The output includes an LDraw model with assembly steps, a bill of materials, a validation report and a PNG.

## Install the Codex skill

Install Git and [uv](https://docs.astral.sh/uv/), then run these commands to set up Python 3.11, fetch the public parts catalog and check the lighthouse example.

```sh
git clone https://github.com/AlexWortega/lego.git ~/.codex/skills/lego
cd ~/.codex/skills/lego
uv sync --frozen --python 3.11
./lego sync
./lego check examples/lighthouse.py --set 10696 --format summary
```

Start a new Codex session and try “$lego build a lighthouse from set 10696.” For terminal use, clone the repository into any directory. Quick previews require a C compiler. To export a PNG and a Blender scene with `build --render`, install Blender.

## Quick start

```sh
./lego check projects/space-cruiser-xl --order
./lego check projects/space-cruiser --set 76901
./lego part 6002 --connectors
./lego build projects/space-cruiser --render
```

The first command checks the large cruiser's 1,470 parts in its 237 assembly steps against the saved set selection. The second lists what the compact cruiser is missing if you have only a Toyota GR Supra set. The third shows a part's physical bounds, mounting dimensions and connector locations. The fourth exports the model, a parts breakdown by donor set and a Blender scene. Each frame on the Blender timeline corresponds to an assembly step.

## Example builds

| Model | Set | Parts | Steps | Design | Output |
|---|---|---:|---:|---|---|
| Lighthouse with a pier and keeper's cottage | 10696-1 | 51 | 7 | [Python](examples/lighthouse.py) | [LDraw](examples/harbor-light/model.ldr) · [PNG](examples/harbor-light/preview.png) · [BOM](examples/harbor-light/bom.csv) |
| Penguin | 11030-1 | 50 | 8 | [Layer grid](examples/penguin.json) | [LDraw](examples/penguin/model.ldr) · [PNG](examples/penguin/preview.png) · [BOM](examples/penguin/bom.csv) |

The lighthouse design specifies each part and where to place it. The penguin design specifies its shape and colors, and the solver finds a brick layout. Both builds passed the inventory, geometry and connectivity checks. Open either `.ldr` in BrickLink Studio or LeoCAD to follow the `0 STEP` markers.

## Find parts and choose sets

```sh
./lego sets 'Medium Creative Brick Box'
./lego parts 'Brick 2 x 4'
./lego sources 3001 --color 4 --limit 10
./lego inventory --set 10696 --set '11001-1*2' --format csv
./lego inventory --set 10696 --part 3001 --usable
```

Use `sources` to find sets containing a part and see how many copies each provides. Catalog commands take Rebrickable color IDs. Repeat `--set` or pass a comma-separated list such as `--set '7052,76901*2'`. A multiplier after `*` selects the number of boxes. The default inventory is the first published version. For example, `--set '10696-1@2*3'` selects three boxes of inventory version 2. The catalog expands nested sets and minifigures into individual parts. Add `--spares` to include spare pieces.

The November 25, 2026 catalog snapshot contains 65,040 part numbers and 28,692 sets. After `./lego sync`, `data/parts.csv` lists the number, name, category and matching LDraw ID for each catalog entry. The builder matches exact part numbers and normalized color names. The snapshot maps 5,421 part numbers to geometry and 83 color names to supported colors. The full inventory also lists unmapped items. The builder can use 476 of the 484 standard pieces in 10696-1 and all 1,000 pieces in 11030-1. [Rebrickable catalog](https://rebrickable.com/downloads/) · [BrickLayer geometry and connectors](https://github.com/AvaLovelace1/brickwright)

## Build a new model

```sh
./lego build examples/penguin.json --set 11030 --render --out builds/my-penguin
./lego build examples/lighthouse.py --set 10696 --render --out builds/my-lighthouse
./lego check builds/my-lighthouse/model.ldr --set 10696
```

**Layer grids.** In a JSON design, `palette` maps characters to color IDs and `layers` lists layers from bottom to top. Each letter occupies one stud in plan and one brick in height. A dot leaves the cell empty. Rows run from front to back. The solver uses rectangular bricks from the selected boxes, minimizes the part count and checks that the bricks connect. Set the search budget with `--solve-seconds` (default 30). The solver detects gaps and handles single-layer shapes before optimization. When searching for a connected layout, each pass adds a constraint at a joint. If the same dead end recurs, the solver stops and reports the cause.

**Python designs.** Define `build(stock)` in a local Python file and return a `bricklayer.LegoBuild`. Use `stock.place(model, 3020, 71, x, y, z_plates, turn=0)` for grid placement. X and Y are in studs, height is in plates and rotation is in quarter turns. `stock.rows()` lists part numbers, colors and quantities. `stock.element("3001", 4)` retrieves a red brick from the selected stock. Use `model.connect` for angled parts and offset connections. The lower-level `model.add` grid uses studs for X and Y and brick heights for Z. One plate is `1/3` of a brick high. Run `.venv/bin/python -m bricklayer` for the full reference.

### Check a build

`check` accepts a source design, an LDraw/MPD file or a project directory. In a directory it looks for a single LDraw/MPD file or a nested `model/model.ldr`. It restores the set selection from `report.json` beside the model. An explicit `--set` replaces that selection. The standard inventory is the default. Restoring a saved build also restores its spare-parts setting.

Use `--format summary` for the result, the first conflicts, shortages and affected placements. Use `--format json` for all collision pairs, connected components, the bill of materials and the positions of problem parts. Placement numbers start at one and follow the flattened LDraw order. Step numbers refer to the top-level model. The `origin_xyz` field gives the part's local origin in BrickLayer world coordinates, with X and Y in studs and Z in brick heights. The default is a summary for a directory or interactive terminal, and JSON for a single file in a script or pipeline.

Add `--order` when building one piece at a time. After the first piece, each part in flattened order must attach to at least one earlier part. Use plain `check` for designs assembled from separate modules. Structural strength and clearance along the insertion path require separate checks.

### Export the model

`build` writes `model.ldr`, `bom.csv`, `steps.csv`, `report.json` and `donor-parts.csv`. For each step, `steps.csv` lists part numbers, colors and quantities. The IDs in its `placements` column match the numbered objects in Blender. For each part and color, `donor-parts.csv` allocates quantities to the selected sets in the order you supplied them. A set column covers all selected boxes of that inventory version. Add `--render` to produce `preview.png` and `model.blend`. Open the scene and scrub the timeline to see each step.

Without `--out`, the default output path is `builds/NAME-hash`. A repeat export checks the artifact hashes after validating the model and reuses the verified files. A different build gets a different directory. If you set `--out` and then edit its files manually, choose a new output path for the next export. The builder makes the output directory available once all requested operations succeed.

The default timeout for `check` and `build` is 600 seconds, including user Python and Blender. Override it with `--timeout`. Exit code 0 indicates a successful check, 2 indicates a shortage or model error, and 124 indicates a timeout. Read and execution errors are printed to stderr.

## Mecabricks references

The reference index covers 21,608 pairs of source JSON and creator previews across 44 shards. After `./lego refs-sync`, `data/mecabricks-parts.csv` lists 16,225 unique official part references from those models' libraries. It retains Mecabricks' internal IDs and names. A single `reference` can have several internal IDs. [Dataset and dataset card](https://huggingface.co/datasets/AlexWortega/mecabricks-json-render-pairs)

```sh
./lego refs 'pine tree' --limit 5
./lego refs lighthouse --part 3001
./lego reference 01w2r5gda8W --out data/pine-example
```

`reference` extracts the source JSON and PNG, checks the JSON's SHA-256 hash and writes source information and a CSV of part instances by color. It keeps internal Mecabricks IDs, Mecabricks references and Rebrickable part numbers in separate fields. A part search matches entries in a scene's official parts library. Previews for new builds are rendered locally from their geometry.

## Test the installation and fetch optional data

Run the tests from the repository root. For `--render`, Blender must be on `PATH` or in the standard macOS Applications directory.

```sh
.venv/bin/python -m unittest discover -s tests -v
```

`sync` creates the SQLite database and CSV files from Rebrickable's public downloads without an API key. Run `sync --refresh` to fetch current tables. The optional `refs-sync` command needs access to the private reference dataset through a saved Hugging Face login or `HF_TOKEN`. The dataset revision is pinned in the reference module. A full snapshot uses about 1.05 GB in the Hugging Face cache. [Reference module](brickwork/references.py)

### Benchmark Codex on larger models

Run `./lego bench prepare`, `./lego bench run --split pilot` and `./lego bench score --split pilot` to prepare tasks, run Codex through Azure and score the results. The builder uses the same catalog through `./lego parts`, `./lego part` and `./lego inspect model.ldr --views views.png`. The benchmark guide documents container setup and scoring metrics. [Benchmark guide](tools/bench/README.md)

Use `./lego bench tune --name my-pilot` to iterate on builds with visual feedback. Each experiment saves the previous build, first draft and final version in its own gallery. The pilot guide explains task selection and budgets. [Pilot guide](tools/bench/README.md#tune-the-scaffold-on-the-pilot)

For Technic builds, `./lego mechanism model.ldr --compact` reports gear seating and crank operation. Add `--sweep` to check spur-gear and worm-gear teeth for interference over one period. Run `./lego bench technic --name my-technic` to compare the result with four hidden references and save a gallery. [Technic calibration examples](tools/bench/README.md#calibrate-technic-mechanisms)
