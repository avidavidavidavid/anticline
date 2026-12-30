"""Weight and center of mass of each part, from the toolpath that prints it.

Context:
    First step of balancing parts that spin (owner, 2026-12-30). The center of mass has to
    come from the printed lines, not from the CAD shape: walls, top and bottom are solid
    and the infill is not, so a part's weight sits somewhere else than its volume.

    A toolpath doesn't say which part a move belongs to, and parts that touch are even
    sliced as one. ``part_of_moves`` works it out afterwards, so the slicer needs no
    change and touching parts still get their own center each.

    Brim and support come off after printing and are left out.

Conventions:
    mm and mm³, machine coordinates (ADR-0004). A uniform error of the flow or the density
    changes the weight, never the center.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

import numpy as np
from numpy.typing import NDArray

from anticline.model.body import Body
from anticline.slicing.geometry import Region, Solid
from anticline.toolpath.ir import Feature, Toolpath, bead_area

NOT_PART: Final = -1
"""``part_of_moves`` for moves that aren't in any part: travel, brim and support."""
LEVEL_MM: Final = 0.05
"""Parts are cut at multiples of this height to see which one a line is in. Lines lie half a
layer (0.05 mm or more) below the surface they make, so the rounding doesn't matter."""
CHUNK: Final = 4096
"""Points tested against an outline at a time, to bound the memory."""

_REMOVED: Final = (
    Feature.TRAVEL,
    Feature.SUPPORT,
    Feature.SUPPORT_INTERFACE,
    Feature.SUPPORT_WALL,
    Feature.BRIM,
)


@dataclass(frozen=True, slots=True, eq=False)
class Mass:
    """How much plastic there is, and where its center is.

    Attributes:
        volume_mm3: Volume of the printed lines (before the flow ratio).
        center_mm: Center of mass, machine coordinates, float64 (3,).
    """

    volume_mm3: float
    center_mm: NDArray[np.float64]

    def weight_g(self, density_g_cm3: float, flow_ratio: float = 1.0) -> float:
        """Weight for a filament, g; the same sum as the G-code's filament weight."""
        return self.volume_mm3 * flow_ratio * density_g_cm3 / 1000.0


def part_masses(toolpath: Toolpath, bodies: Sequence[Body]) -> list[Mass | None]:
    """The mass of each of ``bodies`` as printed; None for one that has no lines."""
    owner = part_of_moves(toolpath, bodies)
    volumes, centers = move_masses(toolpath)
    return [_total(volumes, centers, owner == i) for i in range(len(bodies))]


def total_mass(masses: Sequence[Mass | None]) -> Mass | None:
    """Several parts together, or None if there are none."""
    known = [m for m in masses if m is not None]
    if not known:
        return None
    volumes = np.array([m.volume_mm3 for m in known])
    centers = np.array([m.center_mm for m in known])
    return _total(volumes, centers, np.ones(len(known), dtype=bool))


def move_masses(toolpath: Toolpath) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """Volume (n,) in mm³ and center (n, 3) of every move's bead.

    Algorithm:
        A bead's cross-section changes evenly from one end to the other, so its center
        is ``(A0 + 2 A1) / (3 (A0 + A1))`` along the move (halfway for an even bead). A
        path runs along the top of its bead, so the center lies half the local layer
        thickness below it.
    """
    volumes = toolpath.segment_volumes()
    area = bead_area(toolpath.width, toolpath.height)
    ends = area[:-1] + area[1:]
    along = np.divide(
        area[:-1] + 2.0 * area[1:], 3.0 * ends, out=np.full(len(ends), 0.5), where=ends > 0.0
    )
    middle = toolpath.pos.copy()
    middle[:, 2] -= toolpath.height.astype(np.float64) / 2.0
    centers: NDArray[np.float64] = middle[:-1] + along[:, None] * np.diff(middle, axis=0)
    return volumes, centers


def part_of_moves(toolpath: Toolpath, bodies: Sequence[Body]) -> NDArray[np.int32]:
    """Which of ``bodies`` each move prints: its index, or ``NOT_PART``, int32 (n,).

    Args:
        toolpath: The slice of a plate.
        bodies: The parts it was sliced from, placed as they were then.

    Algorithm:
        A move belongs to the part whose bounding box holds the middle of its bead. If
        several boxes do, those parts are cut at the bead's height, and the first one in
        the list whose outline holds the point gets it (so where parts overlap, the
        plastic counts once). A bead outside every part, such as one squeezed out over an
        edge, goes to the nearest box.

    Complexity:
        O(moves x parts) for the boxes; one cut per part and height where boxes overlap.
    """
    owner = np.full(max(len(toolpath) - 1, 0), NOT_PART, dtype=np.int32)
    printed = np.flatnonzero(~np.isin(toolpath.feature[1:], _REMOVED))
    if not len(printed) or not bodies:
        return owner
    _volumes, centers = move_masses(toolpath)
    points = centers[printed]
    # Distance to each box; 0 inside it.
    boxes = [body.world_bounds() for body in bodies]
    distance = np.stack(
        [
            np.linalg.norm(np.maximum(np.maximum(lo - points, points - hi), 0.0), axis=1)
            for lo, hi in boxes
        ],
        axis=1,
    )
    found = np.argmin(distance, axis=1).astype(np.int32)
    inside = distance == 0.0
    unsure = np.flatnonzero(np.count_nonzero(inside, axis=1) > 1)
    if len(unsure):
        found[unsure] = _by_outline(points[unsure], inside[unsure], bodies)
    owner[printed] = found
    return owner


def _by_outline(
    points: NDArray[np.float64], candidates: NDArray[np.bool_], bodies: Sequence[Body]
) -> NDArray[np.int32]:
    """The first candidate whose cut holds each point; the first candidate if none does.

    Args:
        points: (n, 3), mm.
        candidates: Which bodies are possible for each point, bool (n, len(bodies)).
        bodies: The parts.
    """
    out = np.argmax(candidates, axis=1).astype(np.int32)
    open_ = np.ones(len(points), dtype=bool)
    level = np.rint(points[:, 2] / LEVEL_MM).astype(np.int64)
    order = np.argsort(level, kind="stable")
    groups = np.split(order, np.flatnonzero(np.diff(level[order])) + 1)
    for i in np.flatnonzero(candidates.any(axis=0)).tolist():  # first in the list wins
        solid = Solid.from_bodies([bodies[i]])
        for group in groups:
            here = group[open_[group] & candidates[group, i]]
            if not len(here):
                continue
            held = here[_contains(solid.section(level[here[0]] * LEVEL_MM), points[here, :2])]
            out[held] = i
            open_[held] = False
    return out


def _contains(region: Region, points: NDArray[np.float64]) -> NDArray[np.bool_]:
    """``region.contains`` in chunks (its memory grows with points x outline edges)."""
    parts = [region.contains(points[k : k + CHUNK]) for k in range(0, len(points), CHUNK)]
    return np.concatenate(parts)


def _total(
    volumes: NDArray[np.float64], centers: NDArray[np.float64], chosen: NDArray[np.bool_]
) -> Mass | None:
    """The mass of the chosen rows, or None if they hold nothing."""
    volume = float(volumes[chosen].sum())
    if volume <= 0.0:
        return None
    return Mass(volume, (volumes[chosen, None] * centers[chosen]).sum(axis=0) / volume)
