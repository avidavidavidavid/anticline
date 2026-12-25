"""The Bambu Lab P1S print head, drawn from the owner's photos (2026-12-25).

Original work: no vendor CAD was used, and the maker's name and logo are left out. The
undersides follow the measured parts in ``bambu_p1s.json`` (docs/machine/head-shapes.md);
the rest is read off the photos, good to 1 or 2 mm. Frame: see ``solids``.
"""

from __future__ import annotations

from solids import (
    Part,
    Point2,
    Shape,
    box,
    common,
    cone,
    cut,
    cylinder,
    ellipse_arc,
    fillet,
    fuse,
    hexagon,
    move,
    prism,
    rounded,
    sphere,
    turn,
)

WHITE, BLACK, RUBBER = "#e9ebec", "#303337", "#222427"
DARK, GREY, CAP = "#131416", "#565a60", "#565a61"
BRASS, STEEL, YELLOW = "#c8963c", "#9aa1a8", "#e3c02a"

LEFT, RIGHT, FRONT, BACK, TOP = -20.8, 36.9, -32.0, 45.5, 104.0
FAN_X, FAN_Z = 8.2, 56.0
WALL = 2.4


def housing_block(inset: float = 0.0) -> Shape:
    """The white housing as a solid, every side moved in by ``inset``.

    Its side, front and top views cut out of each other. Seen from the side, the bottom
    edge swoops up towards the front and the top front corner is one big curve.
    """
    d = inset
    bottom = rounded(
        [(BACK - d, 21 + d), (-2, 21 + d), (-10, 27.5 + d), (FRONT + d, 27.5 + d)], [0, 3, 3, 0]
    )
    curve = ellipse_arc((FRONT + 30, TOP - 26), 30 - d, 26 - d, 180, 90)
    side = prism(
        "x", LEFT + d, RIGHT - d, [*bottom, *curve, (BACK - 7, TOP - d), (BACK - d, 99 - d)]
    )
    corner = max(11 - d, 1.0)
    front = prism(
        "y",
        FRONT - 1,
        BACK + 1,
        rounded(
            [(LEFT + d, 10), (RIGHT - d, 10), (RIGHT - d, TOP - d), (LEFT + d, TOP - d)],
            [0, 0, corner, corner],
        ),
    )
    top_view: list[Point2] = [
        (LEFT + d, BACK - d),
        (LEFT + d, FRONT + 4.5 + d),
        (LEFT + 5.5 + d, FRONT + d),
        (RIGHT - 5.5 - d, FRONT + d),
        (RIGHT - d, FRONT + 4.5 + d),
        (RIGHT - d, BACK - d),
    ]
    return common(side, front, prism("z", 10, 110, rounded(top_view, 2)))


def housing() -> list[Part]:
    """The white shell with its openings, the dark inside, and the side screws."""
    openings = [
        cone((FAN_X, FRONT - 0.01, FAN_Z), "y", 19.6, 16.8, WALL),  # bevel round the fan
        cylinder((FAN_X, FRONT, FAN_Z), "y", 16.8, 15),
        # Left side: slots for the cutter lever, the yellow wheel and the belt.
        prism(
            "x",
            LEFT - 1,
            LEFT + 4,
            rounded([(-6.3, 31), (7, 31), (7, 95.5), (-6.3, 95.5)], [1, 1, 6.3, 6.3]),
        ),
        box(LEFT - 1, LEFT + 4, 9.7, 15.6, 49, 69),
        box(LEFT - 1, LEFT + 4, 22.6, 26.2, 44, 88),
        # Right side: the window, two triangles with a bar between them.
        prism(
            "x",
            RIGHT - 4,
            RIGHT + 1,
            rounded([(-24.5, 75), (-3.4, 75), (-20.2, 97.5), (-24.5, 94)], [2, 2, 2, 3]),
        ),
        prism("x", RIGHT - 4, RIGHT + 1, rounded([(-0.8, 81), (-0.8, 100.5), (-15.5, 100.5)], 2)),
        # Seams between the shell's pieces.
        box(LEFT - 1, LEFT + 0.5, 24.3, 24.7, 20, 35),
        box(LEFT - 1, LEFT + 0.5, 0.2, 0.6, 91, 105),
        box(RIGHT - 0.5, RIGHT + 1, 0.3, 0.8, 20, 105),
        box(RIGHT - 0.5, RIGHT + 1, 28.8, 29.2, 20, 34.6),
    ]
    openings += [cylinder((LEFT - 1, 24.5, z), "x", 5.4, 60) for z in (40, 92)]  # X rods
    openings += [  # vent holes: 2 x 6 on the left, 9 x 7 on the right
        cylinder((LEFT - 1, -8.2 - 3.2 * i, 34 + 3.15 * k), "x", 1.05, 6)
        for i in range(2)
        for k in range(6)
    ]
    openings += [
        cylinder((RIGHT + 1, -12 + 3.12 * i, 31 + 3.15 * k), "x", 1.1, -6)
        for i in range(9)
        for k in range(7)
    ]
    screws = [(LEFT, y, z) for y, z in ((37, 92), (18, 75), (37.5, 26), (17.5, 26))]
    screws += [(RIGHT, y, z) for y, z in ((16.5, 75.3), (17.5, 25.5), (37.5, 25.5))]
    parts: list[Part] = []
    for x, y, z in screws:
        inwards = 1.0 if x == LEFT else -1.0
        openings.append(cylinder((x - 0.1 * inwards, y, z), "x", 2.4, 1.3 * inwards))
        head = cylinder((x + 1.1 * inwards, y, z), "x", 1.9, -0.9 * inwards)
        parts.append(("screw", cut(head, prism("x", x - 2, x + 2, hexagon(y, z, 1.0))), STEEL))
    hollow = housing_block(WALL)
    shell = cut(housing_block(), *openings, hollow, move(hollow, z=-3))  # open at the bottom
    inside = cut(housing_block(WALL + 0.05), cylinder((FAN_X, FRONT, FAN_Z), "y", 16.9, 15))
    return [("housing", shell, WHITE), ("inside", inside, DARK), *parts]


def fan() -> list[Part]:
    """The part-cooling fan in the front."""
    axis = (FAN_X, 0, FAN_Z)
    hub = cylinder((FAN_X, FRONT + 2.2, FAN_Z), "y", 12.4, 9)
    cap = cut(
        cylinder((FAN_X, FRONT + 2.0, FAN_Z), "y", 2.1, 1),
        cylinder((FAN_X, FRONT + 1.9, FAN_Z), "y", 1.2, 0.8),
    )
    blade = box(FAN_X - 0.35, FAN_X + 0.35, FRONT + 3.2, FRONT + 11, FAN_Z + 12.2, FAN_Z + 16.3)
    blade = turn(blade, (FAN_X, 0, FAN_Z + 12.2), "y", 28)
    return [
        ("fan hub", fillet(hub, 0.9, lambda a, b: bool(a[1] < FRONT + 3)), GREY),
        ("fan hub cap", cap, CAP),
        ("fan blades", fuse(blade, *[turn(blade, axis, "y", 10 * k) for k in range(1, 36)]), GREY),
    ]


def lever_and_wheel() -> list[Part]:
    """Left side: the filament cutter's lever with its thumb rest, and the extruder wheel."""
    x = LEFT
    lever = common(
        prism(
            "x",
            x - 6,
            x + 3,
            rounded([(-5.6, 33), (6.3, 33), (6.3, 94.8), (-5.6, 94.8)], [0.8, 0.8, 5.9, 5.9]),
        ),
        prism(  # seen from the front it bulges 3.5 mm out of the housing
            "y",
            -8,
            8,
            rounded(
                [
                    (x + 3, 96),
                    (x - 0.3, 96),
                    (x - 3.5, 72),
                    (x - 3.5, 46),
                    (x - 0.3, 32),
                    (x + 3, 32),
                ],
                [0, 3, 30, 30, 3, 0],
            ),
        ),
        prism(
            "z",
            30,
            97,
            rounded([(x + 3, -5.6), (x - 3.6, -5.6), (x - 3.6, 6.3), (x + 3, 6.3)], [0, 2, 2, 0]),
        ),
    )
    axis = (x + 12, 0, 59)
    tooth = box(x + 0.2, x + 1.1, 10, 15.3, 58.6, 59.4)
    wheel = cut(
        cylinder((x + 12, 10.2, 59), "y", 11.4, 4.9),
        *[turn(tooth, axis, "y", 9 * k) for k in range(-4, 5)],
    )
    return [
        ("cutter lever", cut(lever, sphere((x - 10, 0.35, 88.6), 10.6)), WHITE),
        ("wheel", wheel, YELLOW),
        ("tube", turn(cylinder((10, -2, 103), "z", 2.1, 13), (10, 0, 103), "y", 18), WHITE),
        ("tube fitting", cylinder((10, -2, 103.4), "z", 4, 1.6), DARK),
    ]


def ducts() -> list[Part]:
    """The black shroud below the housing: left duct, front bar, right duct, middle duct."""
    swoop = [(-2.0, 20.9), (-10.0, 27.4), (FRONT, 27.4), (FRONT, 20.0), (-28.2, 14.0)]
    outline = prism(
        "z",
        0,
        40,
        rounded(
            [
                (LEFT, 12),
                (LEFT, FRONT + 4.4),
                (LEFT + 5.4, FRONT),
                (RIGHT - 5.4, FRONT),
                (RIGHT, FRONT + 4.4),
                (RIGHT, 12),
            ],
            [0, 1.5, 1.5, 1.5, 1.5, 0],
        ),
    )

    def grooves(x: float) -> list[Shape]:
        """Three slanted grooves high on the outer side."""
        return [
            prism(
                "x",
                x - 0.6,
                x + 0.6,
                rounded([(y, 19.8), (y + 1.3, 19.8), (y - 2.3, 26), (y - 3.6, 26)], 0.6),
            )
            for y in (-11.6, -14.8, -18)
        ]

    # Side view and front view (with the chamfered outer edge) cut out of each other.
    left = common(
        prism(
            "x",
            LEFT,
            -8.6,
            rounded(
                [(-28.2, 3.8), (10.8, 3.8), (10.8, 20.9), *swoop], [0.8, 1.2, 0, 3, 3, 0, 1, 2]
            ),
        ),
        prism(
            "y",
            -40,
            20,
            rounded(
                [(LEFT, 30), (LEFT, 11.1), (-13.5, 3.8), (-8.6, 3.8), (-8.6, 30)],
                [0, 2, 1.5, 0.6, 0],
            ),
        ),
        outline,
    )
    outlet = prism("z", 3, 12, rounded([(-12.6, -7), (-9.6, -7), (-9.6, 8.8), (-12.6, 8.8)], 1))
    right = common(
        prism(
            "x",
            23.7,
            RIGHT,
            rounded(
                [(-28.2, 3.1), (-14, 3.1), (-14, 14), (3.5, 14), (3.5, 20.9), *swoop],
                [0.8, 1.2, 2, 1, 0, 3, 3, 0, 1, 2],
            ),
        ),
        prism(
            "y",
            -40,
            20,
            rounded(
                [(23.7, 30), (23.7, 3.1), (29.9, 3.1), (RIGHT, 10.9), (RIGHT, 30)],
                [0, 0.8, 1.5, 2, 0],
            ),
        ),
        outline,
    )
    bar = prism(
        "x",
        -15.3,
        31.2,
        rounded(
            [(-28.2, 12.9), (-14, 12.9), (-14, 27.4), (-32.6, 27.4), (-32.6, 24.6), (-31, 23.4)],
            [1, 0, 0, 0.5, 0.6, 0.5],
        ),
    )
    shroud = fuse(
        cut(left, outlet, *grooves(LEFT)),
        cut(right, box(23, 33, -13.9, 5, 10, 20.9), *grooves(RIGHT)),
        bar,
    )
    middle = prism(
        "x",
        8,
        17,
        rounded(
            [(-28.1, 12.5), (-19.5, 3.5), (-0.6, 3.5), (-0.6, 20.9), (-28.1, 20.9)],
            [2, 3, 1.2, 0, 0],
        ),
    )
    slit = prism("z", 3, 11, rounded([(9.2, -16.5), (11.6, -16.5), (11.6, -2.6), (9.2, -2.6)], 0.9))
    vane: list[Point2] = [
        (-12.4, -6.8),
        (-11.6, -6.8),
        (-10.4, 1),
        (-11.6, 8.6),
        (-12.4, 8.6),
        (-11.4, 1),
    ]
    return [
        ("ducts", shroud, BLACK),
        ("middle duct", cut(middle, slit), BLACK),
        ("left duct vane", prism("z", 5.4, 11.5, vane), GREY),
    ]


def hot_end() -> list[Part]:
    """The silicone sock, the brass nozzle, and what shows of the carriage from below."""
    sock_outline: list[Point2] = [
        (-5.0, 6.1),
        (-7, 3.8),
        (-7, -4.6),
        (-5.9, -5.7),
        (5.8, -5.7),
        (6.9, -4.6),
        (6.9, 3.8),
        (4.7, 6.1),
    ]
    sock = cut(prism("z", 2, 14, sock_outline), cone((0, 0, 1.9), "z", 4.3, 3.3, 0.9))
    ribs = fuse(box(-3.2, -0.3, -6.1, -5.6, 5, 10), box(0.5, 3.2, -6.1, -5.6, 5, 10))
    # 0.75 mm: half of the tip's flat, 1.5 mm across (owner).
    nozzle = fuse(cone((0, 0, 0), "z", 0.75, 2.5, 2), prism("z", 2, 4, hexagon(0, 0, 3.1)))
    clips = fuse(
        box(-19, 20, 11.2, 29.5, 17, 21.4),
        cylinder((-10, 16, 16.6), "z", 2.4, 2),
        cylinder((-2, 16, 16.6), "z", 2.4, 2),
        cylinder((8, 21, 16.6), "z", 1.8, 2),
    )
    return [
        ("silicone sock", sock, RUBBER),
        ("sock ribs", ribs, GREY),
        ("nozzle", nozzle, BRASS),
        ("heat break", cylinder((0, 0, 13), "z", 3.4, 9), STEEL),
        ("cable clips", clips, BLACK),
        ("rear cover", box(-17, 33, 30, 43, 20.2, 23.4), BLACK),
    ]


def parts() -> list[Part]:
    """Every piece of the head."""
    return [*housing(), *fan(), *lever_and_wheel(), *ducts(), *hot_end()]
