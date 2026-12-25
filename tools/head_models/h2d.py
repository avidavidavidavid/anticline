"""The Bambu Lab H2D print head, right nozzle down, drawn from photos (owner, 2026-12-25).

Original work: no vendor CAD was used, and the maker's name and logo are left out. The
undersides follow the measured parts in ``bambu_h2d.json`` (docs/machine/head-shapes.md);
the rest is read off the photos, good to 1 or 2 mm. Frame: see ``solids``; the origin is
the right nozzle's tip.
"""

from __future__ import annotations

import math

import numpy as np
from solids import (
    Part,
    Point2,
    Shape,
    box,
    common,
    cone,
    cut,
    cylinder,
    fillet,
    fuse,
    lettering,
    loft,
    prism,
    rectangle,
    rounded,
)

BLACK, RUBBER, DARK = "#33363a", "#26282b", "#141517"
METAL, FINS, BACK_GREY, BOLT = "#6d6860", "#565b61", "#5d6066", "#45494e"
NOZZLE, STEEL, SMOKE, CLEAR = "#8f9296", "#a4a9ae", "#2b333b", "#cfd8dc"
ORANGE, YELLOW, WHITE, PAD, RED = "#e58a3a", "#e3c02a", "#e9ebec", "#d9d6cd", "#a8413a"

LEFT, RIGHT = -49.6, 23.9
LEFT_NOZZLE_X, LEFT_NOZZLE_Z = -25.0, 4.8
"""Where the left nozzle's tip is while it is lifted."""
SIDE_PROFILE: list[Point2] = [
    (30, 6.7),
    (58.2, 12.1),
    (68, 17.6),
    (86, 35),
    (86, 58),
    (62, 58),
    (62, 53),
    (52, 44.5),
]
"""The black lower body from the side (y, z), from the flat underside round the back."""


def shroud(x0: float, x1: float, *, left: bool) -> Shape:
    """One fan shroud, with the air slots in its underside and the seam on its outer side."""
    side = prism(
        "x",
        x0,
        x1,
        rounded([(-16, 44.5), (-16, 6.7), *SIDE_PROFILE], [4, 3, 25, 20, 20, 4, 0, 0, 2, 5]),
    )
    # From the front: chamfered so that only a 5 mm strip is at the lowest height.
    a, b = (x0 + 3.1, x0 + 8.1) if left else (x1 - 8.1, x1 - 3.1)
    z_left, z_right = (11, 10) if left else (10, 11)
    front = prism(
        "y",
        -20,
        90,
        rounded(
            [(x0, 70), (x0, z_left), (a, 6.7), (b, 6.7), (x1, z_right), (x1, 70)],
            [0, 3, 1.2, 1.2, 3, 0],
        ),
    )
    above = prism("z", 0, 70, rounded([(x0, 90), (x0, -16), (x1, -16), (x1, 90)], [0, 4.6, 4.6, 0]))
    middle = (a + b) / 2
    slots = []
    for i, y in enumerate((-10.5, -3.3, 3.9, 11.1, 18.3)):
        ends = [1.8 if i == 0 else 0.3] * 2 + [1.8 if i == 4 else 0.3] * 2
        corners: list[Point2] = [
            (middle - 1.9, y),
            (middle + 1.9, y),
            (middle + 1.9, y + 6.2),
            (middle - 1.9, y + 6.2),
        ]
        slots.append(prism("z", 5, 15, rounded(corners, ends)))
    seam = rounded(
        [(18, 28.2), (36, 28.2), (52.4, 44.6), (51.6, 45.2), (35.6, 29), (18, 29)],
        [0, 6, 0, 0, 6, 0],
    )
    groove = prism("x", x0 - 1, x0 + 0.4, seam) if left else prism("x", x1 - 0.4, x1 + 1, seam)
    return cut(common(side, front, above), *slots, groove)


def lower_body() -> list[Part]:
    """Both fan shrouds and the cover that joins them at the back."""
    cover = common(
        prism(
            "x",
            LEFT,
            RIGHT,
            rounded(
                [(30, 14), (58.2, 14), (68, 17.7), *SIDE_PROFILE[3:], (30, 44.5)],
                [0, 20, 20, 4, 0, 0, 2, 5, 0],
            ),
        ),
        prism(
            "z",
            0,
            70,
            rounded(
                [
                    (LEFT + 0.2, 30),
                    (RIGHT - 0.2, 30),
                    (RIGHT - 0.2, 62),
                    (RIGHT - 9, 86),
                    (LEFT + 9, 86),
                    (LEFT + 0.2, 62),
                ],
                [0, 0, 14, 5, 5, 14],
            ),
        ),
    )
    opening = prism(  # around the nozzle camera
        "z",
        0,
        40,
        rounded(
            [
                (-39.2, 20),
                (14, 20),
                (14, 44),
                (3, 60),
                (-1, 70),
                (-25, 70),
                (-29, 60),
                (-39.2, 44),
            ],
            [0, 0, 3, 3, 2, 2, 3, 3],
        ),
    )
    bolts = [
        cut(cylinder((x, 42, 27), "x", 3.4, 0.6 * way), cylinder((x, 42, 27), "x", 2, 0.5 * way))
        for x, way in ((RIGHT + 0.05, -1), (LEFT - 0.05, 1))
    ]
    return [
        ("left fan shroud", shroud(LEFT, -39.2, left=True), BLACK),
        ("right fan shroud", shroud(14, RIGHT, left=False), BLACK),
        ("left fan shroud inside", box(LEFT + 2, -41.2, -9, 26, 13, 30), DARK),
        ("right fan shroud inside", box(16, RIGHT - 2, -9, 26, 13, 30), DARK),
        ("rear cover", cut(cover, opening), BLACK),
        *[("bolt", bolt, BOLT) for bolt in bolts],
    ]


def heat_wave(x: float, z: float) -> list[Point2]:
    """One wavy line of the hot-surface sign, as a closed outline 0.84 mm wide."""
    up = np.linspace(0.0, 4.2, 15).tolist()
    return [
        (x + 0.75 * math.sin(2.1 * t) + shift, z + 1.25 * t)
        for shift, steps in ((-0.42, up), (0.42, up[::-1]))
        for t in steps
    ]


def hot_end(x: float, z: float) -> list[Part]:
    """One hot end: nozzle, sock, heater cover, label and heat sink; its tip is at (x, z)."""

    def section(half: float, y0: float, y1: float, height: float) -> list[tuple[float, ...]]:
        """A rectangle with cut corners at ``height`` above the tip."""
        c = 1.1
        outline = [
            (-half + c, y0),
            (half - c, y0),
            (half, y0 + c),
            (half, y1 - c),
            (half - c, y1),
            (-half + c, y1),
            (-half, y1 - c),
            (-half, y0 + c),
        ]
        return [(x + px, py, z + height) for px, py in outline]

    sock = loft(
        [section(4.4, -3.1, 7.5, 2.8), section(7.6, -6.3, 8, 7.5), section(7.6, -6.3, 8, 14)]
    )
    cover = fillet(
        prism("y", -9, 6, rectangle(x - 10.4, x + 10.9, z + 13.6, z + 31, 3)),
        1.2,
        lambda a, b: max(float(a[1]), float(b[1])) < -8.9,
    )
    sign = fuse(
        *[prism("y", -9.12, -8.9, heat_wave(x + dx, z + 23)) for dx in (-1.6, 0.25, 2.1)],
        box(x - 2.8, x + 3.3, -9.12, -8.9, z + 21.7, z + 22.1),
        *lettering("CAUTION HOT", x + 0.25, z + 18.3, -9.12, -8.9, 0.36),
    )
    arrows = [
        prism(
            "y",
            -9.1,
            -8.9,
            [(x + 0.25 + s * r, z + h) for r, h in ((8.9, 22.2), (7.8, 23.1), (7.8, 21.3))],
        )
        for s in (-1, 1)
    ]
    # The label: a small square, a nozzle, and the nozzle size.
    nozzle_icon = [(-4.4, 36.8), (-4.4, 35.4), (-3.4, 34.3), (-2.6, 34.3), (-1.6, 35.4)]
    print_ = fuse(
        box(x - 6.6, x - 5.4, -9.52, -9.3, z + 35.6, z + 36.8),
        prism("y", -9.52, -9.3, [(x + a, z + b) for a, b in [*nozzle_icon, (-1.6, 36.8)]]),
        box(x - 0.6, x - 0.2, -9.52, -9.3, z + 34, z + 37),
        *lettering("0.4", x + 4.2, z + 34.3, -9.52, -9.3, 0.5),
    )
    fins = [box(x - 9.2, x + 9.6, -8.6, 4, h, h + 0.9) for h in np.arange(z + 39.4, 57, 2.5)]
    nozzle = fuse(  # the tip's flat is 1.25 mm across (owner)
        cone((x, 0, z), "z", 0.625, 2.6, 2.9), cylinder((x, 0, z + 2.8), "z", 2.7, 3)
    )
    wires = [cylinder((x + dx, 13, z + h), "y", 0.7, 16) for dx, h in ((2, 9), (4.2, 9.6))]
    return [
        ("nozzle", nozzle, NOZZLE),
        ("silicone sock", cut(sock, cone((x, 0, z + 2.7), "z", 3.6, 2.8, 0.8)), RUBBER),
        (
            "sock mark",
            prism("y", -6.6, -6.2, [(x - 1.4, z + 11), (x + 1.4, z + 11), (x, z + 9.4)]),
            DARK,
        ),
        ("heater cover", cover, RUBBER),
        ("hot sign", sign, ORANGE),
        *[("arrow", arrow, DARK) for arrow in arrows],
        ("label", fillet(box(x - 9.2, x + 9.6, -9.4, -2, z + 33, z + 38), 0.5), BLACK),
        ("label print", print_, WHITE),
        ("insulation", box(x - 5.6, x + 6, 7.9, 13.5, z + 6.8, z + 13), PAD),
        ("wires", fuse(*wires), DARK),
        ("red wire", cylinder((x + 3.1, 13, z + 8.4), "y", 0.6, 16), RED),
        ("heat sink core", box(x - 8.6, x + 9, -6.6, 3, z + 31, 58), DARK),
        ("fins", fuse(*fins), FINS),
    ]


def underside() -> list[Part]:
    """What sits between the shrouds: wiper, nozzle lift and the camera that sees the nozzle."""
    wiper = fuse(
        box(-28, -22, -7, 14.9, 3.9, 5),
        box(-28, -26.6, -7, 8, 4, 5.9),
        box(-23.4, -22, -7, 8, 4, 5.9),
    )
    arm = prism("x", -29, -21, [(14.7, 1.1), (22.4, 1.1), (35.8, 3.2), (35.8, 7.4), (14.7, 7.4)])
    plate = prism(
        "z",
        5.2,
        12,
        rounded(
            [
                (-45, 30.2),
                (-30, 30.2),
                (-28, 33),
                (-9, 33),
                (-7, 30.2),
                (1, 30.2),
                (1, 41.8),
                (-45, 41.8),
            ],
            [1.5, 1, 1, 1, 1, 1.5, 1.5, 1.5],
        ),
    )
    screws = [
        cut(cylinder((x, y, 5.05), "z", 2, 1), cylinder((x, y, 5), "z", 0.9, 0.8))
        for x, y in ((-24.5, 39), (-13, 40))
    ]
    camera = fillet(
        prism(
            "x",
            -25,
            0,
            rounded([(50, 8.9), (62, 10.5), (67.5, 12.1), (67.5, 18), (50, 18)], [1, 1, 1.5, 1, 1]),
        ),
        0.8,
        lambda a, b: abs(float(a[0] - b[0])) < 0.01,
    )
    lens = cut(
        cylinder((-12.5, 55.5, 9.5), "z", 4.1, 12), cylinder((-12.5, 55.5, 9.4), "z", 3.1, 4)
    )
    return [
        ("wiper", wiper, BLACK),
        ("wiper arm", fillet(arm, 0.6), BLACK),
        ("wiper pin", cylinder((-25, 27.5, 1.75), "z", 0.8, 1), STEEL),
        ("lift plate", plate, BLACK),
        *[("screw", screw, STEEL) for screw in screws],
        ("sensor", cylinder((-7, 36.5, 5), "z", 2.5, 1), YELLOW),
        ("sensor 2", cylinder((-12.8, 35.5, 5), "z", 2.1, 1), DARK),
        ("motor", box(-20, -6, 16, 29, 15, 30), FINS),
        ("lift rod", cylinder((-2, 24, 9), "z", 1.8, 20), STEEL),
        ("frame inside", box(-39, 13.8, 6, 30, 30, 49), DARK),
        (
            "divider",
            fuse(box(-13.6, -11.2, -6, 4, 37, 58), box(-14.6, -10.2, -6.4, -5, 38, 41)),
            STEEL,
        ),
        ("nozzle camera", cut(camera, cylinder((-12.5, 55.5, 5), "z", 4.2, 20)), CLEAR),
        ("camera lens", lens, DARK),
        ("camera bracket", box(-19, -6, 42, 52, 11, 18), CLEAR),
    ]


def side_camera() -> list[Part]:
    """The camera box on the right."""
    outline = rounded(
        [
            (-15.8, 22),
            (23, 20.9),
            (27, 24),
            (27, 35.5),
            (19, 35.5),
            (15.5, 40.5),
            (-15.8, 42.5),
        ],
        [1.5, 2, 1, 1, 1.5, 1.5, 1.5],
    )
    return [
        ("side camera", prism("x", 24.4, 34.9, outline), BLACK),
        (
            "side camera window",
            prism("y", -16, -15.7, rectangle(26.2, 33.2, 25.5, 35.5, 0.6)),
            DARK,
        ),
        ("side camera arm", box(23, 25, 30, 42, 24, 36), BLACK),
    ]


def fan_sector(start_deg: float, end_deg: float) -> Shape:
    """One window in the extruder disc, between two angles from straight up."""
    corners = [(10, start_deg), (21, start_deg * 1.17), (21, end_deg), (10, end_deg)]
    return prism(
        "y",
        1,
        5,
        [
            (-12.8 + r * math.sin(math.radians(a)), 97 + r * math.cos(math.radians(a)))
            for r, a in corners
        ],
    )


def carriage() -> list[Part]:
    """The metal carriage, the extruder plate on it, and the grey cover behind."""
    slot = rounded([(-19.8, 60), (-15.8, 60), (-15.8, 76), (-19.8, 76)], 1.9)
    pocket = rounded([(22, 52), (47, 52), (56, 60), (56, 100), (22, 100)], [2, 4, 4, 2, 2])
    body = cut(
        prism(
            "y",
            4,
            62,
            rounded([(-46.5, 44.6), (20.8, 44.6), (20.8, 128), (-46.5, 128)], [2, 2, 6, 6]),
        ),
        prism("x", -47, -44, pocket),
        prism("x", 18.3, 21.5, pocket),
        *[cylinder((x, 3.9, z), "y", 2.6, 2.5) for x in (-41, 15.3) for z in (60, 112)],
        prism("y", 3.9, 7, slot),
    )
    vents = [
        cylinder((x, 66.5 + 3.2 * i, 64 + 3.1 * k), "x", 1.1, depth)
        for x, depth in ((20.8, -3), (-46.5, 3))
        for i in range(2)
        for k in range(6)
    ]
    back = prism("x", -46, 20.3, rounded([(62, 58), (86, 58), (86, 120), (62, 120)], [0, 0, 10, 0]))
    plate = prism(
        "y",
        1.6,
        4.1,
        rounded(
            [
                (-34, 52),
                (8.3, 52),
                (8.3, 58),
                (15, 58),
                (15, 70),
                (8, 72),
                (5, 92),
                (-2, 97),
                (-23.7, 97),
                (-30.7, 92),
                (-33.7, 72),
                (-40.7, 70),
                (-40.7, 58),
                (-34, 58),
            ],
            1.2,
        ),
    )
    disc = cut(
        cylinder((-12.8, 3.9, 97), "y", 25, -1.9),
        box(-40, 15, 0, 6, 60, 97.5),
        fan_sector(-40, -18),
        fan_sector(40, 18),
    )
    screws = [
        cut(cylinder((x, 1.8, z), "y", 2.5, -1.8), cylinder((x, -0.1, z), "y", 1.2, 1.5))
        for x, z in ((-31, 66), (5.3, 66), (-12.8, 81), (-12.8, 97), (-37, 60.5), (11.5, 60.5))
    ]
    return [
        ("carriage", body, METAL),
        ("back cover", cut(back, *vents), BACK_GREY),
        ("extruder plate", cut(plate, prism("y", 0, 7, slot)), METAL),
        ("extruder disc", disc, FINS),
        *[("screw", screw, STEEL) for screw in screws],
    ]


def front_cover() -> list[Part]:
    """The smoked see-through cover, the metal wings beside it, and the filament tubes."""
    outer = common(
        prism("y", -19, 4, rectangle(-47.7, 22, 46.5, 136, 6)),
        prism(
            "x",
            -50,
            25,
            rounded(
                [(4, 40), (4, 140), (-14, 140), (-19, 132), (-19, 54), (-11, 44)],
                [0, 0, 3, 4, 4, 0],
            ),
        ),
    )
    inner = common(
        prism("y", -17.4, 5, rectangle(-46, 20.3, 48.2, 134.3, 5)),
        prism(
            "x",
            -50,
            25,
            rounded(
                [(5, 40), (5, 137), (-12.5, 137), (-17.4, 131), (-17.4, 55), (-9.8, 45)],
                [0, 0, 3, 3, 3, 0],
            ),
        ),
    )
    tubes = (-31, 5.4)
    wing = rounded([(6, 56), (40, 56), (40, 118), (14, 118), (6, 104)], [3, 3, 3, 5, 5])
    parts: list[Part] = [
        ("left wing", prism("x", -49.2, -52.6, wing), METAL),
        ("right wing", prism("x", 23.4, 26.8, wing), METAL),
        (
            "front cover",
            cut(outer, inner, *[cylinder((x, -4, 130), "z", 4.3, 10) for x in tubes]),
            SMOKE,
        ),
    ]
    for x in tubes:
        parts.append(("tube", cylinder((x, -4, 133), "z", 2, 17), WHITE))
        parts.append(("tube fitting", cylinder((x, -4, 134), "z", 4.2, 4), FINS))
    return parts


def parts() -> list[Part]:
    """Every piece of the head."""
    return [
        *lower_body(),
        *hot_end(0.0, 0.0),
        *hot_end(LEFT_NOZZLE_X, LEFT_NOZZLE_Z),
        *underside(),
        *side_camera(),
        *carriage(),
        *front_cover(),
    ]
