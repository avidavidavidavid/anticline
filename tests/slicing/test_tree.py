"""Tests for ``anticline.slicing.tree``: branch growth, merging, walls and safety."""

from __future__ import annotations

import math

import numpy as np
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from anticline.slicing.geometry import Region
from anticline.slicing.supports import MIN_SUPPORT_MM2
from anticline.slicing.tree import (
    MAX_RADIUS_MM,
    TreePlan,
    _combine,
    _free,
    _interior_point,
    _merge,
    _Node,
    _seed_points,
    plan_tree,
    plan_tree_supports,
)

H = 0.2


def _box(x0: float, y0: float, x1: float, y1: float) -> Region:
    return Region.from_polygons([np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], float)])


def _plan(
    outlines: list[Region],
    *,
    angle: float = 45.0,
    threshold: float = 45.0,
    gap: float = 0.2,
    branch_radius: float = 0.8,
    max_radius: float = MAX_RADIUS_MM,
    merge: float = 1.2,
    seed_spacing: float = 1.0,
) -> TreePlan:
    return plan_tree(
        outlines,
        [H] * len(outlines),
        threshold_angle_deg=threshold,
        z_gap_mm=gap,
        branch_radius_mm=branch_radius,
        max_radius_mm=max_radius,
        merge_mm=merge,
        slope_deg=angle,
        seed_spacing_mm=seed_spacing,
    )


def _stepped() -> list[Region]:
    return [_box(0, 0, 10, 10)] * 5 + [_box(0, 0, 14, 10)] * 4


def _tall_stepped() -> list[Region]:
    return [_box(0, 0, 10, 10)] * 20 + [_box(0, 0, 14, 10)] * 4


def _two_seed_outlines() -> list[Region]:
    """A 3.8 x 2 mm overhang with exactly two seeds, 2 mm apart."""
    return [_box(0, 0, 10, 10)] * 5 + [_box(0, 0, 14, 2)] * 4


def test_a_straight_wall_has_no_branches() -> None:
    plan = _plan([_box(0, 0, 10, 10)] * 6)
    assert all(not layer for layer in plan.layers)


def test_branches_start_one_gap_below_the_overhang() -> None:
    plan = _plan(_stepped())
    assert plan.layers[3]
    assert not plan.layers[4]
    assert not plan.layers[5]


def test_branches_reach_the_bed_and_merge() -> None:
    plan = _plan(_stepped())
    at_seed = len(plan.layers[3])
    at_bed = len(plan.layers[0])
    assert at_seed > 1
    assert 0 < at_bed < at_seed


def test_radius_grows_toward_the_bed() -> None:
    plan = _plan(_stepped())
    top = max(node.radius for node in plan.layers[3])
    bottom = max(node.radius for node in plan.layers[0])
    assert bottom > top


def test_a_new_seed_starts_at_the_branch_radius() -> None:
    """Growth applies only to branches that already existed (review fix 3)."""
    plan = _plan(_stepped(), branch_radius=0.6, merge=0.0)
    assert plan.layers[3]
    assert all(node.radius == pytest.approx(0.6) for node in plan.layers[3])
    assert all(node.radius == pytest.approx(0.62) for node in plan.layers[2])


def test_branch_centres_stay_out_of_the_part() -> None:
    outlines = _stepped()
    plan = _plan(outlines)
    for k, nodes in enumerate(plan.layers):
        for node in nodes:
            assert not bool(outlines[k].contains(node.xy[None, :])[0])


def test_merge_moves_at_most_the_slope_step() -> None:
    nodes = [
        _Node(np.array([0.0, 0.0]), 0.8, 4),
        _Node(np.array([1.0, 0.0]), 0.8, 4),
    ]
    _merge(nodes, Region.empty(), merge_mm=1.2, max_step=0.2, max_radius_mm=MAX_RADIUS_MM)
    assert len(nodes) == 2
    assert nodes[0].xy[0] == pytest.approx(0.2, abs=1e-9)
    assert nodes[1].xy[0] == pytest.approx(0.8, abs=1e-9)


def test_merge_clusters_are_transitive() -> None:
    """A chain 0-1-2 at the merge distance is one cluster (review fix 4)."""
    nodes = [
        _Node(np.array([0.0, 0.0]), 0.8, 4),
        _Node(np.array([1.0, 0.0]), 0.8, 4),
        _Node(np.array([2.0, 0.0]), 0.8, 4),
    ]
    _merge(nodes, Region.empty(), merge_mm=1.1, max_step=2.0, max_radius_mm=MAX_RADIUS_MM)
    assert len(nodes) == 1
    assert nodes[0].xy[0] == pytest.approx(1.0, abs=1e-9)


def test_combine_never_crosses_a_thin_part_wall() -> None:
    """Two branches either side of a 0.4 mm wall stay separate (review fix 1)."""
    wall = _box(-0.2, -10.0, 0.2, 10.0)
    nodes = [
        _Node(np.array([-1.0, 0.0]), 0.5, 4),
        _Node(np.array([1.0, 0.0]), 0.5, 4),
    ]
    combined = _combine(nodes, tolerance_mm=10.0, part=wall, max_radius_mm=5.0)
    assert len(combined) == 2
    assert combined[0].xy[0] == pytest.approx(-1.0)
    assert combined[1].xy[0] == pytest.approx(1.0)


def test_free_sees_a_thin_island_between_samples() -> None:
    """The geometric test catches a sliver the old 16-point ring missed (fix 2)."""
    sliver = _box(0.3, -0.05, 0.5, 0.05)
    assert not _free(np.zeros(2), 0.8, sliver)
    assert _free(np.zeros(2), 0.8, _box(2.0, 2.0, 3.0, 3.0))


def test_seed_fallback_is_inside_a_narrow_overhang() -> None:
    """A narrow overhang gets an interior point, never a polygon vertex (fix 5)."""
    narrow = _box(0.0, 0.0, 0.6, 0.4)
    points = _seed_points(narrow, 1.0)
    assert len(points) == 1
    assert bool(narrow.contains(points[0][None, :])[0])
    vertices = narrow.polygons()[0]
    assert not any(np.allclose(points[0], vertex) for vertex in vertices)
    assert _interior_point(Region.empty()) is None


def test_larger_merge_distance_gives_fewer_trunks_at_the_bed() -> None:
    separate = _plan(_tall_stepped(), merge=0.0)
    merged = _plan(_tall_stepped(), merge=2.5)
    assert len(separate.layers[0]) > len(merged.layers[0])


def test_smaller_angle_moves_less_per_layer() -> None:
    """The slope setting bounds lateral movement per layer (from vertical)."""
    gentle = _plan(_two_seed_outlines(), angle=10.0, merge=5.0, seed_spacing=2.0)
    steep = _plan(_two_seed_outlines(), angle=80.0, merge=5.0, seed_spacing=2.0)
    assert len(gentle.layers[3]) == 2
    assert len(gentle.layers[2]) == 2
    assert len(steep.layers[2]) == 1
    gentle_move = max(
        abs(node.xy[0] - seed.xy[0])
        for seed, node in zip(gentle.layers[3], gentle.layers[2], strict=True)
    )
    assert gentle_move == pytest.approx(H * math.tan(math.radians(10.0)), rel=1e-6)
    assert gentle_move < 1.0


def test_tree_supports_have_area_an_interface_and_a_wall() -> None:
    outlines = _stepped()
    plan = plan_tree_supports(
        outlines,
        [H] * len(outlines),
        threshold_angle_deg=45.0,
        z_gap_mm=0.2,
        interface_layers=2,
    )
    top = plan.layers[3]
    assert top is not None
    assert not top.interface.is_empty
    assert top.outer.area > top.area.area
    bed = plan.layers[0]
    assert bed is not None
    assert bed.interface.is_empty
    for layer in plan.layers:
        if layer is None:
            continue
        assert Region(layer.interface.cross_section - layer.area.cross_section).area < 1e-6
        assert layer.area.area >= MIN_SUPPORT_MM2


def test_zero_wall_loops_makes_outer_equal_area() -> None:
    outlines = _stepped()
    plan = plan_tree_supports(
        outlines,
        [H] * len(outlines),
        threshold_angle_deg=45.0,
        z_gap_mm=0.2,
        interface_layers=2,
        wall_loops=0,
    )
    assert any(layer is not None for layer in plan.layers)
    for layer in plan.layers:
        if layer is not None:
            assert layer.outer.area == pytest.approx(layer.area.area, abs=1e-6)


def test_tree_support_keeps_the_xy_distance_from_the_part() -> None:
    """Default 0.35 mm: no area or wall boundary comes within 0.35 mm of the part."""
    outlines = _stepped()
    plan = plan_tree_supports(
        outlines,
        [H] * len(outlines),
        threshold_angle_deg=45.0,
        z_gap_mm=0.2,
        interface_layers=2,
    )
    assert any(layer is not None for layer in plan.layers)
    for k, layer in enumerate(plan.layers):
        if layer is None:
            continue
        grown = outlines[k].offset(0.35 - 1e-3)
        for region in (layer.area, layer.outer):
            assert Region(region.cross_section ^ grown.cross_section).area < 1e-6


def test_a_shelf_above_lower_material_is_blocked() -> None:
    """Bed-only: overhang over an earlier shelf is reported, not supported."""
    outlines = [_box(0, 0, 10, 10)] * 5 + [_box(0, 0, 5, 10)] + [_box(0, 0, 10, 10)] * 3
    plan = plan_tree_supports(
        outlines,
        [H] * len(outlines),
        threshold_angle_deg=45.0,
        z_gap_mm=0.2,
        interface_layers=2,
    )
    assert plan.blocked_mm2 > 10.0
    assert all(layer is None for layer in plan.layers)


@st.composite
def _stepped_parts(draw: st.DrawFn) -> list[Region]:
    """A random rectangular part with a random rectangular overhang on top."""
    x = draw(st.floats(-10.0, 10.0))
    y = draw(st.floats(-10.0, 10.0))
    width = draw(st.floats(4.0, 12.0))
    depth = draw(st.floats(4.0, 12.0))
    sides = draw(st.lists(st.floats(0.0, 4.0), min_size=4, max_size=4))
    reach = draw(st.floats(0.5, 4.0))
    side = draw(st.integers(0, 3))
    extents = list(sides)
    extents[side] = max(extents[side], reach)
    left, front, right, back = extents
    base = _box(x, y, x + width, y + depth)
    top = _box(x - left, y - front, x + width + right, y + depth + back)
    return [base] * 6 + [top] * 4


@settings(max_examples=30, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(outlines=_stepped_parts())
def test_tree_support_never_overlaps_the_part(outlines: list[Region]) -> None:
    """Area, outer and interface stay clear; every branch reaches the bed."""
    thicknesses = [H] * len(outlines)
    plan = plan_tree_supports(
        outlines,
        thicknesses,
        threshold_angle_deg=45.0,
        z_gap_mm=0.2,
        interface_layers=2,
    )
    no_wall = plan_tree_supports(
        outlines,
        thicknesses,
        threshold_angle_deg=45.0,
        z_gap_mm=0.2,
        interface_layers=2,
        wall_loops=0,
    )
    tree = plan_tree(outlines, thicknesses, threshold_angle_deg=45.0, z_gap_mm=0.2)
    assert tree.blocked_mm2 <= 1e-6
    assert plan.blocked_mm2 <= 1e-6
    for k, layer in enumerate(plan.layers):
        if layer is None:
            assert no_wall.layers[k] is None
            continue
        assert Region(layer.area.cross_section ^ outlines[k].cross_section).area < 1e-6
        assert Region(layer.outer.cross_section ^ outlines[k].cross_section).area < 1e-6
        assert Region(layer.interface.cross_section - layer.area.cross_section).area < 1e-6
        other = no_wall.layers[k]
        assert other is not None
        assert other.outer.area == pytest.approx(layer.area.area, abs=1e-6)
    started = False
    for nodes in reversed(tree.layers):
        if nodes:
            started = True
        elif started:
            pytest.fail("branches vanished before reaching the bed")
    assert not started or tree.layers[0]


def test_tree_support_layers_are_hollow() -> None:
    outlines = _stepped()
    plan = plan_tree_supports(
        outlines,
        [H] * len(outlines),
        threshold_angle_deg=45.0,
        z_gap_mm=0.2,
        interface_layers=2,
    )
    layers = [layer for layer in plan.layers if layer is not None]
    assert layers
    assert all(layer.hollow is True for layer in layers)
