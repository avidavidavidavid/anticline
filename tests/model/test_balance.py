"""Tests for ``anticline.model.balance``: the width field and the balance a part remembers."""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.model.balance import MAX_NODES, SHARE_DIGITS, Balance, BalanceGoal, WidthField
from anticline.model.transform import Transform

F64 = NDArray[np.float64]


def field(
    shape: tuple[int, int, int] = (3, 4, 5),
    *,
    origin: tuple[float, float, float] = (10.0, 20.0, 0.0),
    cell: float = 2.0,
    fill: float = 1.0,
) -> WidthField:
    return WidthField(np.array(origin), cell, np.full(shape, fill))


def linear_field(
    coefficients: tuple[float, float, float, float],
    shape: tuple[int, int, int] = (4, 5, 6),
    origin: tuple[float, float, float] = (-3.0, 2.0, 1.0),
    cell: float = 1.5,
) -> WidthField:
    """Shares a + b x + c y + d z at the grid points."""
    a, b, c, d = coefficients
    ix, iy, iz = np.meshgrid(*(np.arange(n) for n in shape), indexing="ij")
    x, y, z = (origin[0] + ix * cell, origin[1] + iy * cell, origin[2] + iz * cell)
    return WidthField(np.array(origin), cell, a + b * x + c * y + d * z)


def inside(f: WidthField, fractions: F64) -> F64:
    """Points inside the grid, given as fractions (n, 3) of its extent."""
    extent = (np.array(f.shares.shape) - 1) * f.cell_mm
    out: F64 = f.origin + fractions * extent
    return out


def test_share_digits_is_a_small_whole_number() -> None:
    assert SHARE_DIGITS == 4
    assert MAX_NODES >= 8


# --------------------------------------------------------------------------- corners
@settings(deadline=None)
@given(
    st.lists(st.tuples(*[st.floats(-50.0, 50.0)] * 3), min_size=1, max_size=30),
)
def test_corner_weights_are_not_negative_and_add_up_to_one_also_outside_the_grid(
    points: list[tuple[float, float, float]],
) -> None:
    f = field()
    index, weight = f.corners(np.array(points))
    assert index.shape == weight.shape == (len(points), 8)
    assert (weight >= -1e-15).all()
    assert weight.sum(axis=1) == pytest.approx(1.0, abs=1e-12)
    assert index.min() >= 0
    assert index.max() < f.shares.size


def test_a_point_on_a_grid_point_counts_only_that_point() -> None:
    f = field((3, 3, 3), cell=1.0, origin=(0.0, 0.0, 0.0))
    index, weight = f.corners(np.array([[1.0, 2.0, 0.0]]))
    flat = (1 * 3 + 2) * 3 + 0
    assert weight[0].max() == pytest.approx(1.0)
    assert index[0, int(np.argmax(weight[0]))] == flat


def test_corners_of_no_points() -> None:
    index, weight = field().corners(np.zeros((0, 3)))
    assert index.shape == weight.shape == (0, 8)


# ------------------------------------------------------------------------------- at
@settings(deadline=None)
@given(
    coefficients=st.tuples(
        st.floats(0.5, 2.0), st.floats(-0.05, 0.05), st.floats(-0.05, 0.05), st.floats(-0.05, 0.05)
    ),
    fractions=st.lists(st.tuples(*[st.floats(0.0, 1.0)] * 3), min_size=1, max_size=20),
)
def test_at_reproduces_any_linear_function_inside_the_grid(
    coefficients: tuple[float, float, float, float], fractions: list[tuple[float, float, float]]
) -> None:
    f = linear_field(coefficients)
    points = inside(f, np.array(fractions))
    a, b, c, d = coefficients
    expected = a + b * points[:, 0] + c * points[:, 1] + d * points[:, 2]
    assert f.at(points) == pytest.approx(expected, abs=1e-9)


def test_outside_the_grid_it_is_the_nearest_surface_point() -> None:
    f = linear_field((1.0, 0.01, -0.02, 0.03))
    lo = f.origin
    hi = f.origin + (np.array(f.shares.shape) - 1) * f.cell_mm
    mid = (lo + hi) / 2.0
    far = np.array([[lo[0] - 100.0, mid[1], mid[2]], [hi[0] + 50.0, hi[1] + 9.0, hi[2] + 3.0]])
    clamped = np.array([[lo[0], mid[1], mid[2]], hi])
    assert f.at(far) == pytest.approx(f.at(clamped), abs=1e-12)
    assert f.at(far)[0] == pytest.approx(1.0 + 0.01 * lo[0] - 0.02 * mid[1] + 0.03 * mid[2])


def test_a_constant_field_is_that_constant_everywhere() -> None:
    f = field(fill=1.37)
    points = np.array([[0.0, 0.0, 0.0], [12.0, 25.0, 3.0], [1000.0, -5.0, 9.0]])
    assert f.at(points) == pytest.approx([1.37] * 3)


def test_at_stays_between_the_smallest_and_largest_share() -> None:
    rng = np.random.default_rng(1)
    f = WidthField(np.zeros(3), 1.0, rng.uniform(0.6, 1.4, size=(4, 4, 4)))
    points = rng.uniform(-3.0, 8.0, size=(200, 3))
    values = f.at(points)
    assert values.min() >= f.shares.min() - 1e-12
    assert values.max() <= f.shares.max() + 1e-12


def test_a_field_of_two_points_each_way_is_the_smallest() -> None:
    f = WidthField(np.zeros(3), 1.0, np.full((2, 2, 2), 1.2))
    assert f.at(np.array([[0.5, 0.5, 0.5]]))[0] == pytest.approx(1.2)


# ---------------------------------------------------------------------------- refusals
@pytest.mark.parametrize(
    "origin", [np.zeros(2), np.zeros((3, 1)), np.array([0.0, np.nan, 0.0]), np.array([np.inf] * 3)]
)
def test_a_bad_origin_is_refused(origin: F64) -> None:
    with pytest.raises(ValueError, match="origin"):
        WidthField(origin, 1.0, np.ones((2, 2, 2)))


@pytest.mark.parametrize("cell", [0.0, -1.0, float("nan"), float("inf"), float("-inf")])
def test_a_bad_cell_is_refused(cell: float) -> None:
    with pytest.raises(ValueError, match="cell"):
        WidthField(np.zeros(3), cell, np.ones((2, 2, 2)))


@pytest.mark.parametrize(
    "shares",
    [np.ones((2, 2)), np.ones((1, 3, 3)), np.ones((3, 1, 3)), np.ones((3, 3, 1)), np.ones(5)],
)
def test_a_bad_shape_is_refused(shares: F64) -> None:
    with pytest.raises(ValueError, match="shape"):
        WidthField(np.zeros(3), 1.0, shares)


def test_too_many_points_are_refused() -> None:
    n = int(np.ceil((MAX_NODES + 1) ** (1 / 3))) + 1
    with pytest.raises(ValueError, match="shape"):
        WidthField(np.zeros(3), 1.0, np.ones((n, n, n)))


def test_the_most_points_allowed_are_fine() -> None:
    assert WidthField(np.zeros(3), 1.0, np.ones((2, 2, MAX_NODES // 4))).shares.size <= MAX_NODES


@pytest.mark.parametrize("bad", [0.0, -0.1, float("nan"), float("inf"), float("-inf")])
def test_every_share_must_be_a_number_above_zero(bad: float) -> None:
    shares = np.ones((3, 3, 3))
    shares[1, 1, 1] = bad
    with pytest.raises(ValueError, match="share"):
        WidthField(np.zeros(3), 1.0, shares)


# ---------------------------------------------------------------------------- equality
def test_equal_fields_are_equal_and_a_different_number_is_not() -> None:
    a, b = field(fill=1.1), field(fill=1.1)
    assert a == b
    assert a == a
    assert a != field(fill=1.2)
    assert a != field(fill=1.1, cell=2.5)
    assert a != field(fill=1.1, origin=(10.0, 20.0, 0.5))
    assert a != field((3, 4, 6), fill=1.1)
    assert a != "field"
    changed = np.full((3, 4, 5), 1.1)
    changed[0, 0, 0] += 1e-12
    assert a != WidthField(a.origin, a.cell_mm, changed)


def test_a_width_field_is_not_hashable() -> None:
    with pytest.raises(TypeError):
        hash(field())


# -------------------------------------------------------------------------- Balance
def balance(**changes: object) -> Balance:
    base = Balance(
        home=Transform.from_parts((10.0, 20.0, 0.0), (0.0, 0.0, 30.0)),
        axis_point=np.array([1.0, 2.0, 3.0]),
        axis_direction=np.array([0.0, 0.0, 1.0]),
        goal=BalanceGoal.EITHER,
        widths=field(fill=1.05),
        target_g=None,
        fingerprint="abc",
    )
    return dataclasses.replace(base, **changes)  # type: ignore[arg-type]


def test_a_balance_equals_one_with_the_same_values() -> None:
    assert balance() == balance()
    assert balance() == balance(home=Transform.from_parts((10.0, 20.0, 0.0), (0.0, 0.0, 30.0)))


@pytest.mark.parametrize(
    "change",
    [
        {"home": Transform.identity()},
        {"axis_point": np.array([1.0, 2.0, 3.1])},
        {"axis_direction": np.array([1.0, 0.0, 0.0])},
        {"goal": BalanceGoal.ADD},
        {"widths": field(fill=1.06)},
        {"target_g": 20.0},
        {"fingerprint": "abd"},
    ],
    ids=["home", "point", "direction", "goal", "widths", "target", "fingerprint"],
)
def test_every_value_matters_for_equality(change: dict[str, object]) -> None:
    assert balance() != balance(**change)


def test_a_balance_is_not_equal_to_something_else_and_not_hashable() -> None:
    assert balance() != 5
    with pytest.raises(TypeError):
        hash(balance())


def test_the_goals_have_stable_names() -> None:
    assert [g.value for g in BalanceGoal] == ["either", "add", "remove", "weight"]
    assert BalanceGoal("weight") is BalanceGoal.WEIGHT


def test_a_balance_is_frozen() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        balance().goal = BalanceGoal.ADD  # type: ignore[misc]
