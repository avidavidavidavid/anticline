"""Anchors as height functions z = T(x, y), read exactly from their triangles (S15).

Context:
    ADR-0010 §1: blend layers are evaluated in closed form at the toolpath points,
    ``S_k = z0 + (k / N) · (T - z0)``, and the last layer must land **exactly** on
    the anchor (the ArcLayer lesson: no filtered or rasterised height maps). So T
    has to be read straight from the anchor's triangles: find the triangle above or
    below a point (x, y) and take the height of its plane there.

    S13 already guarantees what makes this well defined: anchors don't fold back
    (the angle check fails them), so their triangles projected onto the bed don't
    overlap, and every (x, y) has at most one height.

    Points can lie a hair outside the anchor's outline even when the anchor covers
    the part: the part and the anchor are tessellated separately, so a curved edge
    of one is a slightly different polygon from the other. Points within
    ``SNAP_MM`` of the anchor take the height of its nearest point; points further
    out have no height (NaN), and the caller decides whether that is an error.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Final

import numpy as np
from numpy.typing import ArrayLike, NDArray

from anticline.model.body import Body

SNAP_MM: Final = 0.05
"""Points this close outside the anchor's outline take the height of its nearest point."""
INSIDE_TOLERANCE: Final = 1e-9
"""Barycentric slack, so points exactly on a shared edge or corner count as inside."""
MIN_PROJECTED_AREA_MM2: Final = 1e-12
"""Triangles seen edge-on from above (vertical) are left out: they have no single height."""
CELLS_PER_TRIANGLE: Final = 2.0
"""Lookup-grid density: about this many grid cells per anchor triangle."""
MAX_CELLS_PER_AXIS: Final = 2048
"""Cap on the lookup grid's size along each axis."""
MEMO_MIN_POINTS: Final = 4096
"""Height queries at least this large are remembered, one per surface (see ``z``)."""


@dataclass(frozen=True, slots=True, eq=False)
class AnchorSurface:
    """An anchor's triangles, ready to answer "how high is the anchor at (x, y)?".

    Attributes:
        triangles: The anchor triangles as placed, float64 (m, 3, 3), mm. Vertical
            triangles are already left out.
        planes: Per triangle, (a, b, c) with z = a·x + b·y + c on it, float64 (m, 3).
        inverse: Per triangle, the inverse of [p1 - p0, p2 - p0] (XY columns), used
            for barycentric coordinates, float64 (m, 2, 2).
        origin: Lower-left corner of the lookup grid, float64 (2,), mm.
        cell_mm: Lookup-grid cell size, mm.
        shape: Lookup-grid cells along x and y.
        starts: CSR offsets into ``members`` per cell (cells + 1,), int64.
        members: Triangle indices whose XY bounding box touches each cell, int64.

    Invariants:
        No two triangles overlap seen from above (guaranteed by the S13 angle check
        for valid anchors; if they do overlap, the first one found wins).

    Complexity:
        Building is O(m + p) for m triangles and p (triangle, cell) pairs; a query
        of n points is O(n · k) for k triangles per cell, about 1 to 4 here.
    """

    triangles: NDArray[np.float64]
    planes: NDArray[np.float64]
    inverse: NDArray[np.float64]
    origin: NDArray[np.float64]
    cell_mm: float
    shape: tuple[int, int]
    starts: NDArray[np.int64]
    members: NDArray[np.int64]
    _memo: list[tuple[NDArray[np.float64], float, NDArray[np.float64]]] = field(
        default_factory=list, repr=False
    )

    @staticmethod
    def from_body(body: Body) -> AnchorSurface:
        """The anchor part of ``body`` as placed.

        That is all of a surface with the Anchor role, or just the anchor faces of a
        part (``Body.anchor_mask``).

        Raises:
            ValueError: If the body has no anchor triangles that face up or down.
        """
        tri = body.world_vertices()[body.mesh.faces[body.anchor_mask()]]
        return AnchorSurface.from_triangles(tri)

    @staticmethod
    def from_triangles(triangles: ArrayLike) -> AnchorSurface:
        """Build the lookup for anchor triangles given as float (m, 3, 3), mm.

        Raises:
            ValueError: If the array has the wrong shape, holds non-finite values, or
                every triangle is vertical (no height function at all).

        Algorithm:
            Drop triangles with (almost) no area seen from above. Fit each one's
            plane z = a·x + b·y + c and invert its 2 × 2 edge matrix once. Register
            each triangle in every grid cell its XY bounding box touches, stored
            CSR-style (``starts``/``members``), so a query only tests the few
            triangles in its own cell.
        """
        tri = np.asarray(triangles, dtype=np.float64)
        if tri.ndim != 3 or tri.shape[1:] != (3, 3):
            raise ValueError(f"anchor triangles must have shape (m, 3, 3), got {tri.shape}")
        if not np.isfinite(tri).all():
            raise ValueError("anchor triangles contain non-finite coordinates")
        edges = np.stack([tri[:, 1, :2] - tri[:, 0, :2], tri[:, 2, :2] - tri[:, 0, :2]], axis=2)
        det = edges[:, 0, 0] * edges[:, 1, 1] - edges[:, 0, 1] * edges[:, 1, 0]
        keep = np.abs(det) / 2.0 > MIN_PROJECTED_AREA_MM2
        if not keep.any():
            raise ValueError("the anchor has no triangles facing up or down")
        tri, edges, det = tri[keep], edges[keep], det[keep]
        inverse = np.empty_like(edges)
        inverse[:, 0, 0] = edges[:, 1, 1] / det
        inverse[:, 0, 1] = -edges[:, 0, 1] / det
        inverse[:, 1, 0] = -edges[:, 1, 0] / det
        inverse[:, 1, 1] = edges[:, 0, 0] / det
        planes = _fit_planes(tri, inverse)

        lo = tri[:, :, :2].min(axis=1)
        hi = tri[:, :, :2].max(axis=1)
        origin = lo.min(axis=0)
        extent = np.maximum(hi.max(axis=0) - origin, 1e-9)
        cell = math.sqrt(float(extent[0] * extent[1]) / (CELLS_PER_TRIANGLE * len(tri)))
        cell = max(cell, float(extent.max()) / MAX_CELLS_PER_AXIS, 1e-6)
        shape = (
            min(int(extent[0] // cell) + 1, MAX_CELLS_PER_AXIS),
            min(int(extent[1] // cell) + 1, MAX_CELLS_PER_AXIS),
        )
        cx0, cy0 = _cell_of(lo, origin, cell, shape)
        cx1, cy1 = _cell_of(hi, origin, cell, shape)
        cells, owners = _enumerate_boxes(cx0, cy0, cx1, cy1, shape[0])
        order = np.argsort(cells, kind="stable")
        starts = np.searchsorted(cells[order], np.arange(shape[0] * shape[1] + 1)).astype(np.int64)
        return AnchorSurface(
            triangles=tri,
            planes=planes,
            inverse=inverse,
            origin=origin,
            cell_mm=cell,
            shape=shape,
            starts=starts,
            members=owners[order].astype(np.int64),
        )

    def locate(self, xy: ArrayLike, snap_mm: float = SNAP_MM) -> NDArray[np.int64]:
        """The anchor triangle above or below each point, or -1 where there is none.

        Args:
            xy: Points on the bed, float (n, 2), mm.
            snap_mm: Points outside every triangle but within this distance of one
                get the nearest triangle (see module doc). 0 disables snapping.

        Returns:
            int64 (n,): index into ``triangles``, or -1.
        """
        q = _as_xy(xy)
        found = self._inside(q)
        missing = np.flatnonzero(found < 0)
        if len(missing) and snap_mm > 0.0:
            found[missing] = self._nearest(q[missing], snap_mm)
        return found

    def z(self, xy: ArrayLike, snap_mm: float = SNAP_MM) -> NDArray[np.float64]:
        """The anchor's height T(x, y) at each point, float64 (n,), mm; NaN off the anchor.

        Args:
            xy: Points on the bed, float (n, 2), mm.
            snap_mm: See ``locate``. A snapped point gets the height of the
                anchor's nearest point (its own edge), not the plane extended.

        Invariants:
            At an anchor vertex, the result equals that vertex's z to float precision.

        Complexity:
            O(n · k) (see the class), except that a large query (``MEMO_MIN_POINTS``
            or more) repeating the previous large one costs one O(n) comparison. A
            blend zone cuts the same solid on every one of its layers, asking for the
            anchor's height at the same vertices each time; with "fade from bottom"
            on a 225k-triangle Benchy that lookup was 93 % of a 336 s slice.
        """
        q = _as_xy(xy)
        large = len(q) >= MEMO_MIN_POINTS
        if large:
            remembered = self._memo[0] if self._memo else None
            if remembered is not None:
                memo_q, memo_snap, memo_z = remembered
                if memo_snap == snap_mm and memo_q.shape == q.shape and np.array_equal(memo_q, q):
                    return memo_z.copy()
        index = self.locate(q, snap_mm)
        result = np.full(len(q), np.nan)
        hit = index >= 0
        if hit.any():
            at = _clamp_to_triangle(q[hit], self.triangles[index[hit]], self.inverse[index[hit]])
            plane = self.planes[index[hit]]
            result[hit] = plane[:, 0] * at[:, 0] + plane[:, 1] * at[:, 1] + plane[:, 2]
        if large:
            # One entry, swapped in one step, so a reader never sees a half-made one.
            self._memo[:] = [(q.copy(), snap_mm, result.copy())]
        return result

    def gradient(self, xy: ArrayLike, snap_mm: float = SNAP_MM) -> NDArray[np.float64]:
        """The anchor's slope vector (dT/dx, dT/dy) at each point, float64 (n, 2); NaN off it.

        Used for the contour direction of solid lines (ADR-0010 §7).
        """
        q = _as_xy(xy)
        index = self.locate(q, snap_mm)
        result = np.full((len(q), 2), np.nan)
        hit = index >= 0
        result[hit] = self.planes[index[hit], :2]
        return result

    def z_range(self) -> tuple[float, float]:
        """Lowest and highest point of the anchor, mm."""
        z = self.triangles[:, :, 2]
        return float(z.min()), float(z.max())

    def _cells(self, q: NDArray[np.float64]) -> NDArray[np.int64]:
        """Grid cell index of each point (n,); points outside the grid clamp to its edge."""
        cx, cy = _cell_of(q, self.origin, self.cell_mm, self.shape)
        return cy * self.shape[0] + cx

    def _inside(self, q: NDArray[np.float64]) -> NDArray[np.int64]:
        """First triangle containing each point (barycentric test), or -1."""
        found = np.full(len(q), -1, dtype=np.int64)
        if len(q) == 0:
            return found
        cell = self._cells(q)
        query, tri = _expand(self.starts[cell], self.starts[cell + 1], self.members)
        if len(query) == 0:
            return found
        u, v = _barycentric(q[query], self.triangles[tri, 0, :2], self.inverse[tri])
        inside = (
            (u >= -INSIDE_TOLERANCE) & (v >= -INSIDE_TOLERANCE) & (u + v <= 1 + INSIDE_TOLERANCE)
        )
        # Reverse so that, for a point on a shared edge, the first candidate wins.
        found[query[inside][::-1]] = tri[inside][::-1]
        return found

    def _nearest(self, q: NDArray[np.float64], snap_mm: float) -> NDArray[np.int64]:
        """Nearest triangle within ``snap_mm`` of each point, or -1.

        Candidates are all triangles in the grid cells the point's snap square touches.
        """
        found = np.full(len(q), -1, dtype=np.int64)
        cx0, cy0 = _cell_of(q - snap_mm, self.origin, self.cell_mm, self.shape)
        cx1, cy1 = _cell_of(q + snap_mm, self.origin, self.cell_mm, self.shape)
        cells, owner = _enumerate_boxes(cx0, cy0, cx1, cy1, self.shape[0])
        query, tri = _expand(self.starts[cells], self.starts[cells + 1], self.members)
        if len(query) == 0:
            return found
        query = owner[query]
        at = _clamp_to_triangle(q[query], self.triangles[tri], self.inverse[tri])
        distance = np.linalg.norm(at - q[query], axis=1)
        close = distance <= snap_mm
        query, tri, distance = query[close], tri[close], distance[close]
        # Per point, keep the closest: sort by (point, distance), take each point's first.
        order = np.lexsort((distance, query))
        query, tri = query[order], tri[order]
        first = np.ones(len(query), dtype=bool)
        first[1:] = query[1:] != query[:-1]
        found[query[first]] = tri[first]
        return found


def _as_xy(xy: ArrayLike) -> NDArray[np.float64]:
    """Points as float64 (n, 2); a single point (2,) becomes (1, 2)."""
    q = np.asarray(xy, dtype=np.float64)
    if q.ndim == 1:
        q = q.reshape(1, -1)
    if q.ndim != 2 or q.shape[1] != 2:
        raise ValueError(f"points must have shape (n, 2), got {q.shape}")
    return q


def _fit_planes(tri: NDArray[np.float64], inverse: NDArray[np.float64]) -> NDArray[np.float64]:
    """Per triangle (a, b, c) with z = a·x + b·y + c through its three corners.

    The gradient (a, b) solves [p1 - p0, p2 - p0]ᵀ · (a, b) = (z1 - z0, z2 - z0),
    i.e. (a, b) = inverseᵀ · Δz.
    """
    dz = np.stack([tri[:, 1, 2] - tri[:, 0, 2], tri[:, 2, 2] - tri[:, 0, 2]], axis=1)
    grad = np.einsum("mji,mj->mi", inverse, dz)
    c = tri[:, 0, 2] - grad[:, 0] * tri[:, 0, 0] - grad[:, 1] * tri[:, 0, 1]
    return np.column_stack([grad, c])


def _cell_of(
    q: NDArray[np.float64], origin: NDArray[np.float64], cell: float, shape: tuple[int, int]
) -> tuple[NDArray[np.int64], NDArray[np.int64]]:
    """Grid (column, row) of each point (n, 2), clamped into the grid."""
    idx = np.floor((q - origin) / cell).astype(np.int64)
    return np.clip(idx[:, 0], 0, shape[0] - 1), np.clip(idx[:, 1], 0, shape[1] - 1)


def _enumerate_boxes(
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
    owner = np.repeat(np.arange(len(counts), dtype=np.int64), counts)
    local = np.arange(int(counts.sum()), dtype=np.int64) - np.repeat(
        np.cumsum(counts) - counts, counts
    )
    width = np.repeat(nx, counts)
    cx = np.repeat(cx0, counts) + local % width
    cy = np.repeat(cy0, counts) + local // width
    return cy * columns + cx, owner


def _expand(
    begin: NDArray[np.int64], end: NDArray[np.int64], members: NDArray[np.int64]
) -> tuple[NDArray[np.int64], NDArray[np.int64]]:
    """Flatten CSR slices ``members[begin[i]:end[i]]`` into (i, member) pairs."""
    counts = end - begin
    which = np.repeat(np.arange(len(counts), dtype=np.int64), counts)
    local = np.arange(int(counts.sum()), dtype=np.int64) - np.repeat(
        np.cumsum(counts) - counts, counts
    )
    return which, members[np.repeat(begin, counts) + local]


def _barycentric(
    q: NDArray[np.float64], p0: NDArray[np.float64], inverse: NDArray[np.float64]
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """Barycentric (u, v) of points q (n, 2) in triangles with corner p0 (n, 2).

    They satisfy q = p0 + u·(p1 - p0) + v·(p2 - p0).
    """
    uv = np.einsum("nij,nj->ni", inverse, q - p0)
    return uv[:, 0], uv[:, 1]


def _clamp_to_triangle(
    q: NDArray[np.float64], tri: NDArray[np.float64], inverse: NDArray[np.float64]
) -> NDArray[np.float64]:
    """The nearest point (XY) of each triangle to each point; the point itself if inside.

    Algorithm:
        Inside (by barycentrics): the point. Outside: the nearest of the three edge
        projections (each clamped to its segment), which is exact for a triangle.
    """
    u, v = _barycentric(q, tri[:, 0, :2], inverse)
    inside = (u >= 0) & (v >= 0) & (u + v <= 1)
    out = q.copy()
    if (~inside).any():
        qo = q[~inside]
        corners = tri[~inside, :, :2]
        best = np.full(len(qo), np.inf)
        nearest = np.empty_like(qo)
        for i in range(3):  # three edges: a fixed, tiny loop over arrays
            a = corners[:, i]
            b = corners[:, (i + 1) % 3]
            ab = b - a
            length2 = np.maximum(np.einsum("ni,ni->n", ab, ab), 1e-300)
            t = np.einsum("ni,ni->n", qo - a, ab) / length2
            p = a + np.clip(t, 0.0, 1.0)[:, None] * ab
            d = np.einsum("ni,ni->n", p - qo, p - qo)
            better = d < best
            best[better] = d[better]
            nearest[better] = p[better]
        out[~inside] = nearest
    return out
