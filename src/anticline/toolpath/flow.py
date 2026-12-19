"""Flow along a toolpath: bead height and volumetric rate at every extrusion vertex (S17).

Context:
    PLAN S17 asks to "review the flow plots for thickness transitions". On a curved
    layer the bead height changes along a line, and with it the extrusion rate
    (ADR-0010 §6). These numbers drive the Preview's colour modes (bead height,
    flow) and the test-print summaries, so a sudden jump shows up before a print.

    Flow at a vertex is the bead's cross-section area there (``bead_area``) times
    the feed of the move. A move therefore has a start flow and an end flow; within
    a line they differ only as much as the gap does, and the planner keeps that
    under 3% per segment (``slicing.lift``).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from anticline.toolpath.ir import Toolpath, bead_area


@dataclass(frozen=True, slots=True)
class MoveValues:
    """A value at the start and end of every extrusion move, in print order.

    Attributes:
        moves: Index of each extrusion move (it ends at row ``moves + 1``), intp (m,).
        start: The value at each move's start, float64 (m,).
        end: The value at each move's end, float64 (m,).
    """

    moves: NDArray[np.intp]
    start: NDArray[np.float64]
    end: NDArray[np.float64]


def move_heights(toolpath: Toolpath) -> MoveValues:
    """Bead height at both ends of every extrusion move, mm."""
    moves = np.flatnonzero(toolpath.extruding).astype(np.intp)
    height = toolpath.height.astype(np.float64)
    return MoveValues(moves, height[moves], height[moves + 1])


def move_flows(toolpath: Toolpath) -> MoveValues:
    """Volumetric flow at both ends of every extrusion move, mm³/s.

    The move's feed (``feed[move + 1]``) times the bead area at each end.
    """
    moves = np.flatnonzero(toolpath.extruding).astype(np.intp)
    area = bead_area(toolpath.width, toolpath.height)
    feed = toolpath.feed[moves + 1].astype(np.float64)
    return MoveValues(moves, area[moves] * feed, area[moves + 1] * feed)


@dataclass(frozen=True, slots=True)
class FlowSummary:
    """What a toolpath's flow looks like, for the Preview card and test prints.

    Attributes:
        height_min_mm: Thinnest bead, mm.
        height_max_mm: Thickest bead, mm.
        flow_min_mm3_s: Lowest flow while extruding, mm³/s.
        flow_max_mm3_s: Highest flow, mm³/s (compare with the hot end's limit).
        step_max_share: Largest flow change within one move, as a share of the
            larger end (0.03 = 3%). This is the thickness transition along a line.
        changing_moves: Extrusion moves whose bead height changes along them.
    """

    height_min_mm: float
    height_max_mm: float
    flow_min_mm3_s: float
    flow_max_mm3_s: float
    step_max_share: float
    changing_moves: int


def flow_summary(toolpath: Toolpath) -> FlowSummary | None:
    """The flow numbers of a toolpath, or None if it extrudes nothing."""
    heights = move_heights(toolpath)
    if len(heights.moves) == 0:
        return None
    flows = move_flows(toolpath)
    larger = np.maximum(np.maximum(flows.start, flows.end), 1e-12)
    step = np.abs(flows.end - flows.start) / larger
    both_h = np.concatenate([heights.start, heights.end])
    both_f = np.concatenate([flows.start, flows.end])
    return FlowSummary(
        height_min_mm=float(both_h.min()),
        height_max_mm=float(both_h.max()),
        flow_min_mm3_s=float(both_f.min()),
        flow_max_mm3_s=float(both_f.max()),
        step_max_share=float(step.max()),
        changing_moves=int(np.count_nonzero(np.abs(heights.end - heights.start) > 1e-6)),
    )


def summary_lines(summary: FlowSummary) -> list[str]:
    """Plain-text lines for a summary (the viewport font has no special signs)."""
    return [
        f"Bead height {summary.height_min_mm:.3f} to {summary.height_max_mm:.3f} mm",
        f"Flow {summary.flow_min_mm3_s:.1f} to {summary.flow_max_mm3_s:.1f} mm3/s",
        f"Largest change along a move {100 * summary.step_max_share:.1f}% "
        f"({summary.changing_moves:,} moves change height)",
    ]
