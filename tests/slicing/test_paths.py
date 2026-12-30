"""Tests for ``anticline.slicing.paths``: bead spacing, fill, loops and ordering."""

from __future__ import annotations

import math
from collections.abc import Callable

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.slicing.geometry import Region
from anticline.slicing.paths import (
    GYROID_CELL_SHARE,
    GYROID_LENGTH_PER_AREA,
    JOIN_REACH,
    WALL_CLIP_STEP_MM,
    Loop,
    _chain,
    _clip_loop,
    _join_open_pieces,
    bead_spacing,
    finite_heights,
    gyroid_paths,
    island_paths,
    island_walls,
    order_paths,
    order_segments,
    scanline_fill,
    sparse_fill,
    start_loop_near,
    zero_lines,
    zoned_walls,
)
from anticline.toolpath.ir import bead_area

WIDTH = 0.42
HEIGHT = 0.2


def rect(x0: float, y0: float, w: float, h: float) -> NDArray[np.float64]:
    """A counter-clockwise rectangle outline (4, 2)."""
    return np.array([[x0, y0], [x0 + w, y0], [x0 + w, y0 + h], [x0, y0 + h]], dtype=np.float64)


def loop_area(points: NDArray[np.float64]) -> float:
    """Absolute shoelace area of a loop."""
    x, y = points[:, 0], points[:, 1]
    return abs(float(0.5 * np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y)))


# --- bead_spacing ----------------------------------------------------------------------


def test_bead_spacing_formula() -> None:
    """Spacing is ``width - height * (1 - pi/4)``."""
    assert bead_spacing(0.42, 0.2) == pytest.approx(0.42 - 0.2 * (1 - math.pi / 4), abs=1e-12)


def test_bead_spacing_covers_one_layer() -> None:
    """Bead area divided by spacing equals the layer height."""
    assert float(bead_area(WIDTH, HEIGHT)) / bead_spacing(WIDTH, HEIGHT) == pytest.approx(
        HEIGHT, abs=1e-12
    )


# --- scanline_fill ---------------------------------------------------------------------


@pytest.mark.parametrize("angle", [0.0, 0.5, math.pi / 4, math.pi / 2, -math.pi / 4, 2.5])
def test_fill_segments_parallel_inside_and_spaced(angle: float) -> None:
    """Fill lines are parallel to the angle, inside the rectangle and one spacing apart."""
    spacing = 0.4
    region = Region.from_polygons([rect(0, 0, 30, 20)])
    segs = scanline_fill(region, spacing, angle)
    assert segs.ndim == 3
    assert segs.shape[1:] == (2, 2)
    assert len(segs) > 0
    direction = np.array([math.cos(angle), math.sin(angle)])
    delta = segs[:, 1] - segs[:, 0]
    cross = delta[:, 0] * direction[1] - delta[:, 1] * direction[0]
    assert np.abs(cross).max() < 1e-9
    assert segs[..., 0].min() >= -1e-9
    assert segs[..., 0].max() <= 30 + 1e-9
    assert segs[..., 1].min() >= -1e-9
    assert segs[..., 1].max() <= 20 + 1e-9
    # Distance across the lines, from the origin: multiples of the spacing.
    across = -math.sin(angle) * segs[:, 0, 0] + math.cos(angle) * segs[:, 0, 1]
    assert np.abs(across / spacing - np.rint(across / spacing)).max() < 1e-6
    levels = np.unique(np.rint(across / spacing).astype(int))
    assert np.all(np.diff(levels) == 1)


def test_fill_skips_holes() -> None:
    """No fill segment crosses the interior of a hole."""
    hole = (8.0, 12.0)
    region = Region.from_polygons([rect(0, 0, 20, 20), rect(8, 8, 4, 4)])
    segs = scanline_fill(region, 0.5, 0.0)
    for a, b in segs:
        y = a[1]
        if hole[0] + 1e-6 < y < hole[1] - 1e-6:
            lo, hi = sorted((a[0], b[0]))
            assert hi <= hole[0] + 1e-9 or lo >= hole[1] - 1e-9
    # Lines through the hole are split in two.
    rows = {round(float(a[1]), 6) for a, _ in segs if 8.1 < a[1] < 11.9}
    assert rows
    for row in rows:
        assert sum(1 for a, _ in segs if round(float(a[1]), 6) == row) == 2


def test_fill_lines_align_across_calls() -> None:
    """Different regions with the same angle put their lines on the same global grid."""
    spacing = 0.37
    angle = math.pi / 4
    a = scanline_fill(Region.from_polygons([rect(0, 0, 10, 10)]), spacing, angle)
    b = scanline_fill(Region.from_polygons([rect(3.3, 2.1, 12, 9)]), spacing, angle)

    def levels(segs: NDArray[np.float64]) -> set[int]:
        across = -math.sin(angle) * segs[:, 0, 0] + math.cos(angle) * segs[:, 0, 1]
        return {int(k) for k in np.rint(across / spacing)}

    shared = levels(a) & levels(b)
    assert shared
    for segs in (a, b):
        across = -math.sin(angle) * segs[:, 0, 0] + math.cos(angle) * segs[:, 0, 1]
        assert np.abs(across / spacing - np.rint(across / spacing)).max() < 1e-6


def test_fill_empty_region() -> None:
    """An empty region gives a (0, 2, 2) array."""
    assert scanline_fill(Region.empty(), 0.4, 0.3).shape == (0, 2, 2)


def _across(segs: NDArray[np.float64], angle: float) -> NDArray[np.float64]:
    """Where each segment lies across the line direction ``angle``, mm."""
    return -math.sin(angle) * segs[:, 0, 0] + math.cos(angle) * segs[:, 0, 1]


def test_fill_offset_zero_is_the_old_result() -> None:
    region = Region.from_polygons([rect(1.3, 0.7, 13, 9)])
    plain = scanline_fill(region, 0.5, 0.4)
    np.testing.assert_array_equal(scanline_fill(region, 0.5, 0.4, offset_mm=0.0), plain)


def test_fill_offset_of_one_spacing_gives_the_same_lines() -> None:
    region = Region.from_polygons([rect(1.3, 0.7, 13, 9)])
    plain = scanline_fill(region, 0.5, 0.4)
    moved = scanline_fill(region, 0.5, 0.4, offset_mm=0.5)
    assert moved.shape == plain.shape
    np.testing.assert_allclose(moved, plain, atol=1e-9)


def test_fill_offset_moves_lines_to_the_left_of_their_direction() -> None:
    """Direction +X: left is +Y, so the lines (at multiples of 1 mm) move up by 0.25."""
    region = Region.from_polygons([rect(0, 0.1, 10, 4)])
    segs = scanline_fill(region, 1.0, 0.0, offset_mm=0.25)
    assert sorted({round(float(a[1]), 6) for a, _ in segs}) == [0.25, 1.25, 2.25, 3.25]


@given(
    angle=st.floats(0.0, math.pi),
    spacing=st.floats(0.3, 2.0),
    offset=st.floats(-50.0, 50.0),
)
def test_fill_lines_sit_at_multiples_of_the_spacing_plus_the_offset(
    angle: float, spacing: float, offset: float
) -> None:
    """Also for negative and large offsets: nothing is lost at the region's ends."""
    region = Region.from_polygons([rect(2.0, 3.0, 20.0, 15.0)])
    segs = scanline_fill(region, spacing, angle, offset_mm=offset)
    assert len(segs) > 0
    steps = (_across(segs, angle) - offset) / spacing
    assert np.abs(steps - np.rint(steps)).max() < 1e-6
    # Every line of the region is there: as many as without the offset, give or take one.
    plain = scanline_fill(region, spacing, angle)
    lines_plain = len(np.unique(np.rint(_across(plain, angle) / spacing)))
    assert abs(len(np.unique(np.rint(steps))) - lines_plain) <= 1
    total = float(np.linalg.norm(segs[:, 1] - segs[:, 0], axis=1).sum())
    assert abs(total * spacing - region.area) <= spacing * 2 * (20.0 + 15.0)


@given(offset=st.floats(-1000.0, 1000.0))
def test_fill_with_a_big_offset_is_the_same_as_the_offset_modulo_the_spacing(
    offset: float,
) -> None:
    region = Region.from_polygons([rect(0, 0, 12, 8)])
    spacing = 0.7
    a = scanline_fill(region, spacing, 0.2, offset_mm=offset)
    b = scanline_fill(region, spacing, 0.2, offset_mm=offset % spacing)
    assert a.shape == b.shape
    np.testing.assert_allclose(a, b, atol=1e-6)


def test_fill_offset_beyond_the_region_gives_no_lines_only_if_there_is_no_room() -> None:
    region = Region.from_polygons([rect(0, 0, 10, 0.3)])
    assert scanline_fill(region, 5.0, 0.0, offset_mm=0.1).shape == (1, 2, 2)
    assert scanline_fill(region, 5.0, 0.0, offset_mm=3.0).shape == (0, 2, 2)


@pytest.mark.parametrize("spacing", [0.0, -0.4, math.nan, math.inf])
def test_fill_bad_spacing_raises(spacing: float) -> None:
    """Non-positive or non-finite spacing raises ``ValueError``."""
    with pytest.raises(ValueError, match="spacing"):
        scanline_fill(Region.from_polygons([rect(0, 0, 5, 5)]), spacing, 0.0)


@given(
    width=st.floats(5.0, 60.0),
    height=st.floats(5.0, 60.0),
    x0=st.floats(0.0, 50.0),
    y0=st.floats(0.0, 50.0),
    angle=st.floats(0.0, math.pi),
    spacing=st.floats(0.2, 1.0),
)
def test_fill_length_times_spacing_is_area(
    width: float, height: float, x0: float, y0: float, angle: float, spacing: float
) -> None:
    """Total fill length times spacing matches the area, within one spacing of the perimeter."""
    region = Region.from_polygons([rect(x0, y0, width, height)])
    segs = scanline_fill(region, spacing, angle)
    total = float(np.linalg.norm(segs[:, 1] - segs[:, 0], axis=1).sum())
    tolerance = spacing * 2 * (width + height)
    assert abs(total * spacing - width * height) <= tolerance


# --- island_paths ----------------------------------------------------------------------


def paths_for(region: Region, walls: int) -> tuple[list[int], NDArray[np.float64]]:
    """Wall numbers of the loops and the fill, for default width/height."""
    result = island_paths(region, walls=walls, width_mm=WIDTH, height_mm=HEIGHT, fill_angle_rad=0.7)
    return [lp.wall for lp in result.loops], result.fill


@pytest.mark.parametrize("walls", [1, 2, 3, 4])
def test_wall_counts_on_square(walls: int) -> None:
    """A roomy square island gets exactly the requested number of wall loops."""
    region = Region.from_polygons([rect(0, 0, 20, 20)])
    wall_ids, fill = paths_for(region, walls)
    assert wall_ids == list(range(walls))
    assert len(fill) > 0


def test_thin_island_gets_fewer_walls() -> None:
    """An island too thin for all walls gets fewer, and still gets its outer wall."""
    region = Region.from_polygons([rect(0, 0, 0.7, 20)])
    wall_ids, _fill = paths_for(region, 3)
    assert wall_ids
    assert len(wall_ids) < 3
    assert wall_ids[0] == 0


def test_too_thin_for_any_wall_has_no_loops() -> None:
    """An island narrower than one line has no loops."""
    region = Region.from_polygons([rect(0, 0, 0.3, 20)])
    wall_ids, _fill = paths_for(region, 2)
    assert wall_ids == []


def test_zero_walls_still_fills() -> None:
    """With ``walls=0`` there are no loops but the island is still filled."""
    region = Region.from_polygons([rect(0, 0, 10, 10)])
    result = island_paths(region, walls=0, width_mm=WIDTH, height_mm=HEIGHT, fill_angle_rad=0.0)
    assert result.loops == []
    assert len(result.fill) > 0
    assert result.fill[..., 0].min() >= -1e-9
    assert result.fill[..., 0].max() <= 10 + 1e-9


def test_walls_are_inward_offsets() -> None:
    """Wall i is the outline offset inward by ``width/2 + i * spacing``."""
    region = Region.from_polygons([rect(0, 0, 20, 20)])
    spacing = bead_spacing(WIDTH, HEIGHT)
    result = island_paths(region, walls=3, width_mm=WIDTH, height_mm=HEIGHT, fill_angle_rad=0.0)
    for loop in result.loops:
        expected = region.offset(-(WIDTH / 2 + loop.wall * spacing)).area
        assert loop_area(loop.points) == pytest.approx(expected, abs=1e-6)
    assert [lp.wall for lp in result.loops] == sorted(lp.wall for lp in result.loops)


def test_fill_stays_inside_innermost_wall_band() -> None:
    """Fill stays inside the island and inside the outer wall's centre line."""
    region = Region.from_polygons([rect(0, 0, 20, 20)])
    _ids, fill = paths_for(region, 2)
    inner = WIDTH / 2
    assert fill.min() >= inner - 1e-9
    assert fill.max() <= 20 - inner + 1e-9


def test_island_with_hole_has_loops_for_hole() -> None:
    """A hole gets its own outer-wall (wall 0) loop in addition to the outline's."""
    region = Region.from_polygons([rect(0, 0, 20, 20), rect(8, 8, 4, 4)])
    wall_ids, _fill = paths_for(region, 1)
    assert wall_ids == [0, 0]


# --- start_loop_near -------------------------------------------------------------------


def test_start_loop_near_rotates_and_closes() -> None:
    """The loop starts and ends at the vertex nearest ``near`` and is closed."""
    loop = rect(0, 0, 10, 10)
    out = start_loop_near(loop, np.array([9.5, 9.0]))
    assert out.shape == (5, 2)
    assert out[0] == pytest.approx([10.0, 10.0], abs=1e-12)
    assert out[-1] == pytest.approx(out[0], abs=1e-12)
    # Same vertices, same cyclic order.
    assert out[1] == pytest.approx([0.0, 10.0], abs=1e-12)
    assert out[2] == pytest.approx([0.0, 0.0], abs=1e-12)


@given(
    near=st.tuples(st.floats(-20.0, 30.0), st.floats(-20.0, 30.0)),
)
def test_start_loop_near_is_nearest_vertex(near: tuple[float, float]) -> None:
    """For any nozzle position the first point is a nearest vertex (closed polyline)."""
    loop = rect(0, 0, 10, 10)
    here = np.array(near)
    out = start_loop_near(loop, here)
    best = np.linalg.norm(loop - here, axis=1).min()
    assert np.linalg.norm(out[0] - here) == pytest.approx(best, abs=1e-9)
    assert out[0] == pytest.approx(out[-1], abs=1e-12)
    assert len(out) == len(loop) + 1


# --- order_segments --------------------------------------------------------------------


def test_order_segments_empty() -> None:
    """Empty input gives an empty (0, 2, 2) result."""
    out = order_segments(np.zeros((0, 2, 2)), np.zeros(2))
    assert out.shape == (0, 2, 2)


def test_order_segments_is_permutation_with_flips() -> None:
    """Every input segment appears once, possibly reversed."""
    rng = np.random.default_rng(1234)
    segs = rng.uniform(0, 50, size=(40, 2, 2))
    out = order_segments(segs, np.array([1.0, 2.0]))
    assert out.shape == segs.shape
    keyed_in = sorted(tuple(sorted(map(tuple, s.round(9).tolist()))) for s in segs)
    keyed_out = sorted(tuple(sorted(map(tuple, s.round(9).tolist()))) for s in out)
    assert keyed_in == keyed_out


def test_order_segments_starts_at_nearest_end() -> None:
    """The first segment starts at the endpoint nearest to ``start``."""
    rng = np.random.default_rng(99)
    segs = rng.uniform(0, 50, size=(25, 2, 2))
    start = np.array([40.0, 5.0])
    out = order_segments(segs, start)
    nearest = np.linalg.norm(segs.reshape(-1, 2) - start, axis=1).min()
    assert np.linalg.norm(out[0, 0] - start) == pytest.approx(nearest, abs=1e-9)


def test_order_segments_goes_to_closest_next() -> None:
    """On a row of parallel segments the order walks along them, flipping alternately."""
    segs = np.array([[[0.0, y], [10.0, y]] for y in (0.0, 1.0, 2.0, 3.0)])
    shuffled = segs[[2, 0, 3, 1]]
    out = order_segments(shuffled, np.array([0.0, -1.0]))
    assert out[:, 0, 1].tolist() == [0.0, 1.0, 2.0, 3.0]
    assert out[:, 0, 0].tolist() == [0.0, 10.0, 0.0, 10.0]


def test_order_segments_does_not_mutate_input() -> None:
    """The input array is left unchanged."""
    segs = np.array([[[5.0, 0.0], [0.0, 0.0]], [[1.0, 1.0], [2.0, 1.0]]])
    before = segs.copy()
    order_segments(segs, np.zeros(2))
    assert np.array_equal(segs, before)


# --- island_walls ----------------------------------------------------------------------


@pytest.mark.parametrize("walls", [0, 1, 2, 3])
def test_island_walls_match_island_paths(walls: int) -> None:
    """Loops equal ``island_paths``' loops, and the region is what its fill covers."""
    region = Region.from_polygons([rect(0, 0, 20, 14)])
    angle = 0.7
    full = island_paths(region, walls=walls, width_mm=WIDTH, height_mm=HEIGHT, fill_angle_rad=angle)
    loops, inner = island_walls(region, walls=walls, width_mm=WIDTH, height_mm=HEIGHT)
    assert [lp.wall for lp in loops] == [lp.wall for lp in full.loops]
    for mine, theirs in zip(loops, full.loops, strict=True):
        np.testing.assert_allclose(mine.points, theirs.points, atol=1e-9)
    spacing = bead_spacing(WIDTH, HEIGHT)
    np.testing.assert_allclose(scanline_fill(inner, spacing, angle), full.fill, atol=1e-9)


def test_island_walls_too_thin_gives_no_loops_and_shrinks_by_half_width() -> None:
    """Narrower than one line: no loops, region is the island offset by -width/2."""
    region = Region.from_polygons([rect(0, 0, 0.3, 20)])
    loops, inner = island_walls(region, walls=2, width_mm=WIDTH, height_mm=HEIGHT)
    assert loops == []
    assert inner.area == pytest.approx(region.offset(-WIDTH / 2).area, abs=1e-6)
    # A wider island with no walls requested shrinks the same way.
    wide = Region.from_polygons([rect(0, 0, 10, 10)])
    loops, inner = island_walls(wide, walls=0, width_mm=WIDTH, height_mm=HEIGHT)
    assert loops == []
    assert inner.area == pytest.approx(wide.offset(-WIDTH / 2).area, abs=1e-6)


# --- sparse_fill -----------------------------------------------------------------------

BIG = Region.from_polygons([rect(0, 0, 100, 100)])


def sparse(
    region: Region = BIG,
    *,
    density: float = 0.15,
    pattern: str = "rectilinear",
    angle: float = 0.0,
    layer: int = 0,
) -> NDArray[np.float64]:
    """``sparse_fill`` with the test defaults."""
    return sparse_fill(
        region,
        width_mm=WIDTH,
        density=density,
        pattern=pattern,
        angle_rad=angle,
        layer_index=layer,
    )


def total_length(segments: NDArray[np.float64]) -> float:
    """Summed length of (n, 2, 2) segments, mm."""
    return float(np.linalg.norm(segments[:, 1] - segments[:, 0], axis=1).sum())


def line_offsets(segments: NDArray[np.float64], direction: float) -> NDArray[np.float64]:
    """Sorted distinct positions of the lines across ``direction`` (radians), mm."""
    normal = np.array([-math.sin(direction), math.cos(direction)])
    across = segments[:, 0] @ normal
    return np.unique(np.round(across, 6))


def directions(segments: NDArray[np.float64]) -> NDArray[np.float64]:
    """Angle of each segment modulo pi, radians."""
    delta = segments[:, 1] - segments[:, 0]
    return np.mod(np.arctan2(delta[:, 1], delta[:, 0]), math.pi)


@pytest.mark.parametrize("pattern", ["grid", "rectilinear", "gyroid", "cubic"])
@pytest.mark.parametrize("density", [0.0, -0.1])
def test_sparse_no_density_gives_no_lines(pattern: str, density: float) -> None:
    """Density 0 (or less) draws nothing."""
    out = sparse(density=density, pattern=pattern)
    assert out.shape == (0, 2, 2)


@pytest.mark.parametrize("pattern", ["grid", "rectilinear", "gyroid", "cubic"])
def test_sparse_empty_region_gives_no_lines(pattern: str) -> None:
    """An empty region draws nothing."""
    assert sparse(Region.empty(), pattern=pattern).shape == (0, 2, 2)


def test_sparse_unknown_pattern_raises() -> None:
    """An unknown pattern name is a ``ValueError``."""
    with pytest.raises(ValueError, match="honeycomb"):
        sparse(pattern="honeycomb")


def test_sparse_rectilinear_spacing_and_direction() -> None:
    """One direction, lines ``width / density`` apart."""
    out = sparse(pattern="rectilinear", density=0.2, angle=0.0, layer=0)
    assert len(out) > 0
    d = directions(out)
    assert np.all(np.minimum(d, math.pi - d) < 1e-6)
    gaps = np.diff(line_offsets(out, 0.0))
    np.testing.assert_allclose(gaps, WIDTH / 0.2, atol=1e-5)


def test_sparse_rectilinear_turns_ninety_degrees_on_odd_layers() -> None:
    """Odd layer indices rotate the lines by 90 degrees."""
    even = sparse(pattern="rectilinear", angle=0.3, layer=2)
    odd = sparse(pattern="rectilinear", angle=0.3, layer=3)
    d_even = directions(even)
    d_odd = directions(odd)
    assert np.allclose(d_even, 0.3, atol=1e-6)
    assert np.allclose(d_odd, 0.3 + math.pi / 2, atol=1e-6)
    gaps = np.diff(line_offsets(odd, 0.3 + math.pi / 2))
    np.testing.assert_allclose(gaps, WIDTH / 0.15, atol=1e-5)


def test_sparse_grid_has_two_directions_at_double_spacing() -> None:
    """Grid: lines in both directions, each ``2 * width / density`` apart."""
    out = sparse(pattern="grid", density=0.2, angle=0.0)
    d = directions(out)
    along_x = np.minimum(d, math.pi - d) < 1e-6
    along_y = np.abs(d - math.pi / 2) < 1e-6
    assert along_x.any()
    assert along_y.any()
    assert np.all(along_x | along_y)
    expected = 2 * WIDTH / 0.2
    np.testing.assert_allclose(np.diff(line_offsets(out[along_x], 0.0)), expected, atol=1e-5)
    np.testing.assert_allclose(
        np.diff(line_offsets(out[along_y], math.pi / 2)), expected, atol=1e-5
    )


def test_sparse_grid_does_not_turn_with_layer() -> None:
    """Grid draws both directions on every layer, so odd layers look the same."""
    even = sparse(pattern="grid", layer=0)
    odd = sparse(pattern="grid", layer=1)
    assert len(even) == len(odd)
    assert total_length(even) == pytest.approx(total_length(odd), abs=1e-6)


@pytest.mark.parametrize("pattern", ["grid", "rectilinear"])
@pytest.mark.parametrize("density", [0.1, 0.15, 0.3])
def test_sparse_deposited_share_matches_density(pattern: str, density: float) -> None:
    """Line length x width / area is the density, within 15 %."""
    out = sparse(pattern=pattern, density=density)
    share = total_length(out) * WIDTH / BIG.area
    assert share == pytest.approx(density, rel=0.15)


@pytest.mark.parametrize("pattern", ["gyroid", "cubic"])
def test_sparse_height_dependent_patterns_fall_back_to_grid(pattern: str) -> None:
    """Gyroid and cubic need the layer's height, so here they are drawn as the grid."""
    np.testing.assert_allclose(sparse(pattern=pattern), sparse(pattern="grid"), atol=1e-12)


@pytest.mark.parametrize("pattern", ["grid", "rectilinear"])
def test_sparse_density_above_one_clamps(pattern: str) -> None:
    """Density 3 draws the same as density 1."""
    region = Region.from_polygons([rect(0, 0, 20, 20)])
    np.testing.assert_allclose(
        sparse(region, density=3.0, pattern=pattern),
        sparse(region, density=1.0, pattern=pattern),
        atol=1e-12,
    )


def test_sparse_stays_inside_region() -> None:
    """Lines never leave the region (here with a hole)."""
    outer = rect(0, 0, 40, 40)
    hole = rect(15, 15, 10, 10)[::-1]
    region = Region.from_polygons([outer, hole])
    out = sparse(region, pattern="grid", density=0.3)
    assert len(out) > 0
    for end in (0, 1):
        x, y = out[:, end, 0], out[:, end, 1]
        assert x.min() >= -1e-6
        assert x.max() <= 40 + 1e-6
        inside_hole = (x > 15 + 1e-6) & (x < 25 - 1e-6) & (y > 15 + 1e-6) & (y < 25 - 1e-6)
        assert not inside_hole.any()


# --- gyroid_paths, order_paths, _chain ---------------------------------------------------


def _const_z(value: float) -> Callable[[NDArray[np.float64]], NDArray[np.float64]]:
    """A flat layer at ``value`` mm."""

    def z_of(points: NDArray[np.float64]) -> NDArray[np.float64]:
        return np.full(len(points), value, dtype=np.float64)

    return z_of


def _gyroid_value(x: NDArray[np.float64], y: NDArray[np.float64], z: float) -> NDArray[np.float64]:
    """The gyroid function sin X cos Y + sin Y cos Z + sin Z cos X (angles in radians)."""
    out: NDArray[np.float64] = np.sin(x) * np.cos(y) + np.sin(y) * np.cos(z) + np.sin(z) * np.cos(x)
    return out


def _all_points(paths: list[NDArray[np.float64]]) -> NDArray[np.float64]:
    return np.concatenate(paths)


def _length(paths: list[NDArray[np.float64]]) -> float:
    return float(sum(np.linalg.norm(np.diff(p, axis=0), axis=1).sum() for p in paths))


def _inside_rect(
    pts: NDArray[np.float64], x0: float, y0: float, x1: float, y1: float, margin: float
) -> bool:
    return bool(
        (pts[:, 0] >= x0 - margin).all()
        and (pts[:, 0] <= x1 + margin).all()
        and (pts[:, 1] >= y0 - margin).all()
        and (pts[:, 1] <= y1 + margin).all()
    )


def test_gyroid_zero_density_and_empty_region() -> None:
    region = Region.from_polygons([rect(0, 0, 20, 20)])
    assert gyroid_paths(region, width_mm=WIDTH, density=0.0, z_of=_const_z(1.0)) == []
    assert gyroid_paths(Region.empty(), width_mm=WIDTH, density=0.15, z_of=_const_z(1.0)) == []


def test_gyroid_points_stay_within_one_cell_of_region() -> None:
    region = Region.from_polygons([rect(5, 5, 20, 12)])
    paths = gyroid_paths(region, width_mm=WIDTH, density=0.15, z_of=_const_z(1.3))
    assert paths
    cell = GYROID_CELL_SHARE * WIDTH
    assert _inside_rect(_all_points(paths), 5, 5, 25, 17, cell + 1e-9)


def test_gyroid_polylines_are_continuous() -> None:
    region = Region.from_polygons([rect(0, 0, 20, 20)])
    paths = gyroid_paths(region, width_mm=WIDTH, density=0.15, z_of=_const_z(0.7))
    cell = GYROID_CELL_SHARE * WIDTH
    assert paths
    for p in paths:
        assert p.shape[1] == 2
        assert len(p) >= 2
        steps = np.linalg.norm(np.diff(p, axis=0), axis=1)
        assert steps.max() < 2 * cell


@pytest.mark.parametrize("density", [0.10, 0.15, 0.30])
def test_gyroid_line_length_matches_density(density: float) -> None:
    side = 60.0
    region = Region.from_polygons([rect(0, 0, side, side)])
    paths = gyroid_paths(region, width_mm=WIDTH, density=density, z_of=_const_z(0.9))
    share = _length(paths) * WIDTH / (side * side)
    assert share == pytest.approx(density, rel=0.25)


@pytest.mark.parametrize("z", [0.0, 0.8, 2.3])
def test_gyroid_points_lie_on_the_zero_set(z: float) -> None:
    density = 0.15
    period = GYROID_LENGTH_PER_AREA * WIDTH / density
    a = 2.0 * math.pi / period
    region = Region.from_polygons([rect(0, 0, 30, 30)])
    paths = gyroid_paths(region, width_mm=WIDTH, density=density, z_of=_const_z(z))
    pts = _all_points(paths)
    f = _gyroid_value(a * pts[:, 0], a * pts[:, 1], a * z)
    # Gradient magnitude bound: |grad f| <= 2 * sqrt(2) * a per mm; one cell of error.
    cell = GYROID_CELL_SHARE * WIDTH
    tol = 2.0 * math.sqrt(2.0) * a * cell
    assert np.abs(f).max() < tol
    # And a typical point is much closer than the bound.
    assert np.median(np.abs(f)) < 0.1 * tol


def test_gyroid_depends_on_z() -> None:
    region = Region.from_polygons([rect(0, 0, 20, 20)])
    a = gyroid_paths(region, width_mm=WIDTH, density=0.15, z_of=_const_z(0.0))
    b = gyroid_paths(region, width_mm=WIDTH, density=0.15, z_of=_const_z(2.0))
    pa, pb = _all_points(a), _all_points(b)
    same = pa.shape == pb.shape and np.allclose(pa, pb)
    assert not same


def test_gyroid_accepts_tilted_plane() -> None:
    region = Region.from_polygons([rect(0, 0, 20, 20)])

    def tilted(points: NDArray[np.float64]) -> NDArray[np.float64]:
        out: NDArray[np.float64] = 1.0 + 0.1 * points[:, 0] + 0.05 * points[:, 1]
        return out

    paths = gyroid_paths(region, width_mm=WIDTH, density=0.15, z_of=tilted)
    assert paths
    flat = gyroid_paths(region, width_mm=WIDTH, density=0.15, z_of=_const_z(1.0))
    assert not (
        _all_points(paths).shape == _all_points(flat).shape
        and np.allclose(_all_points(paths), _all_points(flat))
    )


def test_gyroid_tolerates_nan_height_outside_region() -> None:
    region = Region.from_polygons([rect(0, 0, 10, 10)])

    def z_of(points: NDArray[np.float64]) -> NDArray[np.float64]:
        z = np.full(len(points), 1.0)
        z[(points[:, 0] > 10.0) | (points[:, 1] > 10.0)] = np.nan
        return z

    paths = gyroid_paths(region, width_mm=WIDTH, density=0.15, z_of=z_of)
    assert paths
    assert np.isfinite(_all_points(paths)).all()


def test_finite_heights_leaves_known_heights_alone() -> None:
    z = np.array([1.0, 2.0, 3.5])
    np.testing.assert_array_equal(finite_heights(z), z)


def test_finite_heights_fills_unknown_ones_with_the_mean_of_the_rest() -> None:
    z = np.array([1.0, np.nan, 3.0, np.inf, -np.inf])
    np.testing.assert_allclose(finite_heights(z), [1.0, 2.0, 3.0, 2.0, 2.0])
    assert np.isnan(z[1])  # the input is not changed


def test_finite_heights_with_none_known_gives_zeros() -> None:
    out = finite_heights(np.full(4, np.nan))
    np.testing.assert_array_equal(out, np.zeros(4))
    assert finite_heights(np.zeros(0)).shape == (0,)


@given(st.lists(st.one_of(st.floats(-100, 100), st.just(math.nan)), min_size=1, max_size=30))
def test_finite_heights_is_always_finite_and_keeps_the_known(values: list[float]) -> None:
    z = np.array(values)
    out = finite_heights(z)
    assert np.isfinite(out).all()
    known = np.isfinite(z)
    np.testing.assert_array_equal(out[known], z[known])


def test_zero_lines_with_two_functions_traces_both_separately() -> None:
    region = Region.from_polygons([rect(0, 0, 10, 10)])

    def fields(nodes: NDArray[np.float64]) -> list[NDArray[np.float64]]:
        return [nodes[:, 0] - 3.2, nodes[:, 1] - 6.3]  # a vertical and a horizontal line

    lines = zero_lines(region, cell_mm=0.5, fields=fields)
    assert len(lines) == 2  # crossing, but not joined
    vertical = [p for p in lines if np.ptp(p[:, 0]) < 1e-9]
    horizontal = [p for p in lines if np.ptp(p[:, 1]) < 1e-9]
    assert len(vertical) == len(horizontal) == 1
    np.testing.assert_allclose(vertical[0][:, 0], 3.2, atol=1e-9)
    np.testing.assert_allclose(horizontal[0][:, 1], 6.3, atol=1e-9)
    assert _length(vertical) == pytest.approx(10.0, abs=0.5)
    assert _length(horizontal) == pytest.approx(10.0, abs=0.5)


def test_zero_lines_of_two_functions_are_the_lines_of_each_alone() -> None:
    region = Region.from_polygons([rect(0, 0, 10, 10)])

    def first(nodes: NDArray[np.float64]) -> NDArray[np.float64]:
        out: NDArray[np.float64] = nodes[:, 0] - 3.2
        return out

    def second(nodes: NDArray[np.float64]) -> NDArray[np.float64]:
        out: NDArray[np.float64] = nodes[:, 1] - 6.3
        return out

    both = zero_lines(region, cell_mm=0.5, fields=lambda n: [first(n), second(n)])
    one = zero_lines(region, cell_mm=0.5, fields=lambda n: [first(n)])
    two = zero_lines(region, cell_mm=0.5, fields=lambda n: [second(n)])
    assert len(both) == len(one) + len(two)
    for expected, got in zip([*one, *two], both, strict=True):
        np.testing.assert_allclose(got, expected)


def test_zero_lines_without_functions_or_region_is_empty() -> None:
    region = Region.from_polygons([rect(0, 0, 10, 10)])
    assert zero_lines(region, cell_mm=0.5, fields=lambda n: []) == []
    assert zero_lines(Region.empty(), cell_mm=0.5, fields=lambda n: [n[:, 0]]) == []


def test_order_paths_empty() -> None:
    assert order_paths([], np.zeros(2)) == []


def test_order_paths_keeps_every_path_and_starts_nearest() -> None:
    a = np.array([[0.0, 0.0], [1.0, 0.0]])
    b = np.array([[10.0, 0.0], [11.0, 0.0]])
    c = np.array([[5.0, 5.0], [5.0, 6.0], [6.0, 6.0]])
    out = order_paths([b, c, a], np.array([0.2, 0.0]))
    assert len(out) == 3
    key = lambda p: sorted(map(tuple, p.tolist()))  # noqa: E731
    assert sorted(map(key, out)) == sorted(map(key, [a, b, c]))
    assert np.allclose(out[0], a)  # nearest end is a's head


def test_order_paths_flips_when_tail_is_nearer() -> None:
    a = np.array([[0.0, 0.0], [1.0, 0.0]])
    out = order_paths([a], np.array([1.2, 0.0]))
    assert np.allclose(out[0], a[::-1])
    b = np.array([[3.0, 0.0], [2.0, 0.0]])
    out2 = order_paths([a, b], np.array([1.2, 0.0]))
    assert np.allclose(out2[0], a[::-1])
    assert np.allclose(out2[1], b[::-1])  # starts at its nearer end (2, 0)


def test_chain_joins_pieces_sharing_edge_ids() -> None:
    pieces = np.array(
        [
            [[0.0, 0.0], [1.0, 0.0]],
            [[2.0, 0.0], [1.0, 0.0]],  # shares edge 11 with the first, reversed
            [[2.0, 0.0], [3.0, 1.0]],
        ]
    )
    ends = np.array([[10, 11], [12, 11], [12, 13]], dtype=np.int64)
    lines = _chain(pieces, ends)
    assert len(lines) == 1
    line = lines[0]
    expected = np.array([[0.0, 0.0], [1.0, 0.0], [2.0, 0.0], [3.0, 1.0]])
    assert np.allclose(line, expected) or np.allclose(line, expected[::-1])


def test_chain_keeps_separate_pieces_separate() -> None:
    pieces = np.array([[[0.0, 0.0], [1.0, 0.0]], [[5.0, 5.0], [6.0, 5.0]]])
    ends = np.array([[1, 2], [3, 4]], dtype=np.int64)
    lines = _chain(pieces, ends)
    assert len(lines) == 2
    assert all(len(line) == 2 for line in lines)


def test_chain_empty() -> None:
    assert _chain(np.zeros((0, 2, 2)), np.zeros((0, 2), dtype=np.int64)) == []


# --- zoned_walls / _clip_loop (S19: seamless modifier wall counts) ----------------------

STEP = WALL_CLIP_STEP_MM
SPACING = bead_spacing(WIDTH, HEIGHT)


def _square() -> Region:
    return Region.from_polygons([rect(0.0, 0.0, 20.0, 20.0)])


def _left(count: int, x1: float = 10.0) -> tuple[Region, int]:
    return Region.from_polygons([rect(-5.0, -5.0, x1 + 5.0, 30.0)]), count


def _zoned(
    zones: list[tuple[Region, int]], walls: int = 2, island: Region | None = None
) -> tuple[list[Loop], Region]:
    return zoned_walls(
        _square() if island is None else island,
        walls=walls,
        zones=zones,
        width_mm=WIDTH,
        height_mm=HEIGHT,
    )


def _plain(walls: int) -> tuple[list[Loop], Region]:
    return island_walls(_square(), walls=walls, width_mm=WIDTH, height_mm=HEIGHT)


def _canon(loops: list[Loop]) -> list[tuple[int, bool, NDArray[np.float64]]]:
    """Loops in a comparable order: (wall, closed, points sorted lexicographically)."""
    out = [
        (lp.wall, lp.closed, lp.points[np.lexsort((lp.points[:, 1], lp.points[:, 0]))])
        for lp in loops
    ]
    return sorted(out, key=lambda item: (item[0], len(item[2]), float(item[2].sum())))


def _assert_same_loops(a: list[Loop], b: list[Loop]) -> None:
    ca, cb = _canon(a), _canon(b)
    assert len(ca) == len(cb)
    for (wa, closed_a, pa), (wb, closed_b, pb) in zip(ca, cb, strict=True):
        assert (wa, closed_a) == (wb, closed_b)
        assert pa.shape == pb.shape
        np.testing.assert_allclose(pa, pb, atol=1e-6)


def _dist_to_ring(points: NDArray[np.float64], ring: NDArray[np.float64]) -> NDArray[np.float64]:
    """Distance (n,) from each point to the closed polygon ``ring`` (k, 2), mm."""
    a = ring
    b = np.roll(ring, -1, axis=0)
    ab = b - a
    denom = np.maximum((ab * ab).sum(axis=1), 1e-18)
    ap = points[:, None, :] - a[None, :, :]
    t = np.clip((ap * ab[None]).sum(axis=2) / denom[None], 0.0, 1.0)
    closest = a[None] + t[..., None] * ab[None]
    out: NDArray[np.float64] = np.linalg.norm(points[:, None, :] - closest, axis=2).min(axis=1)
    return out


def test_zoned_walls_without_zones_is_island_walls() -> None:
    loops, fill = _zoned([])
    ref_loops, ref_fill = _plain(2)
    _assert_same_loops(loops, ref_loops)
    assert fill.area == pytest.approx(ref_fill.area, abs=1e-6)


def test_zoned_walls_with_zones_equal_to_walls_is_island_walls() -> None:
    loops, fill = _zoned([_left(2), _left(2, 15.0)])
    ref_loops, ref_fill = _plain(2)
    _assert_same_loops(loops, ref_loops)
    assert all(lp.closed for lp in loops)
    assert fill.area == pytest.approx(ref_fill.area, abs=1e-6)


def test_more_walls_in_a_zone_leave_two_closed_loops_and_one_joined_open_path() -> None:
    """Walls 2..4 are cut at the zone edge, then joined by turns into one serpentine."""
    loops, _fill = _zoned([_left(5)])
    assert sorted((lp.wall, lp.closed) for lp in loops) == [(0, True), (1, True), (2, False)]
    (path,) = (lp for lp in loops if not lp.closed)
    # It stays on the zone's side, except the turns, which reach at most JOIN_REACH spacings over.
    assert path.points[:, 0].max() <= 10.0 + JOIN_REACH * SPACING
    # Away from the turns every step is a clip step; the turns are short (about one spacing).
    steps = np.linalg.norm(np.diff(path.points, axis=0), axis=1)
    assert float(steps.max()) <= max(STEP, JOIN_REACH * SPACING) + 1e-9


def test_more_walls_in_a_zone_fill_is_between_two_and_five_walls() -> None:
    _loops, fill = _zoned([_left(5)])
    assert _plain(5)[1].area < fill.area < _plain(2)[1].area


def test_zone_pieces_lie_on_the_islands_offset_rings() -> None:
    """Every vertex, turns included, lies on one of the island's offset rings (walls 0..4)."""
    loops, _fill = _zoned([_left(5)])
    island = _square()
    rings = [island.offset(-(WIDTH / 2.0 + w * SPACING)).polygons()[0] for w in range(5)]
    for lp in loops:
        nearest = np.min([_dist_to_ring(lp.points, ring) for ring in rings], axis=0)
        assert float(nearest.max()) == pytest.approx(0.0, abs=1e-6)
    # The wall-0 and wall-1 loops lie on their own rings, as before.
    for lp in loops:
        if lp.closed:
            ring = rings[lp.wall]
            assert float(_dist_to_ring(lp.points, ring).max()) == pytest.approx(0.0, abs=1e-6)


def test_no_loop_runs_along_the_zone_edge() -> None:
    """The point of S19: the zone edge x = 10 gets no wall, only short turns at the joins."""
    loops, _fill = _zoned([_left(5)])
    max_turns = 2  # three open walls (2, 3, 4) join in at most two pairs
    along_total = 0
    for lp in loops:
        near_edge = np.abs(lp.points[:, 0] - 10.0) < 0.05
        both = near_edge[:-1] & near_edge[1:]
        if lp.closed:
            assert not np.any(near_edge & np.roll(near_edge, -1))
            continue
        steps = np.linalg.norm(np.diff(lp.points, axis=0), axis=1)
        # Only a join's turn may lie on the edge, and it is short.
        assert np.all(steps[both] <= JOIN_REACH * SPACING + 1e-9)
        along_total += int(both.sum())
    assert along_total <= max_turns


def test_fewer_walls_in_a_zone_keep_inner_loops_only_outside_it() -> None:
    loops, _fill = _zoned([_left(1)], walls=3)
    for lp in loops:
        if lp.wall == 0:
            assert lp.closed
        else:
            assert not lp.closed
            # Outside the zone, give or take a clip step and a turn at the edge.
            assert lp.points[:, 0].min() >= 10.0 - STEP - JOIN_REACH * SPACING - 1e-9
    # Walls 1 and 2 are joined into one path labelled with the lowest wall.
    assert sorted((lp.wall, lp.closed) for lp in loops) == [(0, True), (1, False)]
    inner = next(lp for lp in loops if lp.wall == 1)
    assert inner.points[:, 0].min() >= 10.0 - STEP - 1e-9


def test_three_outside_pieces_with_four_walls_become_one_path() -> None:
    loops, _fill = _zoned([_left(1)], walls=4)
    assert sorted((lp.wall, lp.closed) for lp in loops) == [(0, True), (1, False)]


def test_a_zone_covering_the_island_gives_that_zones_walls() -> None:
    whole = Region.from_polygons([rect(-5.0, -5.0, 30.0, 30.0)])
    loops, fill = _zoned([(whole, 4)])
    ref_loops, ref_fill = _plain(4)
    assert all(lp.closed for lp in loops)
    _assert_same_loops(loops, ref_loops)
    assert fill.area == pytest.approx(ref_fill.area, abs=1e-6)


def test_overlapping_zones_the_first_listed_wins() -> None:
    wide = _left(0, 15.0)
    first_wins, fill_a = _zoned([_left(5), wide])
    disjoint = Region.from_polygons([rect(10.0, -5.0, 5.0, 30.0)]), 0
    explicit, fill_b = _zoned([_left(5), disjoint])
    _assert_same_loops(first_wins, explicit)
    assert fill_a.area == pytest.approx(fill_b.area, abs=1e-6)
    swapped, _ = _zoned([wide, _left(5)])
    assert sum(lp.points[:, 0].min() < 9.0 for lp in swapped if lp.wall >= 2) == 0


def test_a_zone_outside_the_island_changes_nothing() -> None:
    far = Region.from_polygons([rect(40.0, 40.0, 5.0, 5.0)]), 5
    loops, fill = _zoned([far])
    ref_loops, ref_fill = _plain(2)
    assert all(lp.closed for lp in loops)
    _assert_same_loops(loops, ref_loops)
    assert fill.area == pytest.approx(ref_fill.area, abs=1e-6)


def test_a_zero_count_zone_has_no_loop_inside_it_not_even_the_outer_wall() -> None:
    loops, _fill = _zoned([_left(0)])
    assert loops
    assert any(lp.wall == 0 for lp in loops)
    for lp in loops:
        assert not lp.closed
        assert lp.points[:, 0].min() >= 10.0 - STEP - 1e-9


# --- _clip_loop ----------------------------------------------------------------------


def _keep(*rects: tuple[float, float, float, float]) -> Region:
    return Region.from_polygons([rect(*r) for r in rects])


def test_clip_loop_fully_inside_is_one_closed_loop() -> None:
    points = rect(0.0, 0.0, 10.0, 10.0)
    out = _clip_loop(points, _keep((-1.0, -1.0, 12.0, 12.0)), 3)
    assert len(out) == 1
    assert out[0].closed
    assert out[0].wall == 3
    np.testing.assert_allclose(out[0].points, points)


def test_clip_loop_fully_outside_is_empty() -> None:
    assert _clip_loop(rect(0.0, 0.0, 10.0, 10.0), _keep((50.0, 50.0, 5.0, 5.0)), 0) == []


def test_clip_loop_two_stretches_give_two_open_pieces_in_loop_order() -> None:
    points = rect(0.0, 0.0, 10.0, 10.0)
    keep = _keep((8.0, -1.0, 3.0, 12.0), (-1.0, 4.0, 3.0, 7.0))
    out = _clip_loop(points, keep, 1)
    assert len(out) == 2
    assert not any(lp.closed for lp in out)
    assert all(lp.wall == 1 for lp in out)
    first, second = out
    np.testing.assert_allclose(first.points[0], (8.0, 0.0), atol=STEP)
    np.testing.assert_allclose(first.points[-1], (8.0, 10.0), atol=STEP)
    np.testing.assert_allclose(second.points[0], (2.0, 10.0), atol=STEP)
    np.testing.assert_allclose(second.points[-1], (0.0, 4.0), atol=STEP)


def test_clip_loop_stretch_crossing_the_loop_start_is_one_piece() -> None:
    points = rect(0.0, 0.0, 10.0, 10.0)  # the loop starts (and ends) at the corner (0, 0)
    out = _clip_loop(points, _keep((-1.0, -1.0, 12.0, 4.0)), 0)
    assert len(out) == 1
    piece = out[0]
    assert not piece.closed
    np.testing.assert_allclose(piece.points[0], (0.0, 3.0), atol=STEP)
    np.testing.assert_allclose(piece.points[-1], (10.0, 3.0), atol=STEP)
    length = float(np.linalg.norm(np.diff(piece.points, axis=0), axis=1).sum())
    assert length == pytest.approx(16.0, abs=2 * STEP)
    assert np.any(np.linalg.norm(piece.points - (0.0, 0.0), axis=1) < 1e-9)


# --- _join_open_pieces ---------------------------------------------------------------


def _open(wall: int, *xy: tuple[float, float]) -> Loop:
    return Loop(np.array(xy, dtype=np.float64), wall, closed=False)


def _line(wall: int, x: float, y0: float, y1: float, n: int = 5) -> Loop:
    """An open piece on the vertical line ``x`` from y0 to y1 with ``n`` points."""
    return Loop(
        np.column_stack([np.full(n, x), np.linspace(y0, y1, n)]).astype(np.float64),
        wall,
        closed=False,
    )


def test_join_two_neighbouring_pieces_with_close_ends() -> None:
    a = _line(1, 0.0, 10.0, 0.0)  # ends at (0, 0)
    b = _line(2, 0.4, 0.0, 5.0)  # starts at (0.4, 0): 0.4 mm away; its far end is 5 mm off
    out = _join_open_pieces([a, b], SPACING)
    assert len(out) == 1
    path = out[0]
    assert not path.closed
    assert path.wall == 1
    # Exactly one step is the turn between the pieces: the 0.4 mm gap.
    steps = np.linalg.norm(np.diff(path.points, axis=0), axis=1)
    assert int(np.sum(np.isclose(steps, 0.4, atol=1e-9))) == 1
    assert len(path.points) == 10


def test_join_keeps_every_point_in_order() -> None:
    a = _line(1, 0.0, 10.0, 0.0, 6)
    b = _line(2, 0.4, 0.0, 5.0, 7)
    (path,) = _join_open_pieces([a, b], SPACING)
    assert len(path.points) == 13
    # Free ends are the two far ends; the path runs through the turn exactly once.
    ends = {tuple(map(float, path.points[0])), tuple(map(float, path.points[-1]))}
    assert ends == {(0.0, 10.0), (0.4, 5.0)}


def test_join_does_not_join_walls_that_are_not_neighbours() -> None:
    a = _line(1, 0.0, 10.0, 0.0)
    b = _line(3, 0.4, 0.0, 10.0)
    out = _join_open_pieces([a, b], SPACING)
    assert len(out) == 2
    assert sorted(lp.wall for lp in out) == [1, 3]


def test_join_does_not_join_the_same_wall() -> None:
    out = _join_open_pieces([_line(2, 0.0, 10.0, 0.0), _line(2, 0.4, 0.0, 10.0)], SPACING)
    assert len(out) == 2


def test_join_ignores_ends_beyond_the_reach() -> None:
    gap = JOIN_REACH * SPACING + 0.05
    out = _join_open_pieces([_line(1, 0.0, 10.0, 0.0), _line(2, gap, 0.0, 10.0)], SPACING)
    assert len(out) == 2


def test_join_accepts_ends_just_inside_the_reach() -> None:
    gap = JOIN_REACH * SPACING - 0.05
    out = _join_open_pieces([_line(1, 0.0, 10.0, 0.0), _line(2, gap, 0.0, 10.0)], SPACING)
    assert len(out) == 1


def test_join_leaves_closed_loops_and_wall_zero_alone() -> None:
    closed = Loop(np.array(rect(0.0, 0.0, 5.0, 5.0), dtype=np.float64), 1)
    outer = _line(0, 0.0, 10.0, 0.0)
    near = _line(1, 0.3, 0.0, 10.0)  # close to the wall-0 piece, but wall 0 is never joined
    out = _join_open_pieces([closed, outer, near], SPACING)
    assert len(out) == 3
    assert any(lp is closed for lp in out)
    assert any(lp is outer for lp in out)
    assert any(lp is near for lp in out)


def test_join_with_fewer_than_two_open_inner_pieces_is_a_no_op() -> None:
    only = _line(1, 0.0, 0.0, 5.0)
    assert _join_open_pieces([only], SPACING) == [only]
    assert _join_open_pieces([], SPACING) == []


def test_join_three_pieces_make_one_serpentine() -> None:
    a = _line(1, 0.0, 10.0, 0.0)  # ends at (0, 0)
    b = _line(2, 0.4, 0.0, 6.0)  # (0.4, 0) .. (0.4, 6)
    c = _line(3, 0.8, 6.0, 0.0)  # starts (0.8, 6): 0.4 from b's end
    out = _join_open_pieces([a, b, c], SPACING)
    assert len(out) == 1
    assert out[0].wall == 1
    assert not out[0].closed
    assert len(out[0].points) == 15
    steps = np.linalg.norm(np.diff(out[0].points, axis=0), axis=1)
    assert float(steps.max()) == pytest.approx(2.5, abs=1e-9)  # a's own 2.5 mm steps
    # The turns are the two 0.4 mm steps.
    assert int(np.sum(np.isclose(steps, 0.4, atol=1e-9))) == 2


def test_join_never_closes_a_ring_of_four_ends() -> None:
    """Both ends of wall 1 and wall 2 are close: only one pair may join, never a cycle."""
    a = _line(1, 0.0, 0.0, 10.0)
    b = _line(2, 0.4, 0.0, 10.0)  # both its ends sit 0.4 mm from a's two ends
    out = _join_open_pieces([a, b], SPACING)
    assert len(out) == 1
    assert not out[0].closed
    assert len(out[0].points) == 10
    steps = np.linalg.norm(np.diff(out[0].points, axis=0), axis=1)
    assert int(np.sum(np.isclose(steps, 0.4, atol=1e-9))) == 1  # one turn, not two


def test_join_three_pieces_in_a_ring_of_ends_stay_acyclic() -> None:
    a = _line(1, 0.0, 0.0, 10.0)
    b = _line(2, 0.4, 0.0, 10.0)
    c = _line(3, 0.8, 0.0, 10.0)  # every neighbouring pair is close at both ends
    out = _join_open_pieces([a, b, c], SPACING)
    assert len(out) == 1
    assert len(out[0].points) == 15
    assert not out[0].closed
    assert out[0].wall == 1


def test_join_is_nearest_first() -> None:
    """a's end has two candidates; the nearer one (0.2) wins, the other stays unjoined."""
    a = _line(1, 0.0, 10.0, 0.0)  # ends at (0, 0)
    near = _line(2, 0.2, 0.0, 5.0)  # starts 0.2 away
    far = _line(2, -0.6, 0.0, 5.0)  # starts 0.6 away; its other end is 5 mm off
    out = _join_open_pieces([a, near, far], SPACING)
    assert len(out) == 2
    joined = next(lp for lp in out if len(lp.points) == 10)
    other = next(lp for lp in out if len(lp.points) == 5)
    assert joined.wall == 1
    np.testing.assert_allclose(other.points[:, 0], -0.6)
    steps = np.linalg.norm(np.diff(joined.points, axis=0), axis=1)
    assert float(steps.min()) == pytest.approx(0.2, abs=1e-9)


def test_join_total_points_are_kept() -> None:
    pieces = [_line(1, 0.0, 10.0, 0.0, 4), _line(2, 0.4, 0.0, 10.0, 7), _line(3, 0.8, 10.0, 0.0, 9)]
    out = _join_open_pieces(pieces, SPACING)
    assert sum(len(lp.points) for lp in out) == 20
