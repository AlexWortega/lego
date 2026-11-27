"""A striped harbor light, keeper's cottage and timber jetty from Classic 10696-1."""

from functools import partial

import bricklayer as bl


def build(stock):
    model = bl.LegoBuild()

    place = partial(stock.place, model)

    # The rocky tower footing and the sea plates clutch onto the common island.
    place("92438", 10, 0, 0, 0)
    place("3036", 72, 4, 1, 1)
    for y in (0, 4):
        place("3031", 1, 0, y, 1)
    model.add_step()

    # Quayside. The planks cross two rows of timber supports.
    for x in (0, 2):
        place("3002", 70, x, 4, 2, 1)
    for y in (4, 5, 6):
        place("3623", 19, 1, y, 5)
    for x, y in [(0, 1), (2, 2), (1, 0)]:
        place("6141", 15, x, y, 2)
    model.add_step()

    # Alternate the seam direction on the broad red and white courses.
    for y in (2, 4):
        place("3001", 4, 5, y, 2)
    for x in (5, 7):
        place("3001", 15, x, 2, 5, 1)
    for y in (2, 4):
        place("3020", 71, 5, y, 8)
    model.add_step()

    for z in (9, 15, 21):
        place("3941", 4, 6, 3, z)
    for z in (12, 18):
        for y in (3, 4):
            place("3004", 15, 6, y, z)
    model.add_step()

    # Octagonal lantern gallery, amber glazing and the black tapered cap.
    place("75937", 15, 6, 3, 24)
    for y in (3, 4):
        place("3065", 46, 6, y, 25)
    cap = place("98100", 0, 6, 3, 28)
    model.connect(stock.element("6141", 36), "tube", to=cap.find_connector("open_stud"))
    model.add_step()

    # Cottage window faces the water-side path, with a two-tone pitched roof.
    for z in (1, 4):
        for x in (12, 15):
            for y in (2, 4):
                place("3004", 484, x, y, z, 1)
        place("3004", 226, 13, 5, z)
    place("60032", 19, 13, 2, 1)
    for y in (2, 4):
        place("3020", 0, 12, y, 7)
    model.add_step()

    for x in (12, 14):
        place("3039", 25, x, 4, 8, 2)
    for x in range(12, 16):
        place("3040b", 484, x, 2, 8)
    for x in (9, 10):
        place("54200", 288, x, 5, 2)
    return model
