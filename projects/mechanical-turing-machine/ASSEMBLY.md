# Assembly and operation

Open the [ERASE-right LDraw model](model.ldr) in an LDraw viewer and step through the build. The [Blender scene](model.blend) shows the same eight steps. All coordinates below are measured from the center of the bed. Positive Z points toward the crank. The tape travels along X, and the red axles slide across it along Z. One stud equals 20 LDraw units. [Full model](preview.png) · [Head close-up](head.png)

## Build the bed, tape and drive

1. Join the six large dark gray base plates. The smooth light gray tiles form two runners. The yellow tiles on the side guides keep the carriage aligned. The carriage must rest on the runners and slide freely.
2. Build the bearing block on the crank side as a separate unit and set it aside. Slide the yellow 5L axle through the two round Technic holes. Fit the gray eight-tooth pinion on the tape side. Fit the full bush, half bush and red crank arm on the outside. The black cylindrical grip goes over the tan pin at the far end of the arm.
3. Build the carriage from two layers of gray plates. Stagger the joints between layers and install the 15 black gear racks (3743) in a continuous row. Two orange tabs on the carriage catch on an orange post on the frame to limit travel in both directions. The long end of the rack extends beyond the last cell.
4. Fit one Technic brick (3700) to each of the eight cell supports. Pass a red four-stud axle (3705) through its round hole. Fit a red bush (3713) on the end away from the crank and a white bush on the crank side. Make the outer face of each bush flush with the end of the axle. The bushes stay fixed on the axle. The clearance between them and the brick gives the axle one stud of sideways travel.
5. To set a cell to **1**, slide its axle toward the crank. The white bush projects outward and the red bush rests against the brick. To set it to **0**, slide the axle the other way. Cells are numbered 0 through 7 from left to right for all four setups.
6. Lay the carriage on the exposed runners. Bring the bearing block up to the rack and turn the crank slightly until the teeth mesh. Position the first cell in the reading direction at the entrance to the red stop, as shown in the LDraw starting pose. Install both head assemblies.

## Change the cartridge

Two removable assemblies set the program. The red read stop sits on a narrow post with a jumper plate (3794b). The yellow writing wedge hangs from a wider post on three projecting plates. Lift each assembly off the base as a unit. The carriage can stay on its runners during a cartridge change. To lift out the carriage, first remove both head assemblies and the bearing block with its overhanging pinion.

The table gives the center of the lowest brick in each post, in studs. Each setup links to its LDraw model.

| Setup | Red post (X, Z) | Yellow post (X, Z) | Lower wedge plate |
| --- | --- | --- | --- |
| [ERASE right](model.ldr) | −0.5, −5.5 | −3, +6 | 43722 |
| [ERASE left](variants/erase-L.ldr) | +0.5, −5.5 | +3, +6 | 43723 |
| [MARK right](variants/mark-R.ldr) | −0.5, +5.5 | −3, −6 | 43723 |
| [MARK left](variants/mark-L.ldr) | +0.5, +5.5 | +3, −6 | 43722 |

Point the projecting plates toward the tape. The narrow end of the wedge faces the incoming cell, and the wide end faces the exit.

- **To switch between ERASE and MARK**, move both posts across the tape to the opposite Z positions. Replace the lower yellow wedge with its mirror image.
- **To reverse the reading direction**, move both posts across the center of the bed to the opposite X positions and swap in the mirrored wedge.
- **To change both settings together**, rotate each assembly 180° and install it in its new position. You can keep the same wedge. One extra wedge of the opposite handedness covers all four setups.

## Run and reset

For **R**, start at cell 0 and crank the carriage to the left. The head advances to the right relative to the tape. For **L**, start at cell 7 and crank the carriage to the right. One and nine sixteenths turns of the crank (1 9/16) advance the tape by exactly one cell.

- **ERASE** admits a cell with its red bush retracted. The yellow wedge pushes the projecting white bush inward and changes the bit from 1 to 0. The first cell already set to 0 catches its red bush on the red read stop.
- **MARK** admits a 0, shifts its axle to 1 and stops at the first cell already set to 1.
- If all eight cells pass the reader, an orange carriage tab meets the orange frame post at the end of the tape. A halt on a symbol happens at the red reader. Stop turning the crank when either stop engages.
- To reset, lift off both head assemblies, crank the tape back to its starting position, set the input bits and reinstall the heads. Pulling the tape backward through the installed wedge can change its contents.

The design still awaits a physical test. On a first build, check that one axle slides freely. Then try two neighboring cells, one set to pass and one set to halt. Watch the first cell finish writing before the second catches the stop.
