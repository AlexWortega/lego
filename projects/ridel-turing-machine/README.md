# Ridel’s mechanical Turing machine in LEGO

A three-position peg stores each symbol on the tape. Two feelers read the peg, and a descending program board brings one of nine rows to seven hammers. The pins in that row specify what to write, which way to move and which state to remember. Richard J. Ridel built this architecture in wood. This project reconstructs it with LEGO parts and includes the binary increment board visible in his film. [Ridel’s design notes, pp. 3–13](https://gwern.net/doc/cs/hardware/2017-ridel.pdf) · [Ridel’s demonstration at 0:52](https://www.youtube.com/watch?v=vo8izCKHiF0&t=52s) · [Hackaday article](https://hackaday.com/2018/03/08/mechanical-wooden-turing-machine/)

[![The complete assembly, showing the crank and removable program board on the left and a hinged tape across the front](preview.png)](preview.png)

**[Download the project](https://raw.githubusercontent.com/AlexWortega/lego/main/projects/ridel-turing-machine.zip)** and unzip it. Open **model.html** to rotate the model, turn the address elevator or watch the 3D increment replay. Open **machine.html** to edit the program pins and input tape. Both work offline.

The CAD drive lifts the program board, and its nine mechanical stops place the correct row at the hammers. The simulator and the 3D program replay supply the commands that connect the individual mechanisms into a computation. The LEGO assembly still needs automatic feedback to select the next state, engage the requested writer and lift the tape catch for the appropriate half-stroke. No physical prototype was built.

## See the machine compute

Select **Ridel’s filmed increment** in the simulator and run it with the supplied input `1011`. Four rightward moves scan the word. At the blank, the tape reverses. The writer clears the two trailing ones and sets the preceding zero, leaving `1100`. This takes eight turns. The last row has no next-state pin, so the simulator pauses after that move. Ridel describes an operator observing the result on his machine. [Original film](https://www.youtube.com/watch?v=vo8izCKHiF0&t=52s) · [Author’s discussion of completion, p. 15](https://gwern.net/doc/cs/hardware/2017-ridel.pdf)

[**model.ldr**](model.ldr) carries an extended increment program. State A scans to the right, B propagates the carry and C returns the head to the first digit. The same input takes ten turns. The simulator also includes a parity program that appends a digit to make the total number of ones even. Direction labels describe head travel relative to the tape. The tape moves in the opposite direction. Both supplied increment examples start on the first digit.

## Follow one turn

| Stage | Ridel’s mechanism | The LEGO reconstruction |
| --- | --- | --- |
| Read the tape | Two feelers compare how far a peg projects on each side of its block. | A 21-cell hinged tape wraps around two under-table drums. Each sliding axle runs through paired bearings. The `b`, `0` and `1` positions are one stud apart. |
| Address the program | A finger window selects the data stop. A state ramp and stepped stop limit the board’s descent. | Two sliding trays select one of nine landings. A keyed eccentric lifts the perforated board on two vertical guide axles. Gravity seats its shoe on the selected landing. A bolt locks the state tray in one of three bores. A fork lifts the bolt near the top of the stroke. |
| Read the row and write | Seven hammers sense pins and set the writer, direction and state controls. Opposed bars can push or center the tape peg. | The board has 63 real pin holes. A cam returns the seven hammers together. The hammers meet a fitted pin earlier than a bare row. Two opposed push rods can reach the peg from either side. |
| Move the tape | A reciprocating catch shifts one cell. The lifter selects which half of the stroke engages. | A bevel pair drives an eccentric and a connecting rod. Its nominal full stroke matches the 60-LDU pitch between neighboring tape cells. |

[![Detail of the reader, opposed rods and tape mover on the right-hand side of the LEGO machine](detail.png)](detail.png)

## Program the board

The rows, top to bottom, are **A1, A0, Ab, B1, B0, Bb, C1, C0, Cb**. The seven columns from left to right select **write 1, write 0, write blank, reverse, next A, next B, next C**. An empty writer field preserves the current symbol. Use at most one write pin and one next-state pin in each row. The direction field has two positions. An empty hole advances the head to the right and a fitted pin directs it left. A missing next-state pin pauses the simulator after the move.

The [filmed pin layout](variants/filmed.ldr) reproduces the board visible in the video. The [extended increment and parity rules](programs.json) are original example programs. The [parity board](variants/parity.ldr) selects a different program on the same machine. The [Blender scene](model.blend) retains separate LEGO parts. The [part index](roles.json) identifies each placement by its LDraw line order, mechanism and assembly step. The [bill of materials](bom.csv) gives quantities for the extended increment setup. Use [steps.csv](steps.csv) with the LDraw step numbers to identify where a part goes.

## What the checks establish

| Measurement on the delivered LDraw assembly | Result |
| --- | --- |
| Starting pose | 951 pieces in 12 assembly steps. Zero intersections and zero isolated pieces. The 189-piece removable tape and the 762-piece machine form two assemblies. [Connector report](verification/connections.json) |
| Reader and address selection | The coupled feelers and reversing linkage reached all three symbol settings within 0.77 mm of the target. The narrowed shoe landed on the intended step in all 153 tests at offsets up to ±0.8 mm. [Reader and rod measurements](verification/geometry.json) · [Elevator sweep](verification/selector.json) |
| Row timing | At 2° shaft intervals the four-bar return and descending board brought the seven hammers to the expected pins in all nine rows. The entire 181-position sweep recorded zero opportunities to read a neighboring row. [Hammer timing](verification/hammer.json) |
| Tape travel | With the reader raised and the catch disengaged, all 21 addresses were accessible. The outward and return sweeps covered 360 intermediate poses with 16.29 mm minimum clearance above a flat work surface. The catch’s drive crank supplies a one-cell stroke. [Travel and bevel tests](verification/geometry.json) |
| Three programs | For each program, the simulator ran all 510 binary words of lengths 1 through 8, including leading zeros. Independent checks decoded the installed pins on the filmed and parity boards. [Program tests](verification/logic.json) · [Alternate boards](verification/variant-boards.json) |

The two directions have separate cam profiles. A single removable pin couples the selected rocker to a common shaft. In the current build the operator must select the state slide, engage the required writing rod and lift the tape catch on its return stroke. The contacts and prescribed motion were tested in CAD. Spring force, sliding friction and operating torque still need a prototype.

The model uses loose parts. An exact inventory check covered all 95 part-and-color combinations using 43 boxes across 31 donor sets, first inventory versions and no spares. The [parts allocation](donor-parts.csv) and [saved inventory selection](report.json) identify every box. The stock checker reports `FAIL` because its single-assembly rule marks all 189 pieces of the free tape as floating. It reports zero missing pieces and zero collisions. The standard `build --render` stops at that check. The studio renders come from the same accepted LDraw file through the project’s [Blender renderer](render.py). [Four standard views](four-views.png)

## Reproduce the checks

From the repository root with the catalog installed, run the following commands.

```sh
P=projects/ridel-turing-machine
./lego check "$P" --format summary
./lego mechanism "$P/model.ldr" --compact
./lego connections "$P/model.ldr"
./lego inspect "$P/model.ldr" --issues 4
.venv/bin/python "$P/check_selector.py" --step 2 --out /tmp/ridel-selector.json
.venv/bin/python "$P/verify_hammer.py" --selector /tmp/ridel-selector.json --out /tmp/ridel-hammers.json
.venv/bin/python "$P/verify_geometry.py" --out /tmp/ridel-geometry.json
node "$P/verify_logic.cjs"
```

To regenerate the geometry, program simulator, offline model viewer or studio scene, use [build.py](build.py), [make_simulator.py](make_simulator.py), [make_model_viewer.py](make_model_viewer.py) and [render.py](render.py). A Blender executable on the PATH or the renderer’s `--blender` option enables the studio renders. [Part geometry and licenses](THIRD_PARTY_NOTICES.txt)
