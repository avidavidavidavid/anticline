"""Check 4 of ``anticline.sim.collision``: the head shape against earlier layers (ADR-0023).

The shape can only add refusals to the clearance cone. These tests run the case it exists
for (a long slope rising towards the P1S's front right, which the 6 degree cone lets
through but the right fan duct would hit), the "additive only" property, material exactly
under and beside a box, the sliding-window helper, and ``check_print``'s use of
``head_shape``.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import msgspec
import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from anticline.machine.clearance import ClearanceCone
from anticline.machine.config import HeadPart, MachineConfig
from anticline.machine.configfile import builtin_machine_configs, head_shape
from anticline.machine.headshape import HeadBox
from anticline.sim import collision
from anticline.sim.collision import (
    TOLERANCE_MM,
    _highest_under,
    check_collisions,
    check_print,
    gate_cone,
)
from anticline.sim.heightfield import DEFAULT_CELL_MM, Heightfield
from anticline.toolpath.ir import Feature, Toolpath, ToolpathBuilder
from anticline.toolpath.safety import SafetyReport

# ---------------------------------------------------------------- fixtures and helpers


@pytest.fixture(scope="module")
def p1s() -> MachineConfig:
    """The built-in Bambu P1S (6 degree cone, measured head shape)."""
    return builtin_machine_configs()["bambu_p1s"]


@pytest.fixture(scope="module")
def p1s_cone(p1s: MachineConfig) -> ClearanceCone:
    """The P1S's trusted cone."""
    cone = gate_cone(p1s)
    assert cone is not None
    return cone


@pytest.fixture(scope="module")
def p1s_shape(p1s: MachineConfig) -> tuple[HeadPart, ...]:
    """The P1S's head parts."""
    return head_shape(p1s)


A1_CONE = ClearanceCone(
    relief_angle_deg=12.0, margin_deg=0.5, start_radius_mm=0.2, height_to_rod_mm=25.0
)
"""The A1 mini's cone numbers, for the synthetic cases (a generous 12 degrees)."""

FRONT_RIGHT, RIGHT, FRONT, FRONT_LEFT, LEFT, BACK = -45.0, 0.0, -90.0, -135.0, 180.0, 90.0
"""Uphill directions, degrees counter-clockwise from +X (+Y is the back)."""


def slab(
    direction_deg: float,
    angle_deg: float,
    *,
    length: float = 60.0,
    width: float = 10.0,
    spacing: float = 1.6,
    layers: int = 2,
    lift_z: float = 7.0,
    centre: tuple[float, float] = (128.0, 128.0),
) -> Toolpath:
    """A sloped slab: zigzag lines running uphill, one stack of ``layers`` layers.

    The slab rises ``angle_deg`` towards ``direction_deg``. Between layers the nozzle lifts
    straight up from the last point (labelled with the finished layer), travels over at
    ``lift_z`` and goes straight down to the next layer's first point, so the travel
    itself never drags over the slab.
    """
    u = np.array([math.cos(math.radians(direction_deg)), math.sin(math.radians(direction_deg))])
    v = np.array([-u[1], u[0]])
    origin = np.array(centre) - u * length / 2 - v * width / 2
    rise = math.tan(math.radians(angle_deg))
    lines = round(width / spacing) + 1

    def point(s: float, c: float, k: int) -> list[float]:
        xy = origin + u * s + v * c
        return [float(xy[0]), float(xy[1]), 0.2 * (k + 1) + rise * s]

    b = ToolpathBuilder()
    for k in range(layers):
        pts: list[list[float]] = []
        for j in range(lines):
            ends = (0.0, length) if j % 2 == 0 else (length, 0.0)
            pts += [point(ends[0], j * spacing, k), point(ends[1], j * spacing, k)]
        first, last = pts[0], pts[-1]
        b.travel_to([[first[0], first[1], lift_z], first], feed=100, layer=float(k))
        b.extrude(
            pts, width=0.42, height=0.2, feed=50, feature=Feature.SOLID_INFILL, layer=float(k)
        )
        b.travel_to([[last[0], last[1], lift_z]], feed=100, layer=float(k))
    return b.build()


def _rows(report: SafetyReport) -> set[int]:
    return {v.row for v in report.violations}


def _reason_for(report: SafetyReport, row: int) -> str:
    return next(v.reason for v in report.violations if v.row == row)


def _block_part(
    name: str, x0: float, x1: float, y0: float, y1: float, z0: float, z1: float
) -> HeadPart:
    pts = tuple((x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1))
    return HeadPart(name=name, points_mm=pts)


# ---------------------------------------------------------------- the case the check exists for

FAST_CELL = 0.5
"""A coarser height map (default 0.2 mm) keeps the quick slab tests to a fraction of a second."""


def fast_slab(direction_deg: float, angle_deg: float, length: float = 50.0) -> Toolpath:
    """A thin slab, two layers, lifts to z = 6: enough to show the effect quickly."""
    return slab(direction_deg, angle_deg, length=length, width=3.2, lift_z=6.0)


def test_front_right_slope_passes_the_cone_but_the_right_fan_duct_refuses_it(
    p1s_cone: ClearanceCone, p1s_shape: tuple[HeadPart, ...]
) -> None:
    """A slab at 4.6 degrees front right: the 6 degree cone accepts it, the shape refuses it."""
    path = fast_slab(FRONT_RIGHT, 4.6)
    assert check_collisions(path, p1s_cone, cell=FAST_CELL).ok
    report = check_collisions(path, p1s_cone, shape=p1s_shape, cell=FAST_CELL)
    assert not report.ok
    assert all("right fan duct" in v.reason for v in report.violations)
    assert all("printed material" in v.reason for v in report.violations)
    assert report.total == len(report.violations) > 0


def test_every_violation_row_is_a_move_end_inside_the_path(
    p1s_cone: ClearanceCone, p1s_shape: tuple[HeadPart, ...]
) -> None:
    """Rows are valid, sorted, unique, and positions are those rows' vertices."""
    path = fast_slab(FRONT_RIGHT, 4.6)
    report = check_collisions(path, p1s_cone, shape=p1s_shape, cell=FAST_CELL)
    rows = [v.row for v in report.violations]
    assert rows
    assert rows == sorted(set(rows))
    assert all(1 <= r < len(path) for r in rows)
    for v in report.violations:
        assert v.position == pytest.approx(tuple(float(c) for c in path.pos[v.row]), abs=1e-6)


def test_the_first_layer_is_never_refused(
    p1s_cone: ClearanceCone, p1s_shape: tuple[HeadPart, ...]
) -> None:
    """Nothing is printed under the first layer, so only later layers can hit."""
    path = fast_slab(FRONT_RIGHT, 4.6)
    first_layer_rows = int(np.flatnonzero(path.layer == 1.0)[0])
    report = check_collisions(path, p1s_cone, shape=p1s_shape, cell=FAST_CELL)
    assert report.violations
    assert min(_rows(report)) >= first_layer_rows


@pytest.mark.parametrize("direction", [RIGHT, FRONT, FRONT_LEFT, LEFT, BACK])
def test_slab_in_the_other_directions_is_accepted(
    p1s_cone: ClearanceCone, p1s_shape: tuple[HeadPart, ...], direction: float
) -> None:
    """Uphill to the right, front, front left, left or back, the shape has no objection."""
    path = fast_slab(direction, 4.6, length=60.0)
    assert check_collisions(path, p1s_cone, shape=p1s_shape, cell=FAST_CELL).ok


def test_short_slab_at_the_steepest_allowed_angle_is_accepted(
    p1s_cone: ClearanceCone, p1s_shape: tuple[HeadPart, ...]
) -> None:
    """A 25 mm slab at 5.4 degrees towards the front right never reaches the duct's height."""
    path = fast_slab(FRONT_RIGHT, 5.4, length=25.0)
    assert check_collisions(path, p1s_cone, cell=FAST_CELL).ok
    assert check_collisions(path, p1s_cone, shape=p1s_shape, cell=FAST_CELL).ok


@pytest.mark.slow
def test_wide_slab_at_the_default_cell_is_refused_only_with_the_shape(
    p1s_cone: ClearanceCone, p1s_shape: tuple[HeadPart, ...]
) -> None:
    """60 mm x 10 mm at 4.6 degrees front right with the default 0.2 mm map."""
    path = slab(FRONT_RIGHT, 4.6)
    assert check_collisions(path, p1s_cone).ok
    report = check_collisions(path, p1s_cone, shape=p1s_shape)
    assert not report.ok
    assert all("right fan duct" in v.reason for v in report.violations)


@pytest.mark.slow
def test_slab_with_the_documented_path_is_refused_only_with_the_shape(
    p1s_cone: ClearanceCone, p1s_shape: tuple[HeadPart, ...]
) -> None:
    """The ADR's slab: 0.8 mm lines, three layers, lifts to z = 60. Cone accepts, shape refuses."""
    path = slab(FRONT_RIGHT, 4.6, width=8.0, spacing=0.8, layers=3, lift_z=60.0)
    assert check_collisions(path, p1s_cone).ok
    report = check_collisions(path, p1s_cone, shape=p1s_shape)
    assert not report.ok
    assert any("right fan duct" in v.reason for v in report.violations)


@pytest.mark.slow
@pytest.mark.parametrize("direction", [RIGHT, FRONT, FRONT_LEFT, LEFT, BACK])
def test_documented_slab_in_the_other_five_directions_is_accepted(
    p1s_cone: ClearanceCone, p1s_shape: tuple[HeadPart, ...], direction: float
) -> None:
    """The same ADR slab uphill in each other direction is accepted with the shape."""
    path = slab(direction, 4.6, width=8.0, spacing=0.8, layers=3, lift_z=60.0)
    assert check_collisions(path, p1s_cone).ok
    assert check_collisions(path, p1s_cone, shape=p1s_shape).ok


@pytest.mark.slow
def test_documented_25mm_slab_at_5_4_degrees_is_accepted(
    p1s_cone: ClearanceCone, p1s_shape: tuple[HeadPart, ...]
) -> None:
    """A 25 mm slab at 5.4 degrees front right, with the ADR's path, is accepted."""
    path = slab(FRONT_RIGHT, 5.4, length=25.0, width=8.0, spacing=0.8, layers=3, lift_z=60.0)
    assert check_collisions(path, p1s_cone, shape=p1s_shape).ok


# ---------------------------------------------------------------- additive only


@st.composite
def random_paths(draw: st.DrawFn) -> Toolpath:
    """Small flat layers with random low travels between and after them (labelled by layer)."""
    xy = st.integers(40, 70).map(float)
    b = ToolpathBuilder()
    layers = draw(st.integers(1, 5))
    for k in range(layers):
        z = 0.4 * (k + 1)
        for _ in range(draw(st.integers(1, 3))):
            x0, y0, x1, y1 = (draw(xy) for _ in range(4))
            b.extrude(
                [[x0, y0, z], [x1, y1, z]],
                width=0.42,
                height=0.2,
                feed=50,
                feature=Feature.OUTER_WALL,
                layer=float(k),
            )
        hops = draw(
            st.lists(st.tuples(xy, xy, st.integers(1, 40).map(lambda i: i * 0.2)), max_size=4)
        )
        if hops:
            b.travel_to([[x, y, h] for x, y, h in hops], feed=100, layer=float(k + 1))
    return b.build()


@st.composite
def random_shapes(draw: st.DrawFn) -> tuple[HeadPart, ...]:
    """One to three blocks hanging at random offsets, 0.3-6 mm above the tip."""
    parts = []
    for i in range(draw(st.integers(1, 3))):
        x0 = draw(st.integers(-20, 15).map(float))
        y0 = draw(st.integers(-20, 15).map(float))
        w = draw(st.integers(2, 12).map(float))
        d = draw(st.integers(2, 12).map(float))
        z0 = draw(st.integers(3, 30).map(lambda n: n * 0.2))
        parts.append(_block_part(f"part_{i}", x0, x0 + w, y0, y0 + d, z0, z0 + 3.0))
    return tuple(parts)


@settings(max_examples=40, deadline=None)
@given(path=random_paths(), shape=random_shapes())
def test_a_shape_only_adds_refusals(path: Toolpath, shape: tuple[HeadPart, ...]) -> None:
    """Every row refused without a shape is refused (for the same reason) with one."""
    without = check_collisions(path, A1_CONE)
    with_shape = check_collisions(path, A1_CONE, shape=shape)
    assert with_shape.total >= without.total
    if with_shape.total <= len(with_shape.violations):  # nothing was cut off the list
        assert _rows(without) <= _rows(with_shape)
        for v in without.violations:
            assert _reason_for(with_shape, v.row) == v.reason


@settings(max_examples=30, deadline=None)
@given(path=random_paths())
def test_an_empty_shape_gives_the_identical_report(path: Toolpath) -> None:
    """``shape=()`` is the same as passing none."""
    assert check_collisions(path, A1_CONE, shape=()) == check_collisions(path, A1_CONE)


def test_the_shape_is_ignored_without_a_cone(p1s_shape: tuple[HeadPart, ...]) -> None:
    """Without a measured cone only flat extrusion passes, with or without parts."""
    flat = fast_slab(FRONT_RIGHT, 0.0, length=20.0)
    sloped = fast_slab(FRONT_RIGHT, 4.6, length=20.0)
    for path in (flat, sloped):
        assert check_collisions(path, None, shape=p1s_shape) == check_collisions(path, None)
    assert check_collisions(flat, None, shape=p1s_shape).ok
    assert not check_collisions(sloped, None, shape=p1s_shape).ok


# ---------------------------------------------------------------- material under a box

MATERIAL_X = 62.0
MATERIAL_TOP = 3.0
BOX_BOTTOM = 1.0
BOX_X0, BOX_X1, BOX_Y0, BOX_Y1 = 10.0, 20.0, -5.0, 5.0
ONE_BOX = (_block_part("duct", BOX_X0, BOX_X1, BOX_Y0, BOX_Y1, BOX_BOTTOM, BOX_BOTTOM + 2.0),)
"""A single head part: a 10 x 10 mm block, its underside 1 mm above the tip, 10-20 mm right."""


def _block_then_plunge(nozzle_x: float, nozzle_y: float, nozzle_z: float) -> Toolpath:
    """A 8 x 2 mm block of material 3 mm high, then a plunge to (x, y, z) at a high travel."""
    b = ToolpathBuilder()
    for k in range(round(MATERIAL_TOP / 0.2)):
        b.extrude(
            [[MATERIAL_X, 50.0, 0.2 * (k + 1)], [MATERIAL_X + 6.0, 50.0, 0.2 * (k + 1)]],
            width=2.0,
            height=0.2,
            feed=50,
            feature=Feature.OUTER_WALL,
            layer=float(k),
        )
    b.travel_to(
        [
            [MATERIAL_X + 6.0, 50.0, 20.0],
            [nozzle_x, nozzle_y, 20.0],
            [nozzle_x, nozzle_y, nozzle_z],
        ],
        feed=100,
        layer=100.0,
    )
    return b.build()


@pytest.mark.parametrize("over", [0.2, 0.5, 1.0])
def test_material_higher_than_the_boxs_underside_is_refused(over: float) -> None:
    """Material ``over`` mm above the box's underside (plus margin) hits it."""
    z = MATERIAL_TOP - BOX_BOTTOM - over
    path = _block_then_plunge(50.0, 50.0, z)  # the box covers x 60-70: the material
    assert check_collisions(path, A1_CONE).ok  # the round cone alone has no objection
    report = check_collisions(path, A1_CONE, shape=ONE_BOX)
    assert _rows(report) == {len(path) - 1}
    assert "duct" in report.violations[0].reason
    assert f"{over:.2f} mm too low" in report.violations[0].reason


@pytest.mark.parametrize("below", [0.2, 0.5, 1.0])
def test_material_lower_than_the_boxs_underside_is_accepted(below: float) -> None:
    """Material ``below`` mm under the box's underside (beyond cell and tolerance) is fine."""
    assert below > TOLERANCE_MM + DEFAULT_CELL_MM * 0.5
    z = MATERIAL_TOP - BOX_BOTTOM + below
    path = _block_then_plunge(50.0, 50.0, z)
    assert check_collisions(path, A1_CONE, shape=ONE_BOX).ok


def test_the_boxes_footprint_matters_material_beside_it_is_not_hit() -> None:
    """Material more than two cells past the box's right edge doesn't trigger it."""
    z = MATERIAL_TOP - BOX_BOTTOM - 1.5  # would be a clear hit if the box covered it
    edge = MATERIAL_X - 1.0 - 4.5 * DEFAULT_CELL_MM  # material's left edge, with deposit padding
    nozzle_x = edge - 3.0 * DEFAULT_CELL_MM - BOX_X1  # the box ends 3 cells short of it
    assert check_collisions(_block_then_plunge(nozzle_x, 50.0, z), A1_CONE, shape=ONE_BOX).ok
    # The same nozzle height with the box over the material is refused.
    assert not check_collisions(_block_then_plunge(50.0, 50.0, z), A1_CONE, shape=ONE_BOX).ok


def test_material_beside_the_box_in_y_is_not_hit() -> None:
    """The same, towards the box's back edge (+Y)."""
    z = MATERIAL_TOP - BOX_BOTTOM - 1.5
    # Material spans y 49..51 (width 2) plus padding; the box's back edge ends well before.
    nozzle_y = 49.0 - 4.5 * DEFAULT_CELL_MM - 3.0 * DEFAULT_CELL_MM - BOX_Y1
    path = _block_then_plunge(50.0, nozzle_y, z)
    assert check_collisions(path, A1_CONE, shape=ONE_BOX).ok


def test_a_box_only_looks_at_material_on_earlier_layers() -> None:
    """Material of the current layer isn't in the map yet (the slope limit stands in)."""
    b = ToolpathBuilder()
    b.extrude(
        [[MATERIAL_X, 50.0, 3.0], [MATERIAL_X + 6.0, 50.0, 3.0]],
        width=2.0,
        height=0.2,
        feed=50,
        feature=Feature.OUTER_WALL,
        layer=0.0,
    )
    b.extrude(
        [[MATERIAL_X + 6.0, 50.0, 3.0], [50.0, 50.0, 3.0]],
        width=0.42,
        height=0.2,
        feed=50,
        feature=Feature.OUTER_WALL,
        layer=0.0,
    )
    assert check_collisions(b.build(), A1_CONE, shape=ONE_BOX).ok


def test_parts_hanging_past_the_printed_area_do_not_crash() -> None:
    """A box far larger than the height map (and than the bed) is tested without error.

    It covers every cell of the map wherever the nozzle is, so a tower 5 mm high is refused
    for a nozzle at 1 mm (underside 2 mm) and accepted for one at 4 mm.
    """
    huge = (_block_part("frame", -250.0, 250.0, -250.0, 250.0, 2.0, 4.0),)
    for z, ok in ((1.0, False), (4.0, True)):
        b = ToolpathBuilder()
        for k, level in enumerate(np.arange(0.2, 5.0 + 1e-9, 0.2)):
            b.extrude(
                [[50.0, 50.0, level], [55.0, 50.0, level]],
                width=2.0,
                height=0.2,
                feed=50,
                feature=Feature.OUTER_WALL,
                layer=float(k),
            )
        b.travel_to([[100.0, 50.0, 20.0], [100.0, 50.0, z]], feed=100, layer=100.0)
        path = b.build()
        assert check_collisions(path, A1_CONE).ok
        assert check_collisions(path, A1_CONE, shape=huge).ok is ok


def test_a_part_at_the_edge_of_the_map_on_every_side_does_not_crash() -> None:
    """Boxes offset hard to each side of a tiny path (the map ends just beyond it)."""
    sides = (
        _block_part("right", 200.0, 240.0, -3.0, 3.0, 0.5, 2.0),
        _block_part("left", -240.0, -200.0, -3.0, 3.0, 0.5, 2.0),
        _block_part("back", -3.0, 3.0, 200.0, 240.0, 0.5, 2.0),
        _block_part("front", -3.0, 3.0, -240.0, -200.0, 0.5, 2.0),
    )
    cone = ClearanceCone(80.0, 0.5, 0.2, 25.0)  # a steep cone: these boxes stay uncovered
    b = ToolpathBuilder()
    for k in range(3):
        b.extrude(
            [[50.0, 50.0, 0.2 * (k + 1)], [51.0, 50.0, 0.2 * (k + 1)]],
            width=0.42,
            height=0.2,
            feed=50,
            feature=Feature.OUTER_WALL,
            layer=float(k),
        )
    b.travel_to([[50.0, 50.0, 5.0], [50.0, 50.0, 0.1]], feed=100, layer=10.0)
    report = check_collisions(b.build(), cone, shape=sides)
    assert isinstance(report, SafetyReport)


# ---------------------------------------------------------------- _highest_under


def _brute_force_highest(field: Heightfield, box: HeadBox, iy: int, ix: int) -> float:
    """Highest cell centre inside the box's rectangle around the nozzle cell (-inf if none)."""
    nx_mm = field.x0 + ix * field.cell
    ny_mm = field.y0 + iy * field.cell
    ys = field.y0 + np.arange(field.shape[0]) * field.cell
    xs = field.x0 + np.arange(field.shape[1]) * field.cell
    in_y = (ys >= ny_mm + box.y0_mm - 1e-9) & (ys <= ny_mm + box.y1_mm + 1e-9)
    in_x = (xs >= nx_mm + box.x0_mm - 1e-9) & (xs <= nx_mm + box.x1_mm + 1e-9)
    block = field.heights[np.ix_(in_y, in_x)]
    return float(block.max()) if block.size else -math.inf


@settings(max_examples=80, deadline=None)
@given(
    data=st.data(),
    ny=st.integers(1, 14),
    nx=st.integers(1, 14),
    cell=st.sampled_from([0.2, 0.5, 1.0]),
)
def test_highest_under_is_never_below_the_brute_force_maximum(
    data: st.DataObject, ny: int, nx: int, cell: float
) -> None:
    """For any box and nozzle cell (edges included), the result covers every cell centre inside."""
    heights = np.array(
        data.draw(st.lists(st.integers(0, 40), min_size=ny * nx, max_size=ny * nx)),
        dtype=np.float32,
    ).reshape(ny, nx) * np.float32(0.2)
    field = Heightfield(3.0, -2.0, cell, heights)
    edge = st.floats(-7.0, 7.0, allow_nan=False, allow_infinity=False)
    a, b, c, d = (data.draw(edge) for _ in range(4))
    box = HeadBox("box", min(a, b), max(a, b), min(c, d), max(c, d), 1.0)
    cells = data.draw(
        st.lists(
            st.tuples(
                st.sampled_from(sorted({0, ny - 1, data.draw(st.integers(0, ny - 1))})),
                st.sampled_from(sorted({0, nx - 1, data.draw(st.integers(0, nx - 1))})),
            ),
            min_size=1,
            max_size=10,
        )
    )
    iy = np.array([p[0] for p in cells], dtype=np.intp)
    ix = np.array([p[1] for p in cells], dtype=np.intp)
    got = _highest_under(field, box, iy, ix)
    assert got.dtype == np.float64
    assert got.shape == (len(cells),)
    for k, (y, x) in enumerate(cells):
        want = _brute_force_highest(field, box, y, x)
        assert got[k] >= want - 1e-6, (got[k], want, y, x)
        assert got[k] <= float(heights.max()) + 1e-6 or got[k] == -math.inf


def test_highest_under_a_box_wholly_off_the_map_is_minus_infinity() -> None:
    """Nothing is printed outside the map, so a box out there sees nothing."""
    field = Heightfield(0.0, 0.0, 0.5, np.full((6, 6), 3.0, dtype=np.float32))
    box = HeadBox("far", 100.0, 110.0, 100.0, 110.0, 1.0)
    got = _highest_under(field, box, np.array([2], dtype=np.intp), np.array([2], dtype=np.intp))
    assert np.isneginf(got).all()


def test_highest_under_sees_a_single_tall_cell_anywhere_in_the_rectangle() -> None:
    """One tall cell inside the rectangle is found; far outside it (more than a cell) it isn't."""
    heights = np.zeros((30, 30), dtype=np.float32)
    heights[10, 20] = 7.0
    field = Heightfield(0.0, 0.0, 0.5, heights)
    box = HeadBox("b", 1.0, 5.0, -1.0, 1.0, 1.0)  # x +1..+5 mm = 2..10 cells right

    def at(y: int, x: int) -> float:
        got = _highest_under(field, box, np.array([y], dtype=np.intp), np.array([x], dtype=np.intp))
        return float(got[0])

    assert at(10, 14) == 7.0  # tall cell 6 cells right: inside 2..10
    assert at(10, 10) == 7.0  # 10 cells right: the far edge
    assert at(10, 18) == 7.0  # 2 cells right: the near edge
    assert at(10, 5) <= 0.0  # 15 cells right of the nozzle: outside
    assert at(17, 14) <= 0.0  # 7 cells to the side (box spans only +-2 cells in y)


# ---------------------------------------------------------------- check_print


def _user_copy(p1s: MachineConfig, shape: tuple[HeadPart, ...] = ()) -> MachineConfig:
    """A user's copy of the P1S, made when it had no shape (or with its own)."""
    head = msgspec.structs.replace(p1s.toolheads[0], shape=shape)
    return msgspec.structs.replace(p1s, id="my_p1s", based_on="bambu_p1s", toolheads=(head,))


@pytest.mark.slow
def test_check_print_refuses_the_front_right_slope_on_the_p1s(p1s: MachineConfig) -> None:
    """The gate runs the shape: the P1S refuses the 4.6 degree front-right slab."""
    path = slab(FRONT_RIGHT, 4.6)
    report = check_print(path, p1s)
    assert not report.ok
    assert any("right fan duct" in v.reason for v in report.violations)


@pytest.mark.slow
def test_check_print_gives_a_user_copy_the_built_ins_shape(p1s: MachineConfig) -> None:
    """A copy with ``based_on`` and no shape is refused just like the P1S itself."""
    path = slab(FRONT_RIGHT, 4.6)
    copy = _user_copy(p1s)
    assert copy.toolheads[0].shape == ()
    assert check_print(path, copy) == check_print(path, p1s)
    assert not check_print(path, copy).ok


@pytest.mark.slow
def test_check_print_uses_a_copys_own_shape_instead(p1s: MachineConfig) -> None:
    """A copy with a shape of its own (here a part above the cone) is judged by that one."""
    high = (_block_part("roof", -20.0, 20.0, -20.0, 20.0, 30.0, 33.0),)
    path = slab(FRONT_RIGHT, 4.6)
    assert check_print(path, _user_copy(p1s, high)).ok


def test_check_print_is_unchanged_without_any_shape() -> None:
    """The A1 mini has no shape: its gate equals the cone-only check."""
    a1 = builtin_machine_configs()["bambu_a1_mini"]
    path = slab(FRONT_RIGHT, 4.6, length=30.0, width=3.2, layers=2, centre=(90.0, 90.0))
    cone = gate_cone(a1)
    assert cone is not None
    assert check_print(path, a1) == check_collisions(path, cone)


@pytest.mark.slow
def test_check_print_matches_check_collisions_with_the_machines_shape(
    p1s: MachineConfig, p1s_cone: ClearanceCone, p1s_shape: Sequence[HeadPart]
) -> None:
    """``check_print`` is bounds, then ``check_collisions`` with the gate cone and head shape."""
    path = slab(FRONT_RIGHT, 4.6)
    assert check_print(path, p1s) == check_collisions(path, p1s_cone, shape=p1s_shape)


def test_check_print_hands_the_machines_shape_to_the_check(
    p1s: MachineConfig, p1s_shape: tuple[HeadPart, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Quick version of the slow ``check_print`` tests: which shape the gate passes on."""
    seen: list[tuple[HeadPart, ...]] = []

    def record(
        toolpath: Toolpath, cone: ClearanceCone | None, *, shape: tuple[HeadPart, ...] = ()
    ) -> SafetyReport:
        seen.append(shape)
        return SafetyReport((), 0)

    monkeypatch.setattr(collision, "check_collisions", record)
    bare_head = msgspec.structs.replace(p1s.toolheads[0], shape=())
    old_copy = msgspec.structs.replace(
        p1s, id="my_p1s", based_on="bambu_p1s", toolheads=(bare_head,)
    )
    no_base = msgspec.structs.replace(old_copy, based_on=None)
    path = fast_slab(FRONT_RIGHT, 1.0, length=10.0)
    for machine in (p1s, old_copy, no_base):
        monkeypatch.setattr(collision, "_last_check", None)
        check_print(path, machine)
    assert seen == [p1s_shape, p1s_shape, ()]
