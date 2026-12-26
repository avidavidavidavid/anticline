"""Fast overlay tests in the bed plane: edges crossing edges, points inside outlines.

Context:
    Laying out blend layers needs the exact corners of an overlay: where the edges of
    one anchor cross those of the next one or a part's outline (``slicing.blend``,
    ``slicing.stack``). Testing every edge against every other is quadratic: two
    generated surfaces of 20,000 triangles each make 3.6 billion pairs, which took
    100 s per pair of anchors (2026-12-26). Here a grid, or a sort, first picks the
    few pairs that can matter, and only those get the exact test.

Invariants:
    Only pairs that can't meet are skipped. The arithmetic on the rest is the plain
    textbook test, so the answers don't depend on the grid.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from typing import Final

import numpy as np
from numpy.typing import NDArray

PAIR_CHUNK: Final = 1 << 20
"""Pairs tested at once, to bound memory."""
REACH_MM: Final = 1e-6
"""Edges are looked up this much larger all round, so rounding can't hide a crossing."""
ENTRIES_PER_EDGE: Final = 8
"""The grid gets coarser until edges are listed in at most about this many cells each."""
MAX_CELLS_PER_AXIS: Final = 2048


def enumerate_boxes(
    cx0: NDArray[np.int64],
    cy0: NDArray[np.int64],
    cx1: NDArray[np.int64],
    cy1: NDArray[np.int64],
    columns: int,
) -> tuple[NDArray[np.int64], NDArray[np.int64]]:
    """Every grid cell inside each box [cx0..cx1] × [cy0..cy1], without a Python loop.

    Returns:
        (cell index, box index) pairs, each int64 (p,).
    """
    nx = cx1 - cx0 + 1
    ny = cy1 - cy0 + 1
    counts = nx * ny
    owner, local = _runs(counts)
    width = np.repeat(nx, counts)
    cx = np.repeat(cx0, counts) + local % width
    cy = np.repeat(cy0, counts) + local // width
    return cy * columns + cx, owner


def expand(
    begin: NDArray[np.int64], end: NDArray[np.int64], members: NDArray[np.int64]
) -> tuple[NDArray[np.int64], NDArray[np.int64]]:
    """Flatten CSR slices ``members[begin[i]:end[i]]`` into (i, member) pairs."""
    which, local = _runs(end - begin)
    return which, members[np.repeat(begin, end - begin) + local]


def _runs(counts: NDArray[np.int64]) -> tuple[NDArray[np.int64], NDArray[np.int64]]:
    """For counts (2, 0, 3): the owners (0, 0, 2, 2, 2) and the places (0, 1, 0, 1, 2)."""
    owner = np.repeat(np.arange(len(counts), dtype=np.int64), counts)
    local = np.arange(int(counts.sum()), dtype=np.int64) - np.repeat(
        np.cumsum(counts) - counts, counts
    )
    return owner, local


def corners_and_edges(
    triangles: NDArray[np.float64],
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """The corners and edges of a triangle mesh seen from above, each listed once.

    Args:
        triangles: float64 (m, 3, 2 or more), mm; anything past XY is ignored.

    Returns:
        (corners (v, 2), edges as (start, end) points (e, 2, 2)), mm.

    Context:
        Triangle by triangle, a corner comes up about six times and an inner edge
        twice, which made four times as many crossings to look up when two meshes are
        laid over each other.
    """
    xy = triangles[:, :, :2].reshape(-1, 2)
    _, first, corner = np.unique(xy[:, 0] + 1j * xy[:, 1], return_index=True, return_inverse=True)
    corner = corner.reshape(-1, 3)
    ends = np.stack([corner, corner[:, [1, 2, 0]]], axis=2).reshape(-1, 2)
    ends.sort(axis=1)
    _, chosen = np.unique(ends[:, 0] * len(first) + ends[:, 1], return_index=True)
    corners = xy[first]
    edges: NDArray[np.float64] = corners[ends[chosen]]
    return corners, edges


def outline_edges(polygons: list[NDArray[np.float64]]) -> NDArray[np.float64]:
    """The edges of closed polygons (n, 2) as (start, end) points, float64 (e, 2, 2), mm."""
    return np.concatenate([np.stack([p, np.roll(p, -1, axis=0)], axis=1) for p in polygons])


def edge_crossings(a: NDArray[np.float64], b: NDArray[np.float64]) -> NDArray[np.float64]:
    """Points where segments ``a`` (p, 2, 2) cross segments ``b`` (q, 2, 2), mm.

    Args:
        a: Segments as (start, end) points, float64 (p, 2, 2), mm.
        b: The other segments, float64 (q, 2, 2), mm.

    Returns:
        float64 (k, 2), ordered by segment of ``a``, then of ``b``. Touching ends count
        as a crossing. Parallel pairs are skipped: their end points are already
        candidates for the callers.

    Algorithm:
        List every segment of ``b`` in the grid cells its bounding box touches, look up
        each segment of ``a`` the same way, and solve a + t·r = b + u·s for the pairs
        that share a cell. A pair sharing several cells is only taken in the one that
        holds the lower-left corner of where their boxes overlap.

    Complexity:
        O(p + q + k) for segments of similar size, against O(p · q) for all pairs.
    """
    found: list[NDArray[np.float64]] = [np.empty((0, 2))]
    order: list[NDArray[np.int64]] = [np.empty(0, dtype=np.int64)]
    if len(a) == 0 or len(b) == 0:
        return found[0]
    for rows, cols in _near_pairs(a, b):
        p0, q0 = a[rows, 0], b[cols, 0]
        r, s = a[rows, 1] - p0, b[cols, 1] - q0
        denom = r[:, 0] * s[:, 1] - r[:, 1] * s[:, 0]
        qp = q0 - p0
        with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
            t = (qp[:, 0] * s[:, 1] - qp[:, 1] * s[:, 0]) / denom
            u = (qp[:, 0] * r[:, 1] - qp[:, 1] * r[:, 0]) / denom
        hit = (np.abs(denom) > 1e-15) & (t >= 0) & (t <= 1) & (u >= 0) & (u <= 1)
        found.append(p0[hit] + t[hit][:, None] * r[hit])
        order.append(rows[hit] * len(b) + cols[hit])
    points: NDArray[np.float64] = np.concatenate(found)[np.argsort(np.concatenate(order))]
    return points


def _near_pairs(
    a: NDArray[np.float64], b: NDArray[np.float64]
) -> Iterator[tuple[NDArray[np.int64], NDArray[np.int64]]]:
    """Index pairs of segments whose (slightly enlarged) boxes share a grid cell, once each.

    Yields:
        (indices into ``a``, indices into ``b``), about ``PAIR_CHUNK`` pairs at a time.
    """
    a_lo, a_hi = a.min(axis=1) - REACH_MM, a.max(axis=1) + REACH_MM
    b_lo, b_hi = b.min(axis=1) - REACH_MM, b.max(axis=1) + REACH_MM
    # Only what lies where both sets are can meet.
    lo = np.maximum(a_lo.min(axis=0), b_lo.min(axis=0))
    hi = np.minimum(a_hi.max(axis=0), b_hi.max(axis=0))
    if not (lo <= hi).all():
        return
    a_ids = np.flatnonzero(((a_lo <= hi) & (a_hi >= lo)).all(axis=1))
    b_ids = np.flatnonzero(((b_lo <= hi) & (b_hi >= lo)).all(axis=1))
    if len(a_ids) == 0 or len(b_ids) == 0:
        return
    extent = np.maximum(hi - lo, REACH_MM)
    total = len(a_ids) + len(b_ids)
    cell = max(
        math.sqrt(float(extent[0] * extent[1]) / total),
        float(extent.max()) / MAX_CELLS_PER_AXIS,
    )
    while True:
        shape = np.minimum((extent // cell).astype(np.int64) + 1, MAX_CELLS_PER_AXIS)

        def cells(
            points: NDArray[np.float64],
            size: float = cell,
            shape: NDArray[np.int64] = shape,
        ) -> NDArray[np.int64]:
            """Grid (column, row) of each point, clamped into the grid, int64 (n, 2)."""
            index = np.floor((points - lo) / size)
            return np.clip(index, 0, shape - 1).astype(np.int64)

        a0, a1 = cells(a_lo[a_ids]), cells(a_hi[a_ids])
        b0, b1 = cells(b_lo[b_ids]), cells(b_hi[b_ids])
        entries = (a1 - a0 + 1).prod(axis=1).sum() + (b1 - b0 + 1).prod(axis=1).sum()
        if entries <= ENTRIES_PER_EDGE * total or (shape == 1).all():
            break
        cell *= 2.0  # long segments: fewer, larger cells
    columns = int(shape[0])
    b_cell, b_owner = enumerate_boxes(b0[:, 0], b0[:, 1], b1[:, 0], b1[:, 1], columns)
    by_cell = np.argsort(b_cell, kind="stable")
    starts = np.searchsorted(b_cell[by_cell], np.arange(columns * int(shape[1]) + 1))
    members = b_owner[by_cell]
    a_cell, a_owner = enumerate_boxes(a0[:, 0], a0[:, 1], a1[:, 0], a1[:, 1], columns)
    sizes = starts[a_cell + 1] - starts[a_cell]
    used = np.flatnonzero(sizes)
    a_cell, a_owner, running = a_cell[used], a_owner[used], np.cumsum(sizes[used])
    begin = 0
    while begin < len(used):
        done = int(running[begin - 1]) if begin else 0
        end = max(int(np.searchsorted(running, done + PAIR_CHUNK, side="right")), begin + 1)
        cell_ids = a_cell[begin:end]
        which, other = expand(starts[cell_ids], starts[cell_ids + 1], members)
        mine, here = a_owner[begin:end][which], cell_ids[which]
        corner = np.maximum(a0[mine], b0[other])
        once = here == corner[:, 1] * columns + corner[:, 0]
        yield a_ids[mine[once]], b_ids[other[once]]
        begin = end


def points_in_polygon(
    points: NDArray[np.float64], polygon: NDArray[np.float64]
) -> NDArray[np.bool_]:
    """Even-odd point-in-polygon test, bool (k,).

    Args:
        points: float64 (k, 2), mm.
        polygon: Corners in order, float64 (n, 2), mm; closed implicitly.

    Algorithm:
        A ray to the right of a point flips "inside" at every edge it crosses. Edge
        (a, b) can only be crossed at heights min(a.y, b.y) <= y < max(a.y, b.y), so
        the points are sorted by y and each edge is tested against its own slice.

    Complexity:
        O(k log k + n log k + crossings), against O(k · n) for all pairs.
    """
    inside = np.zeros(len(points), dtype=bool)
    if len(points) == 0 or len(polygon) == 0:
        return inside
    a, b = polygon, np.roll(polygon, -1, axis=0)
    by_y = np.argsort(points[:, 1], kind="stable")
    x, y = points[by_y, 0], points[by_y, 1]
    first = np.searchsorted(y, np.minimum(a[:, 1], b[:, 1]), side="left")
    last = np.searchsorted(y, np.maximum(a[:, 1], b[:, 1]), side="left")
    running = np.cumsum(last - first)
    places = np.arange(len(points), dtype=np.int64)
    flips = np.zeros(len(points), dtype=np.int64)
    begin = 0
    while begin < len(a):
        done = int(running[begin - 1]) if begin else 0
        end = max(int(np.searchsorted(running, done + PAIR_CHUNK, side="right")), begin + 1)
        edge, point = expand(first[begin:end], last[begin:end], places)
        p, q = a[begin:end][edge], b[begin:end][edge]
        x_at = p[:, 0] + (y[point] - p[:, 1]) * (q[:, 0] - p[:, 0]) / (q[:, 1] - p[:, 1])
        flips += np.bincount(point[x[point] < x_at], minlength=len(points))
        begin = end
    inside[by_y] = flips % 2 == 1
    return inside
