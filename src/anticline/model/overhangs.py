"""Unsupported overhangs on parts: a warning, not an error (S13).

Context:
    Owner decision (2026-12-05): Anticline has no support material yet, but there
    will be models with unsupported overhangs, so an overhang on a **part** only
    produces a warning. (An anchor that folds back is different: it fails the
    angle check, see ``model.anchors.triangle_slopes``.)

    An overhang here is a downward-facing surface closer to horizontal than the
    usual 45° rule, i.e. whose outward normal is within ``OVERHANG_ANGLE_DEG`` of
    straight down, and that isn't resting on the bed.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final

import numpy as np
from numpy.typing import NDArray

from anticline.model.body import Body

OVERHANG_ANGLE_DEG: Final = 45.0
"""Surfaces facing down within this many degrees of straight down need support."""
ON_BED_MM: Final = 0.05
"""Downward faces this close to the bed rest on it (the bottom of the part)."""


@dataclass(frozen=True, slots=True)
class OverhangStats:
    """How much of a part overhangs.

    Attributes:
        area_mm2: Overhanging area as placed, mm².
        lowest_z_mm: Height of the lowest overhanging point above the bed, mm.
    """

    area_mm2: float
    lowest_z_mm: float


def overhang_mask(body: Body) -> NDArray[np.bool_]:
    """Per triangle (m,): True where the placed part overhangs (see module doc)."""
    v = body.world_vertices()
    tri = v[body.mesh.faces]
    normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    double_area = np.linalg.norm(normals, axis=1)
    nz = np.divide(normals[:, 2], double_area, out=np.zeros(len(tri)), where=double_area > 1e-12)
    facing_down = nz < -math.cos(math.radians(OVERHANG_ANGLE_DEG))
    on_bed = tri[:, :, 2].max(axis=1) <= ON_BED_MM
    mask: NDArray[np.bool_] = facing_down & ~on_bed
    return mask


def overhang_stats(body: Body) -> OverhangStats | None:
    """Overhanging area of a placed part, or None if it has none."""
    mask = overhang_mask(body)
    if not mask.any():
        return None
    tri = body.world_vertices()[body.mesh.faces[mask]]
    area = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1) / 2.0
    return OverhangStats(float(area.sum()), float(tri[:, :, 2].min()))


def overhang_card_line(stats: OverhangStats) -> str:
    """The info-card warning for a part with overhangs (plain text)."""
    return (
        f"Warning: {stats.area_mm2:,.1f} mm2 overhangs from Z {stats.lowest_z_mm:.1f} "
        "(no supports yet)"
    )
