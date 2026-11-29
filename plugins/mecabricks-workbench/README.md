# Mecabricks Workbench

A Codex plugin for building LEGO mechanisms with the local parts catalog, rendering LDraw assemblies and checking their geometry. The optional remote launcher uses the SSH alias `eva01`, the Docker socket `/run/lego-bench-docker.sock` and the `brickwork-sol:2` image.

## Install from this checkout

Set up the catalog with the instructions in the [repository README](../../README.md). Run these commands from the repository root.

```sh
codex plugin marketplace add .
codex plugin add mecabricks-workbench@mecabricks-local
codex plugin list --marketplace mecabricks-local
```

Select **Mecabricks Workbench** in a new Codex task. For example, ask it to inspect the elevator in the [Ridel machine](../../projects/ridel-turing-machine/README.md) and identify the parts that constrain its motion.

## Command line

```sh
LEGO="$PWD/plugins/mecabricks-workbench/skills/lego-workbench/scripts/lego"
"$LEGO" part 3702 --connectors
"$LEGO" --eva01 inspect projects/ridel-turing-machine/model.ldr --issues 4
```

The [workbench skill](skills/lego-workbench/SKILL.md) covers donor inventories, revisions, rendering, Technic checks and remote use. Set `MECABRICKS_ROOT` to the absolute path of another configured checkout to use its catalog.
