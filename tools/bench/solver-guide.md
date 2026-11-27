# Build and refine in /work

Only brief.txt describes the target. The full catalogue, meshes and Python modules are installed offline.
Start from a procedural draft. In your first few actions choose the dominant silhouette, relative dimensions, major colour masses and the most distinctive feature in the text. Set explicit dimensions or ratios in the generator so they are easy to revise. Pick a scale large enough for the defining contours, repetition and small details to read.

    ./lego palette 'wedge plate' 'curved slope' 3001 --limit 3

Each hit has its exact part ID, raw bounding box in LDraw units and stocked LDraw colour codes. In output, XYZ means width / DOWN / depth. For attachment geometry, ./lego palette 3001 3700 --connectors --limit 1 returns mating points and axes in the same raw LDraw frame. Use ./lego part ID --connectors for SDK alignment coordinates (studs, studs, bricks). The meshes are bundled in BrickLayer, so use its mesh API for special shapes. Common LDraw colours include 0 black, 1 blue, 4 red, 14 yellow, 15 white, 25 orange, 71 light bluish grey, 72 dark bluish grey. Standard library, NumPy, SciPy, PIL and BrickLayer are installed. Use Python for JSON filtering.

    from brickwork.draft import Draft
    model = Draft()
    model.add("3001", 4, x=0, z=0, base=0)  # center in studs, bottom in plates
    model.add("3020", 15, x=0, z=0, base=3, yaw=0)  # yaw in degrees
    model.write("candidate.ldr")  # working version
    # model.raw(part, color, x, y, z, matrix) also supports any proper LDraw rotation.

Keep editable parameters in a Python generator in /work. Make a recognizable first version early. Run the generator, ./lego preview candidate.ldr --save draft and ./lego keep draft in one shell command, then open /work/preview.png with view_image. The sheet shows the silhouette in perspective, front, side and top. Look at relative sizes, negative spaces, dominant colours, focal detail and spacing. For a hidden feature use ./lego preview candidate.ldr --angle 145 10 --out rear.png and open rear.png.

Pick the largest visible mismatch with the brief. Edit the generator, rebuild, save a uniquely named revision, and inspect the new image alongside the previous one. Try a different shape/layout if uncertain. First improve proportions, then refine distinguishing details, repeated elements, layering and real attachments. Reuse a mirrored or repeated subassembly with real rotations where appropriate. Keep experimenting in candidate.ldr. Promote a revision with ./lego keep NAME only when its renders improve on the best so far. This leaves the strongest accepted model in model.ldr even if a later attempt runs out of time. Stop when another edit has no concrete visible benefit.

For the final candidate run ./lego inspect model.ldr --issues 4 to get part locations for collisions and disconnected groups. Keep intentional separate objects from the brief. Re-render after repairs. Submit model.ldr.

For Technic, ./lego mechanism candidate.ldr --compact reports keyed shafts, gear pairs, differential side gears and crank-linked pistons. Inspect a suspect part index in the full JSON. With a compound or worm drive use --sweep to rotate the tooth meshes through 25 poses. If they clash, adjust the phase of the wheel together with its axle and keyed accessories, then recheck. On a whole vehicle, keep a complete rough body and chassis early. After repairing a mechanism, keep the complete assembly again.

Use ./lego connections model.ldr to trace a direct crank, inline axle coupler and open differential to both driven tyres. Use --part N for the actual connector mates of placement N. Bearings and chassis connections do not carry torque. A disconnected body can coexist with a correct drivetrain.
