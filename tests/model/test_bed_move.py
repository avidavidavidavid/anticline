"""Tests for ``transform.BedMove``: a turn about the vertical and a shift along the bed."""

from __future__ import annotations

import math

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.model.transform import BedMove, Transform

F64 = NDArray[np.float64]
angle = st.floats(-180.0, 180.0)
shift = st.floats(-300.0, 300.0)
points_st = st.lists(st.tuples(*[st.floats(-200.0, 200.0)] * 3), min_size=1, max_size=15).map(
    lambda p: np.array(p)
)


def placed(x: float, y: float, z: float, turn: float, **parts: object) -> Transform:
    return Transform.from_parts((x, y, z), (0.0, 0.0, turn), **parts)  # type: ignore[arg-type]


# -------------------------------------------------------------------------- between
@given(
    x0=shift,
    y0=shift,
    t0=angle,
    x1=shift,
    y1=shift,
    t1=angle,
    z=st.floats(0.0, 50.0),
    points=points_st,
)
def test_a_turn_about_z_and_a_shift_is_a_move_that_takes_every_point_along(
    x0: float, y0: float, t0: float, x1: float, y1: float, t1: float, z: float, points: F64
) -> None:
    before, after = placed(x0, y0, z, t0), placed(x1, y1, z, t1)
    move = BedMove.between(before, after)
    assert move is not None
    expected = after.apply(points)
    got = move.apply(before.apply(points))
    assert got == pytest.approx(expected, abs=1e-6)


def test_the_same_placement_is_no_move() -> None:
    move = BedMove.between(Transform.identity(), Transform.identity())
    assert move is not None
    assert move.angle_rad == pytest.approx(0.0, abs=1e-12)
    assert move.shift == pytest.approx([0.0, 0.0], abs=1e-12)


def test_the_same_turned_placement_is_no_move_either() -> None:
    move = BedMove.between(placed(5.0, 6.0, 0.0, 20.0), placed(5.0, 6.0, 0.0, 20.0))
    assert move is not None
    assert move.angle_rad == pytest.approx(0.0, abs=1e-12)
    assert move.shift == pytest.approx([0.0, 0.0], abs=1e-9)


def test_a_pure_shift_and_a_pure_turn() -> None:
    shifted = BedMove.between(Transform.identity(), Transform.from_parts((3.0, -4.0, 0.0)))
    assert shifted is not None
    assert shifted.cos == pytest.approx(1.0)
    assert shifted.sin == pytest.approx(0.0, abs=1e-12)
    assert shifted.shift == pytest.approx([3.0, -4.0])
    turned = BedMove.between(Transform.identity(), placed(0.0, 0.0, 0.0, 90.0))
    assert turned is not None
    assert turned.angle_rad == pytest.approx(math.pi / 2)
    assert turned.cos == pytest.approx(0.0, abs=1e-12)
    assert turned.sin == pytest.approx(1.0)


def test_the_turn_is_counter_clockwise_seen_from_above() -> None:
    move = BedMove.between(Transform.identity(), placed(0.0, 0.0, 0.0, 90.0))
    assert move is not None
    assert move.apply(np.array([[1.0, 0.0, 5.0]]))[0] == pytest.approx([0.0, 1.0, 5.0], abs=1e-12)


def test_scale_is_kept_when_both_placements_are_scaled_the_same() -> None:
    a = placed(0.0, 0.0, 0.0, 10.0, scale=(2.0, 2.0, 2.0))
    b = placed(5.0, 5.0, 0.0, 70.0, scale=(2.0, 2.0, 2.0))
    assert BedMove.between(a, b) is not None


@pytest.mark.parametrize(
    "after",
    [
        Transform.from_parts((0.0, 0.0, 0.0), (10.0, 0.0, 0.0)),
        Transform.from_parts((0.0, 0.0, 0.0), (0.0, 10.0, 0.0)),
        Transform.from_parts((0.0, 0.0, 0.0), (0.0, 0.0, 0.0), (1.1, 1.1, 1.1)),
        Transform.from_parts((0.0, 0.0, 0.0), (0.0, 0.0, 0.0), (1.0, 1.0, 1.2)),
        Transform.from_parts((0.0, 0.0, 0.0), (0.0, 0.0, 0.0), (1.2, 1.0, 1.0)),
        Transform.from_parts((0.0, 0.0, 0.001)),
        Transform.from_parts((5.0, 5.0, -2.0), (0.0, 0.0, 40.0)),
        Transform.from_parts((0.0, 0.0, 0.0), (180.0, 0.0, 0.0)),
    ],
    ids=["tilt x", "tilt y", "scale all", "scale z", "scale x", "lift 1 um", "lift", "upside down"],
)
def test_a_tilt_a_scale_or_a_lift_is_not_a_move(after: Transform) -> None:
    assert BedMove.between(Transform.identity(), after) is None


def test_a_tiny_lift_under_the_tolerance_still_counts_as_a_move() -> None:
    move = BedMove.between(Transform.identity(), Transform.from_parts((1.0, 0.0, 1e-8)))
    assert move is not None


def test_the_first_placement_may_already_be_turned() -> None:
    before = Transform.from_parts((0.0, 0.0, 0.0), (0.0, 0.0, 33.0), (1.5, 1.5, 1.5))
    after = Transform.from_parts((10.0, 0.0, 0.0), (0.0, 0.0, 80.0), (1.5, 1.5, 1.5))
    move = BedMove.between(before, after)
    assert move is not None
    assert move.angle_rad == pytest.approx(math.radians(47.0))


def test_a_tilted_part_stays_a_move_if_only_turned_about_z() -> None:
    before = Transform.from_parts((0.0, 0.0, 0.0), (20.0, 0.0, 0.0))
    after = Transform.from_parts((7.0, 3.0, 0.0), (20.0, 0.0, 0.0))
    move = BedMove.between(before, after)
    assert move is not None
    assert move.shift == pytest.approx([7.0, 3.0])


# ----------------------------------------------------------------------- apply / undo
@given(t=angle, x=shift, y=shift, points=points_st)
def test_undo_is_the_inverse_of_apply(t: float, x: float, y: float, points: F64) -> None:
    move = BedMove.between(Transform.identity(), placed(x, y, 0.0, t))
    assert move is not None
    assert move.undo(move.apply(points)) == pytest.approx(points, abs=1e-6)
    assert move.apply(move.undo(points)) == pytest.approx(points, abs=1e-6)


@given(t=angle, x=shift, y=shift)
def test_heights_never_change_and_two_columns_work_too(t: float, x: float, y: float) -> None:
    move = BedMove.between(Transform.identity(), placed(x, y, 0.0, t))
    assert move is not None
    points = np.array([[1.0, 2.0, 3.5], [-4.0, 7.0, 0.25]])
    assert move.apply(points)[:, 2].tolist() == [3.5, 0.25]
    assert move.undo(points)[:, 2].tolist() == [3.5, 0.25]
    flat = move.apply(points[:, :2])
    assert flat.shape == (2, 2)
    assert flat == pytest.approx(move.apply(points)[:, :2])


def test_apply_does_not_change_its_input() -> None:
    move = BedMove.between(Transform.identity(), placed(5.0, 5.0, 0.0, 30.0))
    assert move is not None
    points = np.array([[1.0, 2.0, 3.0]])
    keep = points.copy()
    move.apply(points)
    move.undo(points)
    assert np.array_equal(points, keep)


def test_lengths_between_points_do_not_change() -> None:
    move = BedMove.between(Transform.identity(), placed(40.0, -9.0, 0.0, 123.0))
    assert move is not None
    p = np.array([[0.0, 0.0, 0.0], [3.0, 4.0, 12.0]])
    q = move.apply(p)
    assert np.linalg.norm(q[1] - q[0]) == pytest.approx(13.0, abs=1e-12)


# -------------------------------------------------------------------- undo_placement
@given(
    x0=shift,
    y0=shift,
    t0=angle,
    x1=shift,
    y1=shift,
    t1=angle,
    mx=shift,
    my=shift,
    mt=angle,
)
def test_undo_placement_of_the_part_after_gives_the_part_before(
    x0: float,
    y0: float,
    t0: float,
    x1: float,
    y1: float,
    t1: float,
    mx: float,
    my: float,
    mt: float,
) -> None:
    """A modifier's placement, seen from the part's old place."""
    before, after = placed(x0, y0, 0.0, t0), placed(x1, y1, 0.0, t1)
    move = BedMove.between(before, after)
    assert move is not None
    assert move.undo_placement(after).matrix == pytest.approx(
        before.matrix, abs=1e-6 * (1.0 + abs(x0) + abs(y0) + abs(x1) + abs(y1))
    )
    modifier = placed(mx, my, 0.0, mt)
    # The modifier moves with the part: its place seen from the part is the same.
    moved_modifier = Transform(move_matrix(move) @ modifier.matrix)
    assert move.undo_placement(moved_modifier).matrix == pytest.approx(
        modifier.matrix, abs=1e-6 * (1.0 + abs(mx) + abs(my) + abs(x1) + abs(y1))
    )


def move_matrix(move: BedMove) -> F64:
    m = np.eye(4)
    m[:2, :2] = [[move.cos, -move.sin], [move.sin, move.cos]]
    m[:2, 3] = move.shift
    return m


def test_undo_placement_of_the_identity_move_changes_nothing() -> None:
    move = BedMove.between(Transform.identity(), Transform.identity())
    assert move is not None
    p = placed(3.0, 4.0, 1.0, 25.0)
    assert move.undo_placement(p) == p
