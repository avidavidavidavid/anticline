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
from collections.abc import Sequence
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

    def many(
        self, paths: Sequence[NDArray[np.float64]]
    ) -> list[tuple[NDArray[np.float64], NDArray[np.float64]]]:
        """The same for several polylines at once, which is much faster on a curved layer."""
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

    def many(
        self, paths: Sequence[NDArray[np.float64]]
    ) -> list[tuple[NDArray[np.float64], NDArray[np.float64]]]:
        """Each polyline at height ``z``."""
        return [self(path) for path in paths]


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
        """The polyline split into chords, lifted onto the surface (see ``many``)."""
        return self.many([xy])[0]

    def many(
        self, paths: Sequence[NDArray[np.float64]]
    ) -> list[tuple[NDArray[np.float64], NDArray[np.float64]]]:
        """Each polyline split into chords and lifted onto the surface.

        Args:
            paths: Flat polylines, float64 (k, 2) with k >= 1, mm.

        Returns:
            Per polyline what lifting it alone gives: (points, bead heights).

        Raises:
            OffSurfaceError: If a vertex lies where the surface isn't defined.

        Context:
            A layer has hundreds of short infill lines. Asking the surface for a few
            points at a time spent most of the slicing time on call overhead, so all
            the lines of one fill are lifted together (2026-12-26).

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

            A gap that was read once is kept, and a segment that didn't bulge isn't
            looked at again until it is split.

        Invariants:
            The original vertices are kept, in order; no piece is longer than
            ``chord_mm``.
        """
        if not paths:
            return []
        points = np.concatenate(paths)
        ends = np.cumsum([len(path) for path in paths]) - 1
        joined = np.ones(len(points), dtype=bool)  # vertex i has a segment to vertex i + 1
        joined[ends] = False
        straight = ~joined  # that segment is known not to bulge
        gaps = self.surface.gap(points)
        for _ in range(SPLIT_PASSES):
            before = len(points)
            pieces = _piece_counts(points, joined, self.chord_mm, gaps, self.gap_share)
            if (pieces > 1).any():
                points, owner, new = _cut(points, pieces)
                gaps, joined = gaps[owner], joined[owner]
                gaps[new] = self.surface.gap(points[new])
                straight = straight[owner] & (pieces[owner] == 1)
            check = np.flatnonzero(~straight)
            middle = (points[check] + points[check + 1]) / 2.0
            at_middle = self.surface.gap(middle)
            g0, g1 = gaps[check], gaps[check + 1]
            with np.errstate(invalid="ignore"):  # NaN counts as no bulge
                bulge = np.abs(at_middle - (g0 + g1) / 2.0) > self.gap_share * np.minimum(g0, g1)
            straight[check] = ~bulge
            if bulge.any():
                after = check[bulge] + 1
                points = np.insert(points, after, middle[bulge], axis=0)
                gaps = np.insert(gaps, after, at_middle[bulge])
                joined = np.insert(joined, after, True)
                straight = np.insert(straight, after, False)
            if len(points) == before:
                break
        z = self.surface.z(points)
        if not (np.isfinite(z).all() and np.isfinite(gaps).all()):
            raise OffSurfaceError("a path leaves the layer surface (anchor not under it)")
        lifted = np.column_stack([points, z])
        cuts = np.flatnonzero(~joined)[:-1] + 1
        return list(zip(np.split(lifted, cuts), np.split(gaps, cuts), strict=True))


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
    points = np.array(xy, dtype=np.float64)
    if len(points) < 2:
        return points
    joined = np.ones(len(points), dtype=bool)
    joined[-1] = False
    return _cut(points, _piece_counts(points, joined, chord_mm, gaps, gap_share))[0]


def _piece_counts(
    points: NDArray[np.float64],
    joined: NDArray[np.bool_],
    chord_mm: float,
    gaps: NDArray[np.float64],
    gap_share: float,
) -> NDArray[np.int64]:
    """Into how many equal pieces the segment after each vertex is cut (see ``densify``).

    ``joined`` (k,) says which vertices have a segment to the next one; the others
    (the last vertex of each polyline) get 1.
    """
    if not math.isfinite(chord_mm) or chord_mm <= 0.0:
        raise ValueError(f"chord length must be positive, got {chord_mm!r}")
    pieces = np.ones(len(points), dtype=np.int64)
    first = np.flatnonzero(joined)
    by_length = np.ceil(np.linalg.norm(points[first + 1] - points[first], axis=1) / chord_mm)
    g0, g1 = gaps[first], gaps[first + 1]
    with np.errstate(divide="ignore", invalid="ignore"):
        by_gap = np.ceil(np.abs(g1 - g0) / (gap_share * np.minimum(g0, g1)))
    by_gap = np.where(np.isfinite(by_gap), by_gap, 1.0)
    pieces[first] = np.maximum(1, np.maximum(by_length, by_gap)).astype(np.int64)
    return pieces


def _cut(
    points: NDArray[np.float64], pieces: NDArray[np.int64]
) -> tuple[NDArray[np.float64], NDArray[np.int64], NDArray[np.bool_]]:
    """Cut the segment after vertex i into ``pieces[i]`` equal pieces.

    Returns:
        (points (m, 2), for each the vertex whose segment it lies on (m,), whether it
        is new (m,)). The original vertices are returned exactly as they were.
    """
    owner = np.repeat(np.arange(len(pieces)), pieces)
    step = np.arange(len(owner)) - np.repeat(np.cumsum(pieces) - pieces, pieces)
    new = step > 0
    result = points[owner]
    on, start = owner[new], result[new]
    t = (step[new] / pieces[on])[:, None]
    result[new] = start + t * (points[on + 1] - start)
    return result, owner, new
