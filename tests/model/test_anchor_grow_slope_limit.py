"""Tests for the bed-plane slope cap of anchor region growing (owner, 2026-12-21)."""

from __future__ import annotations

import math

import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.io.step_mesh import TriMesh
from anticline.model.anchors import (
    NEIGHBOUR_DEG,
    anchor_region,
    grow_region,
    triangle_slopes,
    world_unit_normals,
)
from anticline.model.body import Body, body_from_mesh
from anticline.model.placement import face_region

from .conftest import make_box_mesh


def _grid(n: int, height: NDArray[np.float64] | None = None, size: float = 40.0) -> TriMesh:
    """An n x n quad grid over [0, size]², two up-facing triangles per quad."""
    xs = np.linspace(0.0, size, n + 1)
    gx, gy = np.meshgrid(xs, xs, indexing="ij")
    z = np.zeros_like(gx) if height is None else height.reshape(gx.shape)
    vertices = np.column_stack([gx.ravel(), gy.ravel(), z.ravel()])
    i, j = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
    a = (i * (n + 1) + j).ravel()
    b, c, d = a + (n + 1), a + (n + 2), a + 1
    faces = np.concatenate([np.column_stack([a, b, c]), np.column_stack([a, c, d])])
    return TriMesh(vertices=vertices, faces=faces.astype(np.int32))


def _body(mesh: TriMesh) -> Body:
    return body_from_mesh("b", "b", mesh)


def _field(fn: object, n: int = 30, size: float = 30.0) -> Body:
    """A height-field body, z = fn(x, y) over [0, size]²."""
    xs = np.linspace(0.0, size, n + 1)
    gx, gy = np.meshgrid(xs, xs, indexing="ij")
    return _body(_grid(n, fn(gx, gy), size))  # type: ignore[operator]


def _wavy(amp: float, kx: float, ky: float, phase: float) -> Body:
    return _field(lambda x, y: amp * np.sin(kx * x + phase) * np.cos(ky * y))


def _closest_slope(body: Body, target: float) -> int:
    return int(np.argmin(np.abs(triangle_slopes(body) - target)))


def _adjacent_angles_deg(body: Body) -> float:
    """Largest angle between the normals of any two edge-sharing triangles."""
    from anticline.model.anchors import triangle_adjacency

    adj = triangle_adjacency(body.mesh.faces)
    normals = world_unit_normals(body)
    src = np.repeat(np.arange(len(normals)), np.diff(adj.indptr))
    cos = np.einsum("ij,ij->i", normals[src], normals[adj.indices])
    return float(np.degrees(np.arccos(np.clip(cos, -1.0, 1.0))).max())


# ------------------------------------------------------------ 1. property: cap
@settings(deadline=None, max_examples=40)
@given(
    amp=st.floats(0.5, 6.0),
    kx=st.floats(0.05, 0.4),
    ky=st.floats(0.05, 0.4),
    phase=st.floats(0.0, 6.0),
    limit=st.floats(1.0, 60.0),
    tri_frac=st.floats(0.0, 1.0),
)
def test_no_triangle_in_a_grown_region_exceeds_the_limit(
    amp: float, kx: float, ky: float, phase: float, limit: float, tri_frac: float
) -> None:
    body = _wavy(amp, kx, ky, phase)
    m = len(body.mesh.faces)
    seed = min(int(tri_frac * m), m - 1)
    slopes = triangle_slopes(body)
    region = grow_region(body, seed, max_slope_deg=limit)
    assert region[seed]
    if slopes[seed] <= limit:
        assert np.all(slopes[region] <= limit)
    else:
        assert np.array_equal(region, face_region(body, seed) | (np.arange(m) == seed))


@settings(deadline=None, max_examples=25)
@given(limit=st.floats(1.0, 60.0), tri_frac=st.floats(0.0, 1.0))
def test_dome_region_respects_the_limit(limit: float, tri_frac: float) -> None:
    n, radius = 30, 40.0
    xs = np.linspace(0.0, 30.0, n + 1) - 15.0
    gx, gy = np.meshgrid(xs, xs, indexing="ij")
    body = _body(_grid(n, np.sqrt(radius**2 - gx**2 - gy**2), 30.0))
    m = len(body.mesh.faces)
    seed = min(int(tri_frac * m), m - 1)
    slopes = triangle_slopes(body)
    region = grow_region(body, seed, max_slope_deg=limit)
    if slopes[seed] <= limit:
        assert np.all(slopes[region] <= limit)


# ------------------------------------------------------------ 2. tilted seed
def test_a_tilted_seed_never_reaches_past_the_limit_on_a_rising_surface() -> None:
    # z = x²/(2R): slope = atan(x/R) keeps rising from 0 to ~37 degrees.
    body = _field(lambda x, y: x**2 / (2 * 40.0))
    slopes = triangle_slopes(body)
    seed = _closest_slope(body, 10.0)
    assert 9.0 < slopes[seed] < 11.0
    region = grow_region(body, seed, max_slope_deg=12.0)
    assert slopes[region].max() <= 12.0
    # The old seed-relative rule (10 + 12 degrees) would have gone well past 12.
    assert (slopes <= 22.0).sum() > (slopes <= 12.0).sum()
    # It does grow: the flat-ish and gently rising part is picked up too.
    assert region.sum() > 1
    assert region[slopes <= 12.0].all()  # whole connected sub-limit surface


# ------------------------------------------------------------ 3. steep seed
def test_a_seed_steeper_than_the_limit_gives_its_exact_flat_region() -> None:
    body = _field(lambda x, y: x**2 / (2 * 40.0))
    seed = _closest_slope(body, 30.0)
    assert triangle_slopes(body)[seed] > 20.0
    region = grow_region(body, seed, max_slope_deg=20.0)
    assert np.array_equal(region, face_region(body, seed))
    assert region[seed]


def test_a_steep_box_face_seed_matches_face_region() -> None:
    body = _body(make_box_mesh(10, 10, 10, (0, 0, 0)))
    slopes = triangle_slopes(body)
    seed = int(np.argmax(slopes > 80.0))
    region = grow_region(body, seed, max_slope_deg=30.0)
    assert np.array_equal(region, face_region(body, seed))


def test_a_degenerate_seed_is_still_in_the_result() -> None:
    mesh = _grid(4)
    v = np.vstack([mesh.vertices, [[1.0, 1.0, 0.0], [2.0, 2.0, 0.0], [3.0, 3.0, 0.0]]])
    k = len(mesh.vertices)
    faces = np.vstack([mesh.faces, np.array([[k, k + 1, k + 2]], dtype=np.int32)])
    body = _body(TriMesh(vertices=v, faces=faces))
    seed = len(faces) - 1
    region = grow_region(body, seed, max_slope_deg=30.0)
    assert region[seed]


# ------------------------------------------------------------ 4. rising past limit
def test_flat_then_a_steep_ramp_is_picked_flat_and_stops_at_the_ramp() -> None:
    tan = math.tan(math.radians(35.0))
    body = _field(lambda x, y: np.maximum(0.0, x - 15.0) * tan)
    slopes = triangle_slopes(body)
    flat = slopes < 1e-6
    assert flat.any()
    assert (~flat).any()
    region = grow_region(body, int(np.argmax(flat)), max_slope_deg=20.0)
    assert np.array_equal(region, flat)


def test_a_curving_rise_is_picked_up_to_the_limit_and_stops_there() -> None:
    # Flat for x < 10, then slope rising steadily (parabola); cells are 1 mm.
    body = _field(lambda x, y: np.maximum(0.0, x - 10.0) ** 2 / 40.0)
    slopes = triangle_slopes(body)
    limit = 15.0
    region = grow_region(body, int(np.argmin(slopes)), max_slope_deg=limit)
    expected = slopes <= limit
    assert np.array_equal(region, expected)
    assert slopes[region].max() > limit - 3.0  # reaches nearly all the way up
    assert (slopes > limit).any()


# ------------------------------------------------------------ 5. sliver strip
def _twisted_strip(n_seg: int = 10, length: float = 20.0, width: float = 0.1) -> Body:
    """A strip of thin triangles whose cross-slope zigzags by about 6 degrees."""
    x = np.linspace(0.0, length, n_seg + 1)
    tilt = np.where(np.arange(n_seg + 1) % 2 == 0, -3.2, 3.2)
    dz = width * np.tan(np.radians(tilt))
    lower = np.column_stack([x, np.zeros_like(x), -dz / 2])
    upper = np.column_stack([x, np.full_like(x, width), dz / 2])
    vertices = np.vstack([lower, upper])
    s = n_seg + 1
    tris = []
    for k in range(n_seg):
        tris.append([k, k + 1, s + k + 1])
        tris.append([k, s + k + 1, s + k])
    return _body(TriMesh(vertices=vertices, faces=np.array(tris, dtype=np.int32)))


def test_twisted_sliver_strip_preconditions() -> None:
    body = _twisted_strip()
    angle = _adjacent_angles_deg(body)
    assert 5.0 <= angle <= 6.5
    assert triangle_slopes(body).max() < 10.0


def test_twisted_sliver_strip_is_picked_whole_with_the_default_step() -> None:
    body = _twisted_strip()
    for seed in (0, len(body.mesh.faces) - 1):
        region = grow_region(body, seed, max_slope_deg=30.0)
        assert region.all()
    assert _adjacent_angles_deg(body) <= NEIGHBOUR_DEG


def test_twisted_sliver_strip_breaks_with_a_three_degree_step() -> None:
    body = _twisted_strip()
    region = grow_region(body, 0, neighbour_deg=3.0, max_slope_deg=30.0)
    assert not region.all()


# ------------------------------------------------------------ 6. walls
def test_a_flat_top_never_grows_onto_a_vertical_wall_in_a_height_field() -> None:
    # A 1 mm wide, 25 mm high step at x = 15: slope ~ 87.7 degrees.
    body = _field(lambda x, y: np.clip(x - 15.0, 0.0, 1.0) * 25.0)
    slopes = triangle_slopes(body)
    wall = slopes > 80.0
    assert wall.any()
    for limit in (5.0, 30.0, 60.0):
        region = grow_region(body, int(np.argmin(slopes)), max_slope_deg=limit)
        assert not (region & wall).any()
        assert region.sum() > 1


def test_a_box_top_does_not_grow_onto_its_walls() -> None:
    body = _body(make_box_mesh(20, 20, 20, (0, 0, 0)))
    slopes = triangle_slopes(body)
    seed = int(np.argmax(slopes < 1.0))
    region = grow_region(body, seed, max_slope_deg=60.0)
    assert not (region & (slopes > 80.0)).any()
    assert region.sum() == 2  # the two triangles of the top


# ------------------------------------------------------------ 7. monotonicity
@settings(deadline=None, max_examples=40)
@given(
    amp=st.floats(0.5, 6.0),
    kx=st.floats(0.05, 0.4),
    ky=st.floats(0.05, 0.4),
    phase=st.floats(0.0, 6.0),
    a=st.floats(1.0, 60.0),
    b=st.floats(1.0, 60.0),
    tri_frac=st.floats(0.0, 1.0),
)
def test_lowering_the_slope_limit_never_grows_the_region(
    amp: float, kx: float, ky: float, phase: float, a: float, b: float, tri_frac: float
) -> None:
    low, high = min(a, b), max(a, b)
    body = _wavy(amp, kx, ky, phase)
    m = len(body.mesh.faces)
    seed = min(int(tri_frac * m), m - 1)
    if triangle_slopes(body)[seed] > low:
        return  # a too-steep seed falls back to its flat region, not comparable
    small = grow_region(body, seed, max_slope_deg=low)
    large = grow_region(body, seed, max_slope_deg=high)
    assert not (small & ~large).any()


# ------------------------------------------------------------ anchor_region
def test_anchor_region_uses_the_bed_plane_cap_on_meshes() -> None:
    body = _field(lambda x, y: x**2 / (2 * 40.0))
    seed = _closest_slope(body, 10.0)
    assert np.array_equal(
        anchor_region(body, seed, max_slope_deg=12.0), grow_region(body, seed, max_slope_deg=12.0)
    )
    assert np.array_equal(anchor_region(body, seed, max_slope_deg=None), face_region(body, seed))
