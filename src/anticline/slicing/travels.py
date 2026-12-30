"""Lifts travels over parts that were laid out separately and stand higher.

Context:
    Parts with anchors and balanced parts are planned one by one, and their layers are then
    printed in turns. A curved layer climbs, so one part can stand several millimetres above
    the layer another one is at. The planner lifts a travel over the part it plans
    (``planner._travel``), but knows nothing about the others: until 0.1.0b6 a travel past a
    higher part ran into it. The collision check found that, so such a plate couldn't be
    exported (found 2026-12-30 with test C1, nine blocks with curved tops).

Algorithm:
    A lifted travel, as ``planner._travel`` makes them, is three moves: straight up, level
    across, down. Other travels stay as they are. For each one, the height every other part
    has reached by then is known. The way across has to stay above all of them, less what
    the head's free cone allows for the distance to the part's box. The box is that of the
    whole part, also of what is printed later, so a travel is sometimes lifted without need.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Sequence
from typing import Final

import numpy as np
from numpy.typing import NDArray

from anticline.toolpath.ir import Feature, Toolpath

_SAMPLE_MM: Final = 1.0
"""The way across is looked at this often."""
_AT_ONCE: Final = 20_000
"""Travels handled together, to keep the memory small."""
_SAME_MM: Final = 1e-9
"""Heights this close are the same."""


def clear_other_parts(
    toolpath: Toolpath,
    ends: Sequence[int],
    parts: Sequence[int],
    *,
    hop_mm: float,
    slope_limit_deg: float | None,
) -> Toolpath:
    """``toolpath`` with its lifted travels high enough to pass every other part.

    Args:
        toolpath: The whole plate, machine coordinates, mm.
        ends: For each planned layer, in print order, the row after its last one.
        parts: For each of them, which separately planned part it belongs to, from 0.
        hop_mm: How far a travel stays above what it passes.
        slope_limit_deg: The steepest layer the head allows: so much lower may a travel be
            per distance to a part. None: the head's shape isn't known, so a travel clears
            everything on the plate.

    Returns:
        The same object if nothing changes.

    Complexity:
        O(rows + lifted travels x millimetres x parts), and nothing for a single part.
    """
    count = max(parts, default=0) + 1
    if count < 2 or not len(toolpath):
        return toolpath
    pos = toolpath.pos
    job = np.searchsorted(np.asarray(ends), np.arange(len(pos)), side="right")
    own = np.asarray(parts)[np.minimum(job, len(parts) - 1)]
    printed = toolpath.feature != Feature.TRAVEL
    boxes, reached = _boxes_and_heights(pos, job, own, printed, len(parts), count)

    rows = _across(toolpath)
    others = reached[job[rows]]
    others[np.arange(len(rows)), own[rows]] = -np.inf
    low = others.max(axis=1) + hop_mm > pos[rows, 2] + _SAME_MM
    rows, others = rows[low], others[low]
    if not len(rows):
        return toolpath
    slope = 0.0 if slope_limit_deg is None else math.tan(math.radians(slope_limit_deg))
    need = np.concatenate(
        [
            _needed(pos, rows[i : i + _AT_ONCE], others[i : i + _AT_ONCE], boxes, slope)
            for i in range(0, len(rows), _AT_ONCE)
        ]
    )
    height = np.maximum(pos[rows, 2], need + hop_mm)
    if (height <= pos[rows, 2] + _SAME_MM).all():
        return toolpath
    raised = pos.copy()
    raised[rows, 2] = height
    raised[rows - 1, 2] = height
    return dataclasses.replace(toolpath, pos=raised)


def _boxes_and_heights(
    pos: NDArray[np.float64],
    job: NDArray[np.int64],
    own: NDArray[np.int64],
    printed: NDArray[np.bool_],
    jobs: int,
    count: int,
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """Each part's box from above (count, 2, 2), and how high it is after each job (jobs, count)."""
    boxes = np.full((count, 2, 2), np.inf)
    boxes[:, 1] = -np.inf
    heights = np.full((jobs, count), -np.inf)
    np.maximum.at(heights, (job[printed], own[printed]), pos[printed, 2])
    np.minimum.at(boxes[:, 0], own[printed], pos[printed, :2])
    np.maximum.at(boxes[:, 1], own[printed], pos[printed, :2])
    return boxes, np.maximum.accumulate(heights, axis=0)


def _across(toolpath: Toolpath) -> NDArray[np.int64]:
    """The rows that end the level part of a lifted travel (the row before starts it)."""
    pos = toolpath.pos
    travel = toolpath.feature == Feature.TRAVEL
    step = np.diff(pos, axis=0)
    level = travel[1:] & (step[:, 2] == 0.0) & (step[:, :2] != 0.0).any(axis=1)
    up = travel[1:] & (step[:, 2] >= 0.0) & (step[:, :2] == 0.0).all(axis=1)
    return np.flatnonzero(level[1:] & up[:-1]) + 2


def _needed(
    pos: NDArray[np.float64],
    rows: NDArray[np.int64],
    others: NDArray[np.float64],
    boxes: NDArray[np.float64],
    slope: float,
) -> NDArray[np.float64]:
    """The height (n,) each way across needs, without the hop."""
    a, b = pos[rows - 1, :2], pos[rows, :2]
    steps = np.ceil(np.linalg.norm(b - a, axis=1) / _SAMPLE_MM).astype(np.int64) + 1
    first = np.cumsum(steps) - steps
    which = np.repeat(np.arange(len(rows)), steps)
    share = (np.arange(int(steps.sum())) - first[which]) / np.maximum(steps[which] - 1, 1)
    points = a[which] + (b - a)[which] * share[:, None]
    most = np.full(len(points), -np.inf)
    for k, box in enumerate(boxes):
        if not np.isfinite(box).all():
            continue  # nothing of it is printed
        beside = np.maximum(np.maximum(box[0] - points, points - box[1]), 0.0)
        away = np.hypot(beside[:, 0], beside[:, 1])
        np.maximum(most, others[which, k] - slope * away, out=most)
    out: NDArray[np.float64] = np.maximum.reduceat(most, first)
    return out
