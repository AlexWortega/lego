# LEGO construction benchmark

Codex CLI 0.167.0 drives the repository's own ./lego against the Azure Responses deployment gpt-6.2-sol. Each solver sees a single English brief in an empty Linux container with the Rebrickable catalogue and BrickLayer. Public prompts and private evaluation files are written under **builds/sol-benchmark**.

## Run from the repository root

    ./lego sync
    ./lego bench prepare
    python3 tools/bench/image.py
    ./lego bench run --split pilot --jobs 4
    ./lego bench score --split pilot

Set `LEGO_AZURE_GROUP` and `LEGO_AZURE_RESOURCE` to your Azure resource group and account before running the hosted benchmark. After building the image, check the Docker runtime using the project interpreter.

    .venv/bin/python -c 'import asyncio; from brickwork.bench.runner import preflight; print(asyncio.run(preflight()))'

For a separate local installation, the image builder supports `--arch amd64` and `--arch arm64`. A Mac using Lima can point `DOCKER_HOST` at its VM socket. Docker Desktop also works. Preparation uses the pinned local Hugging Face snapshot, or the HF client's configured credentials to download it. Azure CLI authentication runs on the host. The configured resource needs working deployments gpt-6.2-sol (solver), gpt-5.4-mini (briefs) and gpt-5.5 (judge).

## Read the outputs

- **tasks.jsonl** contains only opaque IDs, split and English prompt. **dataset.json** identifies the revision, cohort and content hashes. **manifest.json** links each task to its source row, counts and original metadata. The HF revision is immutable. Re-preparing an existing output resumes missing tasks. New runs generate briefs from the source images. To reproduce an existing reviewed pilot, supply its `data/reviewed-pilot.json` before preparation. Regenerating briefs can change prompts and scores.
- **runs/ID/** contains model.ldr when submitted, a four-view rendering, the native JSONL trace, per-request usage, stop reason and evidence for both scores. **gallery.html** places the candidate alongside the hidden reference. **summary.json** reports denominators, token use and projected solver cost. The included pricing.json records the Azure retail meters for Global Standard in Sweden Central. Override prices with --rates INPUT CACHED OUTPUT WRITE (USD per million tokens).
- The ten pilot keys are frozen before running any solver. The other 990 form the holdout. To evaluate them, use --split holdout for both run and score. A recorded attempt is reused when resuming the same split. Archive an old run directory before repeating an experiment. Score results are cached by input hashes.
- **calibration/results.json** gives positive and perturbed controls. Run them with the project Python and **from brickwork.bench.calibrate import calibrate; calibrate()**. All physical checks are digital. A flagged connector or interference can require inspection of the SDK geometry.
- The gallery and private directory contain the answer key. Only the public prompt crosses into the solver container. The image build copies an explicit allowlist and excludes dataset caches, credentials, repository projects and source-retrieval code. The container has only loopback. A standard-IO proxy on the host forwards Responses requests to one permitted solver deployment. Trials allow up to 30 minutes and 40 client tool calls. A model response that would exceed the tool budget is withheld in full.
- Brief checking and visual comparison use separate judge requests. The brief grader receives only the candidate views and criteria. The visual grader receives only the two images. Empty or unreadable submissions score zero. An unavailable judge is reported separately with the scoring denominator. The expected number of connected objects is reference metadata, and zero means an ensemble with unknown count.

Transport errors stay in the primary cohort. Use **./lego bench run --split pilot --retry-infra** for a separate recovery attempt. These artifacts are written to **infra-retry/** without replacing the first submission. Retail cost projections refer to metered solver responses in the primary cohort. Setup, secondary attempts, brief preparation and judging are separate workloads. Primary pilot tasks are deliberately varied and the estimate is a planning approximation.

## Tune the scaffold on the pilot

    python3 tools/bench/image.py
    ./lego bench tune --name refine-v2 --task 764d48a27359a6 --task 9036df3e0f0374 --task 4963cca6344879 --jobs 3 --max-calls 72 --minutes 20

Omit --task to use all ten development briefs. A named experiment pins the image ID, public briefs, task order and budgets. Repeating the same command resumes completed trials and retries unavailable judge scores. Use a fresh name for a new configuration. A resumed primary run continues using its recorded Docker image.

The solver sees the English description, the offline catalogue, a short building guide and its own images. It uses ./lego palette to look up several shapes and their stocked LDraw colours at once. Python generators can use brickwork.draft.Draft to place parts on a stud and plate grid. A working render takes one command. The C preview rasterizer ships prebuilt in the image. On a Mac or Linux host it compiles on first use with cc.

    ./lego preview model.ldr --save draft
    ./lego preview model.ldr --angle 135 15 --out rear.png
    ./lego inspect model.ldr --issues 4

Each named preview saves a model and image under revisions/. A solver can restore an earlier model with cp revisions/NAME.ldr model.ldr. The first draft and submitted model are graded after the session with the primary four-view renderer and the original judge rubrics. The solver receives no reference picture or judge scores. The twenty-minute and 72-call defaults apply to tune. --minutes and --max-calls allow equal-budget comparisons against the primary protocol (30 minutes and 40 calls).

Open builds/sol-benchmark/experiments/NAME/gallery.html for the reference, historical baseline, first draft and final model. comparison.json reports paired means and denominators, total solver time, client calls, time until the first image appeared in a model request, and distinct image inputs. A missing historical baseline or draft is excluded from its paired comparison. Missing final submissions score zero, and unavailable judge scores are null.

Use --effort medium or --effort low to try a faster reasoning setting. The default is high. Each new experiment keeps a local Docker tag for its frozen solver image. Editable Python generators and named model revisions are collected under NAME/ID/workspace/. You can continue a particular version locally or inspect its source from the comparison gallery.

Keep work in candidate.ldr while experimenting. To accept a reviewed shape, run ./lego preview candidate.ldr --save wing-v2 and ./lego keep wing-v2. Promotion atomically replaces model.ldr and keeps a usable submission while the next candidate is being edited.

To resume or regenerate the gallery later, just give the experiment name. For example, ./lego bench tune --name refine-v2 reuses the recorded tasks and settings.

For quick drafts use ./lego bench tune --name quick-drafts --effort medium --draft-only. At the next solver request after revisions/draft.ldr has been saved, the host submits that checkpoint and skips the remaining model turns. The same hidden-reference grader evaluates it. The recorded stop reason is draft_ready.

## Calibrate Technic mechanisms

    ./lego bench technic --name baseline --no-guided --jobs 3
    ./lego bench technic --name guided --guided --jobs 3
    ./lego bench technic --name checkpoint --task charger --checkpoint-first
    ./lego bench technic --name guided --report-only
    ./lego mechanism builds/sol-benchmark/technic/guided/differential/model.ldr --compact

Open `builds/sol-benchmark/technic/gallery.html` for the paired models, views, mechanical evidence, per-run summaries and controls. Each new run pins its solver image. Use `--image` with the digest in a saved protocol to repeat that environment under a new name. Both modes use Codex with GPT-6.2-Sol at medium effort, 32 client tool calls and nine minutes per model. Each run uses the most recently kept submission, including after a limit. A fresh guided run starts with moving parts on the three teaching rigs and asks for an early complete vehicle on the Charger. Use `--no-checkpoint-first` to request mechanism-first on all four, or `--checkpoint-first` to require an early entire model on each selected task. Existing named runs retain their original guidance. Both solvers see only the text and their own work. GPT-5.5 grades visual likeness using the hidden reference. For educational illustrations it is instructed to ignore hands.

The four cases form a separate development suite outside the frozen 1,000-model benchmark. G5, G8 and G9 cover a compound 9:1 reduction, a 28T open differential with independent outputs, and a 24:1 worm drive. The fourth case uses a car with eight crank-driven pistons from Mecabricks, model `7X2RPV49vZY`. [LEGO Education gear models](https://education.lego.com/en-us/lessons/advancing-with-spm/gear/) · [Dom’s Dodge Charger on Mecabricks](https://www.mecabricks.com/en/models/7X2RPV49vZY)

The mechanical verifier uses LDraw coordinates (20 units per stud). It checks gear pitch, orientation, overlapping keyed shafts, and through-hole bearings. For V8s it checks distinct pistons, rods and bores on a connected set of crank webs, solving the slider position in five-degree increments over one turn. See `mechanics.json` for part indices, shaft positions and predicted stroke. A positive result identifies the modelled linkage. The report also gives BrickLayer contacts and connected components for the full model. The optional `--sweep` samples each spur or worm mesh at 25 poses per tooth period and reports flagged angles. For worms it reports both helix direction hypotheses. This checks the two gear meshes. Running clearance against the rest of the assembly, power transfer from the wheels to the V8 and physical operation require separate tests. The two-piece 65414 carrier has a seating check for its ring and internal gears. Its external input mesh is reported as unverified.

Two positive controls use analytic gear rigs and two use subassemblies derived from the public 42111 LDraw model. Each has four position faults, including an offset of 0.2 studs, with the original part and colour multiset preserved. The solver image excludes these controls and the reference models. [LDraw OMR 42111 and model credit](https://library.ldraw.org/omr/sets/1200) · [LDraw 65414 carrier assembly](https://library.ldraw.org/parts/11789)

For a focused visual repair, run `./lego bench technic --name charger-body --task charger --refine-from checkpoint --design-notes tools/bench/briefs/charger-body.txt`. The solver receives the selected run's submitted LDraw, its editable generators and the public correction text. The run pins input hashes and keeps the original checklist and similarity rubric. New unseeded Charger runs also include the case's vehicle identity in the prompt. A repair with notes is a development result with extra input. The case's `comparison.html` shows the target, original seed and revised geometry. A supplemental judge compares both candidate orders. On this Mac the page also includes matched-angle Blender renders.

From the second repair onward, the pairwise judge also compares the output with its immediate predecessor. The two image orders and the visual evidence for each vote are saved in `parent-comparison.json`. The original four-view score remains available for all versions.

To use a remote Docker engine, configure `DOCKER_HOST` or `DOCKER_CONTEXT`. A project-specific `data/bench-docker.json` may also supply `host`, `arch` and `build_network`. Docker environment variables take precedence.

For a submitted Charger, `./lego connections MODEL --part N` reports the physical connector pairs of placement N. The full graph is available with `--full`. The Technic grader records a separate crank-to-both-tyres result for supported open differentials, inline rigid couplers and mounted tyres. Round axle bearings count as physical contacts. The drivetrain trace uses keyed axles, the measured differential and tyre mounts. Run `PYTHONPATH=. .venv/bin/python tools/bench/charger_exploded.py` to regenerate the interactive cutaway from the saved Charger.
