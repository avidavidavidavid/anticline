"""Tests for ``anticline.toolpath.flow``: bead height and flow per move, and the summary (S17)."""

from __future__ import annotations

import itertools
import math

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from anticline.toolpath.flow import (
    FlowSummary,
    flow_summary,
    move_flows,
    move_heights,
    summary_lines,
)
from anticline.toolpath.ir import Feature, Toolpath, ToolpathBuilder, bead_area

WIDTH = 0.42


def _area(height: float, width: float = WIDTH) -> float:
    """Stadium bead area, mm2, from first principles (matches PLAN §4.3)."""
    return height * (width - height * (1.0 - math.pi / 4.0))


def _line(heights: list[float], feed: float = 50.0, width: float = WIDTH) -> Toolpath:
    """One extrusion along +x with one vertex per height (1 mm apart)."""
    pts = [[float(i), 0.0, 0.2] for i in range(len(heights))]
    b = ToolpathBuilder()
    b.extrude(pts, width=width, height=heights, feed=feed, feature=Feature.OUTER_WALL)
    return b.build()


# ------------------------------------------------------------ move_heights / move_flows


def test_move_heights_start_and_end_per_extrusion_move() -> None:
    path = _line([0.10, 0.15, 0.20])
    values = move_heights(path)
    assert list(values.moves) == [0, 1]  # move i runs from row i to row i + 1
    assert values.start == pytest.approx([0.10, 0.15], abs=1e-6)
    assert values.end == pytest.approx([0.15, 0.20], abs=1e-6)
    assert values.start.dtype == np.float64


def test_travels_are_excluded() -> None:
    b = ToolpathBuilder()
    b.extrude(
        [[0, 0, 0.2], [5, 0, 0.2]], width=WIDTH, height=0.2, feed=50, feature=Feature.SOLID_INFILL
    )
    b.travel_to([[20, 0, 0.2], [20, 5, 0.2]], feed=150)
    b.extrude(
        [[30, 0, 0.3], [35, 0, 0.3]], width=WIDTH, height=0.3, feed=60, feature=Feature.SOLID_INFILL
    )
    path = b.build()
    heights = move_heights(path)
    flows = move_flows(path)
    assert len(heights.moves) == len(flows.moves) == 2
    assert heights.start == pytest.approx([0.2, 0.3], abs=1e-6)
    assert heights.end == pytest.approx([0.2, 0.3], abs=1e-6)
    np.testing.assert_array_equal(heights.moves, np.flatnonzero(path.extruding))


def test_move_flows_are_bead_area_times_the_moves_feed() -> None:
    path = _line([0.10, 0.20], feed=40.0)
    flows = move_flows(path)
    assert flows.start == pytest.approx([_area(0.10) * 40.0], abs=1e-5)
    assert flows.end == pytest.approx([_area(0.20) * 40.0], abs=1e-5)
    expected = bead_area(path.width[1], path.height[1]) * 40.0
    assert flows.end[0] == pytest.approx(float(expected), abs=1e-9)


def test_move_flows_use_each_moves_own_feed() -> None:
    b = ToolpathBuilder()
    b.extrude(
        [[0, 0, 0.2], [5, 0, 0.2]], width=WIDTH, height=0.2, feed=20, feature=Feature.SOLID_INFILL
    )
    b.extrude(
        [[5, 0, 0.2], [10, 0, 0.2]], width=WIDTH, height=0.2, feed=80, feature=Feature.SOLID_INFILL
    )
    flows = move_flows(b.build())
    assert flows.end == pytest.approx([_area(0.2) * 20.0, _area(0.2) * 80.0], abs=1e-5)


def test_no_extrusion_gives_empty_values() -> None:
    b = ToolpathBuilder()
    b.travel_to([[0, 0, 1], [5, 0, 1]], feed=150)
    path = b.build()
    for values in (move_heights(path), move_flows(path)):
        assert len(values.moves) == len(values.start) == len(values.end) == 0
    empty = move_heights(Toolpath.empty())
    assert len(empty.moves) == 0


# ------------------------------------------------------------------- flow_summary


def test_summary_is_none_without_extrusion() -> None:
    assert flow_summary(Toolpath.empty()) is None
    b = ToolpathBuilder()
    b.travel_to([[0, 0, 1], [5, 0, 1]], feed=150)
    assert flow_summary(b.build()) is None


def test_summary_of_a_constant_bead() -> None:
    summary = flow_summary(_line([0.2, 0.2, 0.2], feed=50.0))
    assert summary is not None
    assert summary.height_min_mm == pytest.approx(0.2, abs=1e-6)
    assert summary.height_max_mm == pytest.approx(0.2, abs=1e-6)
    assert summary.flow_min_mm3_s == pytest.approx(_area(0.2) * 50.0, abs=1e-5)
    assert summary.flow_max_mm3_s == pytest.approx(_area(0.2) * 50.0, abs=1e-5)
    assert summary.step_max_share == pytest.approx(0.0, abs=1e-9)
    assert summary.changing_moves == 0


def test_summary_ranges_and_step_share() -> None:
    summary = flow_summary(_line([0.10, 0.15, 0.20], feed=50.0))
    assert summary is not None
    assert summary.height_min_mm == pytest.approx(0.10, abs=1e-6)
    assert summary.height_max_mm == pytest.approx(0.20, abs=1e-6)
    assert summary.flow_min_mm3_s == pytest.approx(_area(0.10) * 50.0, abs=1e-5)
    assert summary.flow_max_mm3_s == pytest.approx(_area(0.20) * 50.0, abs=1e-5)
    first = (_area(0.15) - _area(0.10)) / _area(0.15)
    second = (_area(0.20) - _area(0.15)) / _area(0.20)
    assert summary.step_max_share == pytest.approx(max(first, second), abs=1e-5)
    assert summary.changing_moves == 2


def test_step_share_is_relative_to_the_larger_end_in_either_direction() -> None:
    up = flow_summary(_line([0.10, 0.20]))
    down = flow_summary(_line([0.20, 0.10]))
    assert up is not None
    assert down is not None
    expected = (_area(0.20) - _area(0.10)) / _area(0.20)
    assert up.step_max_share == pytest.approx(expected, abs=1e-5)
    assert down.step_max_share == pytest.approx(expected, abs=1e-5)
    assert 0.0 <= up.step_max_share < 1.0


def test_changing_moves_counts_only_height_changes() -> None:
    summary = flow_summary(_line([0.2, 0.2, 0.25, 0.25, 0.3]))
    assert summary is not None
    assert summary.changing_moves == 2


def test_a_width_only_change_is_not_a_changing_move_but_changes_flow() -> None:
    b = ToolpathBuilder()
    b.extrude(
        [[0, 0, 0.2], [5, 0, 0.2]],
        width=[0.40, 0.50],
        height=0.2,
        feed=50,
        feature=Feature.SOLID_INFILL,
    )
    summary = flow_summary(b.build())
    assert summary is not None
    assert summary.changing_moves == 0
    assert summary.step_max_share > 0.0


def test_the_largest_step_comes_from_the_worst_move_across_lines() -> None:
    b = ToolpathBuilder()
    b.extrude(
        [[0, 0, 0.2], [5, 0, 0.2]], width=WIDTH, height=0.2, feed=50, feature=Feature.SOLID_INFILL
    )
    b.extrude(
        [[0, 5, 0.2], [5, 5, 0.2]],
        width=WIDTH,
        height=[0.10, 0.12],
        feed=50,
        feature=Feature.SOLID_INFILL,
    )
    summary = flow_summary(b.build())
    assert summary is not None
    assert summary.step_max_share == pytest.approx(
        (_area(0.12) - _area(0.10)) / _area(0.12), abs=1e-5
    )
    assert summary.changing_moves == 1


# ------------------------------------------------------------------- summary_lines


def test_summary_lines_are_three_plain_ascii_lines() -> None:
    summary = FlowSummary(0.1, 0.2, 3.0, 9.5, 0.026, 1234)
    lines = summary_lines(summary)
    assert len(lines) == 3
    for line in lines:
        assert line.isascii()
        assert line.isprintable()
        assert "\u00b3" not in line
    assert "0.100" in lines[0]
    assert "0.200" in lines[0]
    assert "3.0" in lines[1]
    assert "9.5" in lines[1]
    assert "2.6%" in lines[2]
    assert "1,234" in lines[2]


def test_summary_lines_of_a_real_toolpath_are_ascii() -> None:
    summary = flow_summary(_line([0.12, 0.15, 0.2]))
    assert summary is not None
    assert all(line.isascii() for line in summary_lines(summary))


# ---------------------------------------------------------------------- property


@settings(deadline=None, max_examples=60)
@given(
    heights=st.lists(st.floats(0.05, 0.4), min_size=2, max_size=12),
    width=st.floats(0.4, 0.8),
    feed=st.floats(5.0, 200.0),
)
def test_step_max_share_equals_the_brute_force_maximum(
    heights: list[float], width: float, feed: float
) -> None:
    path = _line(heights, feed=feed, width=width)
    summary = flow_summary(path)
    assert summary is not None
    # Brute force from what the toolpath stored (heights and widths are float32).
    stored = path.height[1:].astype(np.float64)
    first = float(path.height[0])
    h = [first, *stored.tolist()]
    w = float(path.width[1])
    best = 0.0
    for a, b in itertools.pairwise(h):
        fa, fb = _area(a, w) * feed, _area(b, w) * feed
        larger = max(fa, fb)
        if larger > 1e-12:
            best = max(best, abs(fb - fa) / larger)
    assert summary.step_max_share == pytest.approx(best, abs=1e-5)
    assert 0.0 <= summary.step_max_share <= 1.0
    assert summary.height_min_mm == pytest.approx(min(h), abs=1e-6)
    assert summary.height_max_mm == pytest.approx(max(h), abs=1e-6)
    assert summary.flow_min_mm3_s <= summary.flow_max_mm3_s
