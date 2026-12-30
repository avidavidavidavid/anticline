"""Sparse infill lines that get wider and narrower along their way.

Context:
    How a balanced part gets its weight in the right places (ADR-0030): a ``WidthField``
    says how wide the lines are at each point of the part. ``anticline.balance`` works the
    field out from the same pieces that ``vary_width`` makes here (``cut_even``), so
    what it calculates is exactly what is printed.
"""

from __future__ import annotations

from typing import Final

import numpy as np
from numpy.typing import NDArray

from anticline.model.balance import WidthField

STEP_MM: Final = 2.0
"""Longest piece of a line with varying width, mm: between its ends the width changes
evenly, which is close to the field while this is less than half its cell."""
SAME_WIDTH_MM: Final = 1e-7
"""A corner is left out if the width there is this close to even without it."""


def cut_even(
    lengths: NDArray[np.float64],
) -> tuple[NDArray[np.int64], NDArray[np.float64], NDArray[np.float64]]:
    """Cut each length into equal pieces no longer than ``STEP_MM``.

    Args:
        lengths: float64 (n,), mm.

    Returns:
        For each piece, in order: which length it is of, int64 (m,), and where on it the
        piece starts and ends, as shares from 0 to 1, float64 (m,) each.
    """
    count = np.maximum(np.ceil(lengths / STEP_MM - 1e-9), 1.0).astype(np.int64)
    of = np.repeat(np.arange(len(count)), count)
    first = np.cumsum(count) - count
    k = np.arange(len(of)) - first[of]
    return of, k / count[of], (k + 1) / count[of]


def split_even(
    points: NDArray[np.float64], heights: NDArray[np.float64]
) -> tuple[NDArray[np.float64], NDArray[np.float64], NDArray[np.bool_]]:
    """A line with corners added so that no piece is longer than ``STEP_MM``.

    Args:
        points: The line, float64 (k, 3), k >= 2, mm.
        heights: Bead height at each corner, float64 (k,), mm.

    Returns:
        (points (m, 3), heights (m,), which corners were there before (m,)); each piece
        is cut into equal parts (``cut_even``), with the height changing evenly along it.
    """
    run = np.diff(points, axis=0)
    of, start, _end = cut_even(np.linalg.norm(run, axis=1))
    out = np.concatenate([points[of] + start[:, None] * run[of], points[-1:]])
    high = np.concatenate([heights[of] + start * np.diff(heights)[of], heights[-1:]])
    return out, high, np.append(start == 0.0, True)


def vary_width(
    points: NDArray[np.float64],
    heights: NDArray[np.float64],
    width_mm: float,
    field: WidthField,
) -> tuple[NDArray[np.float64], NDArray[np.float64], NDArray[np.float64]]:
    """A line of sparse infill with the widths of ``field``.

    Args:
        points: The line, float64 (k, 3), k >= 2, mm.
        heights: Bead height at each corner, float64 (k,), mm.
        width_mm: The usual line width.
        field: The share of it at each point, in the same coordinates.

    Returns:
        (points (m, 3), heights (m,), widths (m,)). Corners that the width doesn't need
        are left out again, so a line with one width stays as it was.
    """
    many, high, old = split_even(points, heights)
    width = width_mm * field.at(many)
    if len(many) > 2:
        # Pieces between two old corners are equally long, so "even" is the mean.
        bend = np.abs(width[1:-1] - (width[:-2] + width[2:]) / 2.0) > SAME_WIDTH_MM
        keep = old.copy()
        keep[1:-1] |= bend
        many, high, width = many[keep], high[keep], width[keep]
    return many, high, width
