"""Anchors: the surfaces the non-planar layer field will follow (S12).

Context:
    PLAN S12 (approach agreed with the owner, 2026-12-05). An **anchor** is either

    - a whole body with ``Role.ANCHOR``: an imported open surface such as
      ``angled_surface`` or ``wave_surface`` (they get that role on import), or a
      body switched to it with the Role dropdown; or
    - **faces of a part** marked with the "Anchor face" tool, such as the roof
      face of the roof test piece. These stay attached to the part
      (``Body.anchor_faces`` for CAD faces, ``Body.anchor_triangles`` for the
      region picked on an STL: grown across gentle edges, ``grow_region``), so they
      move, rotate and scale with it.

    This module edits those markings and measures anchors for the info card: the
    area and the steepest slope, compared with the toolhead's slope limit (S6) as
    an early taste of the S13 validation. Nothing here changes slicing yet; the
    blended field (S15) is where anchors start shaping layers.
"""

from __future__ import annotations

import dataclasses
import math
import weakref
from collections import OrderedDict
from dataclasses import dataclass
from typing import Final

import numpy as np
from numpy.typing import NDArray

from anticline.model.body import NO_FACE, AnchorBeforeMode, AnchorMode, Body, Role
from anticline.model.placement import face_region


def set_role(body: Body, role: Role) -> Body:
    """The body with another role (Part, Anchor, ...); anchor faces are kept."""
    return dataclasses.replace(body, role=role)


def set_anchor_mode(body: Body, mode: AnchorMode) -> Body:
    """The body with another anchor mode: what its layers do above the anchor (S16)."""
    return dataclasses.replace(body, anchor_mode=mode)


def set_anchor_before_mode(body: Body, mode: AnchorBeforeMode) -> Body:
    """The body with another before-anchor mode: what its layers do below the anchor."""
    return dataclasses.replace(body, anchor_before_mode=mode)


def set_modifier_infill(body: Body, density_pct: float | None, pattern: str | None) -> Body:
    """The body with modifier infill overrides (S19); None keeps the plate's setting."""
    return dataclasses.replace(body, infill_density_pct=density_pct, infill_pattern=pattern)


def set_modifier_walls(body: Body, wall_loops: int | None) -> Body:
    """The body with a modifier wall count (S19); None keeps the plate's setting."""
    return dataclasses.replace(body, wall_loops=wall_loops)


NEIGHBOUR_DEG: Final = 10.0
"""Region growing: most a triangle's normal may turn from the neighbour it joins
through, degrees. Stops at real edges (walls meet a top at tens of degrees) while
crossing the creases of a coarsely faceted surface: the Benchy's twisted gunwale
top is long sliver triangles meeting at up to about 6.5 degrees, and its fillet
facets turn 3 to 10 degrees each. The slope limit, not this step, bounds how far a
pick climbs (owner, 2026-12-21); on the Benchy any step from 8 to 20 degrees gives
the same picks."""

FALLBACK_SLOPE_DEG: Final = 30.0
"""Slope limit for grown picks when the printer's limit isn't measured, degrees."""


def selection_slope_limit_deg(
    expand: bool, user_limit_deg: float | None, printer_limit_deg: float | None
) -> float | None:
    """The steepest slope a grown pick may reach, or None for the exact flat region.

    Args:
        expand: The "Expand anchor selections on meshes" preference.
        user_limit_deg: The user's slope limit, degrees; None (or <= 0) for the
            printer's limit.
        printer_limit_deg: The printer's layer-slope limit (S6), degrees, or None
            if not measured (then ``FALLBACK_SLOPE_DEG``).

    Returns:
        None when ``expand`` is off; otherwise the printer's limit, lowered to the
        user's limit if that is smaller. The user's value only ever *lowers* the
        limit (owner, 2026-12-20): a pick never grows onto a slope the printer
        can't follow.
    """
    if not expand:
        return None
    printer = FALLBACK_SLOPE_DEG if printer_limit_deg is None else printer_limit_deg
    if user_limit_deg is None or not user_limit_deg > 0.0:
        return printer
    return min(user_limit_deg, printer)


ADJACENCY_CACHE_SIZE: Final = 8
"""How many meshes keep their triangle adjacency (a few MB each for dense meshes)."""


@dataclass(frozen=True, slots=True)
class TriangleAdjacency:
    """Which triangles share an edge, in CSR form.

    Attributes:
        indptr: int64 (m + 1,); the neighbours of triangle t are
            ``indices[indptr[t]:indptr[t + 1]]``.
        indices: int64 (k,), neighbour triangle indices.
    """

    indptr: NDArray[np.int64]
    indices: NDArray[np.int64]


# id(faces array) -> (weak reference to that array, its adjacency). The faces array,
# not the mesh, is the key: TriMesh has slots and no weakref, but numpy arrays do,
# and a frozen mesh never swaps its faces. The weak reference makes a reused id safe.
_ADJACENCY_CACHE: OrderedDict[int, tuple[weakref.ref[NDArray[np.int32]], TriangleAdjacency]] = (
    OrderedDict()
)


def triangle_adjacency(faces: NDArray[np.int32]) -> TriangleAdjacency:
    """Edge adjacency of a triangle mesh (two triangles are neighbours if they share an edge).

    Args:
        faces: int32 (m, 3) vertex indices per triangle.

    Returns:
        The adjacency; symmetric, without self-loops. Cached per faces array
        (``ADJACENCY_CACHE_SIZE`` most recent), so repeated clicks and hovers on
        the same mesh don't rebuild it.

    Algorithm:
        Every triangle contributes its three edges as sorted vertex pairs, encoded
        as one int64 key. Sorting the keys puts the triangles sharing an edge next
        to each other; consecutive equal keys become neighbour pairs. A
        non-manifold edge (three or more triangles) links them in a chain, which
        keeps them connected. The pairs, both ways round, are sorted by source
        into CSR arrays.

    Invariants:
        t in neighbours(u) iff u in neighbours(t); t never neighbours itself.

    Complexity:
        O(m log m) time, O(m) memory; vectorized.
    """
    key = id(faces)
    cached = _ADJACENCY_CACHE.get(key)
    if cached is not None and cached[0]() is faces:
        _ADJACENCY_CACHE.move_to_end(key)
        return cached[1]
    adjacency = _build_adjacency(faces)
    _ADJACENCY_CACHE[key] = (weakref.ref(faces), adjacency)
    _ADJACENCY_CACHE.move_to_end(key)
    while len(_ADJACENCY_CACHE) > ADJACENCY_CACHE_SIZE:
        _ADJACENCY_CACHE.popitem(last=False)
    return adjacency


def _build_adjacency(faces: NDArray[np.int32]) -> TriangleAdjacency:
    """``triangle_adjacency`` without the cache."""
    m = len(faces)
    f = faces.astype(np.int64, copy=False)
    edges = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    edges.sort(axis=1)
    owner = np.tile(np.arange(m, dtype=np.int64), 3)
    count = int(f.max()) + 1 if m else 1
    keys = edges[:, 0] * count + edges[:, 1]
    order = np.argsort(keys, kind="stable")
    keys, owner = keys[order], owner[order]
    same = keys[1:] == keys[:-1]
    a, b = owner[:-1][same], owner[1:][same]
    keep = a != b  # a degenerate triangle can list one edge twice
    a, b = a[keep], b[keep]
    src = np.concatenate([a, b])
    dst = np.concatenate([b, a])
    by_src = np.argsort(src, kind="stable")
    indptr = np.zeros(m + 1, dtype=np.int64)
    np.cumsum(np.bincount(src, minlength=m), out=indptr[1:])
    return TriangleAdjacency(indptr=indptr, indices=dst[by_src])


def world_unit_normals(body: Body) -> NDArray[np.float64]:
    """Unit normal of every triangle as placed, float64 (m, 3); zero for degenerate ones.

    Context:
        Normals use the inverse-transpose of the placement's linear part, so they
        stay correct under non-uniform scale.

    Complexity:
        O(m), vectorized.
    """
    v = body.mesh.vertices
    tri = v[body.mesh.faces]
    local = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    linear = body.transform.matrix[:3, :3]
    # Row-vector form of inv(linear).T @ n. Under a mirror every normal flips
    # alike; region growing compares normals only with each other, so that's fine.
    world = local @ np.linalg.inv(linear)
    length = np.linalg.norm(world, axis=1)
    unit: NDArray[np.float64] = np.divide(
        world, length[:, None], out=np.zeros_like(world), where=length[:, None] > 1e-300
    )
    return unit


def grow_region(
    body: Body,
    triangle: int,
    *,
    neighbour_deg: float = NEIGHBOUR_DEG,
    max_slope_deg: float,
) -> NDArray[np.bool_]:
    """Triangles reached from ``triangle`` across gently turning shared edges, up to a slope.

    Context:
        Owner request (2026-12-20): on a dense STL, the triangles of a surface that
        is flat in practice are not exactly coplanar, so the exact-plane pick
        (``face_region``) catches strange triangles or half a face. Growing the
        region across shared edges follows the surface instead, also round gentle
        curves. Growth stops where the surface gets steeper than ``max_slope_deg``
        measured from the bed plane (owner, 2026-12-21; first built as a spread
        from the clicked triangle, which let a pick on a tilted triangle reach past
        the printer's limit). So a click on a face that rises past the limit still
        picks the part the printer can follow, and a rounded edge doesn't leak
        down a side wall. Used for meshes without B-rep face ids only.

    Args:
        body: The body (its placement orients the normals).
        triangle: Index of the clicked triangle, the seed.
        neighbour_deg: Most a joining triangle's normal may differ from the
            neighbour it joins through, degrees.
        max_slope_deg: Steepest triangle the region may include, degrees from the
            bed plane, as ``triangle_slopes`` measures it (the slope the info card
            checks against the printer's limit).

    Returns:
        bool (m,): the region; always contains ``triangle``. If the clicked
        triangle is itself steeper than ``max_slope_deg``, nothing grows from it
        and the result is its exact flat region (``face_region``, or the seed
        alone if it has no area): the click still
        marks something, and the card shows it as too steep.

    Raises:
        IndexError: If ``triangle`` is out of range.

    Algorithm:
        Breadth-first flood over the edge adjacency (``triangle_adjacency``). A
        triangle u joins through a region neighbour t if angle(n_u, n_t) <=
        ``neighbour_deg`` and slope(u) <= ``max_slope_deg``. Each step handles the
        whole frontier at once with numpy gathers.

    Invariants:
        The result is the connected component of the seed in the graph whose
        edges pass both tests, so it doesn't depend on visiting order, and
        lowering either angle never grows it. No triangle but a too-steep seed
        is steeper than ``max_slope_deg``. Degenerate (zero-area) triangles have
        no normal and never join.

    Complexity:
        O(m log m) for the first call on a mesh (adjacency), then O(region + its
        boundary) per call, with one numpy round per BFS ring.
    """
    faces = body.mesh.faces
    m = len(faces)
    if not 0 <= triangle < m:
        raise IndexError(f"triangle {triangle} is out of range (0..{m - 1})")
    # Per triangle: may it be in the region at all? NaN (degenerate) compares False.
    allowed = triangle_slopes(body) <= max_slope_deg
    if not allowed[triangle]:
        steep: NDArray[np.bool_] = face_region(body, triangle) | (np.arange(m) == triangle)
        return steep
    adjacency = triangle_adjacency(faces)
    normals = world_unit_normals(body)
    cos_step = math.cos(math.radians(neighbour_deg))
    region = np.zeros(m, dtype=np.bool_)
    region[triangle] = True
    frontier = np.array([triangle], dtype=np.int64)
    indptr, indices = adjacency.indptr, adjacency.indices
    while frontier.size:
        starts, stops = indptr[frontier], indptr[frontier + 1]
        counts = stops - starts
        total = int(counts.sum())
        if total == 0:
            break
        # Gather every neighbour of every frontier triangle in one go.
        offsets = np.repeat(starts - np.cumsum(counts) + counts, counts)
        nbr = indices[offsets + np.arange(total)]
        src = np.repeat(frontier, counts)
        fresh = ~region[nbr] & allowed[nbr]
        nbr, src = nbr[fresh], src[fresh]
        smooth = np.einsum("ij,ij->i", normals[nbr], normals[src]) >= cos_step
        frontier = np.unique(nbr[smooth])
        region[frontier] = True
    return region


def anchor_region(
    body: Body, triangle: int, *, max_slope_deg: float | None = None
) -> NDArray[np.bool_]:
    """The triangles a click on ``triangle`` toggles with the anchor-face tool.

    Args:
        body: The body under the pointer.
        triangle: Index of the clicked (or hovered) triangle.
        max_slope_deg: Steepest slope a grown region may include, degrees; None
            turns growing off (the user preference) and picks the exact flat region.

    Returns:
        bool (m,): the whole B-rep face when the mesh has face ids (STEP); else the
        grown region (``grow_region``) or, with ``max_slope_deg`` None, the flat
        region around the triangle (``face_region``, as Lay flat picks it).

    Raises:
        IndexError: If ``triangle`` is out of range.
    """
    if not 0 <= triangle < len(body.mesh.faces):
        raise IndexError(f"triangle {triangle} is out of range")
    if max_slope_deg is None or int(body.face_ids[triangle]) != NO_FACE:
        return face_region(body, triangle)
    return grow_region(body, triangle, max_slope_deg=max_slope_deg)


def toggle_anchor_region(body: Body, region: NDArray[np.bool_]) -> Body:
    """Add ``region``'s triangles to the anchors, or remove them if all already are.

    Args:
        body: The body.
        region: bool (m,), triangles to toggle (from ``anchor_region``). On a mesh
            with B-rep face ids, the faces it touches are toggled as whole faces.

    Returns:
        The updated body.
    """
    ids = np.unique(body.face_ids[region])
    if ids.size and int(ids[0]) != NO_FACE:
        faces = set(body.anchor_faces)
        faces.symmetric_difference_update(int(i) for i in ids if int(i) != NO_FACE)
        return dataclasses.replace(body, anchor_faces=frozenset(faces))
    picked = {int(i) for i in np.flatnonzero(region)}
    current = set(body.anchor_triangles)
    updated = current - picked if picked <= current else current | picked
    return dataclasses.replace(body, anchor_triangles=frozenset(updated))


def toggle_anchor_face(body: Body, triangle: int, *, max_slope_deg: float | None = None) -> Body:
    """Mark the face under ``triangle`` as an anchor, or unmark it if it already is.

    Args:
        body: The body that was clicked.
        triangle: Index of the clicked triangle (from viewport picking).
        max_slope_deg: For meshes without B-rep face ids: grow the region up to
            this slope (``grow_region``); None picks the exact flat region.

    Returns:
        The body with the face added to or removed from its anchors: the whole
        B-rep face when the mesh has face ids (STEP), otherwise the grown or
        flat region around the triangle (STL).

    Raises:
        IndexError: If ``triangle`` is out of range.
    """
    return toggle_anchor_region(body, anchor_region(body, triangle, max_slope_deg=max_slope_deg))


@dataclass(frozen=True, slots=True)
class AnchorStats:
    """What an anchor looks like, for the info card.

    Attributes:
        area_mm2: Anchor area as placed, mm².
        max_slope_deg: Steepest anchor triangle against the bed plane, degrees.
        steep_area_mm2: Area steeper than the slope limit, mm² (0 if none).
        limit_deg: The slope limit compared against, degrees (None if unknown).
    """

    area_mm2: float
    max_slope_deg: float
    steep_area_mm2: float
    limit_deg: float | None


def triangle_slopes(body: Body) -> NDArray[np.float64]:
    """Slope of every triangle as placed, degrees (m,): 0 flat, 90 vertical, up to 180.

    Context:
        S13 (owner, 2026-12-05): an anchor that folds back over itself (an
        overhang) can't be printed on a 3-axis machine, so it must **fail the
        angle check** rather than be a separate kind of error. Slopes are
        therefore *signed* by the side the surface faces: a triangle facing the
        surface's "up" side has slope arccos(n_z) in 0..90°; one facing the other
        way (a fold) gets more than 90°, which no slope limit allows.

        Which side is "up": for a body with ``Role.ANCHOR`` (an open imported
        surface, whose normals may point either way), the side most of its area
        faces (area-weighted sign of n_z); for anchor faces of a solid part, the
        outward normal (a top face faces up). Zero-area triangles get NaN.

    Returns:
        float64 (m,), degrees.
    """
    v = body.world_vertices()
    tri = v[body.mesh.faces]
    normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    double_area = np.linalg.norm(normals, axis=1)
    nz = np.divide(
        normals[:, 2], double_area, out=np.full(len(tri), np.nan), where=double_area > 1e-12
    )
    if body.role is Role.ANCHOR:
        flip = -1.0 if float(np.nansum(normals[:, 2])) < 0.0 else 1.0
        nz = nz * flip
    slopes: NDArray[np.float64] = np.degrees(np.arccos(np.clip(nz, -1.0, 1.0)))
    return slopes


def steep_anchor_mask(body: Body, limit_deg: float | None) -> NDArray[np.bool_]:
    """Per triangle (m,): True where an anchor is steeper than ``limit_deg`` or folds.

    With no measured limit, only folds (over 90°) are marked. Drawn in salmon.
    """
    anchors = body.anchor_mask()
    if not anchors.any():
        return anchors
    slopes = triangle_slopes(body)
    limit = 90.0 if limit_deg is None else limit_deg
    bad: NDArray[np.bool_] = anchors & (slopes > limit)
    return bad


def anchor_stats(body: Body, limit_deg: float | None) -> AnchorStats | None:
    """Area and slope of the body's anchor triangles as placed, or None if it has none.

    Args:
        body: The body.
        limit_deg: The toolhead slope limit (``ClearanceCone.max_layer_slope_deg``),
            or None when the relief angle isn't measured.

    Algorithm:
        Signed triangle slopes (``triangle_slopes``): folds count as steeper than
        90°. Degenerate (zero-area) triangles are ignored.
    """
    mask = body.anchor_mask()
    if not mask.any():
        return None
    v = body.world_vertices()
    tri = v[body.mesh.faces[mask]]
    double_area = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
    slopes = triangle_slopes(body)[mask]
    keep = (double_area > 1e-12) & np.isfinite(slopes)
    if not keep.any():
        return AnchorStats(0.0, 0.0, 0.0, limit_deg)
    area = double_area[keep] / 2.0
    slope = slopes[keep]
    limit = 90.0 if limit_deg is None else limit_deg
    steep = float(area[slope > limit].sum())
    return AnchorStats(float(area.sum()), float(slope.max()), steep, limit_deg)


def anchor_card_lines(stats: AnchorStats) -> list[str]:
    """Info-card lines for an anchor (plain text; the viewport font is limited)."""
    folds = stats.max_slope_deg > 90.0
    steepest = "folds back (overhang)" if folds else f"steepest {stats.max_slope_deg:.1f} deg"
    lines = [f"Anchor: {stats.area_mm2:,.1f} mm2, {steepest}"]
    if stats.steep_area_mm2 > 0:
        share = 100.0 * stats.steep_area_mm2 / max(stats.area_mm2, 1e-12)
        limit = "90 deg (folds)" if stats.limit_deg is None else f"{stats.limit_deg:g} deg limit"
        lines.append(f"Too steep: {share:.0f}% over the {limit} (salmon)")
    elif stats.limit_deg is None:
        lines.append("Toolhead slope limit not measured")
    else:
        lines.append(f"Within the {stats.limit_deg:g} deg slope limit")
    return lines
