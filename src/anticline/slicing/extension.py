"""Extended anchors: continue an anchor across the part it shapes (ADR-0011).

Context:
    A curved layer is cut by evaluating its surface at every point of the part in
    the zone (ADR-0010 §5), so the anchor must exist over the zone's whole shadow
    on the bed. It often doesn't, for example:

    - a tilted part, whose shadow is wider than its top face (the owner's tilted
      orientation cube, 2026-12-05);
    - a notch, hole or recess in an anchor face (the same cube: its top face is
      L-shaped around a corner notch);
    - a part that reaches past its anchor.

    Only the true cut is ever printed; the extension only says where the layers run
    in those columns.

    The extension is a triangle mesh over the uncovered region, joined to the
    anchor's own triangles. A vertex's height is the anchor's **trend** plus its
    **detail**:

    - **Trend:** the anchor's best-fit plane, continued outwards and eased towards
      flat, the anchor's mean height (owner: fading to flat beside the anchor is
      fine). The easing is never faster than the toolhead's slope limit allows, so
      a tilted top continues as the same tilted plane near the part.
    - **Detail:** the anchor's difference from that plane. On the anchor's edge it
      is exact; across the region it is spread by a screened Laplace equation, so
      it stays local and fades out.

    Vertices on the anchor's edge therefore take the anchor's exact height. Both
    meshes are linear along that edge, so the join is seamless. Holes (every vertex
    on the rim) are filled linearly from the rim, which reproduces a flat or planar
    face exactly (owner: what's in a hole is cut by the same layers).

    The caller checks the extension's slope against the toolhead limit, like the
    anchor's own. A too-steep spot counts only if it also raises the layer
    noticeably (``EXTRA_HEIGHT_MM``). A pick grown up to the slope limit
    (``model.anchors.grow_region``) has a jagged edge, and the extension fills its
    notches with specks a few thousandths of a millimetre wide. Their slope can be
    anything, but the toolhead can't tell them from a surface at the limit (Benchy
    cabin roof on the A1 mini: 13.4 degrees, 0.002 mm of extra height; owner's
    regression test, 2026-12-27). The export gate (``sim.collision``) still
    measures every move of the finished toolpath.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final

# No stubs ship with this compiled module (see slicing.geometry).
import manifold3d  # type: ignore[import-not-found]
import numpy as np

# scipy ships without type stubs; only the sparse solver is used here.
import scipy.sparse  # type: ignore[import-untyped]
import scipy.sparse.linalg  # type: ignore[import-untyped]
from numpy.typing import NDArray

from anticline.slicing.geometry import Region
from anticline.slicing.surface import AnchorSurface

FADE_MM: Final = 10.0
"""Shortest distance over which the extension eases to flat, mm (longer when the
slope limit needs it)."""
EDGE_MM: Final = 1.0
"""Longest edge of the extension's outline before triangulating, mm."""
ON_EDGE_MM: Final = 1e-4
"""Extension vertices this close to the anchor take its height (they lie on its edge)."""
MIN_AREA_MM2: Final = 1e-6
"""Uncovered areas smaller than this need no extension."""
SLIVER_MM2: Final = 1e-3
"""Extension triangles smaller than this (seen from above) are triangulation slivers
along split edges; their slope is not meaningful and is not reported."""
EXTRA_HEIGHT_MM: Final = 0.05
"""A too-steep spot of the extension counts only if it raises the surface by more than
this over one that stays at the slope limit (``_extra_heights``), mm. Checked on grown
picks of real parts (2026-12-27): specks along a pick's edge add at most 0.04 mm, and
no slice with only those failed the gate's slope check on the A1 mini; steep patches
that did fail it add 0.16 mm and more."""
PROBE_MM: Final = tuple(0.05 * 1.5**k for k in range(16))
"""Distances up and down the slope at which ``_extra_heights`` looks, mm (to 22 mm)."""
SLOPE_SHARE: Final = 0.95
"""The easing to flat may use at most this share of the slope headroom below the limit."""
EDGE_CHUNK: Final = 1 << 20
"""(Vertex, edge) pairs measured at once when finding distances to the anchor."""


@dataclass(frozen=True, slots=True)
class Extension:
    """An anchor continued across a region, and what that took.

    Attributes:
        surface: The anchor plus the extension, as one height function.
        added_area_mm2: Area the extension covers (0 if the anchor covered it all).
        max_slope_deg: Steepest extension triangle, degrees (0 if none). Excluded are
            slivers and, given a slope limit, triangles above it that add no more
            than ``EXTRA_HEIGHT_MM``.
    """

    surface: AnchorSurface
    added_area_mm2: float
    max_slope_deg: float


def extend_anchor(
    anchor: AnchorSurface,
    outline: Region,
    shadow: Region,
    *,
    slope_limit_deg: float | None = None,
    fade_mm: float = FADE_MM,
    edge_mm: float = EDGE_MM,
) -> Extension:
    """Continue ``anchor`` across the part of ``shadow`` it doesn't cover (ADR-0011).

    Args:
        anchor: The anchor (exact heights).
        outline: The anchor's outline seen from above (``anchor_outline``).
        shadow: Where the layer surfaces must exist: the zone's shadow on the bed.
        slope_limit_deg: The toolhead's slope limit; the easing to flat stays within
            it (None: ease over ``fade_mm``).
        fade_mm: Shortest easing distance, mm.
        edge_mm: Split the uncovered region's outline into edges this long, mm.

    Returns:
        The extended surface, equal to ``anchor`` wherever the anchor exists.

    Algorithm:
        Uncovered = shadow minus the outline. Its outlines are split into short
        edges, with every anchor vertex lying on them added (so both meshes bend
        at the same points along the shared edge), and triangulated (manifold3d,
        edges kept). Heights are trend plus
        detail (module doc, ``_vertex_heights``). The triangles are added to the
        anchor's own in a new ``AnchorSurface``. Too-steep triangles that hardly
        raise it are then left out of the reported slope (``_extra_heights``).

    Complexity:
        One sparse solve in the free vertices, plus vertex-to-outline distances in
        chunks.
    """
    uncovered = Region(shadow.cross_section - outline.cross_section)
    if uncovered.area < MIN_AREA_MM2:
        return Extension(anchor, 0.0, 0.0)
    corners = np.unique(anchor.triangles[:, :, :2].reshape(-1, 2), axis=0)
    polygons = [_split_edges(p, edge_mm, corners) for p in uncovered.polygons()]
    points = np.concatenate(polygons)
    faces = np.asarray(manifold3d.triangulate(polygons), dtype=np.int64)
    if len(faces) == 0:
        return Extension(anchor, 0.0, 0.0)
    heights = _vertex_heights(anchor, outline, points, faces, slope_limit_deg, fade_mm)
    triangles = np.concatenate([points[faces], heights[faces][:, :, None]], axis=2)
    slopes = _slopes_deg(triangles)
    combined = AnchorSurface.from_triangles(np.concatenate([anchor.triangles, triangles]))
    if slope_limit_deg is not None:
        steep = np.flatnonzero(slopes > slope_limit_deg)  # NaN (slivers) compares False
        extra = _extra_heights(combined, triangles[steep], slope_limit_deg)
        slopes[steep[extra <= EXTRA_HEIGHT_MM]] = math.nan
    max_slope = float(np.nanmax(slopes)) if np.isfinite(slopes).any() else 0.0
    return Extension(combined, uncovered.area, max_slope)


def best_fit_plane(anchor: AnchorSurface) -> NDArray[np.float64]:
    """The anchor's area-weighted least-squares plane: (a, b, c) with z = a·x + b·y + c.

    Each triangle's three corners count by a third of its area seen from above.
    Corners, not centroids: a face of two triangles has only two centroids, which
    don't fix a plane. Coordinates are centred first, for a well-conditioned solve.
    A planar anchor gives its own plane exactly.
    """
    tri = anchor.triangles
    e1, e2 = tri[:, 1, :2] - tri[:, 0, :2], tri[:, 2, :2] - tri[:, 0, :2]
    weight = np.repeat(np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]) / 6.0, 3)
    corners = tri.reshape(-1, 3)
    origin = np.average(corners, axis=0, weights=weight)
    shifted = corners - origin
    design = np.column_stack([shifted[:, 0], shifted[:, 1], np.ones(len(corners))])
    root = np.sqrt(weight)[:, None]
    (a, b, c), *_ = np.linalg.lstsq(design * root, shifted[:, 2] * root[:, 0], rcond=None)
    return np.array([a, b, origin[2] + c - a * origin[0] - b * origin[1]])


def _vertex_heights(
    anchor: AnchorSurface,
    outline: Region,
    points: NDArray[np.float64],
    faces: NDArray[np.int64],
    slope_limit_deg: float | None,
    fade_mm: float,
) -> NDArray[np.float64]:
    """Heights for extension vertices (n, 2): trend plus detail (module doc).

    Algorithm:
        Plane P (``best_fit_plane``) and level L = P at the anchor's centroid.
        - Trend: L + (P - L) · exp(-d / fade), where d is the distance to the
          anchor's outline and fade >= max |P - L| / (tan(limit') - |grad P|).
          The easing then adds at most tan(limit') - |grad P| of slope
          (limit' = ``SLOPE_SHARE`` of the headroom).
        - Detail: D = T - P on the edge; elsewhere the screened Laplace solution
          (``_spread``), which fades D to 0.
        - Height = trend + detail; exactly T on the edge, where d = 0.
    """
    exact = anchor.z(points, snap_mm=ON_EDGE_MM)
    on_edge = np.isfinite(exact)
    plane = best_fit_plane(anchor)
    trend_plane = points @ plane[:2] + plane[2]
    centre = anchor.triangles.reshape(-1, 3).mean(axis=0)
    level = float(centre[:2] @ plane[:2] + plane[2])
    distance = _distance_to(points, outline)
    fade = _fade_length(trend_plane - level, plane, slope_limit_deg, fade_mm)
    trend = level + (trend_plane - level) * np.exp(-distance / fade)
    detail = np.where(on_edge, exact - trend_plane, np.nan)
    detail = _spread(detail, points, faces, fade_mm)
    heights: NDArray[np.float64] = np.where(on_edge, exact, trend + detail)
    return heights


def _fade_length(
    rise: NDArray[np.float64],
    plane: NDArray[np.float64],
    slope_limit_deg: float | None,
    fade_mm: float,
) -> float:
    """Easing distance that keeps the trend within the slope limit (see ``_vertex_heights``)."""
    if slope_limit_deg is None:
        return fade_mm
    headroom = math.tan(math.radians(slope_limit_deg)) - float(np.hypot(plane[0], plane[1]))
    if headroom <= 0.0:
        return math.inf  # the plane itself is at the limit: don't ease at all
    needed = float(np.abs(rise).max(initial=0.0)) / (SLOPE_SHARE * headroom)
    return max(fade_mm, needed)


def _distance_to(points: NDArray[np.float64], outline: Region) -> NDArray[np.float64]:
    """Distance from each point (n, 2) to the nearest edge of ``outline``, mm."""
    polygons = outline.polygons()
    result = np.full(len(points), np.inf)
    if not polygons:
        return result
    a = np.concatenate(polygons)
    b = np.concatenate([np.roll(p, -1, axis=0) for p in polygons])
    ab = b - a
    length2 = np.maximum(np.einsum("ki,ki->k", ab, ab), 1e-300)
    step = max(1, EDGE_CHUNK // max(len(a), 1))
    for start in range(0, len(points), step):  # chunks of whole arrays, not per point
        q = points[start : start + step]
        t = np.clip(np.einsum("nki,ki->nk", q[:, None, :] - a[None], ab) / length2, 0.0, 1.0)
        nearest = a[None] + t[..., None] * ab[None]
        result[start : start + step] = np.linalg.norm(nearest - q[:, None, :], axis=2).min(axis=1)
    return result


def _spread(
    values: NDArray[np.float64],
    points: NDArray[np.float64],
    faces: NDArray[np.int64],
    fade_mm: float,
) -> NDArray[np.float64]:
    """Fill the NaN entries of ``values`` (n,) from the known ones, fading to 0.

    Algorithm:
        For each unknown vertex i on the triangulation's edges:
        sum_j w_ij (u_i - u_j) + s_i u_i = 0, with w_ij = 1 / |edge ij| and
        s_i = (sum_j w_ij) · (l_i / fade)^2, where l_i is the vertex's mean edge
        length. Known neighbours move to the right-hand side. Positive weights give
        a maximum principle: unknowns stay between 0 and the known values' range.
        The screening term also makes pieces with no known vertex solvable (they
        come out 0).
    """
    known = np.isfinite(values)
    free = np.flatnonzero(~known)
    result = values.copy()
    if len(free) == 0:
        return result
    if not known.any():
        result[:] = 0.0
        return result
    edges = np.unique(
        np.sort(np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]), axis=1),
        axis=0,
    )
    length = np.linalg.norm(points[edges[:, 0]] - points[edges[:, 1]], axis=1)
    keep = length > 1e-12
    edges, length = edges[keep], length[keep]
    weight = 1.0 / length
    n = len(points)
    ends = edges.ravel()
    degree = np.bincount(ends, weights=np.repeat(weight, 2), minlength=n)
    count = np.maximum(np.bincount(ends, minlength=n), 1)
    mean_length = np.bincount(ends, weights=np.repeat(length, 2), minlength=n) / count
    screen = degree * (mean_length / fade_mm) ** 2
    index = np.full(n, -1, dtype=np.int64)
    index[free] = np.arange(len(free))
    rows: list[NDArray[np.int64]] = [np.arange(len(free))]
    cols: list[NDArray[np.int64]] = [np.arange(len(free))]
    vals: list[NDArray[np.float64]] = [degree[free] + screen[free] + 1e-12]
    rhs = np.zeros(len(free))
    for a, b in ((edges[:, 0], edges[:, 1]), (edges[:, 1], edges[:, 0])):
        on_free = index[a] >= 0
        a, b, w = a[on_free], b[on_free], weight[on_free]
        both = index[b] >= 0
        rows.append(index[a[both]])
        cols.append(index[b[both]])
        vals.append(-w[both])
        np.add.at(rhs, index[a[~both]], w[~both] * values[b[~both]])
    matrix = scipy.sparse.csr_matrix(
        (np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
        shape=(len(free), len(free)),
    )
    result[free] = scipy.sparse.linalg.spsolve(matrix, rhs)
    return result


def _split_edges(
    polygon: NDArray[np.float64], edge_mm: float, corners: NDArray[np.float64]
) -> NDArray[np.float64]:
    """The closed polygon (k, 2) with its edges split, keeping it seamless with the anchor.

    Args:
        polygon: The outline, float64 (k, 2), first point not repeated.
        edge_mm: Split every edge into pieces of at most this length, mm.
        corners: The anchor's vertices seen from above, float64 (c, 2). Those that
            lie on an edge (within ``ON_EDGE_MM``) are added as split points.
            The anchor's height bends only at its vertices, and the extension's
            only at its own, so this makes them agree all along the shared edge.

    Returns:
        float64 (m, 2), the original vertices and all split points, in order.
    """
    start = polygon
    end = np.roll(polygon, -1, axis=0)
    span = end - start
    length = np.linalg.norm(span, axis=1)
    pieces = np.maximum(1, np.ceil(length / edge_mm)).astype(np.int64)
    edge = np.repeat(np.arange(len(polygon)), pieces)
    t = (np.arange(int(pieces.sum())) - np.repeat(np.cumsum(pieces) - pieces, pieces)) / pieces[
        edge
    ]
    extra_edge, extra_t = _corners_on_edges(start, span, length, corners)
    edge = np.concatenate([edge, extra_edge])
    t = np.concatenate([t, extra_t])
    order = np.lexsort((t, edge))
    edge, t = edge[order], t[order]
    keep = np.ones(len(t), dtype=bool)
    keep[1:] = (edge[1:] != edge[:-1]) | (t[1:] - t[:-1] > 1e-12)
    edge, t = edge[keep], t[keep]
    split: NDArray[np.float64] = start[edge] + t[:, None] * span[edge]
    return split


def _corners_on_edges(
    start: NDArray[np.float64],
    span: NDArray[np.float64],
    length: NDArray[np.float64],
    corners: NDArray[np.float64],
) -> tuple[NDArray[np.int64], NDArray[np.float64]]:
    """(edge index, position 0..1) of every corner lying strictly inside an edge.

    Done in chunks of whole arrays (corners × edges), not per corner.
    """
    found_edge: list[NDArray[np.int64]] = [np.empty(0, dtype=np.int64)]
    found_t: list[NDArray[np.float64]] = [np.empty(0)]
    length2 = np.maximum(length**2, 1e-300)
    step = max(1, EDGE_CHUNK // max(len(start), 1))
    for first in range(0, len(corners), step):
        q = corners[first : first + step]
        rel = q[:, None, :] - start[None]
        t = np.einsum("cki,ki->ck", rel, span) / length2
        off = np.abs(rel[..., 0] * span[None, :, 1] - rel[..., 1] * span[None, :, 0]) / np.maximum(
            length, 1e-300
        )
        inside = (off < ON_EDGE_MM) & (t > 1e-9) & (t < 1.0 - 1e-9)
        corner, edge = np.nonzero(inside)
        found_edge.append(edge.astype(np.int64))
        found_t.append(t[corner, edge])
    return np.concatenate(found_edge), np.concatenate(found_t)


def _slopes_deg(triangles: NDArray[np.float64]) -> NDArray[np.float64]:
    """Slope of each triangle (m, 3, 3) against the bed, degrees; NaN for slivers.

    Slivers (``SLIVER_MM2``) come from nearly collinear points along split edges;
    a hair of height difference over a hair of width reads as nearly vertical
    there, but no layer point can land inside one.
    """
    normal = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    length = np.linalg.norm(normal, axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        nz = np.abs(normal[:, 2]) / length
    slopes: NDArray[np.float64] = np.degrees(np.arccos(np.clip(nz, 0.0, 1.0)))
    slopes[np.abs(normal[:, 2]) / 2.0 < SLIVER_MM2] = math.nan
    return slopes


def _extra_heights(
    surface: AnchorSurface, triangles: NDArray[np.float64], slope_limit_deg: float
) -> NDArray[np.float64]:
    """How far too-steep triangles raise a surface above one at the slope limit, mm.

    Context:
        The toolhead clears a surface that never rises faster than the limit. Where
        it does rise faster, what matters is by how much height, not the angle: that
        is how deep a toolhead shaped exactly to the limit would dig in there.

    Args:
        surface: The whole surface (anchor and extension), so neighbouring steep
            triangles add up.
        triangles: The too-steep triangles, float64 (k, 3, 3), mm; none vertical.
        slope_limit_deg: The toolhead's slope limit, degrees.

    Returns:
        float64 (k,), each >= 0.

    Algorithm:
        With L = tan(limit), the extra height between a low point p and a high point
        q is z(q) - z(p) - L·|q - p|. Each triangle takes the larger of two values:
        - its own: the longest chord along its uphill direction u (twice the area
          over the width across u) times its gradient beyond L;
        - through its centroid c, along u: the largest of z(c + a·u) - z(c) - L·a
          plus the largest of z(c) - z(c - b·u) - L·b, over a and b in ``PROBE_MM``
          (0 included; points off the surface are ignored). The distances grow by
          half each time, so an even patch reads at least two thirds of its value.

    Complexity:
        2 · len(``PROBE_MM``) surface lookups of k points.
    """
    if len(triangles) == 0:
        return np.zeros(0)
    normal = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    gradient = -normal[:, :2] / normal[:, 2:3]
    steepness = np.linalg.norm(gradient, axis=1)
    uphill = gradient / steepness[:, None]
    limit = math.tan(math.radians(slope_limit_deg))
    side = np.column_stack([-uphill[:, 1], uphill[:, 0]])
    across = np.ptp(np.einsum("tki,ti->tk", triangles[:, :, :2], side), axis=1)
    own = np.abs(normal[:, 2]) / across * (steepness - limit)
    centre = triangles.mean(axis=1)
    above, below = np.zeros(len(triangles)), np.zeros(len(triangles))
    for reach in PROBE_MM:
        up = surface.z(centre[:, :2] + reach * uphill) - centre[:, 2] - limit * reach
        down = centre[:, 2] - surface.z(centre[:, :2] - reach * uphill) - limit * reach
        above, below = np.fmax(above, up), np.fmax(below, down)  # fmax skips NaN
    extra: NDArray[np.float64] = np.maximum(own, above + below)
    return extra
