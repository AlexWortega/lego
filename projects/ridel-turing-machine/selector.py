"""Gravity-selected program elevator with a two-axis stepped stop and eccentric lift."""

from math import sqrt

import numpy as np


def install(m):
    m.step("Sliding state memory and nine stepped address stops")
    fixed, state, data = "selector.fixed", "selector.state", "selector.data"
    panel, crank = "board.moving", "selector.crank"
    ochre, timber, gray, cream = 19, 70, 72, 15

    def put(part, color, x, height, z, role, group, turn=0):
        return m.block(
            part, color, x, height, z, turn, role="selector." + role, group=group
        )

    # The bottom plate stores the state as X position. The smaller tray on
    # top takes the transverse reader motion. Both bear on smooth tiled rails.
    for z in (100, 120, 140, 160, 180, 200):
        put("4162", gray, -230, 8, z, "foundation.track", fixed)
    put("3008", timber, -230, 24, 220, "foundation.side_guide", fixed)
    for x in (-260, -180):
        put("3005", timber, x, 24, 80, "foundation.side_guide", fixed)
    put("3958", gray, -220, 16, 150, "state.sled", state)
    for x in (-250, -230, -210, -190):
        put("6636", gray, x, 24, 150, "state.track", state, 90)
    for x in (-270, -170):
        put("3009", ochre, x, 40, 150, "state.side_guide", state, 90)
    put("3031", ochre, -220, 32, 170, "data.sled", data)

    stops = {}
    for i, state_name in enumerate("ABC"):
        for j, symbol in enumerate("10b"):
            row = state_name + symbol
            x, z = -250 + 20 * i, 160 + 20 * j
            n = 1 + 3 * i + j
            for k in range(n):
                put(
                    "3005",
                    (ochre, timber, ochre)[i],
                    x,
                    56 + 24 * k,
                    z,
                    "stair." + row,
                    data,
                )
            stops[row] = put("3070b", cream, x, 40 + 24 * n, z, "landing." + row, data)
    # The smooth crank-driven transverse axle slides through this eye as
    # the state carriage moves along X. Its Z displacement picks the symbol.
    for k in range(5):
        put("3005", ochre, -190, 56 + 24 * k, 180, "data.signal_post", data)
    for h in (160, 168, 176):
        put("3623", ochre, -190, h, 160, "data.signal_bridge", data, 90)
    eye = put("6541", gray, -190, 200, 140, "data.reader_eye", data, 90)

    m.step("Elevator, contact shoe and keyed lift crank")
    # Attach to the underside of the removable board. Both narrow follower
    # rails are interrupted at the shaft, allowing the yoke to pass its axis.
    put("3460", timber, -280, 168, 40, "crosshead", panel)
    for x in (-330, -250):
        put("60479", timber, x, 160, 150, "crosshead.arm", panel, 90)
    for z in (40, 180):
        for k in range(3):
            put("3005", ochre, -330, 152 - 24 * k, z, "elevator.leg", panel)
        put("3024", ochre, -330, 80, z, "elevator.packing", panel)
    # Two parallel vertical axles constrain the table to pure translation.
    upright = np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1]])
    for x in (-290, -210):
        for h in (24, 48, 72, 96):
            put("3941", timber, x, h, 70, "guide.socket", fixed)
        m.add(
            "50451", 0, (x, -208, 70), upright, role="selector.guide.rod", group=fixed
        )
        put("3176", ochre, x - 30, 152, 70, "guide.eye", panel, -90)
    # The state tongue has a bore for each possible destination. A vertical
    # bolt holds one bore until the elevator is high enough to reindex. The
    # moving fork catches the upper collar shortly before top dead centre.
    latch = "selector.latch"
    tongue = put("3709", gray, -140, 48, 190, "memory.tongue", state)
    for h in (24, 48):
        put("3003", timber, -130, h, 230, "memory.support", fixed)
    for h in (56, 64):
        put("3022", timber, -130, h, 230, "memory.support", fixed)
    put("3020", ochre, -130, 72, 210, "memory.gantry", fixed, 90)
    put("3176", ochre, -130, 80, 190, "memory.guide", fixed, 90)
    put("3832", timber, -240, 152, 230, "memory.lift_bridge", panel)
    fork = put("3709", gray, -160, 144, 210, "memory.lift_fork", panel, 90)
    bolt = m.add(
        "50451",
        0,
        (-160, -200.5, 190),
        upright,
        role="selector.memory.bolt",
        group=latch,
    )
    vertical_bush = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]])
    m.add(
        "32123b",
        14,
        (-160, -85, 190),
        vertical_bush,
        role="selector.memory.rest_collar",
        group=latch,
    )
    collar = m.add(
        "3713",
        71,
        (-160, -344.5, 190),
        vertical_bush,
        role="selector.memory.lift_collar",
        group=latch,
    )
    # Split runners meet the wheel on the front and back of the drive axle.
    for part, z in (("3710", 50), ("3666", 170)):
        put(part, ochre, -330, 72, z, "elevator.follower", panel, 90)
    # The stop shoe only descends above one column. The other eight teeth can
    # extend alongside it. The top of the bridge clears the nonselected steps
    # along this lane because its approach is from the short end of the stair.
    for h in (152, 128):
        put("3005", timber, -250, h, 160, "shoe", panel)
    # A narrow telescope end clears the adjacent taller stair when the
    # reader settles fractionally off the centre of the selected landing.
    shoe = put("64644", timber, -250, 104, 160, "shoe", panel)

    # Positive axle drive at both ends of the first two links (80 + 20 LDU).
    # A belt wheel bridges the 20 LDU clearance slot in the follower.
    down = np.array([[0, 1, 0], [0, 0, 1], [1, 0, 0]])
    across = np.array([[0, 0, 1], [0, 1, 0], [-1, 0, 0]])

    def shaft_part(part, color, x, h, z, r, role):
        return m.add(part, color, (x, -h, z), r, role="selector." + role, group=crank)

    shaft_part("11478", gray, -355, 94, 100, down, "crank.long_link")
    shaft_part("41677", ochre, -345, 54, 100, down, "crank.short_link")
    shaft_part("32062", 0, -353, 54, 100, np.eye(3), "crank.knee_axle")
    shaft_part("32062", 0, -342, 34, 100, np.eye(3), "crank.roller_axle")
    wheel = shaft_part("4185", gray, -327, 34, 100, across, "crank.roller")

    m.metadata["selector"] = {
        "stateSled": state,
        "symbolSled": data,
        "boardGroup": panel,
        "crankGroup": crank,
        "shoe": shoe,
        "wheel": wheel,
        "readerEye": eye,
        "landings": stops,
        "shaft": [-355, -134, 100],
        "wheelCenter": [-327, -34, 100],
        "stateOffsetsX": [0, -20, -40],
        "symbolOffsetsZ": {"1": 0, "0": -20, "b": -40},
        "rowPitch": 24,
        "landingHeightA1": 64,
        "followerRailGap": [90, 110],
        "memory": {
            "bolt": bolt,
            "collar": collar,
            "tongue": tongue,
            "fork": fork,
            "pickupHeight": 186.5,
            "latchGroup": latch,
        },
        "idealWheelRadius": 30,
        "idealLiftAtCrest": 134 + 100 + sqrt(30**2 - 10**2) - 64,
    }
