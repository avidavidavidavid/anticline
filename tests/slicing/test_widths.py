"""Tests for ``slicing.widths``: lines of sparse infill whose width changes along their way."""

from __future__ import annotations

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.model.balance import WidthField
from anticline.slicing.widths import SAME_WIDTH_MM, STEP_MM, cut_even, split_even, vary_width
from anticline.toolpath.ir import bead_area

F64 = NDArray[np.float64]
WIDTH = 0.42
lengths_st = st.lists(st.floats(0.0, 40.0), min_size=1, max_size=12).map(np.array)
corner_st = st.tuples(*[st.floats(-30.0, 30.0)] * 3)
line_st: st.SearchStrategy[F64] = st.lists(corner_st, min_size=2, max_size=6).map(np.array)


def volume(points: F64, heights: F64, widths: F64) -> float:
    """Trapezoid volume of a line whose width and height are given at its corners."""
    run = np.linalg.norm(np.diff(points, axis=0), axis=1)
    area = bead_area(widths, heights)
    return float((run * (area[:-1] + area[1:]) / 2.0).sum())


def noisy_field(seed: int, spread: float = 0.2) -> WidthField:
    rng = np.random.default_rng(seed)
    return WidthField(
        np.array([-40.0, -40.0, -40.0]), 10.0, 1.0 + spread * rng.uniform(-1, 1, size=(9, 9, 9))
    )


# ---------------------------------------------------------------------------- cut_even
@given(lengths=lengths_st)
def test_no_piece_is_longer_than_the_step_and_the_pieces_add_up(lengths: F64) -> None:
    of, start, end = cut_even(lengths)
    assert len(of) == len(start) == len(end)
    piece = (end - start) * lengths[of]
    assert (piece <= STEP_MM + 1e-9).all()
    assert (start >= 0.0).all()
    assert (end <= 1.0 + 1e-12).all()
    assert (end > start).all()
    for i, length in enumerate(lengths):
        mine = of == i
        assert mine.sum() >= 1
        assert (end[mine] - start[mine]).sum() == pytest.approx(1.0, abs=1e-12)
        assert start[mine][0] == 0.0
        assert end[mine][-1] == pytest.approx(1.0, abs=1e-12)
        # Equal pieces, and each starts where the one before ends.
        assert np.allclose(np.diff(end[mine] - start[mine]), 0.0, atol=1e-12)
        assert np.allclose(start[mine][1:], end[mine][:-1], atol=1e-12)
        assert mine.sum() == max(int(np.ceil(length / STEP_MM - 1e-9)), 1)


def test_a_short_or_empty_length_is_one_piece() -> None:
    of, start, end = cut_even(np.array([0.0, 1.0, STEP_MM, STEP_MM + 0.01]))
    assert of.tolist() == [0, 1, 2, 3, 3]
    assert start.tolist() == [0.0, 0.0, 0.0, 0.0, 0.5]
    assert end.tolist() == [1.0, 1.0, 1.0, 0.5, 1.0]


def test_no_lengths_no_pieces() -> None:
    of, start, end = cut_even(np.zeros(0))
    assert of.shape == start.shape == end.shape == (0,)


# --------------------------------------------------------------------------- split_even
@given(points=line_st, high=st.floats(0.1, 0.4), low=st.floats(0.1, 0.4))
def test_a_split_line_has_no_piece_longer_than_the_step_and_keeps_its_corners(
    points: F64, high: float, low: float
) -> None:
    heights = np.linspace(high, low, len(points))
    many, many_heights, old = split_even(points, heights)
    pieces = np.linalg.norm(np.diff(many, axis=0), axis=1)
    assert (pieces <= STEP_MM + 1e-9).all()
    assert len(many) == len(many_heights) == len(old)
    assert old.dtype == np.bool_
    assert int(old.sum()) == len(points)
    assert many[old] == pytest.approx(points, abs=1e-9)
    assert many_heights[old] == pytest.approx(heights, abs=1e-12)
    assert old[0]
    assert old[-1]
    # The new corners lie on the old line, and the line is as long as before.
    assert np.linalg.norm(np.diff(many, axis=0), axis=1).sum() == pytest.approx(
        np.linalg.norm(np.diff(points, axis=0), axis=1).sum(), abs=1e-6
    )


def test_heights_change_evenly_along_a_piece_and_equal_pieces() -> None:
    points = np.array([[0.0, 0.0, 0.2], [10.0, 0.0, 0.2]])
    many, heights, old = split_even(points, np.array([0.2, 0.3]))
    assert len(many) == 6
    assert many[:, 0].tolist() == pytest.approx([0.0, 2.0, 4.0, 6.0, 8.0, 10.0])
    assert heights.tolist() == pytest.approx([0.2, 0.22, 0.24, 0.26, 0.28, 0.3])
    assert old.tolist() == [True, False, False, False, False, True]


def test_a_line_already_short_enough_is_returned_as_it_is() -> None:
    points = np.array([[0.0, 0.0, 0.2], [1.5, 0.0, 0.2], [1.5, 1.5, 0.2]])
    heights = np.array([0.2, 0.2, 0.25])
    many, high, old = split_even(points, heights)
    assert np.array_equal(many, points)
    assert np.array_equal(high, heights)
    assert old.tolist() == [True, True, True]


# --------------------------------------------------------------------------- vary_width
@given(points=line_st, share=st.floats(0.6, 1.6), h=st.floats(0.1, 0.4))
def test_a_constant_field_gives_the_line_back_unchanged(
    points: F64, share: float, h: float
) -> None:
    heights = np.full(len(points), h)
    constant = WidthField(np.full(3, -100.0), 100.0, np.full((3, 3, 3), share))
    many, high, width = vary_width(points, heights, WIDTH, constant)
    assert np.array_equal(many, points)
    assert np.array_equal(high, heights)
    assert width == pytest.approx(np.full(len(points), WIDTH * share), abs=1e-12)


@settings(deadline=None)
@given(points=line_st, seed=st.integers(0, 1000), h=st.floats(0.1, 0.4))
def test_old_corners_are_kept_and_the_widths_are_the_fields(
    points: F64, seed: int, h: float
) -> None:
    field = noisy_field(seed)
    heights = np.full(len(points), h)
    many, high, width = vary_width(points, heights, WIDTH, field)
    assert len(many) == len(high) == len(width)
    for corner in points:
        assert np.linalg.norm(many - corner, axis=1).min() < 1e-9
    assert many[0] == pytest.approx(points[0], abs=1e-12)
    assert many[-1] == pytest.approx(points[-1], abs=1e-12)
    assert width == pytest.approx(WIDTH * field.at(many), abs=1e-12)


@settings(deadline=None)
@given(points=line_st, seed=st.integers(0, 1000), h=st.floats(0.1, 0.4))
def test_the_volume_equals_the_one_with_all_the_corners_of_split_even(
    points: F64, seed: int, h: float
) -> None:
    field = noisy_field(seed)
    heights = np.full(len(points), h)
    many, high, width = vary_width(points, heights, WIDTH, field)
    full, full_high, _old = split_even(points, heights)
    full_width = WIDTH * field.at(full)
    assert volume(many, high, width) == pytest.approx(
        volume(full, full_high, full_width), rel=1e-6, abs=1e-8
    )


@settings(deadline=None)
@given(points=line_st, seed=st.integers(0, 1000))
def test_with_changing_heights_the_volume_is_the_same_to_within_three_percent(
    points: F64, seed: int
) -> None:
    """Not exact: with a height that changes, the area is a product of two straight changes,
    which a dropped corner replaces by a straight one. That is off by about a sixth of the
    two relative changes multiplied: here 0.3 x 0.4 / 6 = 2 %."""
    field = noisy_field(seed, 0.15)
    heights = np.linspace(0.16, 0.24, len(points))
    many, high, width = vary_width(points, heights, WIDTH, field)
    full, full_high, _old = split_even(points, heights)
    expected = volume(full, full_high, WIDTH * field.at(full))
    assert volume(many, high, width) == pytest.approx(expected, rel=3e-2, abs=1e-6)


def test_a_width_that_changes_keeps_the_corners_it_needs() -> None:
    points = np.array([[0.0, 0.0, 0.2], [10.0, 0.0, 0.2]])
    # Narrow at the start of the line, wide at its end, and wider again round the middle.
    shares = np.ones((2, 2, 2))
    shares[1, :, :] = 1.4
    field = WidthField(np.array([0.0, -1.0, 0.0]), 10.0, shares)
    many, _high, width = vary_width(points, np.array([0.2, 0.2]), WIDTH, field)
    assert len(many) == 2  # a line that changes evenly needs no more than its ends
    assert width.tolist() == pytest.approx([WIDTH, WIDTH * 1.4])
    bumpy = np.ones((3, 2, 2))
    bumpy[1, :, :] = 1.5
    field = WidthField(np.array([0.0, -1.0, 0.0]), 4.0, bumpy)
    many, _high, width = vary_width(points, np.array([0.2, 0.2]), WIDTH, field)
    assert len(many) > 2
    assert width.max() == pytest.approx(WIDTH * 1.5)
    assert many[:, 0].tolist() == sorted(many[:, 0].tolist())


def test_a_corner_is_dropped_only_if_the_width_there_is_even_without_it() -> None:
    points = np.array([[0.0, 0.0, 0.2], [10.0, 0.0, 0.2]])
    field = WidthField(np.array([0.0, -1.0, 0.0]), 10.0, np.full((2, 2, 2), 1.0))
    many, _h, _w = vary_width(points, np.array([0.2, 0.2]), WIDTH, field)
    assert len(many) == 2
    assert SAME_WIDTH_MM > 0.0
