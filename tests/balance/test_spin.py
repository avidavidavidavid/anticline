"""Tests for ``anticline.balance.spin``: offset, wobble and what they do to the axle.

The properties follow from the definitions in the module's docstring: the offset is the
centre of mass minus its shadow on the axis, the wobble is ``sum(t r dm)`` plus the bead's own
``v dt dr / 12``. Known values are worked out by hand in comments.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np
import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.balance.axis import Axis
from anticline.balance.mass import move_masses, part_of_moves
from anticline.balance.spin import Spin, spin_of, spin_of_beads
from anticline.model.transform import rotation_matrix
from anticline.toolpath.ir import Feature, Toolpath, ToolpathBuilder

F64 = NDArray[np.float64]
Bead = tuple[float, tuple[float, float, float], tuple[float, float, float]]

vec3 = st.tuples(*[st.floats(-50.0, 50.0)] * 3)
run3 = st.tuples(*[st.floats(-5.0, 5.0)] * 3)
beads_st = st.lists(st.tuples(st.floats(0.1, 100.0), vec3, run3), min_size=1, max_size=8)
direction_st = st.tuples(*[st.floats(-1.0, 1.0)] * 3).filter(
    lambda v: float(np.linalg.norm(v)) > 0.2
)
angles_st = st.tuples(*[st.floats(-180.0, 180.0)] * 3)


def arrays(beads: Sequence[Bead]) -> tuple[F64, F64, F64]:
    volumes = np.array([b[0] for b in beads])
    centers = np.array([b[1] for b in beads])
    lengths = np.array([b[2] for b in beads])
    return volumes, centers, lengths


def axis_of(point: tuple[float, float, float], direction: tuple[float, float, float]) -> Axis:
    unit = np.array(direction) / np.linalg.norm(direction)
    return Axis(np.array(point), unit)


def spin(beads: Sequence[Bead], axis: Axis) -> Spin:
    result = spin_of_beads(*arrays(beads), axis)
    assert result is not None
    return result


def close(a: F64, b: F64, scale: float = 1.0) -> bool:
    """Equal to float64 rounding of sums of magnitude ``scale``."""
    return bool(np.allclose(a, b, rtol=1e-9, atol=1e-9 * max(scale, 1.0)))


def scale_of(beads: Sequence[Bead]) -> float:
    """A size for the wobble sums, so tolerances follow the data."""
    return float(sum(b[0] * (np.abs(b[1]).max() + 60.0) ** 2 for b in beads))


Z_AXIS = Axis(np.zeros(3), np.array([0.0, 0.0, 1.0]))


# ------------------------------------------------------------------ properties
@given(beads=beads_st, point=vec3, direction=direction_st)
def test_beads_mirrored_through_the_axis_at_the_same_height_have_no_offset_and_no_wobble(
    beads: list[Bead], point: tuple[float, float, float], direction: tuple[float, float, float]
) -> None:
    axis = axis_of(point, direction)
    d, p = axis.direction, axis.point
    mirrored: list[Bead] = []
    for volume, centre, run in beads:
        c, r = np.array(centre), np.array(run)
        along = p + ((c - p) @ d) * d
        mirrored.append((volume, tuple(2.0 * along - c), tuple(2.0 * (r @ d) * d - r)))
    result = spin([*beads, *mirrored], axis)
    scale = scale_of(beads)
    assert close(result.offset_mm, np.zeros(3), scale)
    assert close(result.wobble_mm5, np.zeros(3), scale)
    assert result.volume_mm3 == pytest.approx(2.0 * sum(b[0] for b in beads), rel=1e-12)


@given(beads=beads_st, point=vec3, direction=direction_st)
def test_the_offset_is_the_center_of_mass_minus_its_shadow_on_the_axis(
    beads: list[Bead], point: tuple[float, float, float], direction: tuple[float, float, float]
) -> None:
    axis = axis_of(point, direction)
    volumes, centers, _lengths = arrays(beads)
    com = (volumes[:, None] * centers).sum(axis=0) / volumes.sum()
    shadow = axis.point + ((com - axis.point) @ axis.direction) * axis.direction
    result = spin(beads, axis)
    assert close(result.offset_mm, com - shadow, scale_of(beads))
    assert abs(float(result.offset_mm @ axis.direction)) < 1e-9 * (1.0 + 60.0)
    assert result.volume_mm3 == pytest.approx(volumes.sum(), rel=1e-12)


@given(
    beads=beads_st,
    point=vec3,
    direction=direction_st,
    slide=st.floats(-100.0, 100.0),
    side=vec3,
)
def test_moving_the_axis_point_along_the_axis_changes_nothing_and_sideways_shifts_the_offset(
    beads: list[Bead],
    point: tuple[float, float, float],
    direction: tuple[float, float, float],
    slide: float,
    side: tuple[float, float, float],
) -> None:
    axis = axis_of(point, direction)
    d = axis.direction
    base = spin(beads, axis)
    scale = scale_of(beads)
    along = spin(beads, Axis(axis.point + slide * d, d))
    assert close(along.offset_mm, base.offset_mm, scale)
    assert close(along.wobble_mm5, base.wobble_mm5, scale)
    sideways = np.array(side) - (np.array(side) @ d) * d  # straight across
    moved = spin(beads, Axis(axis.point + sideways, d))
    assert close(moved.offset_mm, base.offset_mm - sideways, scale)
    assert close(moved.wobble_mm5, base.wobble_mm5, scale)


@given(beads=beads_st, point=vec3, direction=direction_st, angles=angles_st)
def test_turning_beads_and_axis_together_turns_offset_and_wobble_with_them(
    beads: list[Bead],
    point: tuple[float, float, float],
    direction: tuple[float, float, float],
    angles: tuple[float, float, float],
) -> None:
    turn = rotation_matrix(*angles)
    axis = axis_of(point, direction)
    base = spin(beads, axis)
    turned_beads: list[Bead] = [
        (v, tuple(turn @ np.array(c)), tuple(turn @ np.array(r))) for v, c, r in beads
    ]
    turned_axis = Axis(turn @ axis.point, turn @ axis.direction)
    turned = spin(turned_beads, turned_axis)
    scale = scale_of(beads)
    assert close(turned.offset_mm, turn @ base.offset_mm, scale)
    assert close(turned.wobble_mm5, turn @ base.wobble_mm5, scale)
    assert turned.volume_mm3 == pytest.approx(base.volume_mm3, rel=1e-12)


@given(beads=beads_st, point=vec3, direction=direction_st, k=st.floats(0.1, 20.0))
def test_scaling_all_volumes_leaves_the_offset_and_scales_the_wobble(
    beads: list[Bead],
    point: tuple[float, float, float],
    direction: tuple[float, float, float],
    k: float,
) -> None:
    axis = axis_of(point, direction)
    base = spin(beads, axis)
    scaled = spin([(v * k, c, r) for v, c, r in beads], axis)
    scale = scale_of(beads) * k
    assert close(scaled.offset_mm, base.offset_mm, scale)
    assert close(scaled.wobble_mm5, k * base.wobble_mm5, scale)
    assert scaled.volume_mm3 == pytest.approx(k * base.volume_mm3, rel=1e-12)


@given(beads=beads_st, point=vec3, direction=direction_st)
def test_reversing_the_axis_keeps_the_offset_and_flips_the_wobble(
    beads: list[Bead], point: tuple[float, float, float], direction: tuple[float, float, float]
) -> None:
    axis = axis_of(point, direction)
    base = spin(beads, axis)
    flipped = spin(beads, Axis(axis.point, -axis.direction))
    scale = scale_of(beads)
    assert close(flipped.offset_mm, base.offset_mm, scale)
    assert close(flipped.wobble_mm5, -base.wobble_mm5, scale)


@settings(deadline=None)
@given(
    start=vec3,
    end=vec3,
    volume=st.floats(0.1, 100.0),
    pieces=st.integers(2, 12),
    point=st.tuples(st.floats(-50, 50), st.floats(-50, 50), st.just(0.0)),
)
def test_cutting_an_even_slanted_bead_into_pieces_changes_neither_result(
    start: tuple[float, float, float],
    end: tuple[float, float, float],
    volume: float,
    pieces: int,
    point: tuple[float, float, float],
) -> None:
    a, b = np.array(start), np.array(end)
    run = b - a
    # A slanted bead about an upright axis: it runs both along and across it.
    assume(abs(run[2]) > 0.5 and float(np.hypot(run[0], run[1])) > 0.5)
    axis = Axis(np.array(point), np.array([0.0, 0.0, 1.0]))
    whole = spin([(volume, tuple((a + b) / 2.0), tuple(run))], axis)
    cut = [
        (volume / pieces, tuple(a + (i + 0.5) / pieces * run), tuple(run / pieces))
        for i in range(pieces)
    ]
    parts = spin(cut, axis)
    scale = volume * (np.abs(a).max() + np.abs(b).max() + 60.0) ** 2
    assert close(parts.offset_mm, whole.offset_mm, scale)
    assert close(parts.wobble_mm5, whole.wobble_mm5, scale)
    assert parts.volume_mm3 == pytest.approx(volume, rel=1e-12)


def test_a_slanted_bead_has_a_wobble_of_its_own_by_hand() -> None:
    # One bead from (0, 0, 0) to (6, 0, 12): centre (3, 0, 6), run (6, 0, 12), volume 12.
    # About the Z axis through the origin there is no other bead, so t = 0 and the bead's own
    # term is all there is: v * dt * dr / 12 = 12 * 12 * (6, 0, 0) / 12 = (72, 0, 0).
    result = spin([(12.0, (3.0, 0.0, 6.0), (6.0, 0.0, 12.0))], Z_AXIS)
    assert result.offset_mm.tolist() == [3.0, 0.0, 0.0]
    assert result.wobble_mm5 == pytest.approx([72.0, 0.0, 0.0], abs=1e-12)


def test_a_bead_along_the_axis_or_across_it_has_no_wobble_of_its_own() -> None:
    along = spin([(5.0, (1.0, 0.0, 4.0), (0.0, 0.0, 8.0))], Z_AXIS)
    across = spin([(5.0, (1.0, 0.0, 4.0), (6.0, 0.0, 0.0))], Z_AXIS)
    assert along.wobble_mm5 == pytest.approx([0.0, 0.0, 0.0], abs=1e-12)
    assert across.wobble_mm5 == pytest.approx([0.0, 0.0, 0.0], abs=1e-12)


# --------------------------------------------------------------------- by hand
def test_two_equal_point_beads_on_opposite_sides_at_different_heights() -> None:
    # Volume 3 each, at (+10, 0, 8) and (-10, 0, 2); axis: Z through the origin.
    # Offset: the beads' centre of mass is (0, 0, 5): on the axis, so 0.
    # Along the axis counted from the centre of mass: +3 and -3.
    # Wobble = 3*(+3)*(+10, 0, 0) + 3*(-3)*(-10, 0, 0) = (90, 0, 0) + (90, 0, 0) = (180, 0, 0),
    # which is volume * r * height difference = 3 * 10 * 6, pointing at the upper bead.
    result = spin(
        [(3.0, (10.0, 0.0, 8.0), (0.0, 0.0, 0.0)), (3.0, (-10.0, 0.0, 2.0), (0.0, 0.0, 0.0))],
        Z_AXIS,
    )
    assert result.volume_mm3 == 6.0
    assert result.offset_mm == pytest.approx([0.0, 0.0, 0.0], abs=1e-12)
    assert result.wobble_mm5 == pytest.approx([180.0, 0.0, 0.0], abs=1e-12)


def test_the_wobble_points_at_the_upper_bead_and_follows_it_when_they_swap() -> None:
    low_right = spin(
        [(1.0, (5.0, 0.0, 0.0), (0.0, 0.0, 0.0)), (1.0, (-5.0, 0.0, 4.0), (0.0, 0.0, 0.0))],
        Z_AXIS,
    )
    assert low_right.wobble_mm5[0] < 0.0  # the upper bead is on the left
    assert low_right.wobble_mm5 == pytest.approx([-20.0, 0.0, 0.0], abs=1e-12)
    flipped = spin(
        [(1.0, (5.0, 0.0, 0.0), (0.0, 0.0, 0.0)), (1.0, (-5.0, 0.0, 4.0), (0.0, 0.0, 0.0))],
        Axis(np.zeros(3), np.array([0.0, 0.0, -1.0])),
    )
    assert flipped.wobble_mm5 == pytest.approx([20.0, 0.0, 0.0], abs=1e-12)


def test_one_bead_beside_the_axis() -> None:
    # Volume 5 at (3, 4, 2): straight across from the axis is (3, 4, 0); a single bead has
    # no spread along the axis, so no wobble.
    result = spin([(5.0, (3.0, 4.0, 2.0), (0.0, 0.0, 0.0))], Z_AXIS)
    assert result.volume_mm3 == 5.0
    assert result.offset_mm.tolist() == [3.0, 4.0, 0.0]
    assert result.wobble_mm5.tolist() == [0.0, 0.0, 0.0]


def test_a_bead_on_the_axis_has_no_offset() -> None:
    result = spin([(5.0, (0.0, 0.0, 7.0), (0.0, 0.0, 2.0))], Z_AXIS)
    assert result.offset_mm.tolist() == [0.0, 0.0, 0.0]
    assert result.wobble_mm5.tolist() == [0.0, 0.0, 0.0]


def test_a_tilted_axis_gives_the_same_as_a_turned_part() -> None:
    d = np.array([1.0, 0.0, 1.0]) / math.sqrt(2.0)
    beads: list[Bead] = [(2.0, (4.0, 3.0, 0.0), (0.0, 0.0, 0.0))]
    result = spin(beads, Axis(np.zeros(3), d))
    # (4, 3, 0) minus its shadow (2, 0, 2) on the axis: (2, 3, -2).
    assert result.offset_mm == pytest.approx([2.0, 3.0, -2.0], abs=1e-12)


def test_no_volume_gives_nothing() -> None:
    assert spin_of_beads(np.zeros(0), np.zeros((0, 3)), np.zeros((0, 3)), Z_AXIS) is None
    assert (
        spin_of_beads(np.zeros(2), np.ones((2, 3)), np.ones((2, 3)), Z_AXIS) is None
    )  # beads of volume 0 print nothing


# ---------------------------------------------------------------------- spin_of
def two_lines() -> Toolpath:
    builder = ToolpathBuilder()
    builder.extrude(
        [[10.0, 0.0, 1.0], [20.0, 0.0, 1.0]],
        width=0.42,
        height=0.2,
        feed=50,
        feature=Feature.OUTER_WALL,
        layer=0,
    )
    builder.extrude(
        [[-10.0, 0.0, 3.0], [-20.0, 0.0, 3.0]],
        width=0.42,
        height=0.2,
        feed=50,
        feature=Feature.OUTER_WALL,
        layer=0,
    )
    return builder.build()


def test_spin_of_takes_only_the_chosen_moves() -> None:
    tp = two_lines()
    volumes, centers = move_masses(tp)
    first = tp.extruding.copy()
    first[1:] = False  # the first move only: the first line
    first[0] = True
    only = spin_of(tp, first, Z_AXIS)
    assert only is not None
    assert only.volume_mm3 == pytest.approx(volumes[0], rel=1e-12)
    assert only.offset_mm == pytest.approx([centers[0][0], centers[0][1], 0.0], abs=1e-9)
    both = spin_of(tp, tp.extruding, Z_AXIS)
    assert both is not None
    assert both.volume_mm3 == pytest.approx(volumes.sum(), rel=1e-12)
    assert both.volume_mm3 > only.volume_mm3
    # The lines are equal beads on opposite sides, so the pair has no offset, only a wobble.
    assert both.offset_mm == pytest.approx([0.0, 0.0, 0.0], abs=1e-6)
    assert float(np.linalg.norm(both.wobble_mm5)) > 1.0
    assert centers[1][2] > centers[0][2]  # the second line is higher, and on the left (-x)
    assert both.wobble_mm5[0] < 0.0  # so the wobble points at it


def test_spin_of_equals_the_beads_version_of_the_same_moves() -> None:
    tp = two_lines()
    volumes, centers = move_masses(tp)
    lengths = np.diff(tp.pos, axis=0)
    axis = Axis(np.array([1.0, 2.0, 0.0]), np.array([0.0, 0.0, 1.0]))
    chosen = tp.extruding
    expected = spin_of_beads(volumes[chosen], centers[chosen], lengths[chosen], axis)
    got = spin_of(tp, chosen, axis)
    assert expected is not None
    assert got is not None
    assert got.volume_mm3 == expected.volume_mm3
    assert np.array_equal(got.offset_mm, expected.offset_mm)
    assert np.array_equal(got.wobble_mm5, expected.wobble_mm5)


def test_spin_of_is_none_when_no_move_is_chosen() -> None:
    tp = two_lines()
    assert spin_of(tp, np.zeros(len(tp) - 1, dtype=bool), Z_AXIS) is None


def test_spin_of_is_none_for_a_toolpath_of_travel_only() -> None:
    builder = ToolpathBuilder()
    builder.travel_to([[0.0, 0.0, 5.0], [30.0, 0.0, 5.0], [30.0, 20.0, 5.0]], feed=100.0)
    tp = builder.build()
    assert spin_of(tp, np.ones(len(tp) - 1, dtype=bool), Z_AXIS) is None


def test_spin_of_is_none_when_the_chosen_moves_are_only_travel() -> None:
    tp = two_lines()
    chosen = ~tp.extruding
    assert chosen.any()
    assert spin_of(tp, chosen, Z_AXIS) is None


# ------------------------------------------------------------------- the axle's load
def test_the_pull_of_100_g_off_by_a_tenth_of_a_millimetre_at_10000_rpm() -> None:
    # 100 g = 0.1 kg; 0.1 mm = 1e-4 m; 10,000 rpm = 1047.2 rad/s, squared 1.0966e6 rad²/s².
    # F = m e w² = 0.1 * 1e-4 * 1.0966e6 = 10.97 N.
    density = 1.24
    volume = 100.0 / density * 1000.0  # mm³ of plastic that weigh 100 g
    result = Spin(volume, np.array([0.06, 0.08, 0.0]), np.zeros(3), np.zeros(3))
    assert result.force_n(10_000.0, density) == pytest.approx(10.97, rel=1e-3)


def test_doubling_the_speed_gives_four_times_the_pull() -> None:
    result = Spin(50_000.0, np.array([0.1, 0.0, 0.0]), np.zeros(3), np.zeros(3))
    slow, fast = result.force_n(3000.0, 1.24), result.force_n(6000.0, 1.24)
    assert fast == pytest.approx(4.0 * slow, rel=1e-12)


def test_the_pull_follows_volume_offset_density_and_flow_ratio() -> None:
    base = Spin(20_000.0, np.array([0.2, 0.0, 0.0]), np.zeros(3), np.zeros(3))
    force = base.force_n(5000.0, 1.24, 1.0)
    assert Spin(40_000.0, base.offset_mm, base.wobble_mm5, base.center_mm).force_n(
        5000.0, 1.24
    ) == (pytest.approx(2.0 * force, rel=1e-12))
    assert Spin(20_000.0, 3.0 * base.offset_mm, base.wobble_mm5, base.center_mm).force_n(
        5000.0, 1.24
    ) == (pytest.approx(3.0 * force, rel=1e-12))
    assert base.force_n(5000.0, 2.48) == pytest.approx(2.0 * force, rel=1e-12)
    assert base.force_n(5000.0, 1.24, 0.5) == pytest.approx(0.5 * force, rel=1e-12)
    assert base.force_n(0.0, 1.24) == 0.0


def test_a_part_with_no_offset_has_no_pull_and_no_wobble_no_couple() -> None:
    balanced = Spin(1000.0, np.zeros(3), np.zeros(3), np.zeros(3))
    assert balanced.force_n(10_000.0, 1.24) == 0.0
    assert balanced.couple_n_mm(10_000.0, 1.24) == 0.0


def test_the_couple_by_hand() -> None:
    # Wobble (3000, 4000, 0) mm³ mm² has length 5000. At 1 g/cm³ (1e-6 kg/mm³) that is
    # 5000 * 1e-6 = 5e-3 kg mm². At 600 rpm, w = 62.83 rad/s and w² = 3947.8 rad²/s².
    # 5e-3 kg mm² * 3947.8 = 19.74 kg mm²/s² = 19.74e-3 N mm (1 kg mm²/s² = 1e-3 N mm).
    result = Spin(1.0, np.zeros(3), np.array([3000.0, 4000.0, 0.0]), np.zeros(3))
    assert result.couple_n_mm(600.0, 1.0) == pytest.approx(0.01973921, rel=1e-6)


def test_the_couple_is_four_times_at_double_speed_and_linear_in_the_flow_ratio() -> None:
    result = Spin(1.0, np.zeros(3), np.array([0.0, 0.0, 7000.0]), np.zeros(3))
    base = result.couple_n_mm(1200.0, 1.24, 1.0)
    assert result.couple_n_mm(2400.0, 1.24, 1.0) == pytest.approx(4.0 * base, rel=1e-12)
    assert result.couple_n_mm(1200.0, 1.24, 0.8) == pytest.approx(0.8 * base, rel=1e-12)
    assert result.couple_n_mm(1200.0, 2.48, 1.0) == pytest.approx(2.0 * base, rel=1e-12)


def test_the_flow_ratio_scales_the_pull_and_the_couple_the_same_way() -> None:
    result = Spin(8000.0, np.array([0.0, 0.3, 0.0]), np.array([100.0, 0.0, 200.0]), np.zeros(3))
    for ratio in (0.5, 0.98, 1.2):
        assert result.force_n(7000.0, 1.24, ratio) == pytest.approx(
            ratio * result.force_n(7000.0, 1.24), rel=1e-12
        )
        assert result.couple_n_mm(7000.0, 1.24, ratio) == pytest.approx(
            ratio * result.couple_n_mm(7000.0, 1.24), rel=1e-12
        )


# ------------------------------------------------------------------------ center_mm
def test_the_center_is_the_volume_weighted_mean_of_the_bead_centers() -> None:
    beads: list[Bead] = [
        (10.0, (1.0, 2.0, 3.0), (0.0, 0.0, 0.0)),
        (30.0, (5.0, 6.0, 7.0), (0.0, 0.0, 0.0)),
    ]
    result = spin(beads, Z_AXIS)
    assert result.center_mm == pytest.approx([4.0, 5.0, 6.0], abs=1e-12)
    assert result.center_mm.shape == (3,)
    assert result.center_mm.dtype == np.float64


@given(beads_st, vec3, direction_st)
@settings(max_examples=60, deadline=None)
def test_the_center_is_the_axis_point_plus_the_offset_plus_a_distance_along_the_axis(
    beads: list[Bead],
    point: tuple[float, float, float],
    direction: tuple[float, float, float],
) -> None:
    axis = axis_of(point, direction)
    result = spin(beads, axis)
    rest = result.center_mm - axis.point - result.offset_mm
    along = float(rest @ axis.direction)
    assert rest == pytest.approx(along * axis.direction, abs=1e-6)


@given(beads_st, vec3, direction_st)
@settings(max_examples=40, deadline=None)
def test_the_center_does_not_depend_on_the_axis(
    beads: list[Bead], point: tuple[float, float, float], direction: tuple[float, float, float]
) -> None:
    here = spin(beads, Z_AXIS)
    there = spin(beads, axis_of(point, direction))
    assert there.center_mm == pytest.approx(here.center_mm, abs=1e-9)


def test_the_center_of_a_toolpath_is_that_of_its_moves() -> None:
    tp = two_lines()
    volumes, centers = move_masses(tp)
    chosen = tp.extruding
    got = spin_of(tp, chosen, Z_AXIS)
    assert got is not None
    expected = (volumes[chosen] @ centers[chosen]) / volumes[chosen].sum()
    assert got.center_mm == pytest.approx(expected, abs=1e-9)


def test_the_center_equals_the_part_mass_center_of_a_sliced_part() -> None:
    import dataclasses

    from anticline.balance.mass import part_masses
    from anticline.slicing.planner import slice_plate

    from .helpers import axis_of as drum_axis
    from .helpers import drum, plate_of
    from .helpers import settings as drum_settings

    body = drum()
    other = dataclasses.replace(
        drum("other"), transform=body.transform.__class__.from_parts((150.0, 150.0, 0.0))
    )
    tp = slice_plate(plate_of(body, other), drum_settings()).toolpath
    masses = part_masses(tp, [body, other])
    for i, expected in enumerate(masses):
        assert expected is not None
        owner = part_of_moves(tp, [body, other]) == i
        got = spin_of(tp, owner, drum_axis(body))
        assert got is not None
        assert got.center_mm == pytest.approx(expected.center_mm, abs=1e-9)
        assert got.volume_mm3 == pytest.approx(expected.volume_mm3, rel=1e-12)
