"""Tests for anchor region growing on meshes without B-rep faces (owner, 2026-12-20)."""

from __future__ import annotations

import gc
import math

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.io.step_mesh import TriMesh
from anticline.model import anchors
from anticline.model.anchors import (
    anchor_region,
    grow_region,
    selection_slope_limit_deg,
    toggle_anchor_face,
    toggle_anchor_region,
    triangle_adjacency,
    world_unit_normals,
)
from anticline.model.body import Body, body_from_mesh
from anticline.model.placement import face_region, set_rotation, set_scale

from .conftest import make_box_mesh


def _grid(n: int, height: NDArray[np.float64] | None = None, size: float = 40.0) -> TriMesh:
    """An n x n quad grid over [0, size]², two up-facing triangles per quad."""
    xs = np.linspace(0.0, size, n + 1)
    gx, gy = np.meshgrid(xs, xs, indexing="ij")
    z = np.zeros_like(gx) if height is None else height.reshape(gx.shape)
    vertices = np.column_stack([gx.ravel(), gy.ravel(), z.ravel()])
    i, j = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
    a = (i * (n + 1) + j).ravel()
    b, c, d = a + (n + 1), a + (n + 2), a + 1  # (i+1, j), (i+1, j+1), (i, j+1)
    faces = np.concatenate([np.column_stack([a, b, c]), np.column_stack([a, c, d])])
    return TriMesh(vertices=vertices, faces=faces.astype(np.int32))


def _body(mesh: TriMesh) -> Body:
    return body_from_mesh("b", "b", mesh)


def _dome(n: int = 40, radius: float = 60.0, size: float = 40.0) -> Body:
    """A shallow spherical cap over the grid, centred; slope at the rim ~28 degrees."""
    xs = np.linspace(0.0, size, n + 1) - size / 2
    gx, gy = np.meshgrid(xs, xs, indexing="ij")
    height = np.sqrt(radius**2 - gx**2 - gy**2)
    return _body(_grid(n, height, size))


def _centre_triangle(body: Body) -> int:
    centroids = body.mesh.vertices[body.mesh.faces].mean(axis=1)
    mid = centroids[:, :2].mean(axis=0)
    return int(np.argmin(np.linalg.norm(centroids[:, :2] - mid, axis=1)))


def _slopes(body: Body) -> NDArray[np.float64]:
    nz = world_unit_normals(body)[:, 2]
    result: NDArray[np.float64] = np.degrees(np.arccos(np.clip(nz, -1.0, 1.0)))
    return result


# ------------------------------------------------------------------ adjacency
def test_adjacency_of_two_triangles_sharing_an_edge() -> None:
    faces = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6]], dtype=np.int32)
    adj = triangle_adjacency(faces)
    assert adj.indptr.tolist() == [0, 1, 2, 2]
    assert adj.indices.tolist() == [1, 0]


def test_adjacency_is_symmetric_on_a_grid() -> None:
    mesh = _grid(6)
    adj = triangle_adjacency(mesh.faces)
    pairs = {
        (t, int(u))
        for t in range(len(mesh.faces))
        for u in adj.indices[adj.indptr[t] : adj.indptr[t + 1]]
    }
    assert pairs == {(u, t) for t, u in pairs}
    assert all(t != u for t, u in pairs)
    counts = np.diff(adj.indptr)
    assert counts.max() == 3  # interior triangles have three neighbours
    assert counts.min() >= 1


def test_adjacency_cache_hits_the_same_array_and_survives_id_reuse() -> None:
    faces = _grid(3).faces
    assert triangle_adjacency(faces) is triangle_adjacency(faces)
    key = id(faces)
    del faces
    gc.collect()
    # A dead entry with the same id must not be served for a new array.
    other = np.array([[0, 1, 2]], dtype=np.int32)
    entry = anchors._ADJACENCY_CACHE.get(key)
    if entry is not None:
        assert entry[0]() is None
    assert triangle_adjacency(other).indptr.tolist() == [0, 0]


def test_adjacency_cache_is_bounded() -> None:
    meshes = [_grid(2) for _ in range(anchors.ADJACENCY_CACHE_SIZE + 3)]
    for mesh in meshes:
        triangle_adjacency(mesh.faces)
    assert len(anchors._ADJACENCY_CACHE) <= anchors.ADJACENCY_CACHE_SIZE


# ------------------------------------------------------------------ grow_region
@settings(deadline=None, max_examples=25)
@given(
    seed=st.integers(0, 2**32 - 1),
    noise=st.floats(0.0, 0.004),
    triangle=st.integers(0, 2 * 12 * 12 - 1),
)
def test_a_noisy_nearly_flat_plane_is_picked_whole(seed: int, noise: float, triangle: int) -> None:
    # 40 mm over 12 quads: 3.3 mm cells, so 0.004 mm noise tilts facets < 0.3 deg,
    # far more than an exact-plane pick tolerates on a dense STL, far less than 3 deg.
    rng = np.random.default_rng(seed)
    body = _body(_grid(12, rng.uniform(-noise, noise, 13 * 13)))
    region = grow_region(body, triangle, max_slope_deg=12.0)
    assert region.all()


def test_growth_stops_at_a_box_edge() -> None:
    body = _body(make_box_mesh(20.0, 10.0, 5.0, (0.0, 0.0, 0.0)))
    top = 2  # triangles 2 and 3 form +Z (conftest)
    region = grow_region(body, top, max_slope_deg=89.0)
    assert np.flatnonzero(region).tolist() == [2, 3]


def test_growth_stops_at_a_rounded_edge_by_the_spread_cap() -> None:
    # A plane that bends down through many small steps (a fillet): each step is
    # under 3 deg, so only the total-spread cap stops the flood.
    n = 30
    xs = np.linspace(0.0, 40.0, n + 1)
    profile = np.where(xs < 20.0, 0.0, -((xs - 20.0) ** 2) / 100.0)
    height = np.repeat(profile[:, None], n + 1, axis=1)
    body = _body(_grid(n, height))
    seed = 0  # in the flat half (x < 20)
    region = grow_region(body, seed, max_slope_deg=12.0)
    slopes = _slopes(body)
    assert region[slopes < 1e-6].all()  # the whole flat half
    assert (slopes[region] <= 12.0 + 1e-9).all()  # nothing past the cap
    assert not region.all()


def test_a_shallow_dome_is_followed_until_the_spread_cap() -> None:
    body = _dome()
    centre = _centre_triangle(body)
    region = grow_region(body, centre, max_slope_deg=12.0)
    slopes = _slopes(body)
    seed_slope = slopes[centre]
    assert seed_slope < 1.0
    # Everything gentle enough is reached (the dome's facets turn < 3 deg each)...
    assert region[slopes <= 12.0 - seed_slope - 1e-6].all()
    # ...and nothing steeper than the cap allows.
    assert (slopes[region] <= 12.0 + seed_slope + 1e-6).all()
    assert 0 < region.sum() < len(region)


def test_a_dome_is_not_followed_with_a_tiny_neighbour_angle() -> None:
    body = _dome()
    centre = _centre_triangle(body)
    region = grow_region(body, centre, neighbour_deg=0.01, max_slope_deg=40.0)
    assert region.sum() < 10


@settings(deadline=None, max_examples=25)
@given(
    above=st.floats(0.0, 30.0),
    more=st.floats(0.0, 30.0),
    triangle=st.integers(0, 2 * 40 * 40 - 1),
)
def test_lowering_the_spread_never_grows_the_region(
    above: float, more: float, triangle: int
) -> None:
    body = _dome()
    # A seed steeper than the lower limit picks its exact flat region instead
    # (grow_region's documented fallback), so the limits start at the seed's slope.
    # Built, not filtered with assume(): too many discarded inputs fail the test.
    low = float(anchors.triangle_slopes(body)[triangle]) + above
    high = low + more
    small = grow_region(body, triangle, max_slope_deg=low)
    large = grow_region(body, triangle, max_slope_deg=high)
    assert not (small & ~large).any()


@settings(deadline=None, max_examples=40)
@given(
    triangle=st.integers(0, 2 * 40 * 40 - 1),
    spread=st.floats(0.0, 90.0),
    neighbour=st.floats(0.0, 10.0),
)
def test_the_clicked_triangle_is_always_in_the_region(
    triangle: int, spread: float, neighbour: float
) -> None:
    region = grow_region(_dome(), triangle, neighbour_deg=neighbour, max_slope_deg=spread)
    assert region[triangle]


def test_a_degenerate_seed_is_still_picked() -> None:
    vertices = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0], [0, 1, 0]], dtype=np.float64)
    faces = np.array([[0, 1, 2], [0, 1, 3]], dtype=np.int32)  # the first has no area
    region = grow_region(_body(TriMesh(vertices, faces)), 0, max_slope_deg=10.0)
    assert region.tolist() == [True, False]


def test_grow_region_rejects_an_out_of_range_triangle() -> None:
    body = _body(_grid(2))
    with pytest.raises(IndexError):
        grow_region(body, 8, max_slope_deg=10.0)
    with pytest.raises(IndexError):
        grow_region(body, -1, max_slope_deg=10.0)


def test_the_slope_is_measured_from_the_bed_as_placed() -> None:
    # A flat grid is picked whole; tilted past the limit, nothing can grow and the
    # pick is the clicked triangle's flat region (here the whole plane again), but
    # tilted under the limit it still grows across the whole grid.
    body = _body(_grid(4))
    whole = np.ones(len(body.mesh.faces), dtype=np.bool_)
    gentle = set_rotation(body, (8.0, 0.0, 0.0), keep_on_plate=False)
    assert np.array_equal(grow_region(gentle, 0, max_slope_deg=12.0), whole)
    steep = set_rotation(body, (20.0, 0.0, 0.0), keep_on_plate=False)
    assert np.array_equal(grow_region(steep, 0, max_slope_deg=12.0), face_region(steep, 0))


def test_a_non_uniform_scale_changes_the_angles() -> None:
    # Stretching z makes the dome steeper, so the same cap reaches less of it.
    body = _dome()
    centre = _centre_triangle(body)
    tall = set_scale(body, (1.0, 1.0, 3.0), keep_on_plate=False)
    assert grow_region(tall, centre, max_slope_deg=12.0).sum() < (
        grow_region(body, centre, max_slope_deg=12.0).sum()
    )


def test_world_unit_normals_are_unit_or_zero() -> None:
    body = set_scale(_dome(), (2.0, 0.5, 1.5), keep_on_plate=False)
    lengths = np.linalg.norm(world_unit_normals(body), axis=1)
    assert np.allclose(lengths, 1.0)
    assert math.isclose(
        float(world_unit_normals(body)[_centre_triangle(body), 2]), 1.0, abs_tol=0.01
    )


# ------------------------------------------------------------------ anchor_region / toggle
def test_anchor_region_without_spread_is_the_flat_region() -> None:
    body = _dome()
    centre = _centre_triangle(body)
    assert np.array_equal(anchor_region(body, centre), face_region(body, centre))


def test_anchor_region_with_spread_grows() -> None:
    body = _dome()
    centre = _centre_triangle(body)
    assert np.array_equal(
        anchor_region(body, centre, max_slope_deg=12.0),
        grow_region(body, centre, max_slope_deg=12.0),
    )


def test_anchor_region_keeps_whole_brep_faces() -> None:
    mesh = make_box_mesh(20.0, 10.0, 5.0, (0.0, 0.0, 0.0))
    face_ids = np.repeat(np.arange(6, dtype=np.int32), 2)
    body = body_from_mesh("b", "b", mesh, face_ids=face_ids)
    region = anchor_region(body, 2, max_slope_deg=89.0)
    assert np.flatnonzero(region).tolist() == [2, 3]
    toggled = toggle_anchor_face(body, 2, max_slope_deg=89.0)
    assert toggled.anchor_faces == frozenset({1})
    assert toggled.anchor_triangles == frozenset()
    assert toggle_anchor_face(toggled, 3, max_slope_deg=89.0).anchor_faces == frozenset()


def test_anchor_region_rejects_an_out_of_range_triangle() -> None:
    with pytest.raises(IndexError):
        anchor_region(_body(_grid(2)), 99, max_slope_deg=5.0)


def test_toggle_with_spread_adds_then_removes_the_grown_region() -> None:
    body = _dome()
    centre = _centre_triangle(body)
    grown = {int(i) for i in np.flatnonzero(grow_region(body, centre, max_slope_deg=12.0))}
    once = toggle_anchor_face(body, centre, max_slope_deg=12.0)
    assert once.anchor_triangles == frozenset(grown)
    assert toggle_anchor_face(once, centre, max_slope_deg=12.0).anchor_triangles == frozenset()


def test_toggle_region_adds_when_only_part_is_anchored() -> None:
    body = _body(_grid(2))
    region = np.array([True, True, False, False, False, False, False, False])
    partly = toggle_anchor_region(body, np.array([True] + [False] * 7))
    assert toggle_anchor_region(partly, region).anchor_triangles == frozenset({0, 1})


# ------------------------------------------------------------------ selection_slope_limit_deg
def test_spread_is_none_when_expansion_is_off() -> None:
    assert selection_slope_limit_deg(False, 5.0, 12.0) is None


def test_spread_defaults_to_the_printer_limit() -> None:
    assert selection_slope_limit_deg(True, None, 11.5) == 11.5
    assert selection_slope_limit_deg(True, 0.0, 11.5) == 11.5


def test_spread_falls_back_when_the_printer_limit_is_unknown() -> None:
    assert selection_slope_limit_deg(True, None, None) == anchors.FALLBACK_SLOPE_DEG


def test_the_user_limit_only_lowers_the_spread() -> None:
    assert selection_slope_limit_deg(True, 5.0, 11.5) == 5.0
    assert selection_slope_limit_deg(True, 40.0, 11.5) == 11.5
