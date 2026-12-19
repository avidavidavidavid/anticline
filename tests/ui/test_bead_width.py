"""Tests for the bead-width helpers behind the Preview's true-width lines."""

from __future__ import annotations

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.toolpath.ir import Feature, Toolpath, ToolpathBuilder
from anticline.ui.viewport import segment_widths, toolpath_segments, width_groups


def _path(*lines: tuple[list[list[float]], float | list[float]]) -> Toolpath:
    b = ToolpathBuilder()
    for pts, width in lines:
        b.extrude(pts, width=width, height=0.2, feed=50, feature=Feature.OUTER_WALL, layer=0)
    return b.build()


def test_no_extrusion_gives_no_widths() -> None:
    empty = ToolpathBuilder().build()
    assert segment_widths(empty).shape == (0,)
    b = ToolpathBuilder()
    b.travel_to([[1.0, 2.0, 0.2]], feed=100)
    assert segment_widths(b.build()).shape == (0,)


def test_constant_width_per_segment() -> None:
    tp = _path(([[0, 0, 0.2], [10, 0, 0.2], [10, 10, 0.2]], 0.42))
    w = segment_widths(tp)
    assert w.shape == (2,)
    np.testing.assert_allclose(w, [0.42, 0.42], atol=1e-6)


def test_width_is_mean_of_vertex_widths() -> None:
    tp = _path(([[0, 0, 0.2], [10, 0, 0.2], [20, 0, 0.2]], [0.4, 0.6, 0.8]))
    np.testing.assert_allclose(segment_widths(tp), [0.5, 0.7], atol=1e-6)


def test_count_and_order_match_toolpath_segments() -> None:
    tp = _path(
        ([[0, 0, 0.2], [10, 0, 0.2]], 0.4),
        ([[50, 50, 0.2], [60, 50, 0.2], [70, 50, 0.2]], 0.5),
    )
    positions, _ = toolpath_segments(tp)
    w = segment_widths(tp)
    assert len(w) == len(positions) // 2 == 3
    np.testing.assert_allclose(w, [0.4, 0.5, 0.5], atol=1e-6)


def test_groups_empty() -> None:
    assert width_groups(np.zeros(0)) == []


def test_groups_round_to_step_and_keep_print_order() -> None:
    widths = np.array([0.45, 0.60, 0.451, 0.60, 0.449])
    groups = width_groups(widths, step_mm=0.01)
    assert [round(w, 6) for w, _ in groups] == [0.45, 0.60]
    assert groups[0][1].tolist() == [0, 2, 4]
    assert groups[1][1].tolist() == [1, 3]


def test_groups_minimum_width_is_one_step() -> None:
    groups = width_groups(np.array([0.0, 0.001]), step_mm=0.01)
    assert len(groups) == 1
    assert groups[0][0] == pytest.approx(0.01, abs=1e-9)
    assert groups[0][1].tolist() == [0, 1]


def test_groups_custom_step() -> None:
    groups = width_groups(np.array([0.41, 0.44, 0.62]), step_mm=0.1)
    assert [round(w, 6) for w, _ in groups] == [0.4, 0.6]


@given(
    st.lists(st.floats(min_value=0.0, max_value=2.0, allow_nan=False), max_size=60),
    st.sampled_from([0.01, 0.05, 0.1]),
)
def test_groups_partition_and_sort(raw: list[float], step: float) -> None:
    widths: NDArray[np.float64] = np.array(raw, dtype=np.float64)
    groups = width_groups(widths, step_mm=step)
    everything = np.concatenate([g for _, g in groups]) if groups else np.zeros(0, np.int64)
    assert sorted(everything.tolist()) == list(range(len(raw)))
    keys = [w for w, _ in groups]
    assert keys == sorted(keys)
    assert len({round(k / step) for k in keys}) == len(keys)  # one group per width
    for w, idx in groups:
        assert w >= step - 1e-9
        assert np.all(np.diff(idx) > 0)  # ascending, print order
        # Every member is within half a step of its group's width (or clamped up).
        assert np.all(np.abs(widths[idx] - w) <= step / 2 + 1e-9) or w == step
