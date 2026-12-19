"""Wave-overhang fronts: rings grown from a supported edge into air (ADR-0014).

Context:
    The planner (``slicing.planner``) calls ``detect_overhang`` per layer of a
    part's series and ``wave_band`` for the layer that prints the band. A wave band
    is a monolayer of thick beads laid in rings outward from material that is
    already supported, so a horizontal overhang prints without supports. The
    algorithm is a discrete wavefront: ring k is the boundary of the supported
    footprint grown k * spacing, clipped to the overhang region. It is a
    reimplementation from the published description (Andersons, Sanchez, Vaneker,
    Additive Manufacturing Letters 18 (2026) 100392); no slicer code was ported.

    The growth is clipped to the layer's own outline, so a front can never jump
    across a hole or into an island that is not continuous with the support. That
    is also how a fold-back (more than 90°) region is refused: it can never be
    reached, so it comes back as fallback area.

Invariants:
    - Ring k lies at distance k * spacing from the support footprint, inside the
      overhang region.
    - No ring is planned over material that is already supported.
    - Everything the fronts cannot reach within the span limit is returned as
      fallback area (ordinary bridging now, supports once they exist).
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from typing import Final

import numpy as np
from numpy.typing import NDArray

from anticline.slicing.geometry import Region
from anticline.slicing.overhang import detect_overhang as detect_overhang

RING_SPACING_MM: Final = 0.35
"""Distance between neighbouring rings, mm (paper: 0.4 mm nozzle minus 0.05 overlap)."""
BEAD_WIDTH_MM: Final = 0.46
"""Wave bead width, mm."""
BEAD_HEIGHT_MM: Final = 0.40
"""Wave bead height, mm. 0.46 x 0.40 is a 0.151 mm2 stadium, the paper's 0.15 mm2."""
SPEED_MM_S: Final = 2.0
"""Overhang print speed, mm/s (paper Table A.3)."""
SPAN_LIMIT_MM: Final = 5.0
"""Widest overhang the waves attempt, mm (ADR-0014; provisional until tuned)."""
FLOOR_LAYERS: Final = 2
"""Solid layers printed over a wave band, above it."""
MIN_OVERHANG_MM2: Final = 0.05
"""Overhangs smaller than this are left to the ordinary bridge, mm2."""
MIN_LINE_MM: Final = 0.05
"""Ring pieces shorter than this are dropped, mm."""
FALLBACK_TOLERANCE_MM2: Final = 0.01
"""Unreached overhang area below this is treated as fully covered, mm2."""
CLIP_EPS_MM: Final = 0.01
"""Slack when testing whether a ring lies inside a region, mm (boundary points)."""
CLIP_SAMPLE_MM: Final = 0.1
"""Lines are sampled this finely before clipping, mm (so a crossing is kept)."""


@dataclass(frozen=True, slots=True)
class WaveLine:
    """One open or closed ring polyline in bed XY.

    Attributes:
        points: Vertices, mm, float64 (k, 2). A closed loop does not repeat its
            first point.
        closed: True when the polyline is a closed loop.
    """

    points: NDArray[np.float64]
    closed: bool = False

    @property
    def length_mm(self) -> float:
        """Path length, mm (a closed loop includes its closing segment)."""
        if len(self.points) < 2:
            return 0.0
        return float(np.linalg.norm(np.diff(self.points, axis=0), axis=1).sum())


@dataclass(frozen=True, slots=True)
class WaveBand:
    """The rings of one wave band, and what the waves could not cover.

    Attributes:
        lines: Ring pieces in generation order (innermost first).
        fallback: Overhang area the fronts did not reach within the span limit,
            mm2. Empty when the waves cover the whole overhang.
        span_mm: How far the fronts were allowed to grow, mm.
    """

    lines: tuple[WaveLine, ...] = ()
    fallback: Region = field(default_factory=Region.empty)
    span_mm: float = 0.0

    @property
    def empty(self) -> bool:
        """True when there is neither a ring nor fallback area."""
        return not self.lines and self.fallback.is_empty


def wave_band(
    overhang: Region,
    below: Region,
    outline: Region,
    *,
    spacing_mm: float = RING_SPACING_MM,
    span_limit_mm: float = SPAN_LIMIT_MM,
) -> WaveBand:
    """Grow wave rings from ``below`` into ``overhang``, within ``outline``.

    Args:
        overhang: Unsupported area of the current layer, mm2 (``detect_overhang``).
        below: The layer's supported footprint under it, mm2.
        outline: The current layer's whole footprint, mm2. Growth is clipped to
            it, so fronts cannot cross a hole or reach a disconnected island.
        spacing_mm: Distance between rings, mm.
        span_limit_mm: How far the fronts may grow, mm.

    Returns:
        The ring pieces and the overhang area left unreached.

    Algorithm:
        shape_0 = below; shape_k = offset(shape_{k-1}, spacing) clipped to
        outline. Ring k is the boundary of shape_k clipped to the overhang, so
        only the advancing front is kept (never the support-side boundary). Rings
        stop at the span limit; what remains is fallback.

    Complexity:
        O(span/spacing) polygon offsets, each vectorized in Clipper2.
    """
    if overhang.is_empty or below.is_empty:
        return WaveBand(fallback=overhang)
    steps = max(math.floor(span_limit_mm / spacing_mm + 1e-9), 0)
    lines: list[WaveLine] = []
    shape = below
    covered = Region.empty()
    # Keep the rings off the part's outer boundary; the wall planner owns that edge.
    safe = Region(
        overhang.cross_section ^ outline.offset(-CLIP_EPS_MM, round_joins=True).cross_section
    )
    # Ring 0 sits on the supported edge, so it may lie outside the overhang proper
    # (which starts one reach away). A bead width of slack reaches back to it.
    near_support = overhang.offset(BEAD_WIDTH_MM, round_joins=True)
    seed = Region(safe.cross_section + near_support.cross_section)
    for k in range(steps + 1):
        if k:
            grown = shape.offset(spacing_mm, round_joins=True)
            shape = Region(grown.cross_section ^ outline.cross_section)
        covered = Region(shape.cross_section ^ overhang.cross_section)
        lines.extend(_front_lines(shape, seed if k == 0 else safe))
    # The outermost bead covers half its width past its centreline.
    spread = covered.offset(BEAD_WIDTH_MM / 2.0, round_joins=True)
    leftover = Region(overhang.cross_section - spread.cross_section)
    if leftover.area <= FALLBACK_TOLERANCE_MM2:
        leftover = Region.empty()
    return WaveBand(tuple(lines), leftover, steps * spacing_mm)


def clip_lines(
    lines: list[WaveLine] | tuple[WaveLine, ...], region: Region, *, outside: bool = False
) -> list[WaveLine]:
    """The parts of ``lines`` inside (or outside) ``region``, split into runs.

    Args:
        lines: Ring polylines, mm.
        region: Where a bead may go (for example, inside the walls), mm2.
        outside: Keep the parts *outside* ``region`` instead (used to cut walls
            away from reserved wave layers).

    Returns:
        Open polylines on the kept side; closed loops stay closed when wholly kept.
    """
    out: list[WaveLine] = []
    for line in lines:
        if line.closed:
            dense = _densify(np.vstack([line.points, line.points[:1]]), CLIP_SAMPLE_MM)[:-1]
            keep = region.contains(dense)
            out.extend(_split_runs(dense, ~keep if outside else keep))
        else:
            sampled = _densify(line.points, CLIP_SAMPLE_MM)
            keep = region.contains(sampled)
            out.extend(_split_open(sampled, ~keep if outside else keep))
    return out


def _front_lines(shape: Region, clip: Region) -> list[WaveLine]:
    """Boundary pieces of ``shape`` that lie inside ``clip``."""
    out: list[WaveLine] = []
    # A ring often runs exactly along the clip's boundary (the shared edge of the
    # support and the overhang); a hair of slack keeps those vertices inside.
    slack = clip.offset(CLIP_EPS_MM, round_joins=True)
    for loop in shape.polygons():
        if len(loop) < 3:
            continue
        dense = _densify(np.vstack([loop, loop[:1]]), CLIP_SAMPLE_MM)[:-1]
        out.extend(_split_runs(dense, slack.contains(dense)))
    return out


def _split_runs(points: NDArray[np.float64], keep: NDArray[np.bool_]) -> list[WaveLine]:
    """Split a closed loop at runs of ``keep``; a fully kept loop stays closed."""
    n = len(points)
    if keep.all():
        return [WaveLine(points, closed=True)]
    if not keep.any():
        return []
    changes = np.flatnonzero(keep != np.roll(keep, 1))
    out: list[WaveLine] = []
    for start in changes:
        if not keep[start]:
            continue
        later = changes[changes > start]
        end = int(later[0]) if len(later) else int(changes[0]) + n
        indices = (int(start) + np.arange(end - int(start))) % n
        run = points[indices]
        if _length(run) >= MIN_LINE_MM:
            out.append(WaveLine(run))
    return out


def _split_open(points: NDArray[np.float64], keep: NDArray[np.bool_]) -> list[WaveLine]:
    """Split an open polyline at runs of ``keep``."""
    if keep.all():
        return [WaveLine(points)] if _length(points) >= MIN_LINE_MM else []
    edges = np.flatnonzero(np.diff(keep.astype(np.int8))) + 1
    bounds = [0, *edges.tolist(), len(points)]
    out: list[WaveLine] = []
    for start, end in itertools.pairwise(bounds):
        if keep[start]:
            run = points[start:end]
            if _length(run) >= MIN_LINE_MM:
                out.append(WaveLine(run))
    return out


def _densify(points: NDArray[np.float64], step_mm: float) -> NDArray[np.float64]:
    """Insert points so no segment is longer than ``step_mm`` (vectorized)."""
    if len(points) < 2:
        return points
    lengths = np.linalg.norm(np.diff(points, axis=0), axis=1)
    counts = np.maximum(np.ceil(lengths / step_mm).astype(np.intp), 1)
    total = int(counts.sum())
    index = np.repeat(np.arange(len(counts)), counts)
    starts = np.repeat(np.cumsum(counts) - counts, counts)
    fraction = (np.arange(total) - starts + 1) / counts[index]
    inserted = points[index] + (points[index + 1] - points[index]) * fraction[:, None]
    return np.vstack([points[:1], inserted])


def _length(points: NDArray[np.float64]) -> float:
    """Polyline length, mm."""
    if len(points) < 2:
        return 0.0
    return float(np.linalg.norm(np.diff(points, axis=0), axis=1).sum())
