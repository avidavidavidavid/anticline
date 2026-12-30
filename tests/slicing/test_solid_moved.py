"""Tests for ``Solid.moved``: a solid after a turn and a shift along the bed."""

from __future__ import annotations

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.model.transform import BedMove, Transform
from anticline.slicing.geometry import Region, Solid

F64 = NDArray[np.float64]


def rect(x0: float, y0: float, x1: float, y1: float) -> Region:
    corners = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], dtype=np.float64)
    return Region.from_polygons([corners])


# An L-shape, so that a turn can't be mistaken for a mirror or for a shift.
ELL = Solid.union(
    [Solid.extruded(rect(0, 0, 40, 10), 0, 6), Solid.extruded(rect(0, 0, 10, 30), 0, 6)]
)


def move_of(x: float, y: float, turn: float) -> BedMove:
    move = BedMove.between(
        Transform.identity(), Transform.from_parts((x, y, 0.0), (0.0, 0.0, turn))
    )
    assert move is not None
    return move


def test_none_is_the_same_object() -> None:
    assert ELL.moved(None) is ELL


@settings(deadline=None, max_examples=40)
@given(x=st.floats(-100, 100), y=st.floats(-100, 100), turn=st.floats(-180, 180))
def test_volume_and_height_do_not_change(x: float, y: float, turn: float) -> None:
    moved = ELL.moved(move_of(x, y, turn))
    assert moved.volume == pytest.approx(ELL.volume, rel=1e-6)
    low, high = moved.bounds()
    assert low[2] == pytest.approx(0.0, abs=1e-9)
    assert high[2] == pytest.approx(6.0, abs=1e-9)


def test_a_shift_moves_the_bounds() -> None:
    low, high = ELL.moved(move_of(100.0, -20.0, 0.0)).bounds()
    assert low[:2] == pytest.approx([100.0, -20.0], abs=1e-9)
    assert high[:2] == pytest.approx([140.0, 10.0], abs=1e-9)


def test_a_quarter_turn_swaps_the_sides() -> None:
    low, high = ELL.moved(move_of(0.0, 0.0, 90.0)).bounds()
    assert low[:2] == pytest.approx([-30.0, 0.0], abs=1e-6)
    assert high[:2] == pytest.approx([0.0, 40.0], abs=1e-6)


@settings(deadline=None, max_examples=30)
@given(x=st.floats(-100, 100), y=st.floats(-100, 100), turn=st.floats(-180, 180))
def test_a_slice_of_the_moved_solid_is_the_moved_slice(x: float, y: float, turn: float) -> None:
    move = move_of(x, y, turn)
    moved = ELL.moved(move).section(3.0)
    expected = ELL.section(3.0).moved(move)
    assert moved.area == pytest.approx(expected.area, rel=1e-6)
    differ = Region(moved.cross_section - expected.cross_section).area
    differ += Region(expected.cross_section - moved.cross_section).area
    assert differ < 1e-3


def test_moving_there_and_back_gives_the_same_solid() -> None:
    there = Transform.from_parts((120.0, 60.0, 0.0), (0.0, 0.0, 37.0))
    move = BedMove.between(Transform.identity(), there)
    assert move is not None
    back = ELL.moved(move).intersection(ELL.moved(move))
    assert back.volume == pytest.approx(ELL.volume, rel=1e-6)
    inverse = BedMove.between(there, Transform.identity())
    assert inverse is not None
    home = ELL.moved(move).moved(inverse)
    assert home.intersection(ELL).volume == pytest.approx(ELL.volume, rel=1e-6)


def test_an_empty_solid_stays_empty() -> None:
    assert Solid.from_bodies([]).moved(move_of(5.0, 5.0, 30.0)).is_empty
