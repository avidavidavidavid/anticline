"""Cubic infill: cubes that stand on a corner, cut at each layer's own height.

Context:
    The default sparse infill (owner, 2026-12-30). Three families of parallel planes
    fill the part with cubes. On a layer they show as three directions of lines, 60°
    apart, that move sideways a little from layer to layer. So the lines cross in a
    different place on every layer (grid crosses in the same place, where the nozzle hits
    the bump of the layer before), and the part is about as stiff upright as sideways.

    The planes are fixed to the bed, not to a layer (ADR-0005): on a curved layer the
    lines are cut where that layer really is, so the cubes go on through blend zones.
    Balancing a part about an axis will build on this pattern, by splitting some of the
    cubes into smaller ones.

Geometry:
    A cube with side s standing on its corner has faces with the normals
    ``n_k = (sqrt(2/3) u_k, 1/sqrt(3))``, where the ``u_k`` are horizontal and 120° apart.
    The planes ``n_k . p = m s`` (m whole) cut the height z in the lines
    ``u_k . (x, y) = m d - z / sqrt(2)``, with ``d = sqrt(3/2) s`` between them. Each
    family covers w / d of the area with lines of width w, so a density of rho needs
    ``d = 3 w / rho``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Final

import numpy as np
from numpy.typing import NDArray

from anticline.slicing.geometry import Region
from anticline.slicing.paths import finite_heights, scanline_fill, zero_lines

FAMILIES: Final = 3
"""Directions of lines on every layer."""
DRIFT: Final = 1.0 / math.sqrt(2.0)
"""How far the lines move sideways per mm of height: the planes lean 35.3° from upright,
so every line rests on the one below at any usual layer height."""
CELL_SHARE: Final = 0.5
"""Sampling cell for tracing the lines on a curved layer, as a share of the line width."""


def cubic_paths(
    region: Region,
    *,
    width_mm: float,
    density: float,
    angle_rad: float,
    height: float | Callable[[NDArray[np.float64]], NDArray[np.float64]],
) -> list[NDArray[np.float64]]:
    """Cubic infill lines for ``region``, as polylines float64 (k, 2).

    Args:
        region: Where sparse infill goes.
        width_mm: Line width, mm.
        density: Share of the volume filled, 0..1.
        angle_rad: Direction of the first family's lines, radians from +X. It has to be
            the same on every layer, or the planes break off.
        height: The layer's height, mm: one number for a flat layer, or a function of
            points (n, 2) -> (n,) for a curved one.

    Returns:
        One straight segment per line on a flat layer; on a curved layer the lines bend
        with it.

    Algorithm:
        Flat: ``scanline_fill`` per family, moved by ``-z * DRIFT``. Curved: the lines are
        where ``sin(pi (u_k . (x, y) + z(x, y) * DRIFT) / d)`` is zero, traced by
        ``zero_lines``.
    """
    if density <= 0.0 or region.is_empty:
        return []
    spacing = FAMILIES * width_mm / min(density, 1.0)
    angles = [angle_rad + 2.0 * math.pi * k / FAMILIES for k in range(FAMILIES)]
    if not callable(height):
        return [
            line
            for angle in angles
            for line in scanline_fill(region, spacing, angle, offset_mm=-height * DRIFT)
        ]
    surface = height

    def fields(nodes: NDArray[np.float64]) -> list[NDArray[np.float64]]:
        moved = finite_heights(surface(nodes)) * DRIFT
        return [
            np.sin(
                math.pi
                / spacing
                * (math.cos(angle) * nodes[:, 1] - math.sin(angle) * nodes[:, 0] + moved)
            )
            for angle in angles
        ]

    return zero_lines(region, cell_mm=CELL_SHARE * width_mm, fields=fields)
