"""Tests for ``anticline.balance.part``: balancing one part of a plate and checking it later.

The part is a small drum with a tooth on one side. Its center of mass is off the axis
through its bore, and sliced again with the chosen widths the offset and the wobble have to
be gone: the numbers come from the second slice, not from the plan.
"""

from __future__ import annotations

import dataclasses
import functools

import numpy as np
import pytest

from anticline.balance.axis import Axis
from anticline.balance.part import (
    Balanced,
    balance_part,
    fingerprint,
    measure_part,
    out_of_date,
)
from anticline.balance.widths import BalanceError, WeightOutOfReach
from anticline.model.balance import Balance, BalanceGoal, WidthField
from anticline.model.body import Body, Role, body_from_mesh
from anticline.model.transform import Transform
from anticline.slicing.planner import SliceCancelled, SliceError, SliceSettings

from .helpers import (
    HOME,
    NOZZLE_MM,
    axis_of,
    box_mesh,
    drum,
    plate_of,
    settings,
)

MOVED = Transform.from_parts((120.0, 60.0, 0.0), (0.0, 0.0, 37.0))
PATTERNS = [
    "cubic",
    pytest.param("gyroid", marks=pytest.mark.slow),
    pytest.param("grid", marks=pytest.mark.slow),
    pytest.param("rectilinear", marks=pytest.mark.slow),
]
GRAMS_PER_MM3 = 1.24e-3 * 0.98
INSIDE = (75.0, 90.0, 4.0)
FAR = (200.0, 200.0, 0.0)


@functools.cache
def _balanced() -> Balanced:
    body = drum()
    return balance_part(plate_of(body), body, axis_of(body), settings(), nozzle_mm=NOZZLE_MM)


def small_modifier(at: tuple[float, float, float]) -> Body:
    """A modifier 4 mm across (a bigger one would cover the whole part)."""
    body = body_from_mesh("mod", "mod", box_mesh(4.0, 4.0, 4.0), role=Role.MODIFIER)
    moved = body.with_transform(Transform.from_parts(at))
    return dataclasses.replace(moved, infill_density_pct=60.0)


def norm(v: object) -> float:
    return float(np.linalg.norm(np.asarray(v)))


# ------------------------------------------------------------------------ balance_part
def test_the_drum_starts_off_balance() -> None:
    before = _balanced().before
    assert norm(before.offset_mm) > 0.1
    assert norm(before.wobble_mm5) > 10.0


@pytest.mark.parametrize("pattern", PATTERNS)
def test_the_second_slice_is_balanced_with_every_pattern(pattern: str) -> None:
    body = drum()
    result = balance_part(
        plate_of(body), body, axis_of(body), settings(pattern), nozzle_mm=NOZZLE_MM
    )
    assert norm(result.before.offset_mm) > 0.1
    assert norm(result.after.offset_mm) < 0.001
    assert norm(result.after.wobble_mm5) < 0.01 * norm(result.before.wobble_mm5)
    assert result.plan.corrected == pytest.approx(1.0)


def test_the_returned_part_carries_the_balance_that_was_measured() -> None:
    result = _balanced()
    body = drum()
    balance = result.body.balance
    assert balance is not None
    assert balance.home == body.transform
    assert balance.goal is BalanceGoal.EITHER
    assert balance.target_g is None
    assert balance.widths == result.plan.field
    own = axis_of(body).seen_from(body.transform)
    assert balance.axis_point == pytest.approx(own.point, abs=1e-9)
    assert balance.axis_direction == pytest.approx(own.direction, abs=1e-12)
    assert balance.fingerprint == fingerprint(plate_of(body), body, settings())


def test_the_part_is_the_same_apart_from_its_balance() -> None:
    result = _balanced()
    assert dataclasses.replace(result.body, balance=None) == drum()
    assert result.body.transform == HOME


def test_slicing_the_returned_part_gives_the_numbers_that_were_reported() -> None:
    result = _balanced()
    spin = measure_part(plate_of(result.body), result.body, axis_of(result.body), settings())
    assert spin.volume_mm3 == pytest.approx(result.after.volume_mm3, rel=1e-9)
    assert spin.offset_mm == pytest.approx(result.after.offset_mm, abs=1e-9)
    assert spin.wobble_mm5 == pytest.approx(result.after.wobble_mm5, abs=1e-6)


def test_the_plan_reports_what_was_added_and_taken_away() -> None:
    result = _balanced()
    assert result.plan.added_mm3 > 0.0
    assert result.plan.removed_mm3 > 0.0
    assert result.after.volume_mm3 == pytest.approx(
        result.before.volume_mm3 + result.plan.added_mm3 - result.plan.removed_mm3, rel=0.02
    )


def test_add_never_makes_the_part_lighter_and_remove_never_heavier() -> None:
    body = drum()
    plate = plate_of(body)
    added = balance_part(
        plate, body, axis_of(body), settings(), nozzle_mm=NOZZLE_MM, goal=BalanceGoal.ADD
    )
    removed = balance_part(
        plate, body, axis_of(body), settings(), nozzle_mm=NOZZLE_MM, goal=BalanceGoal.REMOVE
    )
    assert added.after.volume_mm3 >= added.before.volume_mm3 - 1e-6
    assert removed.after.volume_mm3 <= removed.before.volume_mm3 + 1e-6
    assert added.plan.removed_mm3 == 0.0
    assert removed.plan.added_mm3 == 0.0
    for result in (added, removed):
        assert norm(result.after.offset_mm) < norm(result.before.offset_mm)
        assert result.body.balance is not None


def test_weight_gives_the_part_the_weight_asked_for() -> None:
    body = drum()
    plain = _balanced().before.volume_mm3
    target_g = (plain + 12.0) * GRAMS_PER_MM3
    result = balance_part(
        plate_of(body),
        body,
        axis_of(body),
        settings(),
        nozzle_mm=NOZZLE_MM,
        goal=BalanceGoal.WEIGHT,
        target_g=target_g,
        grams_per_mm3=GRAMS_PER_MM3,
    )
    assert result.after.volume_mm3 * GRAMS_PER_MM3 == pytest.approx(target_g, rel=0.002)
    assert norm(result.after.offset_mm) < 0.1
    assert result.body.balance is not None
    assert result.body.balance.goal is BalanceGoal.WEIGHT
    assert result.body.balance.target_g == target_g


def test_a_weight_out_of_reach_says_what_is_in_reach() -> None:
    body = drum()
    plain = _balanced().before.volume_mm3
    with pytest.raises(WeightOutOfReach) as error:
        balance_part(
            plate_of(body),
            body,
            axis_of(body),
            settings(),
            nozzle_mm=NOZZLE_MM,
            goal=BalanceGoal.WEIGHT,
            target_g=3.0 * plain * GRAMS_PER_MM3,
            grams_per_mm3=GRAMS_PER_MM3,
        )
    assert error.value.lowest_mm3 < plain < error.value.highest_mm3
    assert error.value.highest_mm3 < 3.0 * plain


def test_a_part_that_was_balanced_before_is_balanced_anew_from_the_plain_part() -> None:
    first = _balanced()
    body = first.body
    again = balance_part(plate_of(body), body, axis_of(body), settings(), nozzle_mm=NOZZLE_MM)
    assert again.before.volume_mm3 == pytest.approx(first.before.volume_mm3, rel=1e-9)
    assert again.before.offset_mm == pytest.approx(first.before.offset_mm, abs=1e-9)
    assert again.plan.field == first.plan.field


def test_other_parts_of_the_plate_do_not_matter() -> None:
    body = drum()
    other = drum("other", Transform.from_parts((150.0, 150.0, 0.0)))
    both = balance_part(plate_of(body, other), body, axis_of(body), settings(), nozzle_mm=NOZZLE_MM)
    assert both.plan.field == _balanced().plan.field
    assert both.after.offset_mm == pytest.approx(_balanced().after.offset_mm, abs=1e-9)


def test_a_modifier_inside_the_part_is_part_of_what_is_balanced() -> None:
    body = drum()
    result = balance_part(
        plate_of(body, small_modifier(INSIDE)),
        body,
        axis_of(body),
        settings(),
        nozzle_mm=NOZZLE_MM,
    )
    assert result.before.volume_mm3 > _balanced().before.volume_mm3  # denser there
    assert norm(result.after.offset_mm) < 0.01
    assert result.body.balance is not None
    assert _balanced().body.balance is not None
    assert result.body.balance.fingerprint != _balanced().body.balance.fingerprint  # type: ignore[union-attr]


def test_a_part_with_all_infill_has_none_to_change() -> None:
    body = drum()
    with pytest.raises(BalanceError, match="sparse infill"):
        balance_part(
            plate_of(body), body, axis_of(body), settings(density=100.0), nozzle_mm=NOZZLE_MM
        )


def test_a_weight_needs_the_target_and_what_the_plastic_weighs() -> None:
    body = drum()
    args = (plate_of(body), body, axis_of(body), settings())
    with pytest.raises(ValueError, match="target_g"):
        balance_part(*args, nozzle_mm=NOZZLE_MM, goal=BalanceGoal.WEIGHT, grams_per_mm3=0.001)
    with pytest.raises(ValueError, match="grams_per_mm3"):
        balance_part(*args, nozzle_mm=NOZZLE_MM, goal=BalanceGoal.WEIGHT, target_g=10.0)
    with pytest.raises(ValueError, match="grams_per_mm3"):
        balance_part(
            *args,
            nozzle_mm=NOZZLE_MM,
            goal=BalanceGoal.WEIGHT,
            target_g=10.0,
            grams_per_mm3=-0.001,
        )


@pytest.mark.parametrize("goal", [BalanceGoal.EITHER, BalanceGoal.ADD, BalanceGoal.REMOVE])
def test_a_target_is_only_for_the_weight_goal(goal: BalanceGoal) -> None:
    body = drum()
    with pytest.raises(ValueError, match="target_g"):
        balance_part(
            plate_of(body),
            body,
            axis_of(body),
            settings(),
            nozzle_mm=NOZZLE_MM,
            goal=goal,
            target_g=10.0,
            grams_per_mm3=0.001,
        )


def test_cancelling_stops_the_balancing() -> None:
    body = drum()
    with pytest.raises(SliceCancelled):
        balance_part(
            plate_of(body),
            body,
            axis_of(body),
            settings(),
            nozzle_mm=NOZZLE_MM,
            cancel=lambda: True,
        )


def test_a_part_without_a_tooth_has_almost_no_offset() -> None:
    body = drum(tooth=False)
    spin = measure_part(plate_of(body), body, axis_of(body), settings())
    assert norm(spin.offset_mm) < 0.05


# ------------------------------------------------------------------------ measure_part
def test_measuring_a_part_without_a_balance_gives_what_balancing_saw_before() -> None:
    body = drum()
    spin = measure_part(plate_of(body), body, axis_of(body), settings())
    before = _balanced().before
    assert spin.volume_mm3 == pytest.approx(before.volume_mm3, rel=1e-12)
    assert spin.offset_mm == pytest.approx(before.offset_mm, abs=1e-9)
    assert spin.wobble_mm5 == pytest.approx(before.wobble_mm5, abs=1e-6)
    assert spin.center_mm == pytest.approx(before.center_mm, abs=1e-9)


def test_measuring_a_balanced_part_gives_what_balancing_saw_after() -> None:
    result = _balanced()
    spin = measure_part(plate_of(result.body), result.body, axis_of(result.body), settings())
    assert spin.volume_mm3 == pytest.approx(result.after.volume_mm3, rel=1e-12)
    assert spin.offset_mm == pytest.approx(result.after.offset_mm, abs=1e-9)
    assert spin.center_mm == pytest.approx(result.after.center_mm, abs=1e-9)


def moved_axis(axis: Axis) -> Axis:
    """The same axis of the part (that of the drum at HOME), after it moved to MOVED."""
    return axis.seen_from(HOME).placed(MOVED)


def test_a_balanced_part_measures_the_same_wherever_it_lies_on_the_bed() -> None:
    result = _balanced()
    here = measure_part(plate_of(result.body), result.body, axis_of(result.body), settings())
    body = result.body.with_transform(MOVED)
    there = measure_part(plate_of(body), body, moved_axis(axis_of(result.body)), settings())
    assert there.volume_mm3 == pytest.approx(here.volume_mm3, rel=1e-9)
    assert norm(there.offset_mm) == pytest.approx(norm(here.offset_mm), abs=1e-6)
    assert norm(there.wobble_mm5) == pytest.approx(norm(here.wobble_mm5), abs=1e-4)
    # the center of mass moved with the part
    back = np.linalg.solve(MOVED.matrix, np.append(there.center_mm, 1.0))[:3]
    start = np.linalg.solve(HOME.matrix, np.append(here.center_mm, 1.0))[:3]
    assert back == pytest.approx(start, abs=1e-6)


def test_a_part_that_prints_nothing_cannot_be_measured() -> None:
    body = drum()
    sunk = body.with_transform(Transform.from_parts((70.0, 90.0, -100.0)))
    with pytest.raises((SliceError, BalanceError)):
        measure_part(plate_of(sunk), sunk, axis_of(body), settings())


# ------------------------------------------------------------------------ fingerprint
def print_of(part: Body, *others: Body, config: SliceSettings | None = None) -> str:
    return fingerprint(plate_of(part, *others), part, config or settings())


def test_a_fingerprint_is_a_stable_hex_digest() -> None:
    first = print_of(drum())
    assert first == print_of(drum())
    assert len(first) == 64
    int(first, 16)


def with_balance_at_home(body: Body, home: Transform = HOME) -> Body:
    """The part with a balance made where ``home`` is (only its home matters here)."""
    balance = Balance(
        home,
        np.zeros(3),
        np.array([0.0, 0.0, 1.0]),
        BalanceGoal.EITHER,
        WidthField(np.zeros(3), 5.0, np.ones((2, 2, 2))),
    )
    return dataclasses.replace(body, balance=balance)


def test_moving_a_balanced_part_on_the_bed_does_not_change_the_fingerprint() -> None:
    plain = print_of(with_balance_at_home(drum()))
    for there in (
        Transform.from_parts((10.0, 20.0, 0.0)),
        Transform.from_parts((200.0, 30.0, 0.0), (0.0, 0.0, 77.0)),
        MOVED,
    ):
        assert print_of(with_balance_at_home(drum(transform=there))) == plain


def test_turning_a_balanced_part_about_z_does_not_change_it_either() -> None:
    plain = print_of(with_balance_at_home(drum()))
    for angle in (1.0, 90.0, 180.0, -45.5):
        body = drum(transform=Transform.from_parts((70.0, 90.0, 0.0), (0.0, 0.0, angle)))
        assert print_of(with_balance_at_home(body)) == plain


def test_an_unbalanced_part_has_a_fingerprint_that_follows_its_place() -> None:
    plain = print_of(drum())
    assert print_of(drum(transform=Transform.from_parts((10.0, 20.0, 0.0)))) != plain
    assert print_of(drum(transform=MOVED)) != plain
    turned = drum(transform=Transform.from_parts((70.0, 90.0, 0.0), (0.0, 0.0, 90.0)))
    assert print_of(turned) != plain


def test_a_balanced_part_is_judged_where_it_was_balanced_not_where_it_was_first_placed() -> None:
    elsewhere = Transform.from_parts((10.0, 20.0, 0.0), (0.0, 0.0, 40.0))
    at_home = print_of(with_balance_at_home(drum(), HOME))
    assert print_of(with_balance_at_home(drum(transform=elsewhere), elsewhere)) != at_home


def test_renaming_does_not_change_it() -> None:
    body = drum()
    assert print_of(dataclasses.replace(body, name="something else", id="other")) == print_of(body)


def test_the_other_parts_do_not_change_it() -> None:
    body = drum()
    other = drum("other", Transform.from_parts((150.0, 150.0, 0.0)))
    assert print_of(body, other) == print_of(body)


@pytest.mark.parametrize(
    "change",
    [
        {"outer_wall_speed_mm_s": 111.0},
        {"inner_wall_speed_mm_s": 111.0},
        {"solid_infill_speed_mm_s": 111.0},
        {"sparse_infill_speed_mm_s": 111.0},
        {"travel_speed_mm_s": 111.0},
        {"initial_layer_speed_mm_s": 11.0},
        {"top_surface_speed_mm_s": 111.0},
        {"z_hop_mm": 0.9},
        {"reduce_infill_retraction": False},
        {"brim_type": "outer"},
        {"brim_width_mm": 9.0},
    ],
    ids=lambda c: next(iter(c)),
)
def test_speeds_and_brim_do_not_change_it(change: dict[str, object]) -> None:
    body = drum()
    other = dataclasses.replace(settings(), **change)  # type: ignore[arg-type]
    assert print_of(body, config=other) == print_of(body)


@pytest.mark.parametrize(
    "change",
    [
        {"wall_loops": 3},
        {"sparse_infill_density_pct": 20.0},
        {"layer_height_mm": 0.16},
        {"sparse_infill_pattern": "grid"},
        {"line_width_mm": 0.45},
        {"top_shell_layers": 4},
    ],
    ids=lambda c: next(iter(c)),
)
def test_walls_density_layer_height_and_the_like_change_it(change: dict[str, object]) -> None:
    body = drum()
    other = dataclasses.replace(settings(), **change)  # type: ignore[arg-type]
    assert print_of(body, config=other) != print_of(body)


def test_a_tilt_changes_it() -> None:
    plain = print_of(drum())
    for rotation in ((5.0, 0.0, 0.0), (0.0, 5.0, 0.0)):
        assert print_of(drum(transform=Transform.from_parts((70.0, 90.0, 0.0), rotation))) != plain


def test_a_scale_changes_it() -> None:
    scaled = drum(
        transform=Transform.from_parts((70.0, 90.0, 0.0), (0.0, 0.0, 0.0), (1.1, 1.1, 1.0))
    )
    assert print_of(scaled) != print_of(drum())


def test_a_different_shape_changes_it() -> None:
    assert print_of(drum(tooth=False)) != print_of(drum())


def test_a_modifier_inside_the_part_changes_it() -> None:
    body = drum()
    assert print_of(body, small_modifier(INSIDE)) != print_of(body)


def test_a_modifier_far_away_does_not() -> None:
    body = drum()
    assert print_of(body, small_modifier(FAR)) == print_of(body)


def test_a_modifier_with_other_settings_changes_it() -> None:
    body = drum()
    light = small_modifier(INSIDE)
    heavy = dataclasses.replace(light, infill_density_pct=40.0)
    assert print_of(body, light) != print_of(body, heavy)


def test_a_hidden_modifier_does_not_count() -> None:
    body = drum()
    hidden = dataclasses.replace(small_modifier(INSIDE), visible=False)
    assert print_of(body, hidden) == print_of(body)


def test_the_fingerprint_of_a_balanced_part_is_the_one_it_was_balanced_with() -> None:
    body = _balanced().body
    assert body.balance is not None
    assert print_of(body) == body.balance.fingerprint
    assert print_of(body.with_transform(MOVED)) == body.balance.fingerprint


def test_a_modifier_that_moves_with_the_part_gives_the_same_fingerprint() -> None:
    body = drum()
    result = balance_part(
        plate_of(body, small_modifier(INSIDE)),
        body,
        axis_of(body),
        settings(),
        nozzle_mm=NOZZLE_MM,
    )
    turn = MOVED.matrix @ np.linalg.inv(HOME.matrix)
    modifier = small_modifier(INSIDE)
    carried = modifier.with_transform(Transform(turn @ modifier.transform.matrix))
    moved = result.body.with_transform(MOVED)
    assert out_of_date(plate_of(moved, carried), moved, settings()) is False


# ------------------------------------------------------------------------ out_of_date
def test_a_part_without_a_balance_is_never_out_of_date() -> None:
    assert out_of_date(plate_of(drum()), drum(), settings()) is False


def test_a_fresh_balance_is_up_to_date() -> None:
    body = _balanced().body
    assert out_of_date(plate_of(body), body, settings()) is False


def test_moving_renaming_or_other_speeds_keep_it_up_to_date() -> None:
    body = _balanced().body
    for other in (body.with_transform(MOVED), dataclasses.replace(body, name="renamed")):
        assert out_of_date(plate_of(other), other, settings()) is False
    fast = dataclasses.replace(settings(), outer_wall_speed_mm_s=99.0, brim_type="outer")
    assert out_of_date(plate_of(body), body, fast) is False


def test_other_settings_make_it_out_of_date() -> None:
    body = _balanced().body
    for change in (
        {"wall_loops": 3},
        {"sparse_infill_density_pct": 25.0},
        {"layer_height_mm": 0.12},
    ):
        other = dataclasses.replace(settings(), **change)
        assert out_of_date(plate_of(body), body, other) is True


def test_a_tilt_or_a_modifier_inside_makes_it_out_of_date() -> None:
    body = _balanced().body
    tilted = body.with_transform(Transform.from_parts((70.0, 90.0, 0.0), (4.0, 0.0, 0.0)))
    assert out_of_date(plate_of(tilted), tilted, settings()) is True
    assert out_of_date(plate_of(body, small_modifier(INSIDE)), body, settings()) is True
    assert out_of_date(plate_of(body, small_modifier(FAR)), body, settings()) is False
