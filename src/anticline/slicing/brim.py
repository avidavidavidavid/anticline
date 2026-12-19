"""Brim: loops around the first layer for bed adhesion, after OrcaSlicer (owner, 2026-12-12).

Context:
    The owner wants a general brim (parts too, as in OrcaSlicer) that fin supports
    (ADR-0018) can rely on, and it must never cross other first-layer paths. The
    design follows OrcaSlicer's ``Brim.cpp`` as described in
    ``docs/research/orca-brim.md`` (AGPL-3.0; no code copied, see THIRD_PARTY.md):
    the brim is loops at increasing offsets of the first-layer islands, starting
    ``gap`` away from the part, outermost first; mouse ears keep only the brim near
    sharp convex corners. Anything the brim would cross (other parts, supports,
    their gap) is cut out of it, so a loop near another part becomes open pieces.

    The first layer is always flat in Anticline (the planar first layer, ADR-0010),
    so the brim is planned in bed XY and printed at the first layer's height.

Invariants:
    - No brim point lies within ``gap_mm`` of first-layer material (parts and
      supports).
    - Loops are returned outermost first.
"""

from __future__ import annotations

import math
from typing import Final

import numpy as np
from numpy.typing import NDArray

from anticline.slicing.geometry import Region
from anticline.slicing.waves import WaveLine, clip_lines

EAR_MAX_ANGLE_DEG: Final = 125.0
"""Convex corners sharper than this (interior angle) get a mouse ear (Orca's default)."""
EAR_SEGMENTS: Final = 24
"""Sides of the polygon that stands in for an ear's disc (Orca uses a 24-gon)."""


def brim_lines(
    islands: Region,
    avoid: Region,
    *,
    width_mm: float,
    gap_mm: float,
    line_mm: float,
    ears: bool = False,
    bed: Region | None = None,
) -> list[WaveLine]:
    """Brim loops around the outer boundaries of ``islands``.

    Args:
        islands: The first-layer parts the brim goes around, mm2.
        avoid: Everything the brim must not touch (first-layer parts and supports
            grown by the gap), mm2.
        width_mm: How far the brim reaches from the part, mm.
        gap_mm: Gap between the part and the first loop, mm.
        line_mm: Brim line width and spacing, mm.
        ears: Keep only ears at sharp convex corners (mouse ears) instead of a
            full ring.
        bed: Where printing is allowed (the bed), mm2; None skips the check.

    Returns:
        Closed loops and, where something was cut out, open pieces; outermost
        first.

    Algorithm:
        n = round(width / line) loops; loop i is the outer boundary (holes are
        left out: outer brim only) of the islands grown by gap + (i + 0.5) line.
        With ears, the loops are instead concentric circles centred on each convex
        corner sharper than ``EAR_MAX_ANGLE_DEG``, out to ``width``. Then ``avoid`` is cut out and,
        if given, everything outside ``bed``.

    Complexity:
        n polygon offsets and one clip per step; vectorized in Clipper2.
    """
    if islands.is_empty or width_mm <= 0.0 or line_mm <= 0.0:
        return []
    count = max(round(width_mm / line_mm), 1)
    lines: list[WaveLine] = []
    if ears:
        lines = _ear_rings(islands, count, gap_mm, line_mm)
    else:
        for i in reversed(range(count)):
            ring = islands.offset(gap_mm + (i + 0.5) * line_mm)
            lines.extend(WaveLine(p, closed=True) for p in ring.polygons() if _signed_area(p) > 0.0)
    lines = clip_lines(lines, avoid, outside=True)
    if bed is not None:
        lines = clip_lines(lines, bed)
    return [line for line in lines if len(line.points) >= 2]


def _ear_rings(islands: Region, count: int, gap_mm: float, line_mm: float) -> list[WaveLine]:
    """Concentric circles around each sharp convex corner, outermost first (mouse ears).

    Owner (2026-12-12): ears are rings centred on the corner, not the ordinary
    brim cut short. Ring i has radius gap + (i + 0.5) line; the caller cuts away
    the part (and its gap), so each ear becomes the arcs outside the corner.
    """
    angles = np.linspace(0.0, 2.0 * math.pi, EAR_SEGMENTS * 2, endpoint=False)
    unit = np.column_stack([np.cos(angles), np.sin(angles)])
    rings: list[WaveLine] = []
    for polygon in islands.polygons():
        if _signed_area(polygon) <= 0.0:
            continue  # a hole: no ears inside it
        for corner in _sharp_corners(polygon, EAR_MAX_ANGLE_DEG):
            rings.extend(
                WaveLine(corner + (gap_mm + (i + 0.5) * line_mm) * unit, closed=True)
                for i in reversed(range(count))
            )
    return rings


def _sharp_corners(polygon: NDArray[np.float64], max_angle_deg: float) -> NDArray[np.float64]:
    """Convex vertices of a counter-clockwise polygon with an interior angle below the limit."""
    prev = np.roll(polygon, 1, axis=0)
    nxt = np.roll(polygon, -1, axis=0)
    a, b = prev - polygon, nxt - polygon
    la, lb = np.linalg.norm(a, axis=1), np.linalg.norm(b, axis=1)
    ok = (la > 1e-9) & (lb > 1e-9)
    cos = np.zeros(len(polygon))
    cos[ok] = (a[ok] * b[ok]).sum(axis=1) / (la[ok] * lb[ok])
    angle = np.degrees(np.arccos(np.clip(cos, -1.0, 1.0)))
    # Convex on a counter-clockwise outline: the path turns left at the vertex.
    turn = (polygon - prev)[:, 0] * (nxt - polygon)[:, 1] - (polygon - prev)[:, 1] * (
        nxt - polygon
    )[:, 0]
    result: NDArray[np.float64] = polygon[ok & (turn > 0.0) & (angle < max_angle_deg)]
    return result


def _signed_area(polygon: NDArray[np.float64]) -> float:
    """Shoelace area, mm2: positive for counter-clockwise (outer) outlines."""
    x, y = polygon[:, 0], polygon[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y))
