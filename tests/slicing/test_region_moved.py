"""Tests for ``Region.moved``: a region after a turn and a shift along the bed."""

from __future__ import annotations

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.model.transform import BedMove, Transform
from anticline.slicing.geometry import Region

F64 = NDArray[np.float64]


def rect(x0: float, y0: float, w: float, h: float) -> F64:
    return np.array([[x0, y0], [x0 + w, y0], [x0 + w, y0 + h], [x0, y0 + h]], dtype=np.float64)


RING = Region.from_polygons([rect(0, 0, 40, 40), rect(10, 10, 20, 20)])
ELL = Region.from_polygons(
    [np.array([[0, 0], [40, 0], [40, 10], [10, 10], [10, 40], [0, 40]], dtype=np.float64)]
)


def move_of(x: float, y: float, turn: float) -> BedMove:
    move = BedMove.between(
        Transform.identity(), Transform.from_parts((x, y, 0.0), (0.0, 0.0, turn))
    )
    assert move is not None
    return move


def test_none_changes_nothing_and_is_the_same_object() -> None:
    assert RING.moved(None) is RING


@settings(deadline=None)
@given(x=st.floats(-100, 100), y=st.floats(-100, 100), turn=st.floats(-180, 180))
def test_the_area_does_not_change(x: float, y: float, turn: float) -> None:
    for region in (RING, ELL):
        assert region.moved(move_of(x, y, turn)).area == pytest.approx(region.area, rel=1e-6)


@settings(deadline=None)
@given(
    x=st.floats(-100, 100),
    y=st.floats(-100, 100),
    turn=st.floats(-180, 180),
    fractions=st.lists(
        st.tuples(st.floats(-0.1, 1.1), st.floats(-0.1, 1.1)), min_size=1, max_size=40
    ),
)
def test_a_point_is_inside_the_moved_region_if_the_moved_point_was_inside_the_old_one(
    x: float, y: float, turn: float, fractions: list[tuple[float, float]]
) -> None:
    move = move_of(x, y, turn)
    points = np.array(fractions) * 40.0
    for region in (RING, ELL):
        old = region.contains(points)
        new = region.moved(move).contains(move.apply(points))
        # Points on an outline could go either way after rounding.
        edge = np.minimum(np.abs(points % 10.0), 10.0 - np.abs(points % 10.0)).min(axis=1) < 1e-6
        assert (old == new)[~edge].all()


def test_a_shift_moves_every_corner_by_it() -> None:
    moved = RING.moved(move_of(7.0, -3.0, 0.0))
    for before, after in zip(RING.polygons(), moved.polygons(), strict=True):
        assert after.shape == before.shape
        assert np.sort(after[:, 0]) == pytest.approx(np.sort(before[:, 0] + 7.0), abs=1e-9)
        assert np.sort(after[:, 1]) == pytest.approx(np.sort(before[:, 1] - 3.0), abs=1e-9)


def test_a_quarter_turn_swaps_the_axes() -> None:
    square = Region.from_polygons([rect(10, 0, 5, 20)])
    moved = square.moved(move_of(0.0, 0.0, 90.0))
    corners = moved.polygons()[0]
    assert corners[:, 0].min() == pytest.approx(-20.0, abs=1e-9)
    assert corners[:, 0].max() == pytest.approx(0.0, abs=1e-9)
    assert corners[:, 1].min() == pytest.approx(10.0, abs=1e-9)
    assert corners[:, 1].max() == pytest.approx(15.0, abs=1e-9)


def test_a_hole_stays_a_hole() -> None:
    moved = RING.moved(move_of(100.0, 100.0, 30.0))
    centre = move_of(100.0, 100.0, 30.0).apply(np.array([[20.0, 20.0]]))
    assert not moved.contains(centre)[0]
    assert moved.contains(move_of(100.0, 100.0, 30.0).apply(np.array([[5.0, 5.0]])))[0]


def test_an_empty_region_stays_empty() -> None:
    assert Region.empty().moved(move_of(5.0, 5.0, 45.0)).is_empty


def test_moving_there_and_back_is_the_same_region() -> None:
    move = move_of(12.0, -7.0, 77.0)
    back = BedMove.between(
        Transform.from_parts((12.0, -7.0, 0.0), (0.0, 0.0, 77.0)), Transform.identity()
    )
    assert back is not None
    there_and_back = ELL.moved(move).moved(back)
    assert there_and_back.area == pytest.approx(ELL.area, rel=1e-9)
    probe = np.array([[5.0, 30.0], [30.0, 5.0], [30.0, 30.0], [-1.0, 5.0]])
    assert there_and_back.contains(probe).tolist() == ELL.contains(probe).tolist()
