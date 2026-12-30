"""What a balanced part remembers: where it was balanced, about which axis, and how.

Context:
    Balancing parts that spin (owner, 2026-12-30; ADR-0030). The result belongs to the
    part: it is saved with it, copies keep it, and it moves and turns with it on the bed.
    ``anticline.balance`` works it out; the slicer only reads it. This module holds the
    data, because ``Body`` refers to it.

    To keep the balance, every line inside the part has to stay where it was, seen from
    the part. So the slicer plans such a part where it was balanced (``Balance.home``)
    and puts the finished lines where the part is now (``transform.BedMove``).

Conventions:
    mm. The widths are in bed coordinates (ADR-0004) at the time the part was balanced; the
    axis is in the part's own frame, so it stays in its bore if the part is tilted.
"""

from __future__ import annotations

import enum
import math
from dataclasses import dataclass
from typing import Final

import numpy as np
from numpy.typing import NDArray

from anticline.model.transform import Transform

MAX_NODES: Final = 50_000
"""Most points a ``WidthField`` may have: a guard for files, above what is made here."""
SHARE_DIGITS: Final = 4
"""Decimals of a share that are kept, in a file and in what is made here, so saving a part
changes nothing. The last one is less than a tenth of a micrometer of line width."""

SHARE_RANGE: Final = (0.5, 2.0)
"""Smallest and largest share of the line width that is made here or read from a file."""


class BalanceGoal(enum.StrEnum):
    """What may happen to the part's weight (owner, 2026-12-30)."""

    EITHER = "either"
    """Add and take away, with the least change in all."""
    ADD = "add"
    REMOVE = "remove"
    WEIGHT = "weight"
    """Add and take away so that the part gets a wanted weight."""


@dataclass(frozen=True, slots=True, eq=False)
class WidthField:
    """How wide the lines of sparse infill are, as a share of the usual width.

    Context:
        The first way to move weight inside a part (ADR-0030). A share is kept for the
        points of a grid, and changes evenly between them, so a line gets wider and
        narrower gradually and the flow never jumps.

    Attributes:
        origin: The grid's first point, mm, float64 (3,).
        cell_mm: Distance between neighbouring points, mm, the same in X, Y and Z.
        shares: Share of the line width at each point, float64 (nx, ny, nz), at least
            2 each way; 1 is the usual width.

    Raises:
        ValueError: From ``__post_init__`` if a value isn't usable.
    """

    origin: NDArray[np.float64]
    cell_mm: float
    shares: NDArray[np.float64]

    def __post_init__(self) -> None:
        if self.origin.shape != (3,) or not np.isfinite(self.origin).all():
            raise ValueError("a width field needs a finite origin (3,)")
        if not (math.isfinite(self.cell_mm) and self.cell_mm > 0.0):
            raise ValueError(f"a width field's cell must be > 0 mm, got {self.cell_mm!r}")
        if self.shares.ndim != 3 or min(self.shares.shape) < 2 or self.shares.size > MAX_NODES:
            raise ValueError(f"a width field can't have the shape {self.shares.shape}")
        if not np.isfinite(self.shares).all() or self.shares.min() <= 0.0:
            raise ValueError("every share of a width field must be a number above 0")

    def __eq__(self, other: object) -> bool:
        """Equal if every number is."""
        if not isinstance(other, WidthField):
            return NotImplemented
        return self is other or (
            self.cell_mm == other.cell_mm
            and np.array_equal(self.origin, other.origin)
            and np.array_equal(self.shares, other.shares)
        )

    __hash__ = None  # type: ignore[assignment]  # numpy content: unhashable

    def corners(self, points: NDArray[np.float64]) -> tuple[NDArray[np.int64], NDArray[np.float64]]:
        """The grid points around each point, and how much each of them counts.

        Args:
            points: float64 (n, 3), mm.

        Returns:
            (index into ``shares.ravel()`` int64 (n, 8), weight float64 (n, 8)). The
            weights are >= 0 and add up to 1. A point outside the grid counts as the
            nearest one on its surface.
        """
        size = np.array(self.shares.shape)
        at = np.clip((points - self.origin) / self.cell_mm, 0.0, size - 1.0)
        low = np.minimum(np.floor(at).astype(np.int64), size - 2)
        part = at - low
        index = np.zeros((len(points), 8), dtype=np.int64)
        weight = np.ones((len(points), 8))
        for k in range(8):
            step = np.array([k >> 2 & 1, k >> 1 & 1, k & 1])
            i = low + step
            index[:, k] = (i[:, 0] * size[1] + i[:, 1]) * size[2] + i[:, 2]
            weight[:, k] = np.where(step == 1, part, 1.0 - part).prod(axis=1)
        return index, weight

    def at(self, points: NDArray[np.float64]) -> NDArray[np.float64]:
        """The share of the usual line width at each of the points (n, 3)."""
        index, weight = self.corners(points)
        out: NDArray[np.float64] = (self.shares.ravel()[index] * weight).sum(axis=1)
        return out


@dataclass(frozen=True, slots=True, eq=False)
class Balance:
    """How a part was balanced.

    Attributes:
        home: Its placement at the time.
        axis_point: A point on the axis, in the part's own frame, mm, float64 (3,).
        axis_direction: Unit vector along it, in the same frame, float64 (3,).
        goal: What was asked for.
        widths: The line widths that balance it.
        target_g: The wanted weight, g, with ``BalanceGoal.WEIGHT``; else None.
        fingerprint: Of everything the answer depends on; "" if it wasn't taken.
    """

    home: Transform
    axis_point: NDArray[np.float64]
    axis_direction: NDArray[np.float64]
    goal: BalanceGoal
    widths: WidthField
    target_g: float | None = None
    fingerprint: str = ""

    def __eq__(self, other: object) -> bool:
        """Equal if every value is."""
        if not isinstance(other, Balance):
            return NotImplemented
        return self is other or (
            (self.goal, self.target_g, self.fingerprint)
            == (other.goal, other.target_g, other.fingerprint)
            and self.home == other.home
            and np.array_equal(self.axis_point, other.axis_point)
            and np.array_equal(self.axis_direction, other.axis_direction)
            and self.widths == other.widths
        )

    __hash__ = None  # type: ignore[assignment]  # numpy content: unhashable
