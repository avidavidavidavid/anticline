"""Tests for ``anticline.sim.collision``: the S10 exit suite (deliberately bad toolpaths)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from unittest import mock

import msgspec
import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.machine.clearance import ClearanceCone
from anticline.machine.config import HeadPart, MachineConfig
from anticline.machine.configfile import builtin_machine_configs
from anticline.model.project import Plate
from anticline.sim import collision
from anticline.sim.collision import (
    FIRST_LEVEL_STEP_MM,
    MAX_LEVELS,
    MIN_LEVEL_STEP_MM,
    TOLERANCE_MM,
    _cone_dilation,
    _layer_order,
    _window,
    check_collisions,
    check_print,
    machine_cone,
)
from anticline.sim.heightfield import Heightfield
from anticline.slicing.planner import SliceSettings, slice_plate
from anticline.toolpath.ir import Feature, Toolpath, ToolpathBuilder
from anticline.toolpath.safety import MAX_REPORTED, SafetyReport
from anticline.ui.startup import load_dev_models

TOWER_X = 50.0
TOWER_Y = 50.0
AFTER = 1000.0  # a layer label after every tower layer


@pytest.fixture(scope="module")
def a1() -> MachineConfig:
    """The built-in A1 mini config."""
    return builtin_machine_configs()["bambu_a1_mini"]


@pytest.fixture(scope="module")
def cone(a1: MachineConfig) -> ClearanceCone:
    """The A1 mini's measured cone (12 deg, margin 0.5, start 0.2 mm, rod 25 mm)."""
    found = machine_cone(a1)
    assert found is not None
    return found


# ---------------------------------------------------------------- helpers


def tower(b: ToolpathBuilder, x: float = TOWER_X, y: float = TOWER_Y, top: float = 5.0) -> None:
    """A 10 x 10 mm tower of square loops at z = 0.2 .. top, loop k labelled layer k."""
    for k, z in enumerate(np.arange(0.2, top + 1e-9, 0.2)):
        b.extrude(
            [[x, y, z], [x + 10, y, z], [x + 10, y + 10, z], [x, y + 10, z], [x, y, z]],
            width=0.42,
            height=0.2,
            feed=50,
            feature=Feature.OUTER_WALL,
            layer=float(k),
        )


def _violating_rows(report: SafetyReport) -> set[int]:
    return {v.row for v in report.violations}


def _extruding_rows(path: Toolpath) -> set[int]:
    return {int(i) + 1 for i in np.flatnonzero(path.extruding)}


def _through_tower(top: float = 5.0, z: float = 2.0) -> Toolpath:
    """A tower, then a travel over to one side, down to ``z`` and straight through it."""
    b = ToolpathBuilder()
    tower(b, top=top)
    b.travel_to([[30, 55, top + 1], [30, 55, z], [75, 55, z]], feed=100, layer=AFTER)
    return b.build()


def _single_extrusion(points: list[list[float]]) -> Toolpath:
    b = ToolpathBuilder()
    b.extrude(points, width=0.42, height=0.2, feed=50, feature=Feature.OUTER_WALL, layer=0.0)
    return b.build()


# ------------------------------------------------------------ bad toolpaths


def test_travel_through_a_printed_tower_is_caught(cone: ClearanceCone) -> None:
    """A travel at z=2 straight through a 5 mm tower hits it, with a reason that says so."""
    path = _through_tower()
    report = check_collisions(path, cone)
    assert not report.ok
    last = len(path) - 1
    assert last in _violating_rows(report)
    assert all("printed material" in v.reason for v in report.violations)
    # The tower itself (planar, below each layer) raises nothing.
    assert all(v.row > 125 for v in report.violations)


def test_each_bad_move_is_reported_once_with_its_worst_overlap(cone: ClearanceCone) -> None:
    """The long travel through a 5 mm tower at z=2 is one violation, 3.00 mm too low."""
    path = _through_tower()
    report = check_collisions(path, cone)
    last = len(path) - 1
    hits = [v for v in report.violations if v.row == last]
    assert len(hits) == 1
    assert "3.00 mm too low" in hits[0].reason
    rows = [v.row for v in report.violations]
    assert len(rows) == len(set(rows))
    assert rows == sorted(rows)
    assert report.total == len(rows)


def test_violation_position_is_the_row_end_vertex(cone: ClearanceCone) -> None:
    """A violation's position is the vertex ending the offending move."""
    path = _through_tower()
    for v in check_collisions(path, cone).violations:
        assert v.position == pytest.approx(tuple(float(c) for c in path.pos[v.row]), abs=1e-6)


def test_layer_printed_4mm_lower_next_to_a_tower_is_caught(cone: ClearanceCone) -> None:
    """A later layer 4 mm under a tower top, 10 mm from it, is inside the cone."""
    b = ToolpathBuilder()
    tower(b)
    b.travel_to([[70, 55, 6.0], [70, 55, 1.0]], feed=100, layer=AFTER)
    b.extrude(
        [[70, 55, 1.0], [70, 58, 1.0]],
        width=0.42,
        height=0.2,
        feed=50,
        feature=Feature.OUTER_WALL,
        layer=AFTER,
    )
    path = b.build()
    report = check_collisions(path, cone)
    assert len(path) - 1 in _violating_rows(report)
    mine = next(v for v in report.violations if v.row == len(path) - 1)
    assert "printed material" in mine.reason
    # The cone only rises about 2.08 mm at 10 mm, so 5 - 2.08 - 1 is about 1.9 too low.
    overlap = float(mine.reason.split("(")[1].split(" mm")[0])
    assert overlap == pytest.approx(5.0 - 1.0 - 9.8 * math.tan(math.radians(12.0)), abs=0.1)


@pytest.mark.parametrize("sign", [1.0, -1.0])
def test_extrusion_steeper_than_the_limit_is_caught(cone: ClearanceCone, sign: float) -> None:
    """A 25 deg extrusion, going up or down, is refused for its slope."""
    rise = sign * 10.0 * math.tan(math.radians(25.0))
    path = _single_extrusion([[50, 50, 6.0], [60, 50, 6.0 + rise]])
    report = check_collisions(path, cone)
    assert report.total == 1
    assert report.violations[0].row == 1
    assert "25.0" in report.violations[0].reason
    assert "slopes" in report.violations[0].reason


def test_extrusion_slightly_over_the_limit_is_caught(cone: ClearanceCone) -> None:
    """12.5 deg is over the 11.5 deg limit (more than the small rounding tolerance)."""
    rise = 10.0 * math.tan(math.radians(12.5))
    report = check_collisions(_single_extrusion([[50, 50, 2.0], [60, 50, 2.0 + rise]]), cone)
    assert report.total == 1


def test_extrusion_at_exactly_the_limit_passes(cone: ClearanceCone) -> None:
    """11.5 deg (relief 12 minus margin 0.5), up or down, is allowed."""
    assert cone.max_layer_slope_deg == pytest.approx(11.5, abs=1e-9)
    rise = 10.0 * math.tan(math.radians(11.5))
    assert check_collisions(_single_extrusion([[50, 50, 2], [60, 50, 2 + rise]]), cone).ok
    assert check_collisions(_single_extrusion([[50, 50, 2 + rise], [60, 50, 2]]), cone).ok


def test_without_a_measured_cone_any_slope_is_refused(a1: MachineConfig) -> None:
    """With the relief angle unmeasured, a sloped extrusion fails and a flat one passes."""
    head = a1.toolheads[0]
    blank = msgspec.structs.replace(
        head, clearance=msgspec.structs.replace(head.clearance, relief_angle_deg=None)
    )
    unmeasured = msgspec.structs.replace(a1, toolheads=(blank,))
    assert machine_cone(unmeasured) is None
    sloped = _single_extrusion([[50, 50, 2.0], [60, 50, 2.2]])
    report = check_collisions(sloped, machine_cone(unmeasured))
    assert report.total == 1
    assert "relief angle" in report.violations[0].reason
    assert not check_print(sloped, unmeasured).ok
    flat = _single_extrusion([[50, 50, 2.0], [60, 50, 2.0]])
    assert check_collisions(flat, None).ok
    assert check_print(flat, unmeasured).ok


def test_a_travel_may_slope_without_a_cone() -> None:
    """Only extrusion is slope-checked: a sloped travel needs no cone."""
    b = ToolpathBuilder()
    b.travel_to([[10, 10, 0.2], [20, 10, 8.0]], feed=100)
    assert check_collisions(b.build(), None).ok


def test_material_taller_than_the_gantry_is_caught(cone: ClearanceCone) -> None:
    """A 30 mm tower, then a move at z=1 nearby, gives the gantry reason."""
    b = ToolpathBuilder()
    tower(b, top=30.0)
    b.travel_to([[30, 55, 31.0], [30, 55, 1.0], [45, 55, 1.0]], feed=100, layer=AFTER)
    path = b.build()
    report = check_collisions(path, cone)
    assert not report.ok
    gantry = [v for v in report.violations if "gantry" in v.reason]
    assert gantry
    assert len(path) - 1 in {v.row for v in gantry}


def test_machine_cone_matches_the_a1_mini(cone: ClearanceCone) -> None:
    """The A1 mini's cone is the owner's measured one."""
    assert cone.relief_angle_deg == pytest.approx(12.0, abs=1e-9)
    assert cone.margin_deg == pytest.approx(0.5, abs=1e-9)
    assert cone.start_radius_mm == pytest.approx(0.2, abs=1e-9)
    assert cone.height_to_rod_mm == pytest.approx(25.0, abs=1e-9)


def test_check_print_reports_bounds_first_without_collisions(
    a1: MachineConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An off-bed vertex is reported alone; the collision check is not even run."""
    b = ToolpathBuilder()
    tower(b)
    b.travel_to([[30, 55, 6.0], [30, 55, 2.0], [75, 55, 2.0]], feed=100, layer=AFTER)
    b.travel_to([[500, 55, 2.0]], feed=100, layer=AFTER)
    path = b.build()

    def boom(*_a: object, **_k: object) -> SafetyReport:
        raise AssertionError("collisions must not run when the bounds fail")

    monkeypatch.setattr(collision, "check_collisions", boom)
    report = check_print(path, a1)
    assert not report.ok
    assert _violating_rows(report) == {len(path) - 1}
    assert "off the bed" in report.violations[0].reason


def test_check_print_runs_collisions_when_bounds_pass(a1: MachineConfig) -> None:
    """On the bed, check_print equals check_collisions with the machine's cone."""
    path = _through_tower()
    assert check_print(path, a1) == check_collisions(path, machine_cone(a1))
    assert not check_print(path, a1).ok


# ------------------------------------------------------------ good toolpaths


def test_travel_above_the_tower_and_printing_far_away_pass(cone: ClearanceCone) -> None:
    """Over the tower at top + 0.4, away, down far from it, then printing there: fine."""
    b = ToolpathBuilder()
    tower(b)
    b.travel_to([[50, 50, 5.4], [90, 50, 5.4], [90, 50, 0.2]], feed=100, layer=AFTER)
    b.extrude(
        [[90, 50, 0.2], [100, 50, 0.2], [100, 60, 0.2]],
        width=0.42,
        height=0.2,
        feed=50,
        feature=Feature.OUTER_WALL,
        layer=AFTER,
    )
    report = check_collisions(b.build(), cone)
    assert report.ok
    assert report.violations == ()


def test_the_4mm_drop_passes_at_25mm_away(cone: ClearanceCone) -> None:
    """The same drop 25 mm from the tower edge is outside the cone's reach."""
    b = ToolpathBuilder()
    tower(b)
    b.travel_to([[85, 55, 6.0], [85, 55, 1.0]], feed=100, layer=AFTER)
    b.extrude(
        [[85, 55, 1.0], [85, 58, 1.0]],
        width=0.42,
        height=0.2,
        feed=50,
        feature=Feature.OUTER_WALL,
        layer=AFTER,
    )
    assert check_collisions(b.build(), cone).ok


def test_travel_leaving_the_tower_top_level_passes(cone: ClearanceCone) -> None:
    """A travel starting at the tower's top and moving away level doesn't collide."""
    b = ToolpathBuilder()
    tower(b)
    b.travel_to([[100, 50, 5.0]], feed=100, layer=AFTER)
    assert check_collisions(b.build(), cone).ok


def test_the_tower_alone_passes(cone: ClearanceCone) -> None:
    """Planar loops stacked up: nothing is ever above the nozzle."""
    b = ToolpathBuilder()
    tower(b)
    assert check_collisions(b.build(), cone).ok


def test_empty_and_single_row_toolpaths_pass(cone: ClearanceCone) -> None:
    """Fewer than two rows has no moves to check."""
    assert check_collisions(ToolpathBuilder().build(), cone) == SafetyReport((), 0)
    b = ToolpathBuilder()
    b.travel_to([[10, 10, 1.0]], feed=100)
    path = b.build()
    assert len(path) == 1
    assert check_collisions(path, cone) == SafetyReport((), 0)
    assert check_collisions(path, None).ok


def test_unlabelled_toolpath_is_one_layer(cone: ClearanceCone) -> None:
    """With no layer labels at all, everything is one layer: nothing is 'earlier'."""
    b = ToolpathBuilder()
    b.extrude(
        [[10, 10, 5.0], [20, 10, 5.0]], width=0.42, height=0.2, feed=50, feature=Feature.OUTER_WALL
    )
    b.travel_to([[15, 10, 1.0]], feed=100)
    assert check_collisions(b.build(), cone).ok


# ----------------------------------------------------------- dev models


@pytest.fixture(scope="module")
def dev_slices() -> dict[str, Toolpath]:
    """The dev models sliced alone and together with default settings."""
    bodies, _ = load_dev_models()
    assert len(bodies) >= 2
    out = {"both": slice_plate(Plate(bodies=tuple(bodies)), SliceSettings()).toolpath}
    for i, body in enumerate(bodies):
        out[f"alone{i}"] = slice_plate(Plate(bodies=(body,)), SliceSettings()).toolpath
    return out


@pytest.mark.slow
@pytest.mark.parametrize("which", ["both", "alone0", "alone1"])
def test_dev_models_pass(
    dev_slices: dict[str, Toolpath], cone: ClearanceCone, a1: MachineConfig, which: str
) -> None:
    """The planar dev-model slices have no collisions, alone or together."""
    path = dev_slices[which]
    assert check_collisions(path, cone).ok
    assert check_print(path, a1).ok


# ------------------------------------------------------------ MAX_REPORTED


def test_max_reported_caps_the_list_but_total_counts_everything(cone: ClearanceCone) -> None:
    """More than MAX_REPORTED bad moves: the list is capped, the total is not."""
    b = ToolpathBuilder()
    tower(b)
    xs = np.linspace(40.0, 70.0, MAX_REPORTED * 2)
    zigzag = [[float(x), 55.0 + (i % 2), 2.0] for i, x in enumerate(xs)]
    b.travel_to([[30, 55, 6.0], [30, 55, 2.0]], feed=100, layer=AFTER)
    b.travel_to(zigzag, feed=100, layer=AFTER)
    report = check_collisions(b.build(), cone)
    assert len(report.violations) == MAX_REPORTED
    assert report.total > MAX_REPORTED
    rows = [v.row for v in report.violations]
    assert rows == sorted(rows)


def test_max_reported_caps_slope_violations_too(cone: ClearanceCone) -> None:
    """A zigzag of steep extrusions beyond the cap is capped the same way."""
    pts = [[10.0 + i * 0.5, 10.0, 1.0 + (i % 2) * 1.0] for i in range(MAX_REPORTED * 2)]
    report = check_collisions(_single_extrusion(pts), cone)
    assert report.total == len(pts) - 1
    assert len(report.violations) == MAX_REPORTED


# ----------------------------------------------------------- _layer_order

_NAN = float("nan")


def _order(*labels: float) -> list[float]:
    order: list[float] = _layer_order(np.array(labels, dtype=np.float32)).tolist()
    return order


def test_layer_order_backfills_unlabelled_rows_from_the_next_label() -> None:
    """Unlabelled rows join the next labelled row's layer."""
    assert _order(_NAN, _NAN, 1.0, _NAN, 2.0) == [1.0, 1.0, 1.0, 2.0, 2.0]


def test_layer_order_forward_fills_trailing_rows() -> None:
    """Unlabelled rows after the last label take the last label."""
    assert _order(0.0, 1.0, _NAN, _NAN) == [0.0, 1.0, 1.0, 1.0]
    assert _order(_NAN, 3.0, _NAN, _NAN) == [3.0, 3.0, 3.0, 3.0]


def test_layer_order_all_unlabelled_is_layer_zero() -> None:
    """With no labels at all, every row is layer 0."""
    assert _order(_NAN, _NAN, _NAN) == [0.0, 0.0, 0.0]


def test_layer_order_keeps_labels_and_handles_empty() -> None:
    """Fully labelled rows are unchanged; an empty input gives an empty output."""
    assert _order(3.0, 1.0, 2.0) == [3.0, 1.0, 2.0]
    assert _layer_order(np.zeros(0, dtype=np.float32)).shape == (0,)


@given(
    st.lists(
        st.one_of(st.just(_NAN), st.floats(min_value=0, max_value=50, width=32)),
        min_size=1,
        max_size=30,
    )
)
def test_layer_order_never_leaves_a_gap(labels: list[float]) -> None:
    """The result is finite and keeps every original label in place."""
    arr = np.array(labels, dtype=np.float32)
    out = _layer_order(arr)
    assert out.shape == arr.shape
    assert np.all(np.isfinite(out))
    known = ~np.isnan(arr)
    assert np.array_equal(out[known], arr[known].astype(np.float64))


# --------------------------------------------------------- _cone_dilation


def _brute_force(field: Heightfield, cone: ClearanceCone, z_floor: float) -> NDArray[np.float64]:
    """G(x) = max over cells y with H(y) > z_floor of H(y) - C(|x - y|), the slow way."""
    ny, nx = field.shape
    iy, ix = np.mgrid[0:ny, 0:nx]
    h = field.heights.astype(np.float64)
    keep = h > z_floor
    out = np.full((ny, nx), -np.inf)
    if not keep.any():
        return out
    ky, kx, kh = iy[keep], ix[keep], h[keep]
    for y in range(ny):
        for x in range(nx):
            c = cone.height_at((kx - x) * field.cell, (ky - y) * field.cell)
            out[y, x] = float(np.max(kh - c))
    return out


@settings(max_examples=40, deadline=None)
@given(
    data=st.data(),
    ny=st.integers(1, 20),
    nx=st.integers(1, 20),
    cell=st.sampled_from([0.2, 0.5, 1.0]),
    z_floor=st.sampled_from([0.0, 1.0]),
    rod=st.sampled_from([25.0, 3.0]),
    levels=st.sampled_from([3, 400]),
)
def test_cone_dilation_matches_brute_force(
    data: st.DataObject,
    ny: int,
    nx: int,
    cell: float,
    z_floor: float,
    rod: float,
    levels: int,
) -> None:
    """G never under-estimates, and is within MIN_LEVEL_STEP_MM of exact with few heights."""
    cone = ClearanceCone(12.0, 0.5, 0.2, rod)
    field = Heightfield(0.0, 0.0, cell, np.zeros((ny, nx), dtype=np.float32))
    pool = data.draw(
        st.lists(
            st.one_of(
                st.just(0.0), st.floats(0.05000000074505806, 10.0, width=32, allow_subnormal=False)
            ),
            min_size=1,
            max_size=levels,
        ),
        label="pool",
    )
    flat = data.draw(
        st.lists(st.sampled_from(pool), min_size=ny * nx, max_size=ny * nx), label="cells"
    )
    field.heights[:] = np.array(flat, dtype=np.float32).reshape(ny, nx)
    tan_a = math.tan(math.radians(cone.relief_angle_deg))
    got = _cone_dilation(field, cone, tan_a, z_floor)
    ref = _brute_force(field, cone, z_floor)
    assert got.shape == ref.shape
    no_material = np.isneginf(ref)
    assert np.all(np.isneginf(got[no_material]))
    real = ~no_material
    assert np.all(got[real] >= ref[real] - 1e-6)
    distinct = np.unique(field.heights[field.heights > z_floor]).size
    if distinct <= MAX_LEVELS:
        assert np.all(got[real] <= ref[real] + MIN_LEVEL_STEP_MM + 1e-6)


def test_cone_dilation_over_estimates_when_levels_are_thinned(cone: ClearanceCone) -> None:
    """More than MAX_LEVELS distinct heights: still never below the exact value."""
    ny, nx = 20, 20
    field = Heightfield(0.0, 0.0, 0.5, np.zeros((ny, nx), dtype=np.float32))
    field.heights[:] = np.linspace(0.1, 20.0, ny * nx, dtype=np.float32).reshape(ny, nx)
    assert np.unique(field.heights).size > MAX_LEVELS
    tan_a = math.tan(math.radians(cone.relief_angle_deg))
    got = _cone_dilation(field, cone, tan_a, 0.0)
    ref = _brute_force(field, cone, 0.0)
    assert np.all(got >= ref - 1e-6)


def test_cone_dilation_without_material_above_the_floor_is_minus_infinity(
    cone: ClearanceCone,
) -> None:
    """Nothing above z_floor: G is -inf everywhere (no collisions possible)."""
    field = Heightfield(0.0, 0.0, 0.2, np.full((5, 5), 1.0, dtype=np.float32))
    got = _cone_dilation(field, cone, math.tan(math.radians(12.0)), 1.0)
    assert np.all(np.isneginf(got))


# ------------------------------------------------------------- _window


def _random_field(
    data: st.DataObject, ny: int, nx: int, cell: float, max_level: int
) -> Heightfield:
    """A height map of multiples of 0.2 mm (at most ``max_level``), fewer than 100 distinct."""
    levels = data.draw(
        st.lists(st.integers(0, max_level), min_size=1, max_size=40, unique=True), label="levels"
    )
    flat = data.draw(
        st.lists(st.sampled_from(levels), min_size=ny * nx, max_size=ny * nx), label="cells"
    )
    heights = (np.array(flat, dtype=np.float64) * 0.2).astype(np.float32).reshape(ny, nx)
    return Heightfield(0.0, 0.0, cell, heights)


def _random_samples(
    data: st.DataObject, ny: int, nx: int
) -> tuple[NDArray[np.intp], NDArray[np.intp]]:
    """A few random sample cells inside the map."""
    pts = data.draw(
        st.lists(st.tuples(st.integers(0, ny - 1), st.integers(0, nx - 1)), min_size=1, max_size=8),
        label="samples",
    )
    arr = np.array(pts, dtype=np.intp)
    return arr[:, 0], arr[:, 1]


@settings(max_examples=60, deadline=None)
@given(
    data=st.data(),
    ny=st.integers(5, 40),
    nx=st.integers(5, 40),
    cell=st.sampled_from([0.5, 1.0]),
    max_level=st.sampled_from([5, 15, 60]),
    z_floor=st.floats(0.0, 3.0),
)
def test_windowed_dilation_agrees_with_the_full_map_where_it_matters(
    data: st.DataObject,
    ny: int,
    nx: int,
    cell: float,
    max_level: int,
    z_floor: float,
    cone: ClearanceCone,
) -> None:
    """Outside the window material is below the cone: the decision G > z (z >= z_floor) holds."""
    field = _random_field(data, ny, nx, cell, max_level)
    iy, ix = _random_samples(data, ny, nx)
    tan_a = math.tan(math.radians(cone.relief_angle_deg))
    full = _cone_dilation(field, cone, tan_a, z_floor)
    rows, cols = _window(field, cone, tan_a, z_floor, iy, ix)
    win = _cone_dilation(field, cone, tan_a, z_floor, (rows, cols))
    assert win.shape == (rows.stop - rows.start, cols.stop - cols.start)
    got = win[iy - rows.start, ix - cols.start]
    want = full[iy, ix]
    assert np.maximum(got, z_floor) == pytest.approx(np.maximum(want, z_floor), abs=1e-9)


def test_window_is_the_whole_map_when_material_reaches_the_rod_height(
    cone: ClearanceCone,
) -> None:
    """max_height - z_floor >= height_to_rod_mm: the gantry spans the bed, no cropping."""
    heights = np.zeros((30, 40), dtype=np.float32)
    field = Heightfield(0.0, 0.0, 0.5, heights)
    tan_a = math.tan(math.radians(cone.relief_angle_deg))
    iy = np.array([15], dtype=np.intp)
    ix = np.array([20], dtype=np.intp)
    whole = (slice(0, 30), slice(0, 40))
    heights[0, 0] = 30.0  # above the rod height
    assert _window(field, cone, tan_a, 1.0, iy, ix) == whole
    heights[0, 0] = 1.0 + cone.height_to_rod_mm  # rise exactly equal to the rod height
    assert _window(field, cone, tan_a, 1.0, iy, ix) == whole


@settings(max_examples=60, deadline=None)
@given(
    data=st.data(),
    ny=st.integers(5, 80),
    nx=st.integers(5, 80),
    cell=st.sampled_from([0.2, 0.5, 1.0]),
    max_level=st.integers(0, 60),
    z_floor=st.floats(0.0, 3.0),
)
def test_window_contains_the_samples_and_stays_inside_the_map(
    data: st.DataObject,
    ny: int,
    nx: int,
    cell: float,
    max_level: int,
    z_floor: float,
    cone: ClearanceCone,
) -> None:
    """The window covers every sample cell and is clipped to the map's bounds."""
    field = _random_field(data, ny, nx, cell, max_level)
    iy, ix = _random_samples(data, ny, nx)
    tan_a = math.tan(math.radians(cone.relief_angle_deg))
    rows, cols = _window(field, cone, tan_a, z_floor, iy, ix)
    assert 0 <= rows.start <= int(iy.min())
    assert int(iy.max()) < rows.stop <= ny
    assert 0 <= cols.start <= int(ix.min())
    assert int(ix.max()) < cols.stop <= nx


def test_window_crops_a_large_map_with_low_material(cone: ClearanceCone) -> None:
    """2 mm of material over a 200 x 200 mm map: the window is much smaller than the map."""
    heights = np.zeros((400, 400), dtype=np.float32)
    heights[200, 200] = 2.0
    field = Heightfield(0.0, 0.0, 0.5, heights)
    tan_a = math.tan(math.radians(cone.relief_angle_deg))
    iy = np.array([200], dtype=np.intp)
    ix = np.array([200], dtype=np.intp)
    rows, cols = _window(field, cone, tan_a, 0.0, iy, ix)
    assert rows.stop - rows.start < 400
    assert cols.stop - cols.start < 400
    assert rows.start < 200 < rows.stop


# ------------------------------------------------------ planar invariant

_rect = st.tuples(
    st.floats(10.0, 120.0), st.floats(10.0, 120.0), st.floats(1.0, 40.0), st.floats(1.0, 40.0)
)


@settings(max_examples=30, deadline=None)
@given(rects=st.lists(_rect, min_size=1, max_size=12))
def test_planar_stacks_never_collide(rects: list[tuple[float, float, float, float]]) -> None:
    """Rectangles at strictly increasing z (any positions) never hit earlier material."""
    cone = ClearanceCone(12.0, 0.5, 0.2, 25.0)
    b = ToolpathBuilder()
    for k, (x, y, w, h) in enumerate(rects):
        z = 0.2 * (k + 1)
        b.extrude(
            [[x, y, z], [x + w, y, z], [x + w, y + h, z], [x, y + h, z], [x, y, z]],
            width=0.42,
            height=0.2,
            feed=50,
            feature=Feature.OUTER_WALL,
            layer=float(k),
        )
    report = check_collisions(b.build(), cone)
    assert report.ok, report.summary()


# ------------------------------------------------- straight-up lifts (S15, commit 35362f4)


def _sloped_bead_then(after: list[list[float]]) -> Toolpath:
    """A 5.7 deg downhill bead (z 1.9 -> 1.0 over 10 mm, layer 0), then ``after`` as layer 1.

    The bead's end is its lowest point, with the layer's higher material beside it.
    """
    b = ToolpathBuilder()
    b.travel_to([[60.0, 50.0, 1.9]], feed=100, layer=0.0)
    b.extrude(
        [[60.0, 50.0, 1.9], [50.0, 50.0, 1.0]],
        width=0.42,
        height=0.2,
        feed=50,
        feature=Feature.OUTER_WALL,
        layer=0.0,
    )
    b.travel_to(after, feed=100, layer=1.0)
    return b.build()


def test_straight_up_lift_after_a_sloped_extrusion_is_not_flagged(cone: ClearanceCone) -> None:
    """The lift that leaves a sloped layer (labelled with the next layer) is no collision."""
    path = _sloped_bead_then([[50.0, 50.0, 1.4]])
    assert path.pos[-1, :2] == pytest.approx(path.pos[-2, :2], abs=1e-9)
    assert path.pos[-1, 2] > path.pos[-2, 2]
    assert check_collisions(path, cone).ok


def test_a_long_straight_up_lift_is_not_flagged(cone: ClearanceCone) -> None:
    path = _sloped_bead_then([[50.0, 50.0, 1.0 + 0.4], [50.0, 50.0, 8.0]])
    assert check_collisions(path, cone).ok


def test_sideways_move_at_the_same_height_into_material_is_still_flagged(
    cone: ClearanceCone,
) -> None:
    """Back at the bead's low end, going sideways at z = 1.0 towards the 1.9 mm end collides."""
    path = _sloped_bead_then([[60.0, 50.0, 1.0]])
    report = check_collisions(path, cone)
    assert not report.ok
    assert len(path) - 1 in _violating_rows(report)


def test_a_slanted_lift_into_material_is_still_flagged(cone: ClearanceCone) -> None:
    """Only exactly-vertical lifts are skipped: a lift that also moves sideways is checked."""
    path = _sloped_bead_then([[55.0, 50.0, 1.05]])
    report = check_collisions(path, cone)
    assert not report.ok


def test_straight_down_plunge_into_a_tower_is_flagged_on_its_own_row(cone: ClearanceCone) -> None:
    """A straight-down move ending inside printed material is a collision on that move."""
    b = ToolpathBuilder()
    tower(b)
    b.travel_to([[50.0, 55.0, 6.0], [50.0, 55.0, 2.0]], feed=100, layer=AFTER)
    path = b.build()
    report = check_collisions(path, cone)
    assert len(path) - 1 in _violating_rows(report)


def test_straight_down_plunge_into_a_tower_is_caught_by_the_next_move(cone: ClearanceCone) -> None:
    """The skip is for moves going up: after a plunge, the move leaving it is still checked."""
    b = ToolpathBuilder()
    tower(b)
    b.travel_to([[50.0, 55.0, 6.0], [50.0, 55.0, 2.0], [50.0, 58.0, 2.0]], feed=100, layer=AFTER)
    path = b.build()
    report = check_collisions(path, cone)
    assert not report.ok
    assert len(path) - 1 in _violating_rows(report)


def test_straight_up_lift_out_of_a_tower_is_not_flagged(cone: ClearanceCone) -> None:
    """Lifting straight up from the tower's top never collides."""
    b = ToolpathBuilder()
    tower(b)
    b.travel_to([[55.0, 55.0, 5.4], [55.0, 55.0, 9.0]], feed=100, layer=AFTER)
    assert check_collisions(b.build(), cone).ok


# ---------------------------------------------------------------- check_print cache (S20)


@pytest.fixture
def check_counter(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Reset the module cache and count real ``check_collisions`` runs (one entry each)."""
    monkeypatch.setattr(collision, "_last_check", None)
    calls: list[int] = []
    real = collision.check_collisions

    def counting(
        path: Toolpath, cone: ClearanceCone | None, *, shape: Sequence[HeadPart] = ()
    ) -> SafetyReport:
        calls.append(1)
        return real(path, cone, shape=shape)

    monkeypatch.setattr(collision, "check_collisions", counting)
    return calls


def _owned_copy(path: Toolpath) -> Toolpath:
    """A toolpath with its own writable arrays (the originals are shared and read-only)."""
    fields = {
        name: np.array(getattr(path, name), copy=True)
        for name in (
            "pos",
            "tool_axis",
            "width",
            "height",
            "feed",
            "feature",
            "tool_id",
            "region_id",
            "layer",
        )
    }
    return Toolpath(**fields)


def test_check_print_reuses_the_result_for_the_same_toolpath_and_machine(
    a1: MachineConfig, check_counter: list[int]
) -> None:
    """A second call with the same objects returns the identical report, no re-run."""
    path = _single_extrusion([[20, 20, 0.2], [60, 20, 0.2]])
    first = check_print(path, a1)
    second = check_print(path, a1)
    assert second is first
    assert len(check_counter) == 1


def test_check_print_reuses_for_an_equal_machine_object(
    a1: MachineConfig, check_counter: list[int]
) -> None:
    """An equal (but distinct) machine still hits the cache."""
    path = _single_extrusion([[20, 20, 0.2], [60, 20, 0.2]])
    same = msgspec.structs.replace(a1)
    first = check_print(path, a1)
    assert check_print(path, same) is first
    assert len(check_counter) == 1


def test_check_print_reruns_for_an_equal_but_different_toolpath(
    a1: MachineConfig, check_counter: list[int]
) -> None:
    """The cache is keyed on the toolpath object, not its contents."""
    one = _single_extrusion([[20, 20, 0.2], [60, 20, 0.2]])
    other = _single_extrusion([[20, 20, 0.2], [60, 20, 0.2]])
    check_print(one, a1)
    check_print(other, a1)
    assert len(check_counter) == 2


def test_check_print_reruns_for_a_different_machine(
    a1: MachineConfig, check_counter: list[int]
) -> None:
    """A machine with another build volume is checked again."""
    path = _single_extrusion([[20, 20, 0.2], [60, 20, 0.2]])
    smaller = msgspec.structs.replace(
        a1, build_volume=msgspec.structs.replace(a1.build_volume, x_mm=a1.build_volume.x_mm - 1)
    )
    assert smaller != a1
    check_print(path, a1)
    check_print(path, smaller)
    assert len(check_counter) == 2


def test_check_print_reruns_after_an_in_place_edit_of_pos(
    a1: MachineConfig, check_counter: list[int]
) -> None:
    """Editing the positions in place invalidates the cached result."""
    path = _owned_copy(_single_extrusion([[20, 20, 0.2], [60, 20, 0.2]]))
    assert check_print(path, a1).ok
    path.pos.setflags(write=True)
    path.pos[-1, 0] = 5000.0  # far off the bed
    report = check_print(path, a1)
    assert not report.ok
    assert "off the bed" in report.violations[0].reason


def test_check_print_in_place_edit_reruns_the_collision_check(
    a1: MachineConfig, check_counter: list[int]
) -> None:
    """An edit that stays on the bed re-runs the collision check (counter goes up)."""
    path = _owned_copy(_single_extrusion([[20, 20, 0.2], [60, 20, 0.2]]))
    check_print(path, a1)
    path.pos.setflags(write=True)
    path.pos[:, 1] += 3.0
    check_print(path, a1)
    assert len(check_counter) == 2


def test_check_print_caches_an_unsafe_report(a1: MachineConfig, check_counter: list[int]) -> None:
    """A failing collision report is cached too, and stays the same failing report."""
    path = _through_tower()
    first = check_print(path, a1)
    assert not first.ok
    second = check_print(path, a1)
    assert second is first
    assert len(check_counter) == 1


def test_check_print_caches_a_bounds_failure(a1: MachineConfig, check_counter: list[int]) -> None:
    """A bounds failure skips collisions and is reused on the second call."""
    path = _single_extrusion([[20, 20, 0.2], [5000, 20, 0.2]])
    first = check_print(path, a1)
    assert not first.ok
    assert check_print(path, a1) is first
    assert check_counter == []


# ------------------------------------------------- coarse height steps first (2026-12-26)


@settings(max_examples=40, deadline=None)
@given(
    data=st.data(),
    ny=st.integers(1, 20),
    nx=st.integers(1, 20),
    cell=st.sampled_from([0.2, 0.5, 1.0]),
    z_floor=st.sampled_from([0.0, 1.0]),
    rod=st.sampled_from([25.0, 3.0]),
    count=st.sampled_from([3, 100]),
)
def test_coarse_dilation_is_never_below_the_exact_or_the_fine_one(
    data: st.DataObject,
    ny: int,
    nx: int,
    cell: float,
    z_floor: float,
    rod: float,
    count: int,
) -> None:
    """With fewer than MAX_LEVELS heights, coarse G >= fine G >= exact G (rounding up)."""
    cone = ClearanceCone(12.0, 0.5, 0.2, rod)
    field = Heightfield(0.0, 0.0, cell, np.zeros((ny, nx), dtype=np.float32))
    pool = data.draw(
        st.lists(
            st.one_of(
                st.just(0.0), st.floats(0.05000000074505806, 10.0, width=32, allow_subnormal=False)
            ),
            min_size=1,
            max_size=count,
        ),
        label="pool",
    )
    flat = data.draw(
        st.lists(st.sampled_from(pool), min_size=ny * nx, max_size=ny * nx), label="cells"
    )
    field.heights[:] = np.array(flat, dtype=np.float32).reshape(ny, nx)
    assert np.unique(field.heights).size < MAX_LEVELS
    tan_a = math.tan(math.radians(cone.relief_angle_deg))
    coarse = _cone_dilation(field, cone, tan_a, z_floor, None, FIRST_LEVEL_STEP_MM)
    fine = _cone_dilation(field, cone, tan_a, z_floor)
    exact = _brute_force(field, cone, z_floor)
    no_material = np.isneginf(exact)
    assert np.all(np.isneginf(coarse[no_material]))
    real = ~no_material
    assert np.all(coarse[real] >= exact[real] - 1e-6)
    assert np.all(coarse[real] >= fine[real] - 1e-6)
    assert np.all(coarse[real] <= exact[real] + FIRST_LEVEL_STEP_MM + 1e-6)


def test_the_coarse_step_is_coarser_than_the_fine_one() -> None:
    assert FIRST_LEVEL_STEP_MM > MIN_LEVEL_STEP_MM > 0.0


class Scene:
    """Material printed as layer 0, then the moves of layer 1 to be checked against it."""

    def __init__(self, path: Toolpath, cell: float) -> None:
        self.path = path
        self.cell = cell


def _scene(seed: int, *, levels: str, cell: float) -> Scene:
    """A random small scene.

    ``levels``: "few" (heights in multiples of 0.2 mm, under 30 distinct), "many" (over
    MAX_LEVELS distinct heights) or "tall" (some material above the gantry height).
    """
    rng = np.random.default_rng(seed)
    b = ToolpathBuilder()
    size = 12.0
    beads = {"few": 12, "many": 3 * MAX_LEVELS, "tall": 10}[levels]
    for k in range(beads):
        x, y = rng.uniform(0.0, size, 2)
        angle = rng.uniform(0.0, 2.0 * math.pi)
        length = rng.uniform(0.3, 4.0)
        if levels == "few":
            z = 0.2 * float(rng.integers(1, 30))
        elif levels == "many":
            z = float(rng.uniform(0.2, 8.0))
        else:
            z = float(rng.uniform(0.2, 12.0) if k < 8 else rng.uniform(26.0, 32.0))
        end = [x + length * math.cos(angle), y + length * math.sin(angle), z]
        b.extrude(
            [[x, y, z], end],
            width=float(rng.uniform(0.4, 1.0)),
            height=0.2,
            feed=50,
            feature=Feature.OUTER_WALL,
            layer=0.0,
        )
    top = {"few": 6.0, "many": 8.0, "tall": 12.0}[levels]
    for _ in range(int(rng.integers(2, 6))):
        pts = np.column_stack(
            [
                rng.uniform(-3.0, size + 3.0, 4),
                rng.uniform(-3.0, size + 3.0, 4),
                rng.uniform(0.1, top + 1.0, 4),
            ]
        )
        if rng.random() < 0.5:
            b.travel_to(pts, feed=100, layer=1.0)
        else:
            b.extrude(pts, width=0.42, height=0.2, feed=50, feature=Feature.OUTER_WALL, layer=1.0)
    return Scene(b.build(), cell)


def _truly_colliding_rows(scene: Scene, cone: ClearanceCone) -> set[int]:
    """Rows ending a layer-1 move that hits layer 0 by more than the tolerance, the slow way.

    Every cell of the height map is looked at for every sample of the move, with no height
    banding and no windows: G(x) = max_y [H(y) - C(|x - y|)] against the nozzle's z.
    """
    path = scene.path
    grids: list[Heightfield] = []
    real_covering = Heightfield.covering

    def spy(lo: NDArray[np.float64], hi: NDArray[np.float64], cell: float) -> Heightfield:
        field = real_covering(lo, hi, cell)
        grids.append(field)
        return field

    with mock.patch.object(Heightfield, "covering", staticmethod(spy)):
        check_collisions(path, cone, cell=scene.cell)
    own = grids[0]
    # The same grid as the check's, filled with layer 0 only.
    field = Heightfield(own.x0, own.y0, own.cell, np.zeros_like(own.heights))
    layer = np.nan_to_num(path.layer.astype(np.float64), nan=0.0)
    first = np.flatnonzero(layer[1:] == 0.0)
    printing = first[path.extruding[first]]
    field.deposit(
        path.pos[printing], path.pos[printing + 1], path.width[printing + 1].astype(np.float64)
    )
    ny, nx = field.shape
    iy, ix = np.mgrid[0:ny, 0:nx]
    material = field.heights > 0.0
    my, mx, mh = iy[material], ix[material], field.heights[material].astype(np.float64)
    rows: set[int] = set()
    step = field.cell / 2.0
    for k in np.flatnonzero(layer[1:] == 1.0):
        start, end = path.pos[k], path.pos[k + 1]
        if np.linalg.norm((end - start)[:2]) < 1e-6 and end[2] > start[2]:
            continue  # a straight-up lift can't hit what its start point doesn't
        n = max(math.ceil(float(np.linalg.norm((end - start)[:2])) / step) + 1, 2)
        t = np.linspace(0.0, 1.0, n)[:, None]
        for point in start + (end - start) * t:
            cy, cx = field.cell_of(point[None, :2])
            dist_x = (mx - int(cx[0])) * field.cell
            dist_y = (my - int(cy[0])) * field.cell
            excess = float(np.max(mh - cone.height_at(dist_x, dist_y))) - float(point[2])
            if excess > TOLERANCE_MM + 1e-6:
                rows.add(int(k) + 1)
                break
    return rows


@settings(max_examples=15, deadline=None)
@given(seed=st.integers(0, 10_000), cell=st.sampled_from([0.2, 0.5]))
def test_no_true_collision_is_missed_with_few_heights(seed: int, cell: float) -> None:
    cone = ClearanceCone(12.0, 0.5, 0.2, 25.0)
    scene = _scene(seed, levels="few", cell=cell)
    truth = _truly_colliding_rows(scene, cone)
    reported = _violating_rows(check_collisions(scene.path, cone, cell=cell))
    assert truth <= reported


@pytest.mark.slow
@settings(max_examples=12, deadline=None)
@given(seed=st.integers(0, 10_000))
def test_no_true_collision_is_missed_with_more_levels_than_the_maximum(seed: int) -> None:
    cone = ClearanceCone(12.0, 0.5, 0.2, 25.0)
    scene = _scene(seed, levels="many", cell=0.5)
    # Many bands: they are thinned, which may only over-estimate.
    assert np.unique(np.round(scene.path.pos[:, 2], 4)).size > MAX_LEVELS
    truth = _truly_colliding_rows(scene, cone)
    reported = _violating_rows(check_collisions(scene.path, cone, cell=0.5))
    assert truth <= reported


@pytest.mark.slow
@settings(max_examples=12, deadline=None)
@given(seed=st.integers(0, 10_000))
def test_no_true_collision_is_missed_when_material_reaches_the_gantry(seed: int) -> None:
    cone = ClearanceCone(12.0, 0.5, 0.2, 25.0)
    scene = _scene(seed, levels="tall", cell=1.0)
    truth = _truly_colliding_rows(scene, cone)
    reported = _violating_rows(check_collisions(scene.path, cone, cell=1.0))
    assert truth <= reported


@pytest.mark.slow
def test_the_scenes_do_contain_collisions() -> None:
    """The safety properties above are not vacuous: most scenes have something to catch."""
    cone = ClearanceCone(12.0, 0.5, 0.2, 25.0)
    found = sum(
        bool(_truly_colliding_rows(_scene(seed, levels="few", cell=0.5), cone))
        for seed in range(20)
    )
    assert found >= 10
    for kind, cell in (("many", 0.5), ("tall", 1.0)):
        hits = sum(
            bool(_truly_colliding_rows(_scene(seed, levels=kind, cell=cell), cone))
            for seed in range(8)
        )
        assert hits >= 3, kind


@settings(max_examples=15, deadline=None)
@given(seed=st.integers(0, 10_000), cell=st.sampled_from([0.2, 0.5]))
def test_reports_are_the_same_without_the_coarse_pass(seed: int, cell: float) -> None:
    cone = ClearanceCone(12.0, 0.5, 0.2, 25.0)
    scene = _scene(seed, levels="few", cell=cell)
    with_coarse = check_collisions(scene.path, cone, cell=cell)
    with mock.patch.object(collision, "FIRST_LEVEL_STEP_MM", MIN_LEVEL_STEP_MM):
        without = check_collisions(scene.path, cone, cell=cell)
    assert with_coarse == without
