"""Support as a 3D solid, built before the layer field cuts the part (ADR-0019).

Context:
    ADR-0019 (accepted 2026-12-12): supports are generated as 3D bodies before
    slicing and cut by the **same** layer field as the part, so any support works
    with non-planar layers ("the layer field everywhere", owner). The planner cuts
    the solid from this module with the part's own layers (``planner``), then
    ``supports.layers_from_cuts`` turns the cuts into ``SupportLayer`` s for the
    existing printer (walls, grid, interface).

    The spike (docs/research/supports-in-field-spike.md) showed the support then
    stops exactly the chosen number of layers below the part in every column, at
    little cost.

    This first version builds **grid** support only, and only from the bed
    (ADR-0015 decision 3): a piece of support that would stand on the part is
    dropped and its footprint reported.

Invariants:
    - The solid never overlaps the part (the part is subtracted exactly; the XY
      distance is applied per layer in 2D, where it is cheap).
    - Every kept piece reaches the bed (its lowest point is at z = 0).
    - Each piece lies under a downward face of the part steeper than the
      threshold, so inside the part's shadow, where the part's layer field exists.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

import numpy as np
from numpy.typing import NDArray

from anticline.slicing.geometry import Region, Solid
from anticline.slicing.paths import scanline_fill

ON_BED_MM: Final = 1e-3
"""A face or piece whose lowest point is this close to z = 0 is on the bed, mm."""
MIN_FACE_MM2: Final = 1e-6
"""Overhang triangles with a smaller projected area are skipped, mm2."""
MIN_PIECE_MM3: Final = 1e-6
"""Support pieces smaller than this are dropped as numerical slivers, mm3."""


@dataclass(frozen=True, slots=True)
class SupportSolid:
    """Bed-only support under one part.

    Attributes:
        solid: The support volume, mm (may be empty).
        blocked_mm2: Footprint of support that would stand on the part instead of
            the bed, so it was dropped (bed-only, ADR-0015), mm2.
    """

    solid: Solid
    blocked_mm2: float = 0.0


def overhang_triangles(part: Solid, threshold_deg: float) -> NDArray[np.float64]:
    """The part's downward faces that need support, as triangles in world mm.

    Args:
        part: The part, in machine coordinates.
        threshold_deg: The steepest overhang from horizontal that prints without
            support (``support_threshold_angle_deg``). A face shallower than this
            needs support; 0 supports nothing, 90 every downward face.

    Returns:
        float64 (k, 3, 3): k triangles, three corners each, x/y/z in mm. Faces on
        the bed and faces with no projected area are left out.

    Algorithm:
        A downward face at angle a from horizontal has a normal with
        n_z = -cos(a); it needs support when a < threshold, that is when
        -n_z > cos(threshold).
    """
    angle = min(max(threshold_deg, 0.0), 90.0)
    if angle <= 0.0 or part.is_empty:
        return np.zeros((0, 3, 3))
    tris = part.triangles()
    if len(tris) == 0:
        return np.zeros((0, 3, 3))
    normal = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    length = np.linalg.norm(normal, axis=1)
    ok = length > 0.0
    nz = np.zeros(len(tris))
    nz[ok] = normal[ok, 2] / length[ok]
    projected = 0.5 * np.abs(normal[:, 2])
    steep_enough = -nz > math.cos(math.radians(angle)) - 1e-12
    off_bed = tris[:, :, 2].max(axis=1) > ON_BED_MM
    keep = ok & steep_enough & off_bed & (projected > MIN_FACE_MM2)
    result: NDArray[np.float64] = tris[keep]
    return result


def grid_support_solid(part: Solid, threshold_deg: float) -> SupportSolid:
    """Bed-only grid support under ``part``: columns from the bed to each overhang.

    Args:
        part: The part, in machine coordinates.
        threshold_deg: See ``overhang_triangles``.

    Returns:
        The support solid and the footprint of support dropped because it would
        stand on the part.

    Algorithm:
        For each overhang triangle, the prism between it and its projection on
        the bed (the convex hull of the six points). The prisms are united, the
        part is subtracted, and the result split into pieces. A piece whose
        lowest point is on the bed is kept; a piece standing on the part is
        dropped and its footprint added to ``blocked_mm2``.

    Complexity:
        One hull per overhang triangle plus one batched union and one difference
        (manifold3d). Fine for coupons; very finely meshed undersides may need
        merging coplanar faces first (ADR-0019, open question on cost).
    """
    tris = overhang_triangles(part, threshold_deg)
    if len(tris) == 0:
        return SupportSolid(Solid.union([]))
    return _on_bed(Solid.prisms_to_bed(tris).minus(part))


def fin_lines(
    overhang: Region,
    supported: Region,
    *,
    spacing_mm: float,
    width_mm: float,
    fall_angle: Callable[[Region], float | None] | None = None,
) -> list[NDArray[np.float64]]:
    """Fin centre lines under an overhang (ADR-0018, fin supports v1).

    Args:
        overhang: The overhang's shadow on the bed, mm2.
        supported: Where the part stands under the overhang's level (waves grow
            from its edge), mm2.
        spacing_mm: Greatest distance between neighbouring fins, mm (about twice
            the wave reach minus a margin; the spike measured a 5.1 mm reach).
        width_mm: Fin thickness, mm.
        fall_angle: For an island, the direction its underside falls in,
            radians from +X, or None when it is flat; sloped islands get fins
            along the fall line (owner, 2026-12-12: fins crosswise on a 30°
            slope let the underside sag; they should run lengthwise).

    Returns:
        Segments, float64 (2, 2) each, mm.

    Algorithm:
        The spike's best layout (parallel fins, the outermost on the free edge):
        for X- and Y-parallel fins, n = ceil((extent - width) / spacing) + 1
        lines spread evenly across the overhang's extent, so the outer fins sit
        on its edges and meet the corners; each is clipped to the overhang. A
        fin wholly within reach of the supported part is dropped (the waves
        get there from the part). The direction with less fin length wins.
    """
    if overhang.is_empty:
        return []
    reach = supported.offset(spacing_mm / 2.0) if not supported.is_empty else Region.empty()
    # Each island separately: spread across the whole plate, the outer fins would
    # miss each part's own free edges (found on the 13-part coupon plate).
    lines: list[NDArray[np.float64]] = []
    for island in overhang.islands():
        best: list[NDArray[np.float64]] = []
        best_length = math.inf
        fall = fall_angle(island) if fall_angle is not None else None
        angles = (fall,) if fall is not None else (0.0, math.pi / 2.0)
        for angle in angles:
            candidates = _even_lines(island, spacing_mm, width_mm, angle)
            kept = [s for s in candidates if not (len(reach.polygons()) and _inside(reach, s))]
            length = float(sum(np.linalg.norm(s[1] - s[0]) for s in kept))
            if kept and length < best_length:
                best, best_length = kept, length
        lines.extend(best)
    return lines


def _even_lines(
    region: Region, spacing_mm: float, width_mm: float, angle: float
) -> list[NDArray[np.float64]]:
    """Lines at ``angle`` spread evenly across ``region``'s extent, the outer ones on its edges."""
    across = np.array([-math.sin(angle), math.cos(angle)])
    points = np.concatenate(region.polygons())
    proj = points @ across
    lo, hi = float(proj.min()) + width_mm / 2.0, float(proj.max()) - width_mm / 2.0
    if hi <= lo:
        offsets = [(lo + hi) / 2.0]
    else:
        n = math.ceil((hi - lo) / spacing_mm - 1e-9) + 1
        offsets = [lo + (hi - lo) * k / (n - 1) for k in range(n)]
    lines: list[NDArray[np.float64]] = []
    for offset in offsets:
        # One scan line at exactly this offset: scanline_fill puts lines at
        # multiples of its spacing, so shift the region and shift back.
        shift = across * offset
        moved = Region.from_polygons([p - shift for p in region.polygons()])
        lines.extend(
            np.asarray(seg, dtype=np.float64) + shift for seg in scanline_fill(moved, 1e6, angle)
        )
    return lines


def _inside(region: Region, segment: NDArray[np.float64]) -> bool:
    """True if ``segment`` lies within ``region`` (sampled every 0.5 mm)."""
    count = max(int(np.linalg.norm(segment[1] - segment[0]) / 0.5), 1) + 1
    t = np.linspace(0.0, 1.0, count)[:, None]
    return bool(region.contains(segment[0] + t * (segment[1] - segment[0])).all())


def fin_support_solid(
    part: Solid, threshold_deg: float, *, spacing_mm: float, width_mm: float
) -> SupportSolid:
    """Bed-only fin supports under ``part`` (ADR-0018 v1).

    Args:
        part: The part, machine coordinates.
        threshold_deg: See ``overhang_triangles``.
        spacing_mm: Greatest fin spacing, mm (``fin_lines``).
        width_mm: Fin thickness, mm.

    Returns:
        The fins as one solid, and the footprint dropped because it would stand
        on the part.

    Algorithm:
        The grid's shadow volume (prisms from the bed to each overhang
        triangle) intersected with the fin strips extruded to the top, minus
        the part; pieces not on the bed are dropped (bed-only, as ADR-0015 v1).
        The fins therefore reach the underside exactly; the planner's gap rule
        decides how close they print (zero by default for fins).
    """
    tris = overhang_triangles(part, threshold_deg)
    if len(tris) == 0:
        return SupportSolid(Solid.union([]))
    shadow = Solid.prisms_to_bed(tris)
    overhang = shadow.footprint()
    supported = Region(part.footprint().cross_section - overhang.cross_section)
    lines = fin_lines(
        overhang,
        supported,
        spacing_mm=spacing_mm,
        width_mm=width_mm,
        fall_angle=lambda island: fall_angle(tris, island),
    )
    if not lines:
        return SupportSolid(Solid.union([]))
    strips = _strips(lines, width_mm)
    top = float(tris[:, :, 2].max()) + 1.0
    fins = shadow.intersection(Solid.extruded(strips, -1.0, top))
    return _on_bed(fins.minus(part))


FALL_MIN_DEG: Final = 5.0
"""An underside sloping less than this is treated as flat (fins by bridging distance)."""


def fall_angle(tris: NDArray[np.float64], island: Region) -> float | None:
    """The direction the underside over ``island`` falls in, radians from +X, or None if flat.

    Args:
        tris: Overhang triangles, float64 (k, 3, 3), mm.
        island: One island of the overhang's shadow, mm2.

    Algorithm:
        The triangles whose centroid lies over the island, weighted by area:
        their mean unit normal's horizontal part points along the fall line (for
        a downward face, z rises along +n_xy; a fin is a line, so the sign
        doesn't matter). Below ``FALL_MIN_DEG`` it is flat.
        Opposite slopes (a V) cancel out and count as flat in this version.
    """
    if len(tris) == 0:
        return None
    inside = island.contains(tris[:, :, :2].mean(axis=1))
    if not inside.any():
        return None
    normal = np.cross(tris[inside, 1] - tris[inside, 0], tris[inside, 2] - tris[inside, 0])
    area = np.linalg.norm(normal, axis=1)
    keep = area > 0.0
    if not keep.any():
        return None
    unit = normal[keep] / area[keep, None]
    mean = (unit * area[keep, None]).sum(axis=0) / area[keep].sum()
    if math.hypot(mean[0], mean[1]) < math.sin(math.radians(FALL_MIN_DEG)):
        return None
    return math.atan2(mean[1], mean[0])


def _strips(lines: list[NDArray[np.float64]], width_mm: float) -> Region:
    """Each segment thickened to a ``width_mm`` rectangle, united."""
    half = width_mm / 2.0
    rects: list[NDArray[np.float64]] = []
    for a, b in lines:
        d = b - a
        n = np.array([-d[1], d[0]]) / max(float(np.linalg.norm(d)), 1e-12) * half
        rects.append(np.array([a - n, b - n, b + n, a + n]))
    total = Region.empty()
    for rect in rects:
        total = Region(total.cross_section + Region.from_polygons([rect]).cross_section)
    return total


def _on_bed(remainder: Solid) -> SupportSolid:
    """Keep the pieces of ``remainder`` that stand on the bed; report the others' footprint."""
    kept: list[Solid] = []
    blocked = 0.0
    for piece in remainder.pieces():
        if piece.volume < MIN_PIECE_MM3:
            continue
        lo, _hi = piece.bounds()
        if lo[2] <= ON_BED_MM:
            kept.append(piece)
        else:
            blocked += piece.footprint().area
    return SupportSolid(Solid.union(kept), blocked)
