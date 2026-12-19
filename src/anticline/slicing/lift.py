"""Lift flat paths onto a layer: the z of every vertex, and its bead height (S15).

Context:
    Walls and fill are planned in the bed's XY view and then lifted onto the layer
    surface (ADR-0010 §5, §7). That is the physically right frame for a vertical
    nozzle: its flat tip squashes each bead horizontally, so neighbouring lines must
    be a line width apart horizontally.

    On a curved layer each vertex gets the surface's height and its own bead
    height (the vertical gap to the layer below, ADR-0010 §6). Long segments are
    split so the straight chords follow the surface (``chord_length_mm``, 1 mm by
    default), and wherever the gap changes by more than ``GAP_SPLIT_SHARE`` (3%),
    so the extrusion, which the post-processor derives per segment from the
    trapezoid of its end bead areas (ADR-0005), tracks the true gap (ArcLayer
    lesson, PLAN S14).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final, Protocol

import numpy as np
from numpy.typing import NDArray

from anticline.slicing.field import LayerSurface

GAP_SPLIT_SHARE: Final = 0.03
"""Split a segment wherever the bead height changes by more than this share (3%)."""
SPLIT_PASSES: Final = 4
"""Rounds of splitting, re-reading the gap at the new points each time."""


class Lift(Protocol):
    """Turns a flat polyline (k, 2) into toolpath vertices on one layer."""

    def __call__(self, xy: NDArray[np.float64]) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
        """(points float64 (m, 3), bead heights float64 (m,)), mm; m >= k."""
        ...


@dataclass(frozen=True, slots=True)
class FlatLift:
    """A flat layer: every vertex at ``z``, every bead ``height`` thick.

    Attributes:
        z: The layer's top, mm (the nozzle tip runs there).
        height: The layer's thickness, mm.
    """

    z: float
    height: float

    def __call__(self, xy: NDArray[np.float64]) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
        """The polyline at height ``z``, unchanged in XY."""
        points = np.column_stack([xy, np.full(len(xy), self.z)])
        return points, np.full(len(xy), self.height)


class OffSurfaceError(ValueError):
    """A path left the layer surface (a point the surface doesn't cover)."""


@dataclass(frozen=True, slots=True)
class CurvedLift:
    """A curved layer: vertices on ``surface``, each with the gap beneath it.

    Attributes:
        surface: The layer's top surface.
        chord_mm: Longest allowed straight segment, mm (> 0).
        gap_share: Split where the bead height changes by more than this share.
    """

    surface: LayerSurface
    chord_mm: float
    gap_share: float = GAP_SPLIT_SHARE

    def __call__(self, xy: NDArray[np.float64]) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
        """The polyline split into chords, lifted onto the surface.

        Raises:
            OffSurfaceError: If a vertex lies where the surface isn't defined.

        Algorithm:
            Segment i of length L_i, with gaps g0 and g1 at its ends, is cut into
            n_i = max(1, ceil(L_i / chord), ceil(|g1 - g0| / (share · min(g0, g1))))
            equal pieces (vectorized). Each pass also reads the gap at every
            segment's midpoint and adds the midpoint where it departs from the
            straight line between the ends by more than the share: on a curved
            anchor the gap can bulge between two ends that match (S17: the wave
            pillar showed a 6% change in one move; a bulge between equal ends was
            missed entirely). Passes repeat on the new points, up to
            ``SPLIT_PASSES`` times. Then every vertex is lifted: z = S_k(x, y), bead
            height = gap(x, y).

        Invariants:
            The original vertices are kept, in order; no piece is longer than
            ``chord_mm``.
        """
        points = xy
        for _ in range(SPLIT_PASSES):
            refined = densify(points, self.chord_mm, self.surface.gap(points), self.gap_share)
            refined = _split_bulges(refined, self.surface, self.gap_share)
            done = len(refined) == len(points)
            points = refined
            if done:
                break
        z = self.surface.z(points)
        heights = self.surface.gap(points)
        if not (np.isfinite(z).all() and np.isfinite(heights).all()):
            raise OffSurfaceError("a path leaves the layer surface (anchor not under it)")
        return np.column_stack([points, z]), heights


def _split_bulges(
    xy: NDArray[np.float64], surface: LayerSurface, gap_share: float
) -> NDArray[np.float64]:
    """Add the midpoint of every segment whose gap bulges away from a straight line.

    A segment bulges when the gap at its midpoint differs from the mean of its end
    gaps by more than ``gap_share`` of the smaller end gap (NaN counts as no bulge).
    """
    if len(xy) < 2:
        return xy
    ends = surface.gap(xy)
    middle = (xy[:-1] + xy[1:]) / 2.0
    at_middle = surface.gap(middle)
    with np.errstate(invalid="ignore"):
        bulge = np.abs(at_middle - (ends[:-1] + ends[1:]) / 2.0) > gap_share * np.minimum(
            ends[:-1], ends[1:]
        )
    if not bulge.any():
        return xy
    order = np.concatenate([np.arange(len(xy)), np.flatnonzero(bulge) + 0.5])
    stacked = np.concatenate([xy, middle[bulge]])
    result: NDArray[np.float64] = stacked[np.argsort(order, kind="stable")]
    return result


def densify(
    xy: NDArray[np.float64],
    chord_mm: float,
    gaps: NDArray[np.float64],
    gap_share: float = GAP_SPLIT_SHARE,
) -> NDArray[np.float64]:
    """Split a polyline's segments by length and by change of bead height.

    Args:
        xy: Polyline vertices, float64 (k, 2), mm.
        chord_mm: Longest piece, mm (> 0).
        gaps: Bead height at each vertex, float64 (k,), mm (NaN counts as no change).
        gap_share: Also split so each piece changes the gap by at most this share of
            the smaller end's gap.

    Returns:
        float64 (m, 2) with the original vertices and the new ones between them.
    """
    if len(xy) < 2:
        return np.asarray(xy, dtype=np.float64).copy()
    if not math.isfinite(chord_mm) or chord_mm <= 0.0:
        raise ValueError(f"chord length must be positive, got {chord_mm!r}")
    start, end = xy[:-1], xy[1:]
    length = np.linalg.norm(end - start, axis=1)
    by_length = np.ceil(length / chord_mm)
    g0, g1 = gaps[:-1], gaps[1:]
    with np.errstate(divide="ignore", invalid="ignore"):
        by_gap = np.ceil(np.abs(g1 - g0) / (gap_share * np.minimum(g0, g1)))
    by_gap = np.where(np.isfinite(by_gap), by_gap, 1.0)
    pieces = np.maximum(1, np.maximum(by_length, by_gap)).astype(np.int64)
    # Each segment contributes its start plus (pieces - 1) points inside it.
    segment = np.repeat(np.arange(len(pieces)), pieces)
    step = np.arange(int(pieces.sum())) - np.repeat(np.cumsum(pieces) - pieces, pieces)
    t = (step / pieces[segment])[:, None]
    inner = start[segment] + t * (end[segment] - start[segment])
    result: NDArray[np.float64] = np.vstack([inner, xy[-1:]])
    return result
