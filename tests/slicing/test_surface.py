"""Tests for AnchorSurface: exact anchor heights T(x, y) read from triangles (S15, ADR-0010 §1)."""

from __future__ import annotations

import functools
import math
import time
from pathlib import Path

import numpy as np
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from numpy.typing import ArrayLike, NDArray

from anticline.io.importer import import_file
from anticline.model.anchors import toggle_anchor_face
from anticline.model.body import Body, BodyKind, Role, body_from_mesh
from anticline.slicing.surface import MEMO_MIN_POINTS, SNAP_MM, AnchorSurface

MODELS = Path(__file__).resolve().parents[2] / "3d_models"
ROOF_FACE = 2

F64 = NDArray[np.float64]


# ------------------------------------------------------------------ helpers


@functools.cache
def _surface(name: str) -> Body:
    """An imported test surface as a free anchor body."""
    imported = import_file(MODELS / f"{name}.STEP").bodies[0]
    return body_from_mesh(
        name,
        name,
        imported.mesh,
        kind=BodyKind.SURFACE,
        role=Role.ANCHOR,
        face_ids=imported.face_ids,
    )


def _grid_triangles(
    xs: ArrayLike, ys: ArrayLike, height: F64 | None = None, jitter: F64 | None = None
) -> F64:
    """Triangulate a (len(xs) x len(ys)) vertex grid into (m, 3, 3); two triangles per cell.

    ``height`` is (nx, ny) vertex z; ``jitter`` is (nx, ny, 2) XY offsets.
    """
    xs = np.asarray(xs, dtype=np.float64)
    ys = np.asarray(ys, dtype=np.float64)
    nx, ny = len(xs), len(ys)
    gx, gy = np.meshgrid(xs, ys, indexing="ij")
    if jitter is not None:
        gx = gx + jitter[..., 0]
        gy = gy + jitter[..., 1]
    gz = np.zeros((nx, ny)) if height is None else height
    pts = np.stack([gx, gy, gz], axis=-1)
    tris = []
    for i in range(nx - 1):
        for j in range(ny - 1):
            a, b, c, d = pts[i, j], pts[i + 1, j], pts[i + 1, j + 1], pts[i, j + 1]
            tris.append([a, b, c])
            tris.append([a, c, d])
    return np.array(tris, dtype=np.float64)


def _reference_z(tri: F64, xy: ArrayLike, tol: float = 1e-9) -> F64:
    """Brute-force T(x, y): loop over triangles, cross-product signs, barycentric height.

    NaN where no triangle contains the point. Degenerate (vertical) triangles are skipped.
    """
    q = np.atleast_2d(np.asarray(xy, dtype=np.float64))
    out = np.full(len(q), np.nan)
    for n, (px, py) in enumerate(q):
        for t in tri:
            (x0, y0, z0), (x1, y1, z1), (x2, y2, z2) = t
            area2 = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
            if abs(area2) < 1e-12:
                continue
            # Signed cross products of each edge with the point, scaled by orientation.
            s = math.copysign(1.0, area2)
            c0 = s * ((x1 - x0) * (py - y0) - (y1 - y0) * (px - x0))
            c1 = s * ((x2 - x1) * (py - y1) - (y2 - y1) * (px - x1))
            c2 = s * ((x0 - x2) * (py - y2) - (y0 - y2) * (px - x2))
            scale = abs(area2)
            if min(c0, c1, c2) >= -tol * scale:
                w2 = c0 / (s * area2)
                w0 = c1 / (s * area2)
                w1 = c2 / (s * area2)
                out[n] = w0 * z0 + w1 * z1 + w2 * z2
                break
    return out


def _roof_anchor(dev_bodies: tuple[Body, Body]) -> Body:
    """The dev roof piece with its roof face toggled as the anchor."""
    roof = dev_bodies[1]
    return toggle_anchor_face(roof, int(np.flatnonzero(roof.face_ids == ROOF_FACE)[0]))


def _unit_triangle() -> F64:
    return np.array([[[0, 0, 1], [10, 0, 2], [0, 10, 3]]], dtype=np.float64)


# ------------------------------------------------------------------ planes


def test_plane_grid_matches_plane_and_gradient() -> None:
    """z = a x + b y + c over a grid: z to 1e-12, gradient exactly (a, b)."""
    a, b, c = 0.0875, -0.0312, 4.5
    xs = np.linspace(-5.0, 25.0, 7)
    ys = np.linspace(2.0, 32.0, 6)
    gx, gy = np.meshgrid(xs, ys, indexing="ij")
    tri = _grid_triangles(xs, ys, height=a * gx + b * gy + c)
    surf = AnchorSurface.from_triangles(tri)
    rng = np.random.default_rng(1)
    q = np.column_stack([rng.uniform(-5, 25, 500), rng.uniform(2, 32, 500)])
    assert surf.z(q) == pytest.approx(a * q[:, 0] + b * q[:, 1] + c, abs=1e-12)
    grad = surf.gradient(q)
    assert grad.shape == (500, 2)
    assert grad[:, 0] == pytest.approx(a, abs=1e-12)
    assert grad[:, 1] == pytest.approx(b, abs=1e-12)


def test_single_point_shape_accepted() -> None:
    surf = AnchorSurface.from_triangles(_unit_triangle())
    z = surf.z(np.array([1.0, 1.0]))
    assert z.shape == (1,)
    # Plane: z = 1 + 0.1 x + 0.2 y
    assert z[0] == pytest.approx(1.0 + 0.1 + 0.2, abs=1e-12)
    assert surf.locate([1.0, 1.0]).shape == (1,)
    assert surf.gradient([1.0, 1.0]).shape == (1, 2)


def test_empty_query() -> None:
    surf = AnchorSurface.from_triangles(_unit_triangle())
    assert surf.z(np.empty((0, 2))).shape == (0,)
    assert surf.locate(np.empty((0, 2))).shape == (0,)
    assert surf.gradient(np.empty((0, 2))).shape == (0, 2)


def test_output_dtypes() -> None:
    surf = AnchorSurface.from_triangles(_unit_triangle())
    q = np.array([[1.0, 1.0], [100.0, 100.0]])
    assert surf.z(q).dtype == np.float64
    assert surf.locate(q).dtype == np.int64
    assert surf.gradient(q).dtype == np.float64


def test_accepts_float32_input() -> None:
    surf = AnchorSurface.from_triangles(_unit_triangle().astype(np.float32))
    assert surf.z([[1.0, 1.0]])[0] == pytest.approx(1.3, abs=1e-6)


# ------------------------------------------------------------- property test


@st.composite
def _height_fields(draw: st.DrawFn) -> tuple[F64, F64, F64]:
    """A jittered grid height field: (triangles, query points inside, query points around)."""
    nx = draw(st.integers(2, 6))
    ny = draw(st.integers(2, 6))
    pitch = draw(st.floats(2.0, 10.0))
    xs = np.arange(nx) * pitch
    ys = np.arange(ny) * pitch
    seed = draw(st.integers(0, 2**32 - 1))
    rng = np.random.default_rng(seed)
    # Jitter below 0.4 pitch keeps the quads convex-ish and the triangles non-overlapping.
    jitter = rng.uniform(-0.4 * pitch, 0.4 * pitch, (nx, ny, 2))
    height = rng.uniform(0.0, 20.0, (nx, ny))
    tri = _grid_triangles(xs, ys, height, jitter)
    lo = tri[:, :, :2].reshape(-1, 2).min(axis=0)
    hi = tri[:, :, :2].reshape(-1, 2).max(axis=0)
    q = rng.uniform(lo - 2.0, hi + 2.0, (60, 2))
    return tri, q, np.stack([lo, hi])


@given(_height_fields())
@settings(deadline=None, max_examples=60, suppress_health_check=[HealthCheck.too_slow])
def test_matches_brute_force_reference(data: tuple[F64, F64, F64]) -> None:
    """With snapping off, z equals the brute-force reference everywhere (NaN outside)."""
    tri, q, _ = data
    surf = AnchorSurface.from_triangles(tri)
    got = surf.z(q, snap_mm=0.0)
    want = _reference_z(tri, q)
    assert np.array_equal(np.isnan(got), np.isnan(want))
    ok = ~np.isnan(want)
    assert got[ok] == pytest.approx(want[ok], abs=1e-9)


@given(_height_fields())
@settings(deadline=None, max_examples=40, suppress_health_check=[HealthCheck.too_slow])
def test_snapped_heights_within_anchor_range(data: tuple[F64, F64, F64]) -> None:
    """Every height (snapped or not) lies in z_range; locate agrees with NaN-ness of z."""
    tri, q, _ = data
    surf = AnchorSurface.from_triangles(tri)
    z = surf.z(q)
    idx = surf.locate(q)
    assert np.array_equal(np.isnan(z), idx < 0)
    lo, hi = surf.z_range()
    ok = z[~np.isnan(z)]
    assert (ok >= lo - 1e-9).all()
    assert (ok <= hi + 1e-9).all()


# ------------------------------------------------------------------ vertices


def test_exact_at_all_vertices_of_shared_grid() -> None:
    """At every vertex (corners and shared edges' ends) z equals the vertex z."""
    rng = np.random.default_rng(7)
    xs = np.arange(5) * 3.7
    ys = np.arange(4) * 2.9
    height = rng.uniform(0, 15, (5, 4))
    tri = _grid_triangles(xs, ys, height)
    surf = AnchorSurface.from_triangles(tri)
    verts = tri.reshape(-1, 3)
    z = surf.z(verts[:, :2])
    assert z == pytest.approx(verts[:, 2], abs=1e-12)
    # Also with snapping disabled: vertices count as inside.
    assert surf.z(verts[:, :2], snap_mm=0.0) == pytest.approx(verts[:, 2], abs=1e-12)


def test_shared_edge_midpoints_are_continuous() -> None:
    """On a shared edge both neighbours give the same height (edge midpoint)."""
    tri = np.array(
        [
            [[0, 0, 0], [10, 0, 4], [10, 10, 2]],
            [[0, 0, 0], [10, 10, 2], [0, 10, 6]],
        ],
        dtype=np.float64,
    )
    surf = AnchorSurface.from_triangles(tri)
    # Shared edge (0,0,0)-(10,10,2): midpoint (5, 5) has z = 1.
    assert surf.z([[5.0, 5.0]], snap_mm=0.0)[0] == pytest.approx(1.0, abs=1e-12)
    assert surf.locate([[5.0, 5.0]], snap_mm=0.0)[0] in (0, 1)


def test_exact_at_extreme_offsets_and_large_coordinates() -> None:
    """Vertices far from the origin still reproduce their z closely."""
    tri = _unit_triangle().copy()
    tri[:, :, :2] += 180.0
    surf = AnchorSurface.from_triangles(tri)
    assert surf.z(tri[0, :, :2]) == pytest.approx(tri[0, :, 2], abs=1e-9)


# ------------------------------------------------------------------ snapping


def test_snap_uses_nearest_point_not_extended_plane() -> None:
    """0.04 mm outside an edge: height at the nearest edge point, not the plane's."""
    tri = np.array([[[0, 0, 0], [10, 0, 10], [0, 10, 0]]], dtype=np.float64)
    surf = AnchorSurface.from_triangles(tri)
    # Plane z = x. Edge y = 0 runs x in [0, 10]; point below it at x = 4.
    z = surf.z([[4.0, -0.04]])[0]
    assert z == pytest.approx(4.0, abs=1e-12)
    # Left of the vertical-in-xy edge x = 0: plane would give -0.04, edge gives 0.
    z = surf.z([[-0.04, 5.0]])[0]
    assert z == pytest.approx(0.0, abs=1e-12)
    assert surf.locate([[-0.04, 5.0]])[0] == 0


def test_snap_beyond_vertex_clamps_to_vertex_height() -> None:
    tri = np.array([[[0, 0, 3], [10, 0, 10], [0, 10, 0]]], dtype=np.float64)
    surf = AnchorSurface.from_triangles(tri)
    assert surf.z([[-0.03, -0.03]])[0] == pytest.approx(3.0, abs=1e-12)


def test_far_outside_is_nan() -> None:
    surf = AnchorSurface.from_triangles(_unit_triangle())
    q = np.array([[-0.1, 3.0], [3.0, -0.1], [100.0, 100.0], [-50.0, -50.0]])
    assert np.isnan(surf.z(q)).all()
    assert (surf.locate(q) == -1).all()
    assert np.isnan(surf.gradient(q)).all()


def test_snap_default_is_documented_constant() -> None:
    assert SNAP_MM == 0.05
    surf = AnchorSurface.from_triangles(_unit_triangle())
    assert not np.isnan(surf.z([[-0.04, 3.0]])[0])
    assert np.isnan(surf.z([[-0.06, 3.0]])[0])


def test_snap_zero_disables_snapping() -> None:
    surf = AnchorSurface.from_triangles(_unit_triangle())
    q = np.array([[-0.001, 3.0], [3.0, 3.0]])
    assert np.isnan(surf.z(q, snap_mm=0.0)[0])
    assert surf.locate(q, snap_mm=0.0).tolist() == [-1, 0]
    assert surf.locate(q).tolist() == [0, 0]


def test_custom_snap_radius() -> None:
    surf = AnchorSurface.from_triangles(_unit_triangle())
    assert not np.isnan(surf.z([[-0.5, 3.0]], snap_mm=1.0)[0])
    assert np.isnan(surf.z([[-1.5, 3.0]], snap_mm=1.0)[0])


def test_snap_picks_nearest_of_several_triangles() -> None:
    """A point in a gap between two separate triangles takes the nearer one's height."""
    tri = np.array(
        [
            [[0, 0, 1], [10, 0, 1], [0, 10, 1]],
            [[10.08, 0, 5], [20, 0, 5], [10.08, 10, 5]],
        ],
        dtype=np.float64,
    )
    surf = AnchorSurface.from_triangles(tri)
    # Gap in x between 10 (hypotenuse at y=0 corner) and 10.08; y small keeps tri 0 edge near.
    assert surf.z([[10.07, 0.0]])[0] == pytest.approx(5.0, abs=1e-12)
    assert surf.z([[10.01, 0.0]])[0] == pytest.approx(1.0, abs=1e-12)


# ------------------------------------------------------------------ errors


@pytest.mark.parametrize(
    "shape",
    [(3, 3), (2, 3), (4, 2, 3), (4, 3, 2), (0,), (2, 3, 3, 1)],
)
def test_from_triangles_wrong_shape(shape: tuple[int, ...]) -> None:
    with pytest.raises(ValueError, match="shape"):
        AnchorSurface.from_triangles(np.zeros(shape))


@pytest.mark.parametrize("bad", [np.nan, np.inf, -np.inf])
def test_from_triangles_non_finite(bad: float) -> None:
    tri = _unit_triangle()
    tri[0, 1, 2] = bad
    with pytest.raises(ValueError, match="finite"):
        AnchorSurface.from_triangles(tri)


def test_from_triangles_all_vertical() -> None:
    walls = np.array(
        [
            [[0, 0, 0], [10, 0, 0], [10, 0, 5]],
            [[0, 0, 0], [10, 0, 5], [0, 0, 5]],
        ],
        dtype=np.float64,
    )
    with pytest.raises(ValueError, match="facing up or down"):
        AnchorSurface.from_triangles(walls)


def test_from_triangles_empty() -> None:
    with pytest.raises(ValueError, match="facing up or down"):
        AnchorSurface.from_triangles(np.empty((0, 3, 3)))


@pytest.mark.parametrize("shape", [(3,), (4, 3), (2, 2, 2), (5, 1)])
def test_query_wrong_shape(shape: tuple[int, ...]) -> None:
    surf = AnchorSurface.from_triangles(_unit_triangle())
    bad = np.zeros(shape)
    with pytest.raises(ValueError, match="shape"):
        surf.z(bad)
    with pytest.raises(ValueError, match="shape"):
        surf.locate(bad)
    with pytest.raises(ValueError, match="shape"):
        surf.gradient(bad)


# ------------------------------------------------------------------ vertical triangles


def test_vertical_triangles_are_ignored_next_to_good_ones() -> None:
    """An open box (top + walls) answers heights from the top; walls are dropped."""
    top = np.array(
        [
            [[0, 0, 5], [10, 0, 5], [10, 10, 5]],
            [[0, 0, 5], [10, 10, 5], [0, 10, 5]],
        ],
        dtype=np.float64,
    )
    walls = np.array(
        [
            [[0, 0, 0], [10, 0, 0], [10, 0, 5]],
            [[0, 0, 0], [10, 0, 5], [0, 0, 5]],
            [[10, 0, 0], [10, 10, 0], [10, 10, 5]],
            [[10, 0, 0], [10, 10, 5], [10, 0, 5]],
        ],
        dtype=np.float64,
    )
    surf = AnchorSurface.from_triangles(np.concatenate([walls, top]))
    assert len(surf.triangles) == 2
    q = np.array([[1.0, 1.0], [5.0, 5.0], [9.0, 0.5], [10.0, 5.0]])
    assert surf.z(q) == pytest.approx(5.0, abs=1e-12)
    assert surf.z_range() == (5.0, 5.0)
    assert surf.gradient(q) == pytest.approx(0.0, abs=1e-12)


# ------------------------------------------------------------------ gradient / range


def test_gradient_of_single_triangle() -> None:
    surf = AnchorSurface.from_triangles(_unit_triangle())
    g = surf.gradient([[2.0, 2.0]])
    assert g[0] == pytest.approx([0.1, 0.2], abs=1e-12)


def test_z_range() -> None:
    tri = _unit_triangle()
    surf = AnchorSurface.from_triangles(tri)
    assert surf.z_range() == (1.0, 3.0)


def test_z_range_ignores_dropped_vertical_triangles() -> None:
    walls = np.array([[[0, 20, -50], [10, 20, -50], [10, 20, 90]]], dtype=np.float64)
    surf = AnchorSurface.from_triangles(np.concatenate([_unit_triangle(), walls]))
    assert surf.z_range() == (1.0, 3.0)


def test_downward_facing_orientation_gives_same_heights() -> None:
    """Reversing the winding must not change T."""
    tri = _unit_triangle()
    flipped = tri[:, [0, 2, 1]]
    a = AnchorSurface.from_triangles(tri)
    b = AnchorSurface.from_triangles(flipped)
    q = np.array([[1.0, 1.0], [3.0, 4.0]])
    assert a.z(q) == pytest.approx(b.z(q), abs=1e-12)
    assert a.gradient(q) == pytest.approx(b.gradient(q), abs=1e-12)


# ------------------------------------------------------------------ real models


def test_roof_anchor_heights_and_slope(dev_bodies: tuple[Body, Body]) -> None:
    """The dev roof's anchor face runs 4.125..5.0 mm with a 5 degree slope."""
    surf = AnchorSurface.from_body(_roof_anchor(dev_bodies))
    lo, hi = surf.z_range()
    assert lo == pytest.approx(4.125, abs=1e-3)
    assert hi == pytest.approx(5.0, abs=1e-3)
    xy = surf.triangles[:, :, :2].reshape(-1, 2)
    gx0, gy0 = xy.min(axis=0)
    gx1, gy1 = xy.max(axis=0)
    grid = np.array(
        [
            [x, y]
            for x in np.linspace(gx0 + 1e-6, gx1 - 1e-6, 15)
            for y in np.linspace(gy0 + 1e-6, gy1 - 1e-6, 15)
        ]
    )
    z = surf.z(grid)
    ok = ~np.isnan(z)
    assert ok.sum() > 0.5 * len(grid)
    assert z[ok].min() >= lo - 1e-9
    assert z[ok].max() <= hi + 1e-9
    g = surf.gradient(grid[ok])
    mag = np.linalg.norm(g, axis=1)
    assert mag == pytest.approx(math.tan(math.radians(5.0)), abs=1e-3)
    # Vertices reproduce their own heights.
    verts = surf.triangles.reshape(-1, 3)
    assert surf.z(verts[:, :2]) == pytest.approx(verts[:, 2], abs=1e-9)


def test_wave_surface_covers_bounds_and_matches_reference() -> None:
    """The free wave anchor has a height everywhere inside its XY bounds."""
    surf = AnchorSurface.from_body(_surface("wave_surface"))
    xy = surf.triangles[:, :, :2].reshape(-1, 2)
    lo = xy.min(axis=0) + 1e-6
    hi = xy.max(axis=0) - 1e-6
    gx, gy = np.meshgrid(np.linspace(lo[0], hi[0], 50), np.linspace(lo[1], hi[1], 50))
    grid = np.column_stack([gx.ravel(), gy.ravel()])
    assert not np.isnan(surf.z(grid)).any()
    assert not np.isnan(surf.z(grid, snap_mm=0.0)).any()

    rng = np.random.default_rng(3)
    q = rng.uniform(lo, hi, (500, 2))
    got = surf.z(q, snap_mm=0.0)
    want = _reference_z(surf.triangles, q)
    assert got == pytest.approx(want, abs=1e-9)


# ------------------------------------------------------------------ performance


@pytest.mark.slow
def test_hundred_thousand_points_are_fast() -> None:
    xs = np.linspace(0.0, 100.0, 41)
    ys = np.linspace(0.0, 100.0, 41)
    gx, gy = np.meshgrid(xs, ys, indexing="ij")
    surf = AnchorSurface.from_triangles(_grid_triangles(xs, ys, np.sin(gx / 10) + gy * 0.01))
    rng = np.random.default_rng(0)
    q = rng.uniform(0.0, 100.0, (100_000, 2))
    start = time.perf_counter()
    z = surf.z(q)
    elapsed = time.perf_counter() - start
    assert not np.isnan(z).any()
    assert elapsed < 2.0


# ------------------------------------------------------------------ large-query memo


def _tilted_square() -> AnchorSurface:
    """Two triangles of the plane z = 10 + 0.1 x over [0, 20] x [0, 20]."""
    p = [(0.0, 0.0), (20.0, 0.0), (20.0, 20.0), (0.0, 20.0)]
    v = [(x, y, 10.0 + 0.1 * x) for x, y in p]
    return AnchorSurface.from_triangles([[v[0], v[1], v[2]], [v[0], v[2], v[3]]])


def _grid(n: int, shift: float = 0.0) -> NDArray[np.float64]:
    g = np.linspace(0.5, 19.5, n)
    xx, yy = np.meshgrid(g, g)
    return np.column_stack([xx.ravel() + shift, yy.ravel()])


def test_a_repeated_large_query_gives_the_same_heights() -> None:
    surface = _tilted_square()
    q = _grid(80)  # 6,400 points, above MEMO_MIN_POINTS
    assert len(q) >= MEMO_MIN_POINTS
    first = surface.z(q)
    again = surface.z(q.copy())
    np.testing.assert_array_equal(first, again)
    np.testing.assert_allclose(first, 10.0 + 0.1 * q[:, 0], atol=1e-12)


def test_changed_points_are_computed_afresh() -> None:
    surface = _tilted_square()
    q = _grid(80)
    surface.z(q)
    moved = _grid(80, shift=0.25)
    np.testing.assert_allclose(surface.z(moved), 10.0 + 0.1 * moved[:, 0], atol=1e-12)


def test_changing_a_returned_array_does_not_change_the_next_answer() -> None:
    surface = _tilted_square()
    q = _grid(80)
    first = surface.z(q)
    expected = first.copy()
    first[:] = -1.0
    again = surface.z(q)
    np.testing.assert_array_equal(again, expected)
    again[:] = -2.0
    np.testing.assert_array_equal(surface.z(q), expected)


def test_changing_the_query_array_after_the_call_does_not_fool_the_memo() -> None:
    surface = _tilted_square()
    q = _grid(80)
    surface.z(q)
    q[:, 0] += 0.5  # the caller reuses its buffer for other points
    np.testing.assert_allclose(surface.z(q), 10.0 + 0.1 * q[:, 0], atol=1e-12)


def test_snap_distance_is_part_of_the_memo() -> None:
    surface = _tilted_square()
    q = _grid(80)
    q[0] = (20.03, 5.0)  # just off the edge: snapped by default, NaN without snapping
    assert np.isfinite(surface.z(q)[0])
    assert np.isnan(surface.z(q, snap_mm=0.0)[0])
    assert np.isfinite(surface.z(q)[0])
