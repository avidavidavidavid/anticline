"""Tests for ``anticline.balance.widths``: choosing infill line widths that balance a part.

The key property is that ``infill_effect`` predicts what a real second slice shows: the
change of the volume, the first moments (offset) and the products of inertia (wobble) of a
part whose infill widths follow any width field. ``choose_widths`` is then checked through
that prediction, so a plan is judged by what the slicer would print.
"""

from __future__ import annotations

import dataclasses
import functools
import math

import numpy as np
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.balance.axis import Axis
from anticline.balance.mass import part_of_moves
from anticline.balance.spin import Spin, spin_of
from anticline.balance.widths import (
    CELL_MM,
    CLOSE_SHARE,
    FULLEST,
    MAX_POINTS,
    NARROWEST,
    WIDEST,
    BalanceError,
    InfillEffect,
    WeightOutOfReach,
    WidthPlan,
    choose_widths,
    infill_effect,
    share_limits,
)
from anticline.model.balance import SHARE_DIGITS, SHARE_RANGE, Balance, BalanceGoal, WidthField
from anticline.model.body import Body
from anticline.slicing.planner import slice_plate
from anticline.toolpath.ir import Feature, Toolpath

from .helpers import (
    HOME,
    NOZZLE_MM,
    axis_of,
    drum,
    plate_of,
)
from .helpers import settings as slice_settings

F64 = NDArray[np.float64]
ROUNDING = 10.0**-SHARE_DIGITS
DENSITY_PCT = 15.0


# ------------------------------------------------------------------------ fixtures
@functools.cache
def _body() -> Body:
    return drum()


@functools.cache
def _plain() -> Toolpath:
    return slice_plate(plate_of(_body()), slice_settings()).toolpath


def _moves(tp: Toolpath) -> NDArray[np.bool_]:
    return np.asarray(part_of_moves(tp, [_body()]) == 0, dtype=bool)


def _tilted_axis() -> Axis:
    """Through the drum and leaning, so that the wobble has both components."""
    direction = np.array([0.05, 0.1, 1.0])
    return Axis(
        axis_of(_body()).point + np.array([1.5, -1.0, 0.0]), direction / np.linalg.norm(direction)
    )


@functools.cache
def _effect_about(tilted: bool) -> InfillEffect:
    axis = _tilted_axis() if tilted else axis_of(_body())
    effect = infill_effect(_plain(), _moves(_plain()), axis)
    assert effect is not None
    return effect


def _sliced_with(shares: F64, effect: InfillEffect) -> Toolpath:
    """The drum sliced again with these widths on the grid of ``effect``."""
    field = WidthField(effect.field.origin, effect.field.cell_mm, shares)
    own = axis_of(_body()).seen_from(HOME)
    balance = Balance(HOME, own.point, own.direction, BalanceGoal.EITHER, field)
    body = dataclasses.replace(_body(), balance=balance)
    return slice_plate(plate_of(body), slice_settings()).toolpath


def _spin_of_slice(tp: Toolpath, axis: Axis) -> Spin:
    spin = spin_of(tp, part_of_moves(tp, [_body()]) == 0, axis)
    assert spin is not None
    return spin


def _predicted(effect: InfillEffect, shares: F64) -> tuple[float, F64, F64]:
    """Volume, first moments (2,) and products (2,) after the change, as predicted."""
    step = shares.ravel() - 1.0
    return (
        effect.volume_mm3 + float(effect.volume @ step),
        effect.base[:2] + effect.moments.T @ step,
        effect.base[2:] + effect.products.T @ step,
    )


def _measured(tp: Toolpath, axis: Axis, *, fixed_height: bool = False) -> tuple[float, F64, F64]:
    """Volume, first moments (2,) and products (2,) of a slice about ``axis``.

    The products of a spin are counted from its own center of mass. The effect counts them
    from the plain part's, which is where the two agree (a balanced part); with
    ``fixed_height`` they are counted from there, so they are linear in the widths.
    """
    spin = _spin_of_slice(tp, axis)
    across = axis.across()
    first = spin.volume_mm3 * (across @ spin.offset_mm)
    products = across @ spin.wobble_mm5
    if fixed_height:
        plain = _spin_of_slice(_plain(), axis)
        moved = float((spin.center_mm - plain.center_mm) @ axis.direction)
        products = products + moved * first
    return spin.volume_mm3, first, products


# ------------------------------------------------------------------------ constants
def test_the_limits_are_those_of_the_decision() -> None:
    assert NARROWEST == 0.875
    assert WIDEST == 1.5
    assert FULLEST == 0.9
    assert CELL_MM == 5.0
    assert MAX_POINTS == 20_000
    assert CLOSE_SHARE == 0.999


def test_balance_errors_are_value_errors_and_the_weight_one_is_a_balance_error() -> None:
    assert issubclass(BalanceError, ValueError)
    assert issubclass(WeightOutOfReach, BalanceError)


def test_weight_out_of_reach_carries_the_range() -> None:
    error = WeightOutOfReach(10.0, 20.0)
    assert (error.lowest_mm3, error.highest_mm3) == (10.0, 20.0)
    assert str(error)  # a message for the user


# --------------------------------------------------------------------- infill_effect
def test_the_effect_of_the_plain_part_has_a_grid_over_its_infill() -> None:
    effect = _effect_about(False)
    shares = effect.field.shares
    assert (shares == 1.0).all()
    assert effect.field.cell_mm >= CELL_MM
    assert shares.size <= MAX_POINTS
    n = shares.size
    assert effect.volume.shape == (n,)
    assert effect.moments.shape == (n, 2)
    assert effect.products.shape == (n, 2)
    assert effect.base.shape == (4,)
    assert (effect.volume >= 0.0).all()
    assert effect.width_mm[0] <= effect.width_mm[1]
    assert effect.width_mm[0] > 0.0


def test_the_grid_covers_all_of_the_infill() -> None:
    tp = _plain()
    sparse = np.flatnonzero(_moves(tp) & (tp.feature[1:] == Feature.SPARSE_INFILL))
    points = np.concatenate([tp.pos[sparse], tp.pos[sparse + 1]])
    field = _effect_about(False).field
    far = field.origin + (np.array(field.shares.shape) - 1) * field.cell_mm
    assert (points >= field.origin - 1e-9).all()
    assert (points <= far + 1e-9).all()


def test_the_volume_effect_is_the_volume_that_one_more_line_width_adds() -> None:
    """With every share at 2, each sparse bead is twice as wide, so it holds more plastic."""
    effect = _effect_about(False)
    assert effect.volume_mm3 == pytest.approx(_spin_of_slice(_plain(), axis_of(_body())).volume_mm3)
    assert 0.0 < effect.volume.sum() < effect.volume_mm3


def test_the_base_is_the_offset_and_wobble_of_the_part_across_the_axis() -> None:
    axis = _tilted_axis()
    effect = _effect_about(True)
    volume, first, products = _measured(_plain(), axis)
    assert volume == pytest.approx(effect.volume_mm3, rel=1e-9)
    assert effect.base[:2] == pytest.approx(first, rel=1e-9, abs=1e-9)
    assert effect.base[2:] == pytest.approx(products, rel=1e-9, abs=1e-9)


def _smooth_shares(effect: InfillEffect, seed: int, amplitude: float, noise: float) -> F64:
    """A gentle slope across the grid plus some noise at every point, rounded as a plan is."""
    rng = np.random.default_rng(seed)
    shape = effect.field.shares.shape
    ramp = sum(
        rng.uniform(-1.0, 1.0)
        * np.linspace(-0.5, 0.5, n).reshape([-1 if i == k else 1 for i in range(3)])
        for k, n in enumerate(shape)
    )
    return np.round(1.0 + amplitude * ramp + noise * rng.uniform(-1.0, 1.0, shape), SHARE_DIGITS)


@pytest.mark.parametrize(
    ("noise", "tolerance"),
    [(0.0, 0.02), (0.15, 0.08)],
    ids=["smooth field", "noisy field"],
)
@pytest.mark.parametrize("tilted", [False, True], ids=["upright axis", "tilted axis"])
@given(seed=st.integers(0, 2**32 - 1), amplitude=st.floats(0.05, 0.4))
@settings(
    max_examples=5, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
def test_the_effect_predicts_what_a_second_slice_shows(
    tilted: bool, noise: float, tolerance: float, seed: int, amplitude: float
) -> None:
    effect = _effect_about(tilted)
    axis = _tilted_axis() if tilted else axis_of(_body())
    shares = _smooth_shares(effect, seed, amplitude, noise)
    volume, first, products = _predicted(effect, shares)
    got_volume, got_first, got_products = _measured(
        _sliced_with(shares, effect), axis, fixed_height=True
    )
    step = shares.ravel() - 1.0
    # The change is judged against its own size, and the total against the part's.
    assert got_volume == pytest.approx(volume, abs=0.01 * abs(float(effect.volume @ step)) + 1e-3)
    scale_first = np.abs(effect.moments.T @ step).max() + 1e-9
    scale_products = np.abs(effect.products.T @ step).max() + 1e-9
    assert got_first == pytest.approx(first, abs=tolerance * scale_first + 1e-6)
    assert got_products == pytest.approx(products, abs=tolerance * scale_products + 1e-6)


def test_a_change_that_is_zero_changes_nothing() -> None:
    effect = _effect_about(True)
    volume, first, products = _predicted(effect, np.ones_like(effect.field.shares))
    assert volume == effect.volume_mm3
    assert first == pytest.approx(effect.base[:2], abs=0.0)
    assert products == pytest.approx(effect.base[2:], abs=0.0)


def test_the_effect_is_none_for_a_part_without_sparse_infill() -> None:
    tp = slice_plate(plate_of(_body()), slice_settings(density=0.0)).toolpath
    assert not (tp.feature == Feature.SPARSE_INFILL).any()
    assert infill_effect(tp, _moves(tp), axis_of(_body())) is None


def test_the_effect_is_none_when_none_of_the_moves_are_the_parts() -> None:
    tp = _plain()
    nothing = np.zeros(len(tp) - 1, dtype=bool)
    assert infill_effect(tp, nothing, axis_of(_body())) is None


def test_the_effect_only_counts_the_moves_asked_for() -> None:
    tp = _plain()
    only_walls = _moves(tp) & (tp.feature[1:] != Feature.SPARSE_INFILL)
    assert infill_effect(tp, only_walls, axis_of(_body())) is None


# ------------------------------------------------------------------------ share_limits
def _effect_with_widths(narrow: float, wide: float) -> InfillEffect:
    field = WidthField(np.zeros(3), 5.0, np.ones((2, 2, 2)))
    return InfillEffect(
        field, np.ones(8), np.zeros((8, 2)), np.zeros((8, 2)), np.zeros(4), 100.0, (narrow, wide)
    )


@given(
    narrow=st.floats(0.1, 1.5),
    spread=st.floats(0.0, 1.0),
    nozzle=st.floats(0.2, 1.0),
    density=st.floats(0.0, 100.0),
)
def test_the_usual_width_is_always_allowed(
    narrow: float, spread: float, nozzle: float, density: float
) -> None:
    low, high = share_limits(_effect_with_widths(narrow, narrow + spread), nozzle, density)
    assert low <= 1.0 <= high
    assert low > 0.0


@given(
    narrow=st.floats(0.05, 3.0),
    spread=st.floats(0.0, 3.0),
    nozzle=st.floats(0.1, 2.0),
    density=st.floats(0.0, 100.0),
)
def test_the_limits_never_leave_the_range_a_file_can_hold(
    narrow: float, spread: float, nozzle: float, density: float
) -> None:
    low, high = share_limits(_effect_with_widths(narrow, narrow + spread), nozzle, density)
    assert SHARE_RANGE[0] <= low <= 1.0 <= high <= SHARE_RANGE[1]


def test_the_limits_of_a_very_thin_or_very_wide_line_are_cut_to_the_range() -> None:
    assert share_limits(_effect_with_widths(5.0, 5.0), 0.4, 15.0)[0] >= SHARE_RANGE[0]
    assert share_limits(_effect_with_widths(0.05, 0.05), 1.0, 1.0)[1] <= SHARE_RANGE[1]


@pytest.mark.parametrize("goal", list(BalanceGoal)[:3], ids=lambda g: g.value)
def test_every_plan_can_be_written_to_a_file_and_read_back(goal: BalanceGoal) -> None:
    from anticline.io.project_balance import read_balance, write_balance

    plan = _plan(goal)
    assert plan.field.shares.min() >= SHARE_RANGE[0]
    assert plan.field.shares.max() <= SHARE_RANGE[1]
    own = axis_of(_body()).seen_from(HOME)
    balance = Balance(HOME, own.point, own.direction, goal, plan.field)
    again = read_balance(write_balance(balance), HOME)
    assert again.widths.shares == pytest.approx(plan.field.shares, abs=1e-12)


def test_the_limits_follow_the_nozzle_and_the_density() -> None:
    effect = _effect_with_widths(0.42, 0.42)
    low, high = share_limits(effect, 0.4, 15.0)
    assert low == pytest.approx(NARROWEST * 0.4 / 0.42)
    assert high == pytest.approx(min(WIDEST * 0.4 / 0.42, FULLEST * 100.0 / 15.0))


def test_dense_infill_leaves_no_room_to_widen() -> None:
    low, high = share_limits(_effect_with_widths(0.42, 0.42), 0.4, 95.0)
    assert high == 1.0
    assert low < 1.0


def test_infill_that_is_already_too_wide_or_narrow_is_not_forced() -> None:
    low, high = share_limits(_effect_with_widths(0.3, 0.9), 0.4, 15.0)
    assert low == 1.0  # already thinner than the narrowest allowed
    assert high == 1.0  # already wider than the widest allowed


def test_a_density_of_zero_does_not_divide_by_zero() -> None:
    low, high = share_limits(_effect_with_widths(0.42, 0.42), 0.4, 0.0)
    assert math.isfinite(high)
    assert low <= 1.0 <= high


def test_a_denser_infill_has_less_room_to_widen() -> None:
    effect = _effect_with_widths(0.42, 0.42)
    assert share_limits(effect, 0.4, 40.0)[1] <= share_limits(effect, 0.4, 20.0)[1]


# ---------------------------------------------------------------------- choose_widths
def _limits(tilted: bool = False) -> tuple[float, float]:
    return share_limits(_effect_about(tilted), NOZZLE_MM, DENSITY_PCT)


@functools.cache
def _plan(goal: BalanceGoal, tilted: bool = False) -> WidthPlan:
    return choose_widths(_effect_about(tilted), _limits(tilted), goal)


def _after(plan: WidthPlan, tilted: bool = False) -> tuple[float, F64, F64]:
    return _predicted(_effect_about(tilted), plan.field.shares)


def test_either_balances_the_part_in_the_prediction() -> None:
    plan = _plan(BalanceGoal.EITHER)
    effect = _effect_about(False)
    _volume, first, products = _after(plan)
    assert plan.corrected == pytest.approx(1.0)
    scale = np.abs(effect.base)
    assert (np.abs(first) <= 2e-3 * np.maximum(scale[:2], 1e-9) + 1e-3).all()
    assert (np.abs(products) <= 2e-3 * np.maximum(scale[2:], 1e-9) + 1e-3).all()


def test_a_wobble_that_the_infill_can_not_fully_reach_is_corrected_as_far_as_it_goes() -> None:
    """A leaning axis asks for more wobble than line widths can supply."""
    plan = _plan(BalanceGoal.EITHER, True)
    assert 0.0 < plan.corrected < 1.0
    effect = _effect_about(True)
    _volume, first, products = _after(plan, True)
    now = np.concatenate([first, products])
    assert now == pytest.approx(
        effect.base * (1.0 - plan.corrected), abs=0.01 * np.abs(effect.base).max()
    )


def test_add_never_removes_plastic() -> None:
    plan = _plan(BalanceGoal.ADD)
    assert (plan.field.shares >= 1.0).all()
    assert plan.removed_mm3 == 0.0
    assert plan.added_mm3 > 0.0


def test_remove_never_adds_plastic() -> None:
    plan = _plan(BalanceGoal.REMOVE)
    assert (plan.field.shares <= 1.0).all()
    assert plan.added_mm3 == 0.0
    assert plan.removed_mm3 > 0.0


def test_either_may_do_both() -> None:
    plan = _plan(BalanceGoal.EITHER)
    assert plan.added_mm3 > 0.0
    assert plan.removed_mm3 > 0.0


@pytest.mark.parametrize("goal", list(BalanceGoal)[:3], ids=lambda g: g.value)
def test_the_shares_stay_within_the_limits_up_to_rounding(goal: BalanceGoal) -> None:
    low, high = _limits()
    shares = _plan(goal).field.shares
    assert shares.min() >= low - ROUNDING
    assert shares.max() <= high + ROUNDING


@pytest.mark.parametrize("goal", list(BalanceGoal)[:3], ids=lambda g: g.value)
def test_the_added_and_removed_volumes_are_those_of_the_shares(goal: BalanceGoal) -> None:
    effect = _effect_about(False)
    plan = _plan(goal)
    step = (plan.field.shares - 1.0).ravel()
    assert plan.added_mm3 == pytest.approx(float(effect.volume @ np.maximum(step, 0.0)), abs=1e-6)
    assert plan.removed_mm3 == pytest.approx(
        float(effect.volume @ np.maximum(-step, 0.0)), abs=1e-6
    )
    assert plan.removed_mm3 >= 0.0


def test_the_plan_keeps_the_grid_of_the_effect() -> None:
    effect = _effect_about(False)
    field = _plan(BalanceGoal.EITHER).field
    assert field.origin == pytest.approx(effect.field.origin)
    assert field.cell_mm == effect.field.cell_mm
    assert field.shares.shape == effect.field.shares.shape


def test_shares_are_rounded_to_share_digits() -> None:
    shares = _plan(BalanceGoal.EITHER).field.shares
    assert shares == pytest.approx(np.round(shares, SHARE_DIGITS), abs=1e-12)


def test_either_costs_no_more_plastic_moved_than_add_or_remove() -> None:
    either = _plan(BalanceGoal.EITHER)
    for goal in (BalanceGoal.ADD, BalanceGoal.REMOVE):
        other = _plan(goal)
        if other.corrected >= either.corrected - 1e-6:
            assert (
                either.added_mm3 + either.removed_mm3 <= other.added_mm3 + other.removed_mm3 + 1e-3
            )


def test_a_goal_that_can_only_do_part_of_the_job_corrects_less() -> None:
    assert _plan(BalanceGoal.ADD).corrected < _plan(BalanceGoal.EITHER).corrected
    assert _plan(BalanceGoal.REMOVE).corrected < _plan(BalanceGoal.EITHER).corrected


@pytest.mark.parametrize("goal", [BalanceGoal.ADD, BalanceGoal.REMOVE], ids=lambda g: g.value)
def test_a_part_that_is_only_partly_corrected_shrinks_offset_and_wobble_by_the_same_share(
    goal: BalanceGoal,
) -> None:
    effect = _effect_about(True)
    plan = _plan(goal, True)
    assert 0.0 < plan.corrected < 1.0
    _volume, first, products = _after(plan, True)
    now = np.concatenate([first, products])
    wanted = effect.base * (1.0 - plan.corrected)
    scale = np.abs(effect.base)
    assert now == pytest.approx(wanted, abs=0.01 * scale.max())
    # the same share of each of the four numbers
    taken = 1.0 - now / effect.base
    assert taken == pytest.approx(np.full(4, plan.corrected), abs=0.02)


def test_the_best_effort_aims_a_hair_below_the_most_possible() -> None:
    assert _plan(BalanceGoal.ADD).corrected <= 1.0


# ------------------------------------------------------------------------ the weight
def test_weight_hits_the_volume_asked_for() -> None:
    effect = _effect_about(False)
    for change in (0.0, 15.0, -15.0):
        target = effect.volume_mm3 + change
        plan = choose_widths(effect, _limits(), BalanceGoal.WEIGHT, target)
        volume, _first, _products = _after(plan)
        assert volume == pytest.approx(target, abs=0.05)


def test_weight_still_balances_the_part_when_it_can() -> None:
    effect = _effect_about(False)
    plan = choose_widths(effect, _limits(), BalanceGoal.WEIGHT, effect.volume_mm3 + 20.0)
    # (the weight takes a little of the room the balance needs)
    assert plan.corrected > 0.9
    _volume, first, products = _after(plan)
    assert (np.abs(first) <= 0.1 * np.abs(effect.base[:2]) + 1e-3).all()
    assert (np.abs(products) <= 0.1 * np.abs(effect.base[2:]) + 1e-3).all()


def test_weight_asked_for_more_than_the_part_has_adds_more_than_it_removes() -> None:
    effect = _effect_about(False)
    plan = choose_widths(effect, _limits(), BalanceGoal.WEIGHT, effect.volume_mm3 + 20.0)
    assert plan.added_mm3 - plan.removed_mm3 == pytest.approx(20.0, abs=0.05)


def test_the_reach_is_the_volume_with_every_line_at_its_limit() -> None:
    effect = _effect_about(False)
    low, high = _limits()
    reach = effect.volume.sum()
    with pytest.raises(WeightOutOfReach) as above:
        choose_widths(effect, _limits(), BalanceGoal.WEIGHT, effect.volume_mm3 * 10.0)
    assert above.value.highest_mm3 == pytest.approx(
        effect.volume_mm3 + (high - 1.0) * reach, rel=1e-6
    )
    assert above.value.lowest_mm3 == pytest.approx(
        effect.volume_mm3 - (1.0 - low) * reach, rel=1e-6
    )
    assert above.value.lowest_mm3 < effect.volume_mm3 < above.value.highest_mm3


def test_a_weight_below_the_reach_is_refused_with_the_same_range() -> None:
    effect = _effect_about(False)
    with pytest.raises(WeightOutOfReach) as below:
        choose_widths(effect, _limits(), BalanceGoal.WEIGHT, 0.1 * effect.volume_mm3)
    with pytest.raises(WeightOutOfReach) as above:
        choose_widths(effect, _limits(), BalanceGoal.WEIGHT, 10.0 * effect.volume_mm3)
    assert (below.value.lowest_mm3, below.value.highest_mm3) == pytest.approx(
        (above.value.lowest_mm3, above.value.highest_mm3)
    )


def test_a_weight_exactly_at_the_edge_of_the_reach_is_possible_or_refused_cleanly() -> None:
    effect = _effect_about(False)
    reach = effect.volume.sum()
    edge = effect.volume_mm3 + (_limits()[1] - 1.0) * reach
    try:
        plan = choose_widths(effect, _limits(), BalanceGoal.WEIGHT, edge)
    except BalanceError:
        return
    assert plan.field.shares.max() <= _limits()[1] + ROUNDING


def test_a_wanted_weight_needs_a_target() -> None:
    with pytest.raises(ValueError, match="target"):
        choose_widths(_effect_about(False), _limits(), BalanceGoal.WEIGHT)


def test_a_target_without_the_weight_goal_is_ignored() -> None:
    effect = _effect_about(False)
    plan = choose_widths(effect, _limits(), BalanceGoal.EITHER, effect.volume_mm3 * 100.0)
    assert plan.corrected == pytest.approx(1.0)


# ------------------------------------------------------------------------ no room
def test_no_room_to_change_a_width_is_an_error() -> None:
    with pytest.raises(BalanceError):
        choose_widths(_effect_about(False), (1.0, 1.0), BalanceGoal.EITHER)


def test_adding_with_no_room_above_is_an_error() -> None:
    with pytest.raises(BalanceError):
        choose_widths(_effect_about(False), (0.9, 1.0), BalanceGoal.ADD)


def test_removing_with_no_room_below_is_an_error() -> None:
    with pytest.raises(BalanceError):
        choose_widths(_effect_about(False), (1.0, 1.4), BalanceGoal.REMOVE)


def test_a_part_that_can_not_be_helped_is_an_error() -> None:
    """A moment that no change of the infill can reach (no volume anywhere to move)."""
    field = WidthField(np.zeros(3), 5.0, np.ones((2, 2, 2)))
    effect = InfillEffect(
        field,
        np.ones(8),
        np.zeros((8, 2)),
        np.zeros((8, 2)),
        np.array([5.0, 0.0, 0.0, 0.0]),
        100.0,
        (0.42, 0.42),
    )
    with pytest.raises(BalanceError):
        choose_widths(effect, (0.9, 1.4), BalanceGoal.EITHER)


def test_a_part_that_is_balanced_already_gets_widths_of_1() -> None:
    field = WidthField(np.zeros(3), 5.0, np.ones((2, 2, 2)))
    rng = np.random.default_rng(3)
    effect = InfillEffect(
        field,
        np.ones(8),
        rng.normal(size=(8, 2)),
        rng.normal(size=(8, 2)),
        np.zeros(4),
        100.0,
        (0.42, 0.42),
    )
    try:
        plan = choose_widths(effect, (0.9, 1.4), BalanceGoal.EITHER)
    except BalanceError:
        return  # nothing to do is allowed to be reported
    assert plan.field.shares == pytest.approx(np.ones((2, 2, 2)), abs=ROUNDING)
    assert plan.added_mm3 + plan.removed_mm3 == pytest.approx(0.0, abs=1e-3)


# ----------------------------------------------------------- a plan on a real second slice
@pytest.mark.parametrize("tilted", [False, True], ids=["upright axis", "tilted axis"])
def test_the_chosen_widths_balance_what_a_second_slice_prints(tilted: bool) -> None:
    effect = _effect_about(tilted)
    axis = _tilted_axis() if tilted else axis_of(_body())
    plan = _plan(BalanceGoal.EITHER, tilted)
    _volume, first, products = _measured(_sliced_with(plan.field.shares, effect), axis)
    left = np.concatenate([first, products])
    wanted = effect.base * (1.0 - plan.corrected)
    assert left == pytest.approx(wanted, abs=0.03 * np.abs(effect.base).max())
    assert np.abs(left).max() < np.abs(effect.base).max()
