"""Tests for ``anticline.slicing.overlay``: fast edge crossings and point-in-polygon tests.

The fast code must give exactly what the plain all-pairs formulas give, so most tests compare
against references written here.
"""

from __future__ import annotations

from unittest import mock

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.slicing import overlay
from anticline.slicing.overlay import (
    corners_and_edges,
    edge_crossings,
    enumerate_boxes,
    expand,
    outline_edges,
    points_in_polygon,
)

F64 = NDArray[np.float64]
I64 = NDArray[np.int64]

# ------------------------------------------------------------------ references


def _crossings_reference(a: F64, b: F64) -> F64:
    """All pairs, in the documented order (segment of a, then of b), same formula."""
    out: list[tuple[float, float]] = []
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        for i in range(len(a)):
            for j in range(len(b)):
                p0, q0 = a[i, 0], b[j, 0]
                r, s = a[i, 1] - p0, b[j, 1] - q0
                denom = r[0] * s[1] - r[1] * s[0]
                qp = q0 - p0
                t = (qp[0] * s[1] - qp[1] * s[0]) / denom
                u = (qp[0] * r[1] - qp[1] * r[0]) / denom
                if abs(denom) > 1e-15 and 0 <= t <= 1 and 0 <= u <= 1:
                    point = p0 + t * r
                    out.append((float(point[0]), float(point[1])))
    return np.array(out, dtype=np.float64).reshape(-1, 2)


def _inside_reference(points: F64, polygon: F64) -> NDArray[np.bool_]:
    """Even-odd ray casting to the right, half-open in y, one point at a time."""
    out = np.zeros(len(points), dtype=bool)
    n = len(polygon)
    for k, (px, py) in enumerate(points):
        inside = False
        for i in range(n):
            ax, ay = polygon[i]
            bx, by = polygon[(i + 1) % n]
            if min(ay, by) <= py < max(ay, by):
                x_at = ax + (py - ay) * (bx - ax) / (by - ay)
                if px < x_at:
                    inside = not inside
        out[k] = inside
    return out


def _same_points(got: F64, want: F64) -> None:
    assert got.shape == want.shape
    np.testing.assert_allclose(got, want, rtol=0, atol=1e-9)


# ------------------------------------------------------------------ strategies

coords = st.floats(-50.0, 50.0, allow_nan=False, allow_infinity=False)
grid_coords = st.integers(0, 4).map(float)


def _segments(coord: st.SearchStrategy[float], max_size: int) -> st.SearchStrategy[F64]:
    segment = st.tuples(st.tuples(coord, coord), st.tuples(coord, coord))
    return st.lists(segment, max_size=max_size).map(
        lambda items: np.array(items, dtype=np.float64).reshape(-1, 2, 2)
    )


# ------------------------------------------------------------------ edge_crossings


@settings(deadline=None, max_examples=100)
@given(a=_segments(coords, 12), b=_segments(coords, 12))
def test_edge_crossings_matches_all_pairs_on_random_segments(a: F64, b: F64) -> None:
    _same_points(edge_crossings(a, b), _crossings_reference(a, b))


@settings(deadline=None, max_examples=150)
@given(a=_segments(grid_coords, 14), b=_segments(grid_coords, 14))
def test_edge_crossings_matches_all_pairs_on_a_coarse_grid(a: F64, b: F64) -> None:
    # Many shared end points, touching ends, parallel, collinear and zero-length segments.
    _same_points(edge_crossings(a, b), _crossings_reference(a, b))


@settings(deadline=None, max_examples=60)
@given(
    a=_segments(st.floats(0.0, 20.0), 10),
    b=_segments(st.floats(0.0, 20.0), 10),
    offset=st.sampled_from([(250.0, 250.0), (250.0, 0.0), (-180.0, 220.0)]),
)
def test_edge_crossings_far_from_the_origin(a: F64, b: F64, offset: tuple[float, float]) -> None:
    shift = np.array(offset)
    got = edge_crossings(a + shift, b + shift)
    want = _crossings_reference(a + shift, b + shift)
    _same_points(got, want)


@settings(deadline=None, max_examples=60)
@given(
    tiny=_segments(st.floats(0.0, 10.0), 15),
    y=st.floats(0.0, 10.0),
)
def test_edge_crossings_one_long_segment_among_many_tiny_ones(tiny: F64, y: float) -> None:
    long_seg = np.array([[[-100.0, y], [100.0, y + 0.5]]])
    tiny = tiny * 0.05 + 5.0  # tiny segments of a few tenths of a mm around (5, 5)
    _same_points(edge_crossings(long_seg, tiny), _crossings_reference(long_seg, tiny))
    _same_points(edge_crossings(tiny, long_seg), _crossings_reference(tiny, long_seg))


def test_edge_crossings_simple_cross() -> None:
    a = np.array([[[0.0, 0.0], [2.0, 2.0]]])
    b = np.array([[[0.0, 2.0], [2.0, 0.0]]])
    assert edge_crossings(a, b).tolist() == [[1.0, 1.0]]


def test_edge_crossings_touching_ends_count() -> None:
    a = np.array([[[0.0, 0.0], [1.0, 0.0]]])
    b = np.array([[[1.0, 0.0], [1.0, 1.0]]])
    assert edge_crossings(a, b).tolist() == [[1.0, 0.0]]


def test_edge_crossings_shared_end_point_of_many_segments() -> None:
    star = np.array([[[0.0, 0.0], [np.cos(k), np.sin(k)]] for k in range(5)])
    got = edge_crossings(star, star)
    # Every pair (including each segment with itself? parallel, so skipped) meets at the origin.
    assert len(got) == 5 * 4
    assert np.allclose(got, 0.0)


def test_edge_crossings_parallel_and_collinear_are_skipped() -> None:
    a = np.array([[[0.0, 0.0], [4.0, 0.0]]])
    parallel = np.array([[[0.0, 1.0], [4.0, 1.0]]])
    collinear = np.array([[[2.0, 0.0], [6.0, 0.0]]])
    assert len(edge_crossings(a, parallel)) == 0
    assert len(edge_crossings(a, collinear)) == 0


def test_edge_crossings_zero_length_segments_give_nothing() -> None:
    a = np.array([[[1.0, 1.0], [1.0, 1.0]]])
    b = np.array([[[0.0, 0.0], [2.0, 2.0]]])
    assert len(edge_crossings(a, b)) == 0
    assert len(edge_crossings(b, a)) == 0


def test_edge_crossings_far_apart_sets_give_nothing() -> None:
    a = np.array([[[0.0, 0.0], [1.0, 1.0]]])
    b = a + 1000.0
    assert edge_crossings(a, b).shape == (0, 2)


@pytest.mark.parametrize("which", ["a", "b", "both"])
def test_edge_crossings_empty_input(which: str) -> None:
    seg = np.array([[[0.0, 0.0], [1.0, 1.0]]])
    empty = np.empty((0, 2, 2))
    a = empty if which in ("a", "both") else seg
    b = empty if which in ("b", "both") else seg
    out = edge_crossings(a, b)
    assert out.shape == (0, 2)
    assert out.dtype == np.float64


def test_edge_crossings_order_is_by_a_then_b() -> None:
    a = np.array([[[0.0, 0.0], [10.0, 0.0]], [[0.0, 1.0], [10.0, 1.0]]])
    b = np.array([[[7.0, -1.0], [7.0, 2.0]], [[3.0, -1.0], [3.0, 2.0]]])
    got = edge_crossings(a, b)
    assert got.tolist() == [[7.0, 0.0], [3.0, 0.0], [7.0, 1.0], [3.0, 1.0]]


@settings(deadline=None, max_examples=30)
@given(a=_segments(grid_coords, 14), b=_segments(grid_coords, 14))
def test_edge_crossings_same_with_a_tiny_pair_chunk(a: F64, b: F64) -> None:
    want = edge_crossings(a, b)
    with mock.patch.object(overlay, "PAIR_CHUNK", 3):
        got = edge_crossings(a, b)
    assert np.array_equal(got, want)


def test_edge_crossings_pair_chunk_boundary(monkeypatch: pytest.MonkeyPatch) -> None:
    rng = np.random.default_rng(7)
    a = rng.uniform(0, 30, size=(60, 2, 2))
    b = rng.uniform(0, 30, size=(60, 2, 2))
    want = edge_crossings(a, b)
    assert len(want) > 20
    for chunk in (1, 2, 5, 17, 100):
        monkeypatch.setattr(overlay, "PAIR_CHUNK", chunk)
        assert np.array_equal(edge_crossings(a, b), want)
    _same_points(want, _crossings_reference(a, b))


def test_edge_crossings_with_a_coarse_grid_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    rng = np.random.default_rng(3)
    a = rng.uniform(0, 30, size=(40, 2, 2))
    b = rng.uniform(0, 30, size=(40, 2, 2))
    want = edge_crossings(a, b)
    monkeypatch.setattr(overlay, "MAX_CELLS_PER_AXIS", 2)
    assert np.array_equal(edge_crossings(a, b), want)


# ------------------------------------------------------------------ points_in_polygon

SQUARE_L = np.array(  # non-convex L shape
    [[0.0, 0.0], [4.0, 0.0], [4.0, 2.0], [2.0, 2.0], [2.0, 4.0], [0.0, 4.0]]
)


@settings(deadline=None, max_examples=100)
@given(
    points=st.lists(st.tuples(coords, coords), max_size=20),
    polygon=st.lists(st.tuples(coords, coords), min_size=3, max_size=9),
)
def test_points_in_polygon_matches_even_odd_reference(
    points: list[tuple[float, float]], polygon: list[tuple[float, float]]
) -> None:
    pts = np.array(points, dtype=np.float64).reshape(-1, 2)
    poly = np.array(polygon, dtype=np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        want = _inside_reference(pts, poly)
        got = points_in_polygon(pts, poly)
    assert np.array_equal(got, want)


@settings(deadline=None, max_examples=150)
@given(
    points=st.lists(st.tuples(grid_coords, grid_coords), max_size=25),
    polygon=st.lists(st.tuples(grid_coords, grid_coords), min_size=3, max_size=8),
)
def test_points_in_polygon_on_a_coarse_grid(
    points: list[tuple[float, float]], polygon: list[tuple[float, float]]
) -> None:
    # Points level with corners and on horizontal edges, many ties in y.
    pts = np.array(points, dtype=np.float64).reshape(-1, 2)
    poly = np.array(polygon, dtype=np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        want = _inside_reference(pts, poly)
        got = points_in_polygon(pts, poly)
    assert np.array_equal(got, want)


def test_points_in_polygon_non_convex_l_shape() -> None:
    pts = np.array([[1.0, 1.0], [3.0, 1.0], [1.0, 3.0], [3.0, 3.0], [5.0, 1.0], [-1.0, 1.0]])
    got = points_in_polygon(pts, SQUARE_L)
    assert got.tolist() == [True, True, True, False, False, False]


def test_points_in_polygon_level_with_a_corner_and_horizontal_edge() -> None:
    # y = 2 holds the L's horizontal edge and corners; the answer must be consistent
    # with the half-open rule, not flip twice.
    pts = np.array([[1.0, 2.0], [3.0, 2.0], [1.0, 4.0], [1.0, 0.0]])
    got = points_in_polygon(pts, SQUARE_L)
    assert np.array_equal(got, _inside_reference(pts, SQUARE_L))


def test_points_in_polygon_empty_points() -> None:
    got = points_in_polygon(np.empty((0, 2)), SQUARE_L)
    assert got.shape == (0,)
    assert got.dtype == np.bool_


def test_points_in_polygon_empty_polygon_is_all_outside() -> None:
    got = points_in_polygon(np.array([[1.0, 1.0], [2.0, 2.0]]), np.empty((0, 2)))
    assert got.tolist() == [False, False]


def test_points_in_polygon_keeps_the_input_order() -> None:
    pts = np.array([[5.0, 5.0], [1.0, 1.0], [-3.0, 1.0], [3.0, 1.0]])
    assert points_in_polygon(pts, SQUARE_L).tolist() == [False, True, False, True]


def test_points_in_polygon_same_with_a_tiny_pair_chunk(monkeypatch: pytest.MonkeyPatch) -> None:
    rng = np.random.default_rng(11)
    pts = rng.uniform(-1, 5, size=(200, 2))
    want = points_in_polygon(pts, SQUARE_L)
    for chunk in (1, 3, 10):
        monkeypatch.setattr(overlay, "PAIR_CHUNK", chunk)
        assert np.array_equal(points_in_polygon(pts, SQUARE_L), want)
    assert np.array_equal(want, _inside_reference(pts, SQUARE_L))


# ------------------------------------------------------------------ corners_and_edges


def _edge_set(edges: F64) -> set[frozenset[tuple[float, float]]]:
    return {frozenset({tuple(e[0]), tuple(e[1])}) for e in edges}


def test_corners_and_edges_single_triangle() -> None:
    tri = np.array([[[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]]])
    corners, edges = corners_and_edges(tri)
    assert corners.shape == (3, 2)
    assert edges.shape == (3, 2, 2)


def test_corners_and_edges_shared_edge_counted_once() -> None:
    tris = np.array(
        [
            [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0]],
            [[0.0, 0.0], [1.0, 1.0], [0.0, 1.0]],
        ]
    )
    corners, edges = corners_and_edges(tris)
    assert len(corners) == 4
    assert len(edges) == 5  # 6 triangle edges, one shared by both
    assert len(_edge_set(edges)) == 5


def test_corners_and_edges_ignores_columns_beyond_xy() -> None:
    tri_xy = np.array([[[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]]])
    tri_xyz = np.concatenate([tri_xy, np.array([[[5.0], [6.0], [7.0]]])], axis=2)
    c1, e1 = corners_and_edges(tri_xy)
    c2, e2 = corners_and_edges(tri_xyz)
    assert np.array_equal(c1, c2)
    assert np.array_equal(e1, e2)


@settings(deadline=None, max_examples=60)
@given(
    cells=st.lists(
        st.tuples(st.integers(0, 4), st.integers(0, 4), st.booleans()),
        min_size=1,
        max_size=12,
        unique_by=lambda c: (c[0], c[1], c[2]),
    )
)
def test_corners_and_edges_match_set_references(cells: list[tuple[int, int, bool]]) -> None:
    # Triangles from unit grid squares, split on either diagonal, so corners and edges
    # are heavily shared (and diagonals may coincide).
    tris: list[list[list[float]]] = []
    for i, j, flip in cells:
        p00, p10, p11, p01 = (
            [float(i), float(j)],
            [i + 1.0, float(j)],
            [i + 1.0, j + 1.0],
            [
                float(i),
                j + 1.0,
            ],
        )
        if flip:
            tris += [[p00, p10, p11], [p00, p11, p01]]
        else:
            tris += [[p00, p10, p01], [p10, p11, p01]]
    arr = np.array(tris)
    corners, edges = corners_and_edges(arr)
    want_corners = {tuple(p) for p in arr.reshape(-1, 2)}
    assert len(corners) == len(want_corners)
    assert {tuple(c) for c in corners} == want_corners
    want_edges = set()
    for t in arr:
        for k in range(3):
            want_edges.add(frozenset({tuple(t[k]), tuple(t[(k + 1) % 3])}))
    assert len(edges) == len(want_edges)
    assert _edge_set(edges) == want_edges


# ------------------------------------------------------------------ outline_edges


def test_outline_edges_closes_each_polygon() -> None:
    sq = np.array([[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]])
    tri = np.array([[5.0, 5.0], [6.0, 5.0], [5.0, 6.0]])
    edges = outline_edges([sq, tri])
    assert edges.shape == (7, 2, 2)
    assert edges[3].tolist() == [[0.0, 1.0], [0.0, 0.0]]
    assert edges[6].tolist() == [[5.0, 6.0], [5.0, 5.0]]
    assert edges[4].tolist() == [[5.0, 5.0], [6.0, 5.0]]


def test_outline_edges_of_nothing_is_an_error() -> None:
    with pytest.raises(ValueError):  # noqa: PT011 - numpy's concatenate message
        outline_edges([])


# ------------------------------------------------------------------ enumerate_boxes, expand


def _a(values: list[int]) -> I64:
    return np.array(values, dtype=np.int64)


def test_enumerate_boxes_small_exact_case() -> None:
    # Box 0: x 1..2, y 0..1 (4 cells) on a 5-column grid; box 1: single cell (3, 2).
    cell, owner = enumerate_boxes(_a([1, 3]), _a([0, 2]), _a([2, 3]), _a([1, 2]), 5)
    assert cell.tolist() == [1, 2, 6, 7, 13]
    assert owner.tolist() == [0, 0, 0, 0, 1]


def test_enumerate_boxes_empty() -> None:
    cell, owner = enumerate_boxes(_a([]), _a([]), _a([]), _a([]), 4)
    assert cell.shape == (0,)
    assert owner.shape == (0,)


@settings(deadline=None, max_examples=60)
@given(
    boxes=st.lists(
        st.tuples(*[st.integers(0, 5)] * 2, st.integers(0, 3), st.integers(0, 3)), max_size=8
    )
)
def test_enumerate_boxes_matches_loops(boxes: list[tuple[int, int, int, int]]) -> None:
    columns = 12
    x0 = _a([b[0] for b in boxes])
    y0 = _a([b[1] for b in boxes])
    x1 = _a([b[0] + b[2] for b in boxes])
    y1 = _a([b[1] + b[3] for b in boxes])
    cell, owner = enumerate_boxes(x0, y0, x1, y1, columns)
    want = [
        (cy * columns + cx, k)
        for k, b in enumerate(boxes)
        for cy in range(b[1], b[1] + b[3] + 1)
        for cx in range(b[0], b[0] + b[2] + 1)
    ]
    assert sorted(zip(cell.tolist(), owner.tolist(), strict=True)) == sorted(want)
    assert len(cell) == len(owner)


def test_expand_flattens_csr_slices() -> None:
    members = _a([10, 11, 12, 13, 14])
    which, member = expand(_a([0, 2, 2, 3]), _a([2, 2, 3, 5]), members)
    assert which.tolist() == [0, 0, 2, 3, 3]
    assert member.tolist() == [10, 11, 12, 13, 14]


def test_expand_empty() -> None:
    which, member = expand(_a([]), _a([]), _a([1, 2]))
    assert which.shape == (0,)
    assert member.shape == (0,)


def test_expand_all_slices_empty() -> None:
    which, member = expand(_a([1, 2]), _a([1, 2]), _a([5, 6, 7]))
    assert which.shape == (0,)
    assert member.shape == (0,)
