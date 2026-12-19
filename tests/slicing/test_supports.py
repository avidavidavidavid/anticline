"""Tests for ``anticline.slicing.supports``: bed-only columns, gap, interface, grid."""

from __future__ import annotations

import itertools

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.slicing.geometry import Region
from anticline.slicing.supports import (
    SupportLayer,
    SupportPlan,
    layers_from_cuts,
    plan_supports,
    support_fill,
)

H = 0.2


def _box(x0: float, y0: float, x1: float, y1: float) -> Region:
    return Region.from_polygons([np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], float)])


def _plan(
    outlines: list[Region],
    *,
    angle: float = 45.0,
    gap: float = 0.2,
    interface: int = 2,
    xy_distance: float = 0.35,
    wall_offset: float = 0.4,
    wall_loops: int = 1,
) -> SupportPlan:
    return plan_supports(
        outlines,
        [H] * len(outlines),
        threshold_angle_deg=angle,
        z_gap_mm=gap,
        interface_layers=interface,
        xy_distance_mm=xy_distance,
        wall_offset_mm=wall_offset,
        wall_loops=wall_loops,
    )


def test_a_straight_wall_needs_no_support() -> None:
    plan = _plan([_box(0, 0, 10, 10)] * 6)
    assert all(layer is None for layer in plan.layers)


def test_a_45_degree_step_needs_no_support() -> None:
    outlines = [_box(0, 0, 10 + 0.2 * i, 10) for i in range(6)]
    assert all(layer is None for layer in _plan(outlines).layers)


def test_a_steep_overhang_gets_a_column_to_the_bed() -> None:
    outlines = [_box(0, 0, 10, 10)] * 5 + [_box(0, 0, 14, 10)] * 4
    plan = _plan(outlines)
    # Overhang at layer 5; gap 0.2 = one layer; the column tops at layer 3.
    assert plan.layers[0] is not None
    assert plan.layers[3] is not None
    assert plan.layers[4] is None
    assert plan.layers[5] is None
    assert plan.layers[3].area.area == pytest.approx(44.0, rel=0.1)
    assert plan.blocked_mm2 == 0.0


def test_interface_is_only_the_top_layers() -> None:
    outlines = [_box(0, 0, 10, 10)] * 5 + [_box(0, 0, 14, 10)] * 4
    plan = _plan(outlines, interface=2)
    top, middle, lower, first = plan.layers[3], plan.layers[2], plan.layers[1], plan.layers[0]
    assert top is not None
    assert middle is not None
    assert lower is not None
    assert first is not None
    assert not top.interface.is_empty
    assert not middle.interface.is_empty
    assert lower.interface.is_empty
    assert first.interface.is_empty


def test_support_stops_a_gap_below_the_overhang() -> None:
    outlines = [_box(0, 0, 10, 10)] * 5 + [_box(0, 0, 14, 10)] * 4
    plan = _plan(outlines, gap=0.4)
    # 0.4 mm gap = two layers: the column tops at layer 2.
    assert plan.layers[2] is not None
    assert plan.layers[3] is None


def test_support_keeps_the_xy_distance_from_the_part() -> None:
    """Default 0.35 mm: no area or wall boundary comes within 0.35 mm of the part."""
    outlines = [_box(0, 0, 10, 10)] * 5 + [_box(0, 0, 14, 10)] * 4
    plan = _plan(outlines)
    assert any(layer is not None for layer in plan.layers)
    for k, layer in enumerate(plan.layers):
        if layer is None:
            continue
        grown = outlines[k].offset(0.35 - 1e-3)
        for region in (layer.area, layer.outer):
            assert Region(region.cross_section ^ grown.cross_section).area < 1e-6


def test_xy_distance_zero_equals_the_old_behaviour() -> None:
    """``xy_distance_mm=0.0`` reproduces the pre-change plan exactly (offset(0) is
    the identity), support touching the part as before."""
    outlines = [_box(0, 0, 10, 10)] * 5 + [_box(0, 0, 14, 10)] * 4
    plan = _plan(outlines, xy_distance=0.0)
    # Areas pinned from the plan the old code (no XY distance argument) produced.
    old_areas = [43.68, 43.68, 43.68, 43.68, None, None, None, None, None]
    old_outers = [47.68, 47.68, 47.68, 47.68, None, None, None, None, None]
    assert len(plan.layers) == len(old_areas)
    for layer, area, outer in zip(plan.layers, old_areas, old_outers, strict=True):
        if area is None:
            assert layer is None
            continue
        assert layer is not None
        assert layer.area.area == pytest.approx(area, abs=1e-5)
        assert layer.outer.area == pytest.approx(outer, abs=1e-5)
    # The support touches the part again: a 1e-6 sliver of the grown part overlaps it.
    for k, layer in enumerate(plan.layers):
        if layer is None:
            continue
        sliver = Region(layer.area.cross_section ^ outlines[k].offset(1e-6).cross_section)
        assert sliver.area > 0.0


def test_larger_xy_distance_gives_less_support() -> None:
    """Monotonic: a larger XY distance never adds support area."""
    outlines = [_box(0, 0, 10, 10)] * 5 + [_box(0, 0, 14, 10)] * 4
    near = _plan(outlines, xy_distance=0.0)
    mid = _plan(outlines, xy_distance=0.35)
    far = _plan(outlines, xy_distance=1.0)
    for a, b, c in zip(near.layers, mid.layers, far.layers, strict=True):
        areas = [0.0 if layer is None else layer.area.area for layer in (a, b, c)]
        outers = [0.0 if layer is None else layer.outer.area for layer in (a, b, c)]
        assert areas[0] >= areas[1] >= areas[2]
        assert outers[0] >= outers[1] >= outers[2]
    assert mid.layers[0] is not None
    assert near.layers[0] is not None
    assert mid.layers[0].area.area < near.layers[0].area.area


def test_threshold_90_supports_every_step() -> None:
    outlines = [_box(0, 0, 10, 10)] * 5 + [_box(0, 0, 10.05, 10)] * 4
    # The 0.05 mm step is smaller than the default XY distance, so this tests the
    # threshold with the support touching the part (xy_distance 0).
    assert any(layer is not None for layer in _plan(outlines, angle=90.0, xy_distance=0.0).layers)


def test_threshold_0_supports_nothing() -> None:
    outlines = [_box(0, 0, 10, 10)] * 5 + [_box(0, 0, 14, 10)] * 4
    assert all(layer is None for layer in _plan(outlines, angle=0.0).layers)


def test_a_shelf_above_lower_material_is_blocked() -> None:
    """Bed-only: the overhang above an earlier shelf is flagged, not supported."""
    outlines = [_box(0, 0, 10, 10)] * 5 + [_box(0, 0, 5, 10)] + [_box(0, 0, 10, 10)] * 3
    plan = _plan(outlines)
    assert plan.blocked_mm2 > 10.0
    assert all(layer is None for layer in plan.layers)


def test_support_fill_grid_and_interface() -> None:
    area = _box(0, 0, 10, 10)
    interface = _box(0, 0, 10, 2)
    normal, dense, walls = support_fill(
        SupportLayer(area, interface, area), width_mm=0.4, density_pct=25.0, wall_loops=0
    )
    assert not walls
    assert normal
    assert dense
    # The normal grid avoids the interface area; the dense grid stays in it.
    normal_points = np.concatenate(normal)
    assert normal_points[:, 1].min() >= 2.0 - 1e-6
    dense_points = np.concatenate(dense)
    assert dense_points[:, 1].max() <= 2.0 + 1e-6


def _strip_plan() -> SupportPlan:
    """A 10 mm x 5 mm overhang over the bed at 90 degrees: exact, no 45-degree wedge."""
    base = _box(0, 0, 10, 10)
    return _plan([base] * 5 + [_box(0, 0, 10, 15)] * 4, angle=90.0)


def test_each_support_layer_has_one_closed_wall_loop() -> None:
    plan = _strip_plan()
    layers = [layer for layer in plan.layers if layer is not None]
    assert layers
    for layer in layers:
        _normal, _interface, walls = support_fill(
            layer, width_mm=0.4, density_pct=15.0, wall_loops=1
        )
        assert len(walls) == 1
        assert np.allclose(walls[0][0], walls[0][-1])


def test_wall_outer_edge_is_the_overhang_offset() -> None:
    """The wall's outside edge is 0.4 mm past the overhang on its free sides."""
    plan = _strip_plan()
    layer = plan.layers[0]
    assert layer is not None
    _normal, _interface, walls = support_fill(layer, width_mm=0.4, density_pct=15.0, wall_loops=1)
    points = np.concatenate(walls)
    half = 0.2  # half a bead: the wall's outside edge
    # The overhang is x 0..10, y 10..15; y = 10 rests on the part below, which
    # keeps the default 0.35 mm XY distance (the wall's outside edge clears it).
    assert points[:, 0].min() - half == pytest.approx(-0.4, abs=1e-6)
    assert points[:, 0].max() + half == pytest.approx(10.4, abs=1e-6)
    assert points[:, 1].min() - half == pytest.approx(10.35, abs=1e-6)
    assert points[:, 1].max() + half == pytest.approx(15.4, abs=1e-6)


def test_fill_stays_inside_the_wall_and_outside_the_part() -> None:
    plan = _strip_plan()
    layer = plan.layers[0]
    assert layer is not None
    normal, interface, walls = support_fill(layer, width_mm=0.4, density_pct=15.0, wall_loops=1)
    points = np.concatenate(normal + interface)
    inside = layer.outer.offset(-0.4).offset(1e-6)
    assert inside.contains(points).all()
    assert not _box(0, 0, 10, 10).contains(np.concatenate(walls)).any()


def test_no_walls_with_zero_loops() -> None:
    area = _box(0, 0, 10, 10)
    layer = SupportLayer(area, _box(0, 0, 10, 2), area)
    normal, interface, walls = support_fill(layer, width_mm=0.4, density_pct=15.0, wall_loops=0)
    assert not walls
    assert normal
    assert interface


def test_two_walls_are_one_width_apart() -> None:
    area = _box(0, 0, 10, 10)
    layer = SupportLayer(area, area, area)
    _normal, _interface, walls = support_fill(layer, width_mm=0.4, density_pct=15.0, wall_loops=2)
    assert len(walls) == 2
    outer = Region.from_polygons([walls[0]])
    inner = Region.from_polygons([walls[1]])
    assert outer.offset(-0.4).area == pytest.approx(inner.area, rel=1e-4)


def test_a_wall_loop_that_does_not_fit_is_dropped() -> None:
    thin = _box(0, 0, 1, 10)
    layer = SupportLayer(thin, thin, thin)
    _normal, _interface, walls = support_fill(layer, width_mm=0.4, density_pct=15.0, wall_loops=2)
    # The second loop is outside the 1 mm-wide island, so only the first exists.
    assert len(walls) == 1


def _directions(lines: list[NDArray[np.float64]]) -> NDArray[np.float64]:
    """Each segment's angle from +X, folded into [0, pi), radians."""
    angles = []
    for line in lines:
        for a, b in itertools.pairwise(line):
            angles.append(np.arctan2(b[1] - a[1], b[0] - a[0]) % np.pi)
    return np.array(angles)


def _length(lines: list[NDArray[np.float64]]) -> float:
    return float(sum(np.linalg.norm(np.diff(line, axis=0), axis=1).sum() for line in lines))


@pytest.mark.parametrize("wall_loops", [0, 1])
def test_normal_grid_is_at_45_and_135_degrees(wall_loops: int) -> None:
    area = _box(0, 0, 10, 10)
    normal, _interface, _walls = support_fill(
        SupportLayer(area, _box(0, 0, 10, 1), area),
        width_mm=0.4,
        density_pct=25.0,
        wall_loops=wall_loops,
    )
    angles = _directions(normal)
    assert angles.size
    to_45 = np.abs(angles - np.pi / 4)
    to_135 = np.abs(angles - 3 * np.pi / 4)
    assert (np.minimum(to_45, to_135) < 1e-9).all()
    assert (to_45 < 1e-9).any()
    assert (to_135 < 1e-9).any()


@pytest.mark.parametrize(
    ("layer_index", "expected"), [(0, 45.0), (1, 135.0), (2, 45.0), (3, 135.0)]
)
def test_interface_direction_alternates_with_layer_index(layer_index: int, expected: float) -> None:
    area = _box(0, 0, 10, 10)
    _normal, interface, _walls = support_fill(
        SupportLayer(area, area, area),
        width_mm=0.4,
        density_pct=25.0,
        wall_loops=0,
        layer_index=layer_index,
    )
    angles = _directions(interface)
    assert angles.size
    assert np.allclose(angles, np.radians(expected), atol=1e-9)


def test_interface_is_one_solid_layer_of_material() -> None:
    """One line set at line-width spacing is one solid layer, not two."""
    area = _box(0, 0, 10, 10)
    _normal, interface, _walls = support_fill(
        SupportLayer(area, area, area), width_mm=0.4, density_pct=25.0, wall_loops=0
    )
    assert _length(interface) * 0.4 == pytest.approx(100.0, rel=0.10)


@settings(deadline=None, max_examples=25)
@given(
    w=st.floats(2.0, 20.0),
    h=st.floats(2.0, 20.0),
    layer_index=st.integers(0, 50),
)
def test_interface_is_parallel_and_inside_outer(w: float, h: float, layer_index: int) -> None:
    area = _box(0, 0, w, h)
    layer = SupportLayer(area, area, area)
    _normal, interface, _walls = support_fill(
        layer, width_mm=0.4, density_pct=20.0, wall_loops=1, layer_index=layer_index
    )
    if not interface:
        return
    expected = np.pi / 4 if layer_index % 2 == 0 else 3 * np.pi / 4
    assert np.allclose(_directions(interface), expected, atol=1e-9)
    assert layer.outer.offset(1e-6).contains(np.concatenate(interface)).all()


# --- hollow (tree-branch) layers -------------------------------------------

_W = 0.4


def _disc(radius: float, cx: float = 0.0, cy: float = 0.0) -> Region:
    t = np.linspace(0.0, 2.0 * np.pi, 32, endpoint=False)
    ring = np.column_stack([cx + radius * np.cos(t), cy + radius * np.sin(t)])
    return Region.from_polygons([ring])


def _hollow(outer: Region, interface: Region | None = None) -> SupportLayer:
    return SupportLayer(outer, outer if interface is None else interface, outer, hollow=True)


def _fill(
    layer: SupportLayer, wall_loops: int = 1, layer_index: int = 0
) -> tuple[list[NDArray[np.float64]], list[NDArray[np.float64]], list[NDArray[np.float64]]]:
    return support_fill(
        layer, width_mm=_W, density_pct=20.0, wall_loops=wall_loops, layer_index=layer_index
    )


def test_hollow_small_island_has_one_closed_wall_and_no_grid() -> None:
    normal, _, walls = _fill(_hollow(_disc(1.2), Region.empty()))
    assert normal == []
    assert len(walls) == 1
    assert np.allclose(walls[0][0], walls[0][-1])


def test_hollow_wide_island_keeps_a_single_wall() -> None:
    """A single wall thickness everywhere, however wide the island (owner, 2026-12-12)."""
    layer = _hollow(_disc(4.0), Region.empty())
    assert len(_fill(layer, wall_loops=1)[2]) == 1
    # More loops only when the setting asks for them.
    assert len(_fill(layer, wall_loops=2)[2]) == 2


def test_hollow_loops_that_do_not_fit_are_dropped() -> None:
    # Radius 0.9 mm: loops at 0.2 and 0.6 mm in fit, the third (1.0 mm) does not.
    layer = _hollow(_disc(0.9), Region.empty())
    assert len(_fill(layer, wall_loops=3)[2]) == 2


def test_hollow_zero_wall_loops_still_prints_one() -> None:
    walls = _fill(_hollow(_disc(1.2), Region.empty()), wall_loops=0)[2]
    assert len(walls) == 1


def test_hollow_islands_each_get_one_wall() -> None:
    small = _disc(1.2, 0.0, 0.0)
    wide = _disc(2.0, 20.0, 0.0)
    outer = Region(small.cross_section + wide.cross_section)
    _, _, walls = _fill(_hollow(outer, Region.empty()))
    assert len(walls) == 2
    in_small = [bool(small.offset(1e-6).contains(w[:-1]).all()) for w in walls]
    in_wide = [bool(wide.offset(1e-6).contains(w[:-1]).all()) for w in walls]
    assert sum(in_small) == 1
    assert sum(in_wide) == 1
    assert all(a or b for a, b in zip(in_small, in_wide, strict=True))


def test_hollow_interface_is_parallel_and_inside_the_walls() -> None:
    island = _disc(3.0)
    _, interface, walls = _fill(_hollow(island), layer_index=0)
    assert len(walls) == 1
    assert interface
    inner = island.offset(-1 * _W + 1e-6)
    for seg in interface:
        d = seg[1] - seg[0]
        assert abs(abs(d[0]) - abs(d[1])) < 1e-6 * max(1.0, float(np.hypot(*d)))
        assert d[0] * d[1] > 0.0  # 45 degrees, not 135
        mid = seg.mean(axis=0, keepdims=True)
        assert bool(inner.offset(1e-6).contains(mid).all())
    odd = _fill(_hollow(island), layer_index=1)[1]
    assert odd
    assert all((s[1] - s[0])[0] * (s[1] - s[0])[1] < 0.0 for s in odd)


def test_hollow_without_interface_prints_only_walls() -> None:
    normal, interface, walls = _fill(_hollow(_disc(3.0), Region.empty()))
    assert normal == []
    assert interface == []
    assert walls


@given(
    radius=st.floats(min_value=0.5, max_value=4.0),
    loops=st.integers(min_value=0, max_value=3),
)
@settings(max_examples=25, deadline=None)
def test_hollow_disc_has_walls_inside_outer_and_no_grid(radius: float, loops: int) -> None:
    disc = _disc(radius)
    normal, _, walls = _fill(_hollow(disc), wall_loops=loops)
    assert normal == []
    assert len(walls) >= 1
    grown = disc.offset(1e-6)
    for wall in walls:
        assert bool(grown.contains(wall[:-1]).all())


# --- layers_from_cuts (ADR-0019) -------------------------------------------------------


def _inter(a: Region, b: Region) -> float:
    """Area shared by two regions, mm2."""
    return float(Region(a.cross_section ^ b.cross_section).area)


def _cut_stack(**overrides: float) -> list[SupportLayer | None]:
    """10 layers: the cut is a 10 x 5 box everywhere, the part is above it from layer 6."""
    cuts = [_box(0, 0, 10, 5)] * 10
    outlines = [Region.empty()] * 6 + [_box(0, 0, 10, 5)] * 4
    kwargs: dict[str, float] = {
        "gap_layers": 1,
        "xy_distance_mm": 0.0,
        "interface_layers": 0,
        "wall_offset_mm": 0.0,
        "wall_loops": 1,
    }
    kwargs.update(overrides)
    return layers_from_cuts(
        cuts,
        outlines,
        gap_layers=int(kwargs["gap_layers"]),
        xy_distance_mm=kwargs["xy_distance_mm"],
        interface_layers=int(kwargs["interface_layers"]),
        wall_offset_mm=kwargs["wall_offset_mm"],
        wall_loops=int(kwargs["wall_loops"]),
    )


def test_cuts_support_stops_gap_layers_below_the_part() -> None:
    layers = _cut_stack()
    assert len(layers) == 10
    assert all(layer is not None for layer in layers[:5])
    assert all(layer is None for layer in layers[5:])
    first = layers[0]
    assert first is not None
    assert first.area.area == pytest.approx(50.0, abs=1e-6)


def test_cuts_a_larger_gap_stops_earlier() -> None:
    layers = _cut_stack(gap_layers=3)
    assert [layer is not None for layer in layers] == [True] * 3 + [False] * 7


def test_cuts_interface_is_the_layers_under_the_gap() -> None:
    layers = _cut_stack(interface_layers=2)
    has_interface = [layer is not None and not layer.interface.is_empty for layer in layers]
    assert has_interface == [False, False, False, True, True] + [False] * 5
    for layer in layers:
        if layer is not None:
            assert _inter(layer.interface, layer.area) == pytest.approx(
                layer.interface.area, abs=1e-6
            )


def test_cuts_xy_distance_keeps_clear_of_the_part() -> None:
    cuts = [_box(0, 0, 12, 5)] * 4
    part = _box(10, 0, 15, 5)
    layers = layers_from_cuts(
        cuts,
        [part] * 4,
        gap_layers=0,
        xy_distance_mm=0.35,
        interface_layers=0,
        wall_offset_mm=0.0,
        wall_loops=1,
    )
    for layer in layers:
        assert layer is not None
        assert _inter(layer.area, part.offset(0.35)) == pytest.approx(0.0, abs=1e-6)
        assert layer.area.area == pytest.approx(9.65 * 5.0, abs=1e-3)


def test_cuts_wall_offset_grows_outer_but_not_into_the_part() -> None:
    part = _box(10.5, 0, 15, 5)
    layers = layers_from_cuts(
        [_box(0, 0, 10, 5)] * 3,
        [part] * 3,
        gap_layers=0,
        xy_distance_mm=0.35,
        interface_layers=0,
        wall_offset_mm=1.0,
        wall_loops=2,
    )
    for layer in layers:
        assert layer is not None
        assert layer.outer.area > layer.area.area
        assert _inter(layer.outer, part.offset(0.35)) == pytest.approx(0.0, abs=1e-6)
        assert _inter(layer.outer, part) == pytest.approx(0.0, abs=1e-6)


def test_cuts_without_wall_loops_outer_is_the_area() -> None:
    layers = layers_from_cuts(
        [_box(0, 0, 10, 5)] * 2,
        [Region.empty()] * 2,
        gap_layers=0,
        xy_distance_mm=0.0,
        interface_layers=0,
        wall_offset_mm=1.0,
        wall_loops=0,
    )
    for layer in layers:
        assert layer is not None
        assert layer.outer.area == pytest.approx(layer.area.area, abs=1e-6)


def test_cuts_mismatched_lengths_raise() -> None:
    with pytest.raises(ValueError, match="3 cuts"):
        layers_from_cuts(
            [_box(0, 0, 1, 1)] * 3,
            [Region.empty()] * 2,
            gap_layers=1,
            xy_distance_mm=0.0,
            interface_layers=0,
            wall_offset_mm=0.0,
            wall_loops=1,
        )


def test_cuts_empty_gives_none_everywhere() -> None:
    layers = layers_from_cuts(
        [Region.empty()] * 4,
        [_box(0, 0, 5, 5)] * 4,
        gap_layers=1,
        xy_distance_mm=0.35,
        interface_layers=2,
        wall_offset_mm=0.4,
        wall_loops=1,
    )
    assert layers == [None] * 4
    assert (
        layers_from_cuts(
            [],
            [],
            gap_layers=1,
            xy_distance_mm=0.0,
            interface_layers=0,
            wall_offset_mm=0.0,
            wall_loops=1,
        )
        == []
    )
