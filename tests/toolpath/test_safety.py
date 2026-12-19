"""Tests for ``anticline.toolpath.safety``: the safety gate and the per-axis feed caps."""

from __future__ import annotations

import dataclasses
import math

import msgspec
import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from anticline.machine.config import KeepOut, MachineConfig
from anticline.machine.configfile import builtin_machine_configs
from anticline.slicing.planner import SliceSettings, slice_plate
from anticline.toolpath.ir import Feature, Toolpath, ToolpathBuilder
from anticline.toolpath.safety import (
    EDGE_TOLERANCE_MM,
    MAX_REPORTED,
    SafetyReport,
    capped_feeds,
    check_toolpath,
)
from anticline.ui.startup import load_dev_models

pytestmark = pytest.mark.filterwarnings("error")


def _machine() -> MachineConfig:
    return builtin_machine_configs()["bambu_a1_mini"]


def _path(
    points: list[tuple[float, float, float]],
    *,
    feed: float = 50.0,
    width: float = 0.42,
    height: float = 0.2,
) -> Toolpath:
    """Start at the first point, then extrude through the rest."""
    builder = ToolpathBuilder()
    builder.extrude(points, width=width, height=height, feed=feed, feature=Feature.OUTER_WALL)
    return builder.build()


def _reasons(report: SafetyReport) -> str:
    return " | ".join(v.reason for v in report.violations)


# ---------------------------------------------------------------- check_toolpath


def test_in_bounds_toolpath_is_ok() -> None:
    """A path inside the build volume is ok with no total and no summary."""
    report = check_toolpath(_path([(10, 10, 0.2), (100, 50, 0.2), (170, 170, 5)]), _machine())
    assert report.ok
    assert report.total == 0
    assert report.violations == ()
    assert report.summary() == ""


def test_empty_and_single_row_toolpaths_are_ok() -> None:
    """Degenerate toolpaths (no moves) pass."""
    assert check_toolpath(Toolpath.empty(), _machine()).ok
    builder = ToolpathBuilder()
    builder.travel_to([[5, 5, 5]], feed=100)
    assert check_toolpath(builder.build(), _machine()).ok


@pytest.mark.parametrize(
    ("point", "needle"),
    [
        ((-1.0, 50.0, 1.0), "X"),
        ((181.0, 50.0, 1.0), "X"),
        ((50.0, -1.0, 1.0), "Y"),
        ((50.0, 181.0, 1.0), "Y"),
        ((50.0, 50.0, -1.0), "Z"),
        ((50.0, 50.0, 181.0), "Z"),
    ],
)
def test_each_out_of_bounds_axis_is_named(point: tuple[float, float, float], needle: str) -> None:
    """A vertex outside the volume is reported once with the axis in the reason."""
    report = check_toolpath(_path([(50, 50, 1), point]), _machine())
    assert not report.ok
    assert report.total == 1
    assert report.violations[0].row == 1
    assert report.violations[0].position == pytest.approx(point, abs=1e-6)
    assert needle in report.violations[0].reason


def test_keepout_is_found_and_named() -> None:
    """A move into or out of a keep-out box is reported with the box name.

    Since the 2026-12-06 audit (F2) a box is tested along each move, so both the
    move ending inside (row 1) and the one leaving it (row 2) are reported.
    """
    box = KeepOut(name="clip", min_mm=(50.0, 50.0, 0.0), max_mm=(60.0, 60.0, 10.0))
    machine = msgspec.structs.replace(_machine(), keepouts=(box,))
    report = check_toolpath(_path([(10, 10, 1), (55, 55, 5), (100, 100, 5)]), machine)
    assert report.total == 2
    assert [v.row for v in report.violations] == [1, 2]
    assert "keep-out" in report.violations[0].reason
    assert "clip" in report.violations[0].reason
    assert check_toolpath(_path([(10, 10, 1), (100, 10, 5)]), machine).ok


def test_keepout_crossed_between_vertices_is_found() -> None:
    """A move with both ends outside a box that cuts through it is reported.

    Review finding 5 / audit F2: a travel past the P1S's front-left bed exclusion.
    """
    box = KeepOut(name="bed_exclude_area", min_mm=(0.0, 0.0, 0.0), max_mm=(18.0, 28.0, 250.0))
    machine = msgspec.structs.replace(_machine(), keepouts=(box,))
    report = check_toolpath(_path([(30, 15, 0.6), (8, 35, 0.6)]), machine)
    assert report.total == 1
    assert report.violations[0].row == 1
    assert "bed_exclude_area" in report.violations[0].reason


def test_keepout_surface_is_not_inside() -> None:
    """A vertex exactly on a keep-out face is allowed (the test is strict)."""
    box = KeepOut(name="clip", min_mm=(50.0, 50.0, 0.0), max_mm=(60.0, 60.0, 10.0))
    machine = msgspec.structs.replace(_machine(), keepouts=(box,))
    assert check_toolpath(_path([(10, 10, 1), (50, 55, 5)]), machine).ok


def test_zero_width_or_height_extrusion_is_found() -> None:
    """An extrusion row with width 0 or height 0 is reported."""
    machine = _machine()
    for width, height in ((0.0, 0.2), (0.42, 0.0)):
        report = check_toolpath(
            _path([(10, 10, 1), (20, 10, 1)], width=width, height=height), machine
        )
        assert not report.ok
        assert "width or height" in _reasons(report)


def test_zero_width_on_a_travel_row_is_fine() -> None:
    """Travel rows legitimately have zero width and height."""
    builder = ToolpathBuilder()
    builder.travel_to([[10, 10, 1], [20, 10, 1]], feed=100)
    assert check_toolpath(builder.build(), _machine()).ok


def test_zero_feed_is_found() -> None:
    """A move with feed 0 is reported."""
    report = check_toolpath(_path([(10, 10, 1), (20, 10, 1)], feed=0.0), _machine())
    assert not report.ok
    assert "speed" in _reasons(report)


def test_row_zero_feed_is_not_a_move() -> None:
    """Row 0 is the start position; its feed is not checked."""
    base = _path([(10, 10, 1), (20, 10, 1)])
    feed = base.feed.copy()
    feed[0] = 0.0
    assert check_toolpath(dataclasses.replace(base, feed=feed), _machine()).ok


def test_edges_are_allowed() -> None:
    """Points exactly on 0 and 180 (and within the rounding tolerance) pass."""
    machine = _machine()
    corners = [(0.0, 0.0, 0.0), (180.0, 0.0, 0.0), (180.0, 180.0, 180.0), (0.0, 180.0, 180.0)]
    assert check_toolpath(_path(corners), machine).ok
    eps = EDGE_TOLERANCE_MM / 2
    assert check_toolpath(
        _path([(-eps, -eps, -eps), (180 + eps, 180 + eps, 180 + eps)]), machine
    ).ok


def test_just_past_the_tolerance_fails() -> None:
    """A vertex clearly beyond the edge tolerance is reported."""
    assert not check_toolpath(_path([(10, 10, 1), (180 + 1e-3, 10, 1)]), _machine()).ok


def test_reported_list_is_capped_but_total_counts_all() -> None:
    """Only MAX_REPORTED violations are listed; total counts every bad vertex."""
    n = MAX_REPORTED + 25
    points = [(200.0, 10.0, 1.0 + 0.001 * i) for i in range(n)]
    report = check_toolpath(_path(points), _machine())
    assert report.total == n
    assert len(report.violations) == MAX_REPORTED
    assert [v.row for v in report.violations] == list(range(MAX_REPORTED))  # toolpath order
    assert not report.ok


def test_summary_lists_at_most_five_moves_with_coordinates() -> None:
    """The summary gives the total and up to five moves with X/Y/Z."""
    points = [(200.0 + i, 10.0, 1.0) for i in range(8)]
    report = check_toolpath(_path(points), _machine())
    text = report.summary()
    assert "8" in text.splitlines()[0]
    assert len(text.splitlines()) == 1 + 5
    assert "X200.00 Y10.00 Z1.00" in text
    assert "move 0:" in text
    assert "move 5:" not in text


def test_summary_with_one_violation() -> None:
    """A single violation produces a header and one line."""
    report = check_toolpath(_path([(10, 10, 1), (190, 10, 1)]), _machine())
    assert len(report.summary().splitlines()) == 2


_inside = st.floats(min_value=0.0, max_value=180.0, allow_nan=False)


@given(
    st.lists(st.tuples(_inside, _inside, _inside), min_size=2, max_size=8),
)
def test_property_points_inside_the_box_are_ok(points: list[tuple[float, float, float]]) -> None:
    """Any path inside the build volume is ok."""
    assert check_toolpath(_path(points), _machine()).ok


@given(
    start=st.tuples(_inside, _inside, _inside),
    axis=st.integers(0, 2),
    beyond=st.floats(min_value=0.01, max_value=100.0, allow_nan=False),
    high=st.booleans(),
)
def test_property_a_point_moved_outside_one_axis_is_not_ok(
    start: tuple[float, float, float], axis: int, beyond: float, high: bool
) -> None:
    """Moving one vertex outside along one axis makes the path unsafe."""
    out = list(start)
    out[axis] = 180.0 + beyond if high else -beyond
    report = check_toolpath(_path([start, (out[0], out[1], out[2])]), _machine())
    assert not report.ok
    assert report.total == 1
    assert report.violations[0].row == 1


@pytest.mark.slow
def test_real_slice_of_the_dev_cube_passes() -> None:
    """A real slice of the dev models stays inside the build volume."""
    from anticline.model.project import Plate

    bodies, _warnings = load_dev_models()
    if not bodies:
        pytest.skip("no dev models available")
    cube = bodies[:1]
    result = slice_plate(Plate(bodies=cube), SliceSettings())
    report = check_toolpath(result.toolpath, _machine())
    assert report.ok, report.summary()


# ---------------------------------------------------------------- capped_feeds


def _moves(*deltas: tuple[float, float, float], feed: float = 700.0) -> Toolpath:
    """Travel from (50, 50, 50) by successive deltas, all at ``feed``."""
    pos = np.array([50.0, 50.0, 50.0])
    points = [tuple(pos)]
    for d in deltas:
        pos = pos + np.array(d)
        points.append(tuple(pos))
    builder = ToolpathBuilder()
    builder.travel_to(np.array(points), feed=feed)
    return builder.build()


def test_pure_z_move_is_capped_to_the_z_limit() -> None:
    """A vertical move at 700 mm/s runs at 30."""
    assert capped_feeds(_moves((0, 0, 10)), _machine())[1] == pytest.approx(30.0, abs=1e-6)
    assert capped_feeds(_moves((0, 0, -10)), _machine())[1] == pytest.approx(30.0, abs=1e-6)


def test_pure_x_and_y_moves_are_capped_to_500() -> None:
    """A pure X or Y move at 700 mm/s runs at 500."""
    capped = capped_feeds(_moves((10, 0, 0), (0, 10, 0)), _machine())
    assert capped[1] == pytest.approx(500.0, abs=1e-6)
    assert capped[2] == pytest.approx(500.0, abs=1e-6)


def test_diagonal_xy_move_is_not_capped() -> None:
    """At 45 degrees in XY each component is 495 mm/s, within 500."""
    assert capped_feeds(_moves((10, 10, 0)), _machine())[1] == pytest.approx(700.0, abs=1e-6)


def test_five_degree_slope_is_capped_by_z() -> None:
    """A 5 degree slope at 700 mm/s is capped to 30 / sin(5 deg), about 344."""
    angle = math.radians(5.0)
    capped = capped_feeds(_moves((10 * math.cos(angle), 0, 10 * math.sin(angle))), _machine())
    assert capped[1] == pytest.approx(30.0 / math.sin(angle), abs=1e-6)
    assert capped[1] == pytest.approx(343.0, abs=2.0)


def test_row_zero_keeps_its_feed() -> None:
    """The start row has no move, so its feed is untouched."""
    assert capped_feeds(_moves((0, 0, 10), feed=700.0), _machine())[0] == pytest.approx(700.0)


def test_feeds_are_never_raised() -> None:
    """A slow move stays slow."""
    capped = capped_feeds(_moves((0, 0, 10), (10, 0, 0), feed=5.0), _machine())
    assert capped.tolist() == pytest.approx([5.0, 5.0, 5.0])


def test_zero_length_move_keeps_its_feed() -> None:
    """A move with no displacement is not capped (no division by zero)."""
    capped = capped_feeds(_moves((0, 0, 0), feed=300.0), _machine())
    assert capped[1] == pytest.approx(300.0)


def test_empty_and_single_row_toolpaths() -> None:
    """Fewer than two rows: the feeds come back unchanged."""
    assert capped_feeds(Toolpath.empty(), _machine()).shape == (0,)
    builder = ToolpathBuilder()
    builder.travel_to([[1, 2, 3]], feed=123.0)
    single = capped_feeds(builder.build(), _machine())
    assert single.shape == (1,)
    assert single[0] == pytest.approx(123.0)


def test_capped_feeds_is_float64() -> None:
    """The result is float64 (N,)."""
    capped = capped_feeds(_moves((1, 2, 3)), _machine())
    assert capped.dtype == np.float64
    assert capped.shape == (2,)


_delta = st.floats(min_value=-50.0, max_value=50.0, allow_nan=False)


@given(
    st.lists(st.tuples(_delta, _delta, _delta), min_size=1, max_size=10),
    st.floats(min_value=1.0, max_value=1000.0, allow_nan=False),
)
def test_property_capped_axis_speeds_respect_the_limits(
    deltas: list[tuple[float, float, float]], feed: float
) -> None:
    """After capping every axis speed is within its limit and no feed is raised."""
    machine = _machine()
    toolpath = _moves(*deltas, feed=feed)
    capped = capped_feeds(toolpath, machine)
    limits: dict[str, float] = {a.name: a.max_speed_mm_s for a in machine.axes}
    names = ("x", "y", "z")
    diff = np.abs(np.diff(toolpath.pos, axis=0))
    length = np.linalg.norm(diff, axis=1)
    original = toolpath.feed.astype(np.float64)
    assert np.all(capped <= original + 1e-9)
    assert capped[0] == original[0]
    for index, name in enumerate(names):
        speed = np.where(
            length > 0, capped[1:] * diff[:, index] / np.where(length > 0, length, 1), 0
        )
        assert np.all(speed <= limits[name] * (1 + 1e-9) + 1e-9)
