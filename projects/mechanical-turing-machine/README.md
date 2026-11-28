# A mechanical Turing machine made of LEGO

Turn the red crank to move an eight-cell tape through a fixed read/write head. Each cell stores one bit in the sideways position of a red axle. If the axle clears the red read stop, a yellow wedge pushes it one stud across and changes its value. An axle in the other position catches on the stop and halts the tape. An eight-tooth pinion drives a rack along the edge of the tape carriage. The complete model uses 161 pieces.

[![The machine with its tape carriage in the starting position](preview.png)](preview.png)

**[Download the complete project](https://raw.githubusercontent.com/AlexWortega/lego/main/projects/mechanical-turing-machine.zip)** and open `machine.html` in a browser with WebGL 2. To get the viewer by itself, open the [interactive model](machine.html) on GitHub and choose **Download raw file**. It runs offline. Choose a cartridge and feed direction, click the tape cells to set the input, then choose **Run** or **Step**. Use **Head close-up** to watch the read stop, wedge and pinion.

## What the four setups do

The machine has one running state and one halt state. Before a run, reposition the two head assemblies to choose the write rule and feed direction. The arrows in the table describe the head's motion relative to the tape. The carriage travels in the opposite direction.

| Setup | On reading 0 | On reading 1 | Example input → output |
| --- | --- | --- | --- |
| ERASE right | Halt | Write 0, move right | `11101010 → 00001010` |
| ERASE left | Halt | Write 0, move left | `01010111 → 01010000` |
| MARK right | Write 1, move right | Halt | `00010101 → 11110101` |
| MARK left | Write 1, move left | Halt | `10101000 → 10101111` |

If all eight cells clear the reader, a separate end stop catches the carriage. Running an arbitrary state-transition table would require an additional mechanical state controller.

[![The yellow writing wedge, red read stop and rack drive beside an axle holding one bit](head.png)](head.png)

## Build files and parts

- [Assembly, cartridge changes, operation and reset](ASSEMBLY.md)
- LDraw models for [ERASE right](model.ldr), [ERASE left](variants/erase-L.ldr), [MARK right](variants/mark-R.ldr) and [MARK left](variants/mark-L.ldr)
- [Blender scene with eight assembly steps](model.blend) and [parts by step](steps.csv)
- [Full model render](preview.png), [head close-up](head.png) and [four views](four-views.png)
- [Bill of materials](bom.csv) with 39 part-and-color combinations for ERASE right. To build any of the four setups, add one yellow mirrored wedge plate, 43723, to the base inventory with wedge 43722. Each assembled machine uses one wedge.

The design draws on the full parts catalog. The quantity check used one box each of ten donor sets, using the first inventory version for each set and excluding spares. Sets 21118-1, 21178-1, 31023-1, 4002015-1, 70839-1, 75435-1, 8147-1, 8292-1, 8404-1 and 8435-1 cover all 161 pieces and the alternate wedge. [Parts by donor set](donor-parts.csv)

## Verification

| Check | Result |
| --- | --- |
| Starting pose in all four setups | Zero collisions and zero skipped parts. Every part-and-color combination appears in the catalog. |
| Connector graph for ERASE right | 172 connector pairs and zero isolated parts. The frame and drive form one assembly of 78 pieces. The removable carriage forms a second assembly of 83. |
| Transition logic | All 256 eight-bit inputs in each of the four setups, for 1,024 checks. |
| Motion in CAD | Nine possible run lengths per setup gave 36 trajectories. The check found zero unintended intersections between moving groups in 14,508 sampled poses at 0.4 mm intervals. |
| Reading and writing | The wedge brings the axle within 0.4 mm of its target with 9 mm of feed travel remaining before the next cell can block the reader. Reading the rewritten cell engages the stop. |
| Rack and pinion | 801 positions per setup. With the rack held still, turning the pinion a further 6–8° brought its teeth into contact. |
| End of tape | The end stop engages 3.84 mm after the eighth step. The pinion stays in mesh. The smallest estimated distance from the carriage's center of mass, projected onto the bed, to the edge of its support area was 3.69 mm. |
| Fault detection | The check caught all three deliberate faults when the reader, writing wedge and end stop were each moved out of position. |

The standard `./lego check` returns `FAIL` because it requires a single connected component. The removable carriage rests on smooth runners and engages the frame through the rack and pinion. The same report found zero collisions, missing parts or floating pieces. The standard `build --render` exited with code 2 on the connectivity check. The Blender scene uses the accepted LDraw geometry. Its two studio cameras show the full assembly and the read/write station. [Standard check](report.json) · [Test matrix](verification/matrix.json) · [Step-by-step trace](verification/erase-R.json) · [Rack engagement](verification/rack.json)

The mechanism has been tested in CAD only. Friction, crank effort and flex in the long carriage still need measurements on a physical build.

## Run the checks locally

From the repository root, with the workbench environment and catalog installed, run the following commands. The last one generates the MARK-left setup as a separate LDraw file.

```sh
P=projects/mechanical-turing-machine
./lego inspect "$P/model.ldr" --issues 4
./lego connections "$P/model.ldr"
.venv/bin/python "$P/check_matrix.py" --jobs 2 --out /tmp/turing-check
.venv/bin/python "$P/check_drive.py" "$P/model.ldr"
.venv/bin/python "$P/build.py" --program mark --direction L --output /tmp/mark-left.ldr
```

## Part geometry

The Blender scene and offline viewer use meshes from the LDraw.org part authors, processed by BrickNet and distributed with BrickLayer. [Source credits and license notices](THIRD_PARTY_NOTICES.txt)
