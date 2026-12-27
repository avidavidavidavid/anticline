"""Tests for ``anticline.slicing.extension`` (extended anchors, ADR-0011).

Anchors are square grids of triangles with known heights; outlines and shadows
are built with ``Region.from_polygons``. Expected values come from the module's
docstrings and the ADR, not from its internals.
"""

from __future__ import annotations

import math

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.slicing.extension import (
    EXTRA_HEIGHT_MM,
    Extension,
    _extra_heights,
    _fade_length,
    _spread,
    best_fit_plane,
    extend_anchor,
)
from anticline.slicing.geometry import Region
from anticline.slicing.surface import AnchorSurface

F64 = NDArray[np.float64]
I64 = NDArray[np.int64]

HOLE = (3, 7)  # hole cells [3, 7) x [3, 7) of an 10 x 10 cell grid


# ------------------------------------------------------------------ helpers


def _square(x0: float, y0: float, size: float, margin: float = 0.0) -> F64:
    """Counter-clockwise square outline (4, 2), grown by ``margin`` on every side."""
    lo_x, lo_y, hi_x, hi_y = x0 - margin, y0 - margin, x0 + size + margin, y0 + size + margin
    return np.array([[lo_x, lo_y], [hi_x, lo_y], [hi_x, hi_y], [lo_x, hi_y]], dtype=np.float64)


def _grid(
    x0: float,
    y0: float,
    size: float,
    cells: int,
    height: F64,
    hole: tuple[int, int] | None = None,
) -> F64:
    """Triangles (m, 3, 3) of a square grid; ``height`` is the (cells+1, cells+1) vertex z.

    Cells with both indices in ``hole`` (a half-open index range) are left out.
    """
    xs = x0 + np.linspace(0.0, size, cells + 1)
    ys = y0 + np.linspace(0.0, size, cells + 1)
    tris: list[list[list[float]]] = []
    for i in range(cells):
        for j in range(cells):
            if hole is not None and hole[0] <= i < hole[1] and hole[0] <= j < hole[1]:
                continue
            a = [xs[i], ys[j], height[i, j]]
            b = [xs[i + 1], ys[j], height[i + 1, j]]
            c = [xs[i + 1], ys[j + 1], height[i + 1, j + 1]]
            d = [xs[i], ys[j + 1], height[i, j + 1]]
            tris += [[a, b, c], [a, c, d]]
    return np.array(tris, dtype=np.float64)


def _plane_height(x0: float, y0: float, size: float, cells: int, plane: tuple[float, ...]) -> F64:
    """Vertex heights of z = a x + b y + c over the grid."""
    xs = x0 + np.linspace(0.0, size, cells + 1)
    ys = y0 + np.linspace(0.0, size, cells + 1)
    gx, gy = np.meshgrid(xs, ys, indexing="ij")
    out: F64 = plane[0] * gx + plane[1] * gy + plane[2]
    return out


def _plane_anchor(
    plane: tuple[float, float, float],
    x0: float = 0.0,
    y0: float = 0.0,
    size: float = 10.0,
    cells: int = 5,
) -> AnchorSurface:
    height = _plane_height(x0, y0, size, cells, plane)
    return AnchorSurface.from_triangles(_grid(x0, y0, size, cells, height))


def _max_slope_deg(triangles: F64) -> float:
    """Steepest triangle against the bed, degrees."""
    normal = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    nz = np.abs(normal[:, 2]) / np.linalg.norm(normal, axis=1)
    return float(np.degrees(np.arccos(np.clip(nz, 0.0, 1.0))).max())


def _line(x_from: float, x_to: float, y: float, step: float = 0.01) -> F64:
    xs = np.arange(x_from, x_to + step / 2, step)
    return np.column_stack([xs, np.full(len(xs), y)])


def _grid_faces(n: int) -> tuple[F64, I64]:
    """Points (n*n, 2) of a unit grid and its triangulation (two per cell)."""
    gx, gy = np.meshgrid(np.arange(n, dtype=np.float64), np.arange(n, dtype=np.float64))
    points = np.column_stack([gx.ravel(), gy.ravel()])
    faces: list[list[int]] = []
    for j in range(n - 1):
        for i in range(n - 1):
            a, b, c, d = j * n + i, j * n + i + 1, (j + 1) * n + i + 1, (j + 1) * n + i
            faces += [[a, b, c], [a, c, d]]
    return points, np.array(faces, dtype=np.int64)


# ------------------------------------------------------------------ best_fit_plane


@pytest.mark.parametrize("origin", [(0.0, 0.0), (100.0, 100.0), (-120.0, 95.0)])
def test_best_fit_plane_many_triangles_exact(origin: tuple[float, float]) -> None:
    plane = (0.0875, -0.0312, 4.5)
    anchor = _plane_anchor(plane, origin[0], origin[1], size=20.0, cells=4)
    assert best_fit_plane(anchor) == pytest.approx(plane, abs=1e-9)


@pytest.mark.parametrize("origin", [(0.0, 0.0), (100.0, 100.0)])
def test_best_fit_plane_two_triangles_exact(origin: tuple[float, float]) -> None:
    """Two triangles (a tilted square) fix the plane; centroids alone would not."""
    plane = (-0.05, 0.12, 7.0)
    anchor = _plane_anchor(plane, origin[0], origin[1], size=10.0, cells=1)
    assert len(anchor.triangles) == 2
    assert best_fit_plane(anchor) == pytest.approx(plane, abs=1e-9)


def test_best_fit_plane_single_triangle_exact() -> None:
    tri = np.array([[[100.0, 100.0, 1.0], [110.0, 100.0, 2.0], [100.0, 110.0, 3.0]]])
    a, b, c = best_fit_plane(AnchorSurface.from_triangles(tri))
    assert (a, b) == pytest.approx((0.1, 0.2), abs=1e-9)
    assert a * 100.0 + b * 100.0 + c == pytest.approx(1.0, abs=1e-9)


def test_best_fit_plane_v_shape_gives_average_tilt() -> None:
    """z = s|x - 5| + t x: the slopes are t - s and t + s; the average tilt is t."""
    s, t = 0.2, 0.05
    xs = [0.0, 5.0, 10.0]
    tris: list[list[list[float]]] = []

    def z(x: float) -> float:
        return s * abs(x - 5.0) + t * x

    for i in range(2):  # each cell is a fan around its centre: symmetric in x and y
        x_a, x_b = xs[i], xs[i + 1]
        corners = [(x_a, 0.0), (x_b, 0.0), (x_b, 10.0), (x_a, 10.0)]
        p = [[x, y, z(x)] for x, y in corners]
        mid_x = (x_a + x_b) / 2.0
        mid = [mid_x, 5.0, z(mid_x)]
        tris.extend([p[k], p[(k + 1) % 4], mid] for k in range(4))
    a, b, c = best_fit_plane(AnchorSurface.from_triangles(np.array(tris)))
    assert a == pytest.approx(t, abs=1e-9)
    assert b == pytest.approx(0.0, abs=1e-9)
    assert 0.0 <= c <= s * 5.0 + 1e-9


# ------------------------------------------------------------------ extend_anchor


def test_shadow_equals_outline_adds_nothing() -> None:
    anchor = _plane_anchor((0.05, 0.0, 3.0))
    outline = Region.from_polygons([_square(0, 0, 10)])
    ext = extend_anchor(anchor, outline, Region.from_polygons([_square(0, 0, 10)]))
    assert isinstance(ext, Extension)
    assert ext.added_area_mm2 == 0.0
    assert ext.max_slope_deg == 0.0
    assert ext.surface is anchor


def test_shadow_inside_outline_adds_nothing() -> None:
    anchor = _plane_anchor((0.05, 0.0, 3.0))
    outline = Region.from_polygons([_square(0, 0, 10)])
    ext = extend_anchor(anchor, outline, Region.from_polygons([_square(2, 2, 5)]))
    assert ext.added_area_mm2 == 0.0
    assert ext.max_slope_deg == 0.0
    q = np.array([[3.0, 3.0], [9.0, 1.0]])
    assert ext.surface.z(q) == pytest.approx(anchor.z(q), abs=1e-12)


def test_added_area_is_the_band() -> None:
    anchor = _plane_anchor((0.0, 0.0, 1.0))
    outline = Region.from_polygons([_square(0, 0, 10)])
    ext = extend_anchor(anchor, outline, Region.from_polygons([_square(0, 0, 10, 2.0)]))
    assert ext.added_area_mm2 == pytest.approx(14.0**2 - 10.0**2, abs=1e-6)


@settings(deadline=None, max_examples=25)
@given(
    seed=st.integers(0, 10_000),
    x0=st.floats(0.0, 120.0),
    y0=st.floats(0.0, 120.0),
    margin=st.floats(0.5, 8.0),
    a=st.floats(-0.15, 0.15),
    b=st.floats(-0.15, 0.15),
    c=st.floats(0.0, 20.0),
)
def test_extension_is_exact_on_the_anchor(
    seed: int, x0: float, y0: float, margin: float, a: float, b: float, c: float
) -> None:
    """Inside the anchor and on its edge the extended surface is the anchor's."""
    rng = np.random.default_rng(seed)
    size, cells = 10.0, 4
    height = _plane_height(x0, y0, size, cells, (a, b, c)) + rng.uniform(
        -0.3, 0.3, (cells + 1, cells + 1)
    )
    anchor = AnchorSurface.from_triangles(_grid(x0, y0, size, cells, height))
    outline = Region.from_polygons([_square(x0, y0, size)])
    shadow = Region.from_polygons([_square(x0, y0, size, margin)])
    ext = extend_anchor(anchor, outline, shadow)
    inside = np.column_stack(
        [
            rng.uniform(x0 + 0.01, x0 + size - 0.01, 200),
            rng.uniform(y0 + 0.01, y0 + size - 0.01, 200),
        ]
    )
    assert ext.surface.z(inside) == pytest.approx(anchor.z(inside), abs=1e-12)
    t = rng.uniform(0.0, size, 50)
    edge = np.concatenate(
        [
            np.column_stack([np.full(50, x0), y0 + t]),
            np.column_stack([x0 + t, np.full(50, y0 + size)]),
        ]
    )
    expected = anchor.z(edge)
    assert np.isfinite(expected).all()
    assert ext.surface.z(edge) == pytest.approx(expected, abs=1e-9)


@settings(deadline=None, max_examples=25)
@given(
    seed=st.integers(0, 10_000),
    x0=st.floats(0.0, 120.0),
    y0=st.floats(0.0, 120.0),
    margin=st.floats(2.5, 8.0),
    a=st.floats(-0.15, 0.15),
    b=st.floats(-0.15, 0.15),
    c=st.floats(0.0, 20.0),
)
def test_extension_is_continuous_across_the_edge(
    seed: int, x0: float, y0: float, margin: float, a: float, b: float, c: float
) -> None:
    """No jump larger than slope x step along a line crossing the anchor's edge."""
    rng = np.random.default_rng(seed)
    size, cells, step = 10.0, 4, 0.01
    height = _plane_height(x0, y0, size, cells, (a, b, c)) + rng.uniform(
        -0.2, 0.2, (cells + 1, cells + 1)
    )
    anchor = AnchorSurface.from_triangles(_grid(x0, y0, size, cells, height))
    outline = Region.from_polygons([_square(x0, y0, size)])
    shadow = Region.from_polygons([_square(x0, y0, size, margin)])
    ext = extend_anchor(anchor, outline, shadow)
    slope = math.tan(math.radians(max(ext.max_slope_deg, _max_slope_deg(anchor.triangles))))
    line = _line(x0 + size - 2.0, x0 + size + 2.0, y0 + size * rng.uniform(0.1, 0.9), step)
    z = ext.surface.z(line)
    assert np.isfinite(z).all()
    assert np.abs(np.diff(z)).max() <= slope * step * (1 + 1e-6) + 1e-9


@settings(deadline=None, max_examples=15)
@given(
    seed=st.integers(0, 10_000),
    cells=st.sampled_from([5, 10]),
    margin=st.floats(2.5, 8.0),
    a=st.floats(-0.15, 0.15),
    b=st.floats(-0.15, 0.15),
)
def test_extension_is_continuous_when_anchor_vertices_meet_the_split_edges(
    seed: int, cells: int, margin: float, a: float, b: float
) -> None:
    """Same property, anchor vertices on the 1 mm split points of its outline."""
    rng = np.random.default_rng(seed)
    size, step = 10.0, 0.01
    height = _plane_height(0.0, 0.0, size, cells, (a, b, 1.0)) + rng.uniform(
        -0.2, 0.2, (cells + 1, cells + 1)
    )
    anchor = AnchorSurface.from_triangles(_grid(0.0, 0.0, size, cells, height))
    outline = Region.from_polygons([_square(0, 0, size)])
    shadow = Region.from_polygons([_square(0, 0, size, margin)])
    ext = extend_anchor(anchor, outline, shadow)
    slope = math.tan(math.radians(max(ext.max_slope_deg, _max_slope_deg(anchor.triangles))))
    line = _line(size - 2.0, size + 2.0, size * rng.uniform(0.1, 0.9), step)
    z = ext.surface.z(line)
    assert np.isfinite(z).all()
    assert np.abs(np.diff(z)).max() <= slope * step * (1 + 1e-6) + 1e-9


def test_planar_continuation_within_band() -> None:
    """A 5 degree plane continues as that plane, easing by exp(-d / fade), fade >= 10."""
    slope = math.tan(math.radians(5.0))
    plane = (slope, 0.0, 2.0)
    anchor = _plane_anchor(plane, 0.0, 0.0, size=10.0, cells=5)
    outline = Region.from_polygons([_square(0, 0, 10)])
    shadow = Region.from_polygons([_square(0, 0, 10, 2.0)])
    ext = extend_anchor(anchor, outline, shadow)
    rng = np.random.default_rng(3)
    pts = rng.uniform(-2.0, 12.0, (400, 2))
    outside = pts[(pts < 0).any(axis=1) | (pts > 10).any(axis=1)]
    plane_z = plane[0] * outside[:, 0] + plane[2]
    z = ext.surface.z(outside)
    assert np.isfinite(z).all()
    # Deviation from the plane at a vertex is |P - L| (1 - exp(-d / fade)), fade >= 10.
    # A point is a mix of the vertices of a triangle up to ~1.5 mm (edge_mm) further out,
    # and |P - L| <= slope x 7 mm over the shadow.
    d = np.hypot(
        np.maximum(np.maximum(-outside[:, 0], outside[:, 0] - 10.0), 0.0),
        np.maximum(np.maximum(-outside[:, 1], outside[:, 1] - 10.0), 0.0),
    )
    bound = plane[0] * 7.0 * (1.0 - np.exp(-(d + 1.5) / 10.0)) + 1e-6
    assert (np.abs(z - plane_z) <= bound).all()
    assert ext.max_slope_deg <= 5.0 + 0.5
    assert ext.max_slope_deg > 4.0  # it did continue the tilt


def test_flat_anchor_with_hole_fills_flat() -> None:
    height = np.full((11, 11), 5.0)
    tris = _grid(0.0, 0.0, 10.0, 10, height, hole=HOLE)
    anchor = AnchorSurface.from_triangles(tris)
    outline = Region.from_polygons([_square(0, 0, 10), _square(3, 3, 4)[::-1]])
    shadow = Region.from_polygons([_square(0, 0, 10)])
    ext = extend_anchor(anchor, outline, shadow)
    assert ext.added_area_mm2 == pytest.approx(16.0, abs=1e-6)
    rng = np.random.default_rng(0)
    pts = rng.uniform(3.0, 7.0, (300, 2))
    assert ext.surface.z(pts) == pytest.approx(np.full(300, 5.0), abs=1e-9)
    assert ext.max_slope_deg == pytest.approx(0.0, abs=1e-6)


def test_tilted_anchor_with_hole_fills_the_plane() -> None:
    plane = (0.08, -0.04, 3.0)
    height = _plane_height(100.0, 100.0, 10.0, 10, plane)
    anchor = AnchorSurface.from_triangles(_grid(100.0, 100.0, 10.0, 10, height, hole=HOLE))
    outline = Region.from_polygons([_square(100, 100, 10), _square(103, 103, 4)[::-1]])
    shadow = Region.from_polygons([_square(100, 100, 10)])
    ext = extend_anchor(anchor, outline, shadow)
    assert ext.added_area_mm2 == pytest.approx(16.0, abs=1e-6)
    rng = np.random.default_rng(1)
    pts = rng.uniform(103.0, 107.0, (300, 2))
    expected = plane[0] * pts[:, 0] + plane[1] * pts[:, 1] + plane[2]
    assert ext.surface.z(pts) == pytest.approx(expected, abs=1e-9)


def test_flat_anchor_stays_flat_everywhere() -> None:
    anchor = _plane_anchor((0.0, 0.0, 4.0))
    outline = Region.from_polygons([_square(0, 0, 10)])
    ext = extend_anchor(anchor, outline, Region.from_polygons([_square(0, 0, 10, 30.0)]))
    rng = np.random.default_rng(5)
    pts = rng.uniform(-30.0, 40.0, (300, 2))
    assert ext.surface.z(pts) == pytest.approx(np.full(300, 4.0), abs=1e-9)
    assert ext.max_slope_deg == pytest.approx(0.0, abs=1e-6)


@pytest.mark.slow
def test_tilted_anchor_fades_to_the_mean_level_far_away() -> None:
    slope = math.tan(math.radians(5.0))
    plane = (slope, 0.0, 2.0)
    anchor = _plane_anchor(plane, 0.0, 0.0, size=10.0, cells=5)
    level = plane[0] * 5.0 + plane[2]
    outline = Region.from_polygons([_square(0, 0, 10)])
    shadow = Region.from_polygons([_square(0, 0, 10, 60.0)])
    ext = extend_anchor(anchor, outline, shadow)
    # The outer ring of the shadow, 60 mm from the anchor: exp(-6) of the rise remains.
    t = np.linspace(-59.9, 69.9, 40)
    ring = np.concatenate(
        [
            np.column_stack([t, np.full(40, -59.9)]),
            np.column_stack([t, np.full(40, 69.9)]),
            np.column_stack([np.full(40, -59.9), t]),
            np.column_stack([np.full(40, 69.9), t]),
        ]
    )
    z = ext.surface.z(ring)
    assert np.isfinite(z).all()
    rise = np.abs(plane[0] * ring[:, 0] + plane[2] - level)
    assert np.abs(z - level).max() <= rise.max() * math.exp(-5.8) + 0.01


@pytest.mark.slow
def test_slope_limit_bounds_the_extension() -> None:
    limit = 11.5
    slope = math.tan(math.radians(5.0))
    anchor = _plane_anchor((slope, 0.0, 2.0), 0.0, 0.0, size=10.0, cells=5)
    outline = Region.from_polygons([_square(0, 0, 10)])
    shadow = Region.from_polygons([_square(0, 0, 10, 60.0)])
    ext = extend_anchor(anchor, outline, shadow, slope_limit_deg=limit)
    assert 0.0 < ext.max_slope_deg <= limit


def test_slope_limit_steep_plane_is_not_eased() -> None:
    """A plane at the limit continues unchanged (no easing at all)."""
    limit = 11.5
    slope = math.tan(math.radians(limit))
    plane = (slope, 0.0, 2.0)
    anchor = _plane_anchor(plane, 0.0, 0.0, size=10.0, cells=5)
    outline = Region.from_polygons([_square(0, 0, 10)])
    shadow = Region.from_polygons([_square(0, 0, 10, 5.0)])
    ext = extend_anchor(anchor, outline, shadow, slope_limit_deg=limit)
    pts = np.array([[-4.0, 3.0], [14.0, 8.0], [5.0, -3.0]])
    assert ext.surface.z(pts) == pytest.approx(plane[0] * pts[:, 0] + plane[2], abs=1e-6)
    assert ext.max_slope_deg <= limit + 1e-6


def test_max_slope_is_zero_without_extension_and_excludes_slivers() -> None:
    anchor = _plane_anchor((0.1, 0.0, 1.0))
    outline = Region.from_polygons([_square(0, 0, 10)])
    none = extend_anchor(anchor, outline, outline)
    assert none.max_slope_deg == 0.0
    # An irregular shadow edge makes slivers; none may be reported as near-vertical.
    shadow = Region.from_polygons([_square(0, 0, 10, 1.37)])
    ext = extend_anchor(anchor, outline, shadow, edge_mm=0.9)
    assert 0.0 < ext.max_slope_deg < 45.0


def test_wavy_anchor_extension_does_not_overshoot() -> None:
    size, cells, margin = 12.0, 6, 6.0
    rng = np.random.default_rng(11)
    plane = (0.04, 0.03, 5.0)
    wave = rng.uniform(-0.5, 0.5, (cells + 1, cells + 1))
    height = _plane_height(0.0, 0.0, size, cells, plane) + wave
    anchor = AnchorSurface.from_triangles(_grid(0.0, 0.0, size, cells, height))
    outline = Region.from_polygons([_square(0, 0, size)])
    shadow = Region.from_polygons([_square(0, 0, size, margin)])
    ext = extend_anchor(anchor, outline, shadow)
    corners = np.array([[-margin, -margin], [size + margin, size + margin]])
    corners = np.array([[x, y] for x in corners[:, 0] for y in corners[:, 1]])
    plane_at = corners @ np.array(plane[:2]) + plane[2]
    detail = height - _plane_height(0.0, 0.0, size, cells, plane)
    low = plane_at.min() + min(0.0, detail.min())
    high = plane_at.max() + max(0.0, detail.max())
    pts = rng.uniform(-margin, size + margin, (500, 2))
    pts = pts[(pts < 0).any(axis=1) | (pts > size).any(axis=1)]
    z = ext.surface.z(pts)
    assert np.isfinite(z).all()
    assert (z >= low - 1e-9).all()
    assert (z <= high + 1e-9).all()


def test_extend_anchor_is_pure() -> None:
    anchor = _plane_anchor((0.05, -0.02, 3.0))
    outline = Region.from_polygons([_square(0, 0, 10)])
    shadow = Region.from_polygons([_square(0, 0, 10, 3.0)])
    before = anchor.triangles.copy()
    first = extend_anchor(anchor, outline, shadow, slope_limit_deg=11.5)
    second = extend_anchor(anchor, outline, shadow, slope_limit_deg=11.5)
    assert first.added_area_mm2 == second.added_area_mm2
    assert first.max_slope_deg == second.max_slope_deg
    assert np.array_equal(first.surface.triangles, second.surface.triangles)
    assert np.array_equal(anchor.triangles, before)


# ------------------------------------------------------------------ _spread


def _known_boundary(n: int, rng: np.random.Generator) -> tuple[F64, F64, I64]:
    """Grid points, faces and values known only on the grid's outer ring."""
    points, faces = _grid_faces(n)
    values = np.full(len(points), np.nan)
    ring = (
        (points[:, 0] == 0)
        | (points[:, 1] == 0)
        | (points[:, 0] == n - 1)
        | (points[:, 1] == n - 1)
    )
    values[ring] = rng.uniform(-2.0, 3.0, int(ring.sum()))
    return values, points, faces


def test_spread_keeps_known_values_exactly() -> None:
    values, points, faces = _known_boundary(6, np.random.default_rng(0))
    out = _spread(values, points, faces, 10.0)
    known = np.isfinite(values)
    assert np.array_equal(out[known], values[known])
    assert np.isfinite(out).all()


def test_spread_does_not_modify_its_input() -> None:
    values, points, faces = _known_boundary(5, np.random.default_rng(1))
    snapshot = values.copy()
    _spread(values, points, faces, 10.0)
    assert np.array_equal(values, snapshot, equal_nan=True)


def test_spread_all_known_returns_values() -> None:
    points, faces = _grid_faces(4)
    values = np.arange(16, dtype=np.float64)
    assert np.array_equal(_spread(values, points, faces, 10.0), values)


@settings(deadline=None, max_examples=40)
@given(
    seed=st.integers(0, 10_000),
    n=st.integers(3, 8),
    fade=st.floats(0.5, 50.0),
)
def test_spread_maximum_principle(seed: int, n: int, fade: float) -> None:
    values, points, faces = _known_boundary(n, np.random.default_rng(seed))
    out = _spread(values, points, faces, fade)
    known = values[np.isfinite(values)]
    low, high = min(0.0, known.min()), max(0.0, known.max())
    assert np.isfinite(out).all()
    assert (out >= low - 1e-9).all()
    assert (out <= high + 1e-9).all()


def test_spread_with_no_known_vertices_is_zero() -> None:
    points, faces = _grid_faces(4)
    out = _spread(np.full(len(points), np.nan), points, faces, 10.0)
    assert np.array_equal(out, np.zeros(len(points)))


def test_spread_piece_without_known_vertices_is_zero() -> None:
    """Two disconnected grids: the one with known values spreads, the other is 0."""
    values, points, faces = _known_boundary(4, np.random.default_rng(2))
    count = len(points)
    points2 = points + np.array([100.0, 0.0])
    all_points = np.concatenate([points, points2])
    all_faces = np.concatenate([faces, faces + count])
    all_values = np.concatenate([values, np.full(count, np.nan)])
    out = _spread(all_values, all_points, all_faces, 10.0)
    assert np.isfinite(out).all()
    assert out[count:] == pytest.approx(np.zeros(count), abs=1e-9)
    assert np.abs(out[:count]).max() > 0.0


def test_spread_short_fade_decays_towards_zero() -> None:
    n = 9
    points, faces = _grid_faces(n)
    values = np.full(len(points), np.nan)
    ring = (
        (points[:, 0] == 0)
        | (points[:, 1] == 0)
        | (points[:, 0] == n - 1)
        | (points[:, 1] == n - 1)
    )
    values[ring] = 1.0
    short = _spread(values, points, faces, 0.5)
    long = _spread(values, points, faces, 500.0)
    centre = (n // 2) * n + n // 2
    assert 0.0 <= short[centre] < 0.05
    assert long[centre] > 0.9  # barely screened: close to the rim's value
    assert short[centre] < long[centre]


# ------------------------------------------------------------------ _fade_length


def test_fade_length_no_limit_is_fade() -> None:
    rise = np.array([-3.0, 5.0])
    assert _fade_length(rise, np.array([0.1, 0.0, 0.0]), None, 12.0) == 12.0


@pytest.mark.parametrize("gradient", [(0.2, 0.0), (0.0, 0.3), (0.15, 0.15)])
def test_fade_length_plane_at_or_over_limit_is_inf(gradient: tuple[float, float]) -> None:
    limit = math.degrees(math.atan(math.hypot(*gradient)))  # exactly at the limit
    plane = np.array([gradient[0], gradient[1], 1.0])
    assert _fade_length(np.array([1.0]), plane, limit, 10.0) == math.inf
    assert _fade_length(np.array([1.0]), plane, limit - 1.0, 10.0) == math.inf


def test_fade_length_headroom_branch() -> None:
    plane = np.array([0.05, 0.0, 0.0])
    limit = 11.5
    headroom = math.tan(math.radians(limit)) - 0.05
    rise = np.array([-40.0, 25.0])
    expected = 40.0 / (0.95 * headroom)
    assert expected > 10.0
    assert _fade_length(rise, plane, limit, 10.0) == pytest.approx(expected, rel=1e-12)


def test_fade_length_never_below_fade() -> None:
    plane = np.array([0.05, 0.0, 0.0])
    got = _fade_length(np.array([0.1]), plane, 11.5, 10.0)
    assert got == 10.0


def test_fade_length_empty_rise() -> None:
    plane = np.array([0.05, 0.0, 0.0])
    assert _fade_length(np.array([]), plane, 11.5, 10.0) == 10.0


# ------------------------------------------------------------------ _extra_heights

LIMIT_DEG = 11.5
LIMIT = math.tan(math.radians(LIMIT_DEG))


def _strip(xs: list[float], zs: list[float], width: float = 10.0) -> F64:
    """Triangles (m, 3, 3) of a strip 0 <= y <= width whose height depends on x only.

    ``xs`` and ``zs`` give the profile; each interval is one cell of two triangles.
    """
    tris: list[list[list[float]]] = []
    for x0, x1, z0, z1 in zip(xs[:-1], xs[1:], zs[:-1], zs[1:], strict=True):
        a, b = [x0, 0.0, z0], [x1, 0.0, z1]
        c, d = [x1, width, z1], [x0, width, z0]
        tris += [[a, b, c], [a, c, d]]
    return np.array(tris, dtype=np.float64)


def _ramp_profile(
    run: float, slope_deg: float, pieces: int, below: float, above: float
) -> tuple[list[float], list[float]]:
    """Profile (xs, zs): ``below`` rise per mm before, a ramp of ``run`` mm in ``pieces``
    equal steps, then ``above`` rise per mm. The ramp starts at x = 0, z = 0."""
    rise = math.tan(math.radians(slope_deg))
    xs = [-5.0] + [run * k / pieces for k in range(pieces + 1)] + [run + 5.0]
    zs = [-5.0 * below] + [rise * run * k / pieces for k in range(pieces + 1)]
    zs.append(zs[-1] + 5.0 * above)
    return xs, zs


def _ramp_triangles(tris: F64, run: float) -> F64:
    """The triangles of ``tris`` lying within the ramp 0 <= x <= run."""
    x = tris[:, :, 0]
    return tris[(x.min(axis=1) >= -1e-9) & (x.max(axis=1) <= run + 1e-9)]


@pytest.mark.parametrize("slope_deg", [20.0, 35.0, 60.0])
@pytest.mark.parametrize("run", [0.05, 0.3, 2.0])
@pytest.mark.parametrize("surround", ["flat", "at_limit"])
def test_extra_heights_uniform_ramp(slope_deg: float, run: float, surround: str) -> None:
    """A steep ramp reads 2/3 to 1 of run * (tan(slope) - tan(limit))."""
    side = 0.0 if surround == "flat" else LIMIT
    xs, zs = _ramp_profile(run, slope_deg, 1, side, side)
    tris = _strip(xs, zs)
    surface = AnchorSurface.from_triangles(tris)
    ramp = _ramp_triangles(tris, run)
    assert len(ramp) == 2
    expected = run * (math.tan(math.radians(slope_deg)) - LIMIT)
    got = _extra_heights(surface, ramp, LIMIT_DEG)
    assert got.shape == (2,)
    assert (got <= expected + 1e-9).all()
    assert (got >= 2.0 / 3.0 * expected - 1e-9).all()


def test_extra_heights_adds_up_across_small_triangles() -> None:
    """Twenty 0.1 mm steps up one slope: each triangle reads the whole patch, not 0.1 mm."""
    run, slope_deg, pieces = 2.0, 40.0, 20
    xs, zs = _ramp_profile(run, slope_deg, pieces, 0.0, 0.0)
    tris = _strip(xs, zs)
    surface = AnchorSurface.from_triangles(tris)
    ramp = _ramp_triangles(tris, run)
    assert len(ramp) == 2 * pieces
    whole = run * (math.tan(math.radians(slope_deg)) - LIMIT)
    one = (run / pieces) * (math.tan(math.radians(slope_deg)) - LIMIT)
    got = _extra_heights(surface, ramp, LIMIT_DEG)
    assert (got <= whole + 1e-9).all()
    # Away from the ends the patch is longer than the probe reach: a good share of it.
    middle = got[len(got) // 2 - 2 : len(got) // 2 + 2]
    assert (middle >= 2.0 / 3.0 * whole - 1e-9).all()
    assert (middle > 5.0 * one).all()


def test_extra_heights_needle_reads_its_width_not_its_length() -> None:
    """A 10 mm long, 5 micron wide steep needle raises the surface by microns only."""
    width, length, slope_deg = 0.005, 10.0, 60.0
    rise = math.tan(math.radians(slope_deg))
    needle = np.array([[[0.0, 0.0, 0.0], [width, 0.0, rise * width], [0.0, length, 0.0]]])
    surface = AnchorSurface.from_triangles(needle)
    expected = width * (rise - LIMIT)
    got = _extra_heights(surface, needle, LIMIT_DEG)
    assert got.shape == (1,)
    assert got[0] <= expected + 1e-9
    assert got[0] >= 2.0 / 3.0 * expected - 1e-9
    assert got[0] < EXTRA_HEIGHT_MM / 5.0


def test_extra_heights_needle_with_neighbours_stays_small() -> None:
    """The same needle set in a flat sheet is still microns, however long it is."""
    width, length = 0.005, 10.0
    rise = math.tan(math.radians(60.0))
    needle = np.array([[[0.0, 0.0, 0.0], [width, 0.0, rise * width], [0.0, length, 0.0]]])
    sheet = np.array(
        [
            [[-5.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, length, 0.0]],
            [[-5.0, 0.0, 0.0], [0.0, length, 0.0], [-5.0, length, 0.0]],
            [[width, 0.0, rise * width], [5.0, 0.0, rise * width], [0.0, length, 0.0]],
        ]
    )
    surface = AnchorSurface.from_triangles(np.concatenate([needle, sheet]))
    got = _extra_heights(surface, needle, LIMIT_DEG)
    assert got[0] < EXTRA_HEIGHT_MM


def test_extra_heights_no_triangles_is_empty() -> None:
    surface = AnchorSurface.from_triangles(_strip([0.0, 1.0], [0.0, 0.0]))
    got = _extra_heights(surface, np.zeros((0, 3, 3)), LIMIT_DEG)
    assert got.shape == (0,)


@pytest.mark.parametrize("slope_deg", [LIMIT_DEG, 15.0, 70.0])
def test_extra_heights_are_never_negative(slope_deg: float) -> None:
    xs, zs = _ramp_profile(1.0, slope_deg, 4, 0.0, LIMIT)
    tris = _strip(xs, zs)
    surface = AnchorSurface.from_triangles(tris)
    got = _extra_heights(surface, _ramp_triangles(tris, 1.0), LIMIT_DEG)
    assert (got >= 0.0).all()


# ------------------------------------------------------------------ extend_anchor: specks


def _spiked_anchor(scale: float) -> tuple[AnchorSurface, Region, Region]:
    """Flat square anchor (0.4 * scale mm, 20 cells) with one edge vertex raised.

    The raised vertex (0.01 * scale mm) next to its neighbours 0.02 * scale mm away is a
    26.6 degree notch; its extension triangles are steep but raise the surface by
    about 0.01 * scale - 0.2 * 0.02 * scale mm, so the filter's verdict depends on scale.
    """
    cells = 20
    height = np.zeros((cells + 1, cells + 1))
    height[cells // 2, 0] = 0.01 * scale
    anchor = AnchorSurface.from_triangles(_grid(0.0, 0.0, 0.4 * scale, cells, height))
    outline = Region.from_polygons([_square(0.0, 0.0, 0.4 * scale)])
    shadow = Region.from_polygons([_square(0.0, 0.0, 0.4 * scale, 2.0 * scale)])
    return anchor, outline, shadow


def test_tiny_steep_notch_is_ignored_with_a_slope_limit() -> None:
    anchor, outline, shadow = _spiked_anchor(1.0)
    limited = extend_anchor(anchor, outline, shadow, slope_limit_deg=LIMIT_DEG)
    plain = extend_anchor(anchor, outline, shadow)
    assert plain.max_slope_deg > 20.0  # the notch really is steep
    assert limited.max_slope_deg <= LIMIT_DEG
    # Only the report changes, never the surface.
    assert np.array_equal(limited.surface.triangles, plain.surface.triangles)
    assert limited.added_area_mm2 == plain.added_area_mm2


def test_same_notch_scaled_up_still_reports_the_steep_slope() -> None:
    anchor, outline, shadow = _spiked_anchor(20.0)
    limited = extend_anchor(anchor, outline, shadow, slope_limit_deg=LIMIT_DEG)
    plain = extend_anchor(anchor, outline, shadow)
    # Extra height is about 0.2 - 0.2 * 0.4 = 0.12 mm here, well over EXTRA_HEIGHT_MM.
    assert 2.0 * EXTRA_HEIGHT_MM < 0.12
    assert limited.max_slope_deg > LIMIT_DEG + 10.0
    assert limited.max_slope_deg == pytest.approx(plain.max_slope_deg, abs=1e-6)
    assert np.array_equal(limited.surface.triangles, plain.surface.triangles)
