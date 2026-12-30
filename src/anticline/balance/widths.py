"""Balancing a part with the line width of its infill: where wider, where narrower.

Context:
    The first of the ways to move weight inside a part (owner, 2026-12-30; ADR-0030). It
    works with every infill pattern and adds no lines and no stops. The part is sliced
    once as usual, ``infill_effect`` says what a wider line at each place would do, and
    ``choose_widths`` picks the widths. The slicer then prints them (``slicing.widths``).

Theory:
    The cross-section of a bead grows evenly with its width (``bead_area``), and the lines
    stay where they are. So the weight, the first moments about the axis and the products
    of inertia are all sums over the points of the grid of ``change of the share x a
    number``. The best widths are therefore the answer of a linear program, exact and
    found in well under a second.

    Offset and wobble are both zero exactly when the first moments and the products of
    inertia are, whatever height the products are counted from (``spin``).

Conventions:
    mm and mm³, machine coordinates (ADR-0004). A share is a part of the usual line width,
    so "no change" is 1.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final

import numpy as np
from numpy.typing import NDArray

from anticline.balance.axis import Axis
from anticline.balance.mass import move_masses
from anticline.balance.solver import solve
from anticline.balance.spin import spin_of_beads
from anticline.model.balance import SHARE_DIGITS, SHARE_RANGE, BalanceGoal, WidthField
from anticline.slicing.widths import cut_even
from anticline.toolpath.ir import Feature, Toolpath

NARROWEST: Final = 0.875
"""Thinnest infill line, as a share of the nozzle's diameter: 0.35 mm with 0.4 mm."""
WIDEST: Final = 1.5
"""Widest infill line, as a share of the nozzle's diameter: 0.60 mm with 0.4 mm."""
FULLEST: Final = 0.9
"""Wider lines may fill this much of the space at most, so dense infill doesn't overflow."""
CELL_MM: Final = 5.0
"""Distance between the points of the width grid, for all but large parts."""
MAX_POINTS: Final = 20_000
"""A large part gets a coarser grid instead of more points than this."""
CLOSE_SHARE: Final = 0.999
"""If a part can't be balanced fully, this much of the best possible is aimed for: the last
bit would need every line at its limit."""


class BalanceError(ValueError):
    """The part can't be balanced as asked; ``str()`` is a message for the user."""


class WeightOutOfReach(BalanceError):  # noqa: N818 (a wish that can't be met, not a fault)
    """The wanted weight is more or less than the infill can give.

    Attributes:
        lowest_mm3: The least volume the part can have.
        highest_mm3: The most.
    """

    def __init__(self, lowest_mm3: float, highest_mm3: float) -> None:
        super().__init__("This weight can't be reached with the line width of the infill.")
        self.lowest_mm3 = lowest_mm3
        self.highest_mm3 = highest_mm3


@dataclass(frozen=True, slots=True, eq=False)
class InfillEffect:
    """What wider infill lines at each point of a grid do to a part.

    Attributes:
        field: The grid, with every share at 1.
        volume: Plastic added by one more line width at each point, mm³, float64 (n,),
            in the order of ``field.shares.ravel()``.
        moments: First moments about the axis added, mm⁴, float64 (n, 2), along the two
            directions of ``Axis.across``.
        products: Products of inertia added, mm⁵, float64 (n, 2), the same way, with
            heights counted from the part's center of mass.
        base: The same four numbers for the part as it is, float64 (4,).
        volume_mm3: The part's printed volume.
        width_mm: Narrowest and widest line of its infill.
    """

    field: WidthField
    volume: NDArray[np.float64]
    moments: NDArray[np.float64]
    products: NDArray[np.float64]
    base: NDArray[np.float64]
    volume_mm3: float
    width_mm: tuple[float, float]


@dataclass(frozen=True, slots=True, eq=False)
class WidthPlan:
    """The chosen line widths.

    Attributes:
        field: They, for the slicer.
        corrected: How much of the offset and the wobble they take away: 1 is all.
        added_mm3: Plastic added where lines get wider.
        removed_mm3: Plastic left out where they get narrower, >= 0.
    """

    field: WidthField
    corrected: float
    added_mm3: float
    removed_mm3: float


def infill_effect(toolpath: Toolpath, moves: NDArray[np.bool_], axis: Axis) -> InfillEffect | None:
    """What the line width of a part's sparse infill can do; None if it has none.

    Args:
        toolpath: The part sliced with its usual widths.
        moves: Which moves belong to the part, bool (n,).
        axis: What it spins about, machine coordinates.

    Algorithm:
        Cuts each infill line into the pieces the slicer will make, where the width
        changes evenly. On a piece the added cross-section goes evenly from ``a0`` to
        ``a1``, so its integrals with the position across the axis (``r``) and along it
        (``t``) have closed forms. Each end counts for the eight grid points around it.

    Complexity:
        O(infill length / STEP_MM).
    """
    infill = np.flatnonzero(moves & (toolpath.feature[1:] == Feature.SPARSE_INFILL))
    volumes, centers = move_masses(toolpath)
    ends = np.diff(toolpath.pos, axis=0)
    spin = spin_of_beads(volumes[moves], centers[moves], ends[moves], axis)
    if spin is None or not len(infill):
        return None
    across = axis.across()
    middle = float(volumes[moves] @ ((centers[moves] - axis.point) @ axis.direction))
    middle /= spin.volume_mm3

    of, start, end = cut_even(np.linalg.norm(ends[infill], axis=1))
    row = infill[of]
    length = (end - start) * np.linalg.norm(ends[row], axis=1)
    height = toolpath.height.astype(np.float64)
    width = toolpath.width.astype(np.float64)
    spots, tall, wide = [], [], []
    for share in (start, end):
        spots.append(toolpath.pos[row] + share[:, None] * ends[row])
        tall.append(height[row] + share * (height[row + 1] - height[row]))
        wide.append(width[row] + share * (width[row + 1] - width[row]))
    grid = _grid(np.concatenate(spots))

    t, r = [], []  # along the axis and across it, of the middle of the bead
    for spot, h in zip(spots, tall, strict=True):
        from_axis = spot - axis.point
        from_axis[:, 2] -= h / 2.0
        t.append((from_axis @ axis.direction - middle)[:, None])
        r.append(from_axis @ across.T)
    volume = np.zeros(grid.shares.size)
    moments = np.zeros((grid.shares.size, 2))
    products = np.zeros((grid.shares.size, 2))
    for here, there in ((0, 1), (1, 0)):
        # What a cross-section that is 1 here and 0 at the other end adds.
        area = (length * tall[here] * wide[here])[:, None]
        first = area * (r[here] / 3.0 + r[there] / 6.0)
        second = area * (t[here] * (3.0 * r[here] + r[there]) + t[there] * (r[here] + r[there]))
        second /= 12.0
        index, weight = grid.corners(spots[here])
        np.add.at(volume, index, weight * area / 2.0)
        for k in range(2):
            np.add.at(moments[:, k], index, weight * first[:, k : k + 1])
            np.add.at(products[:, k], index, weight * second[:, k : k + 1])
    base = np.concatenate([spin.volume_mm3 * (across @ spin.offset_mm), across @ spin.wobble_mm5])
    widths = np.concatenate(wide)
    return InfillEffect(
        grid,
        volume,
        moments,
        products,
        base,
        spin.volume_mm3,
        (float(widths.min()), float(widths.max())),
    )


def share_limits(effect: InfillEffect, nozzle_mm: float, density_pct: float) -> tuple[float, float]:
    """Smallest and largest share of the line width that prints well.

    Args:
        effect: From ``infill_effect``.
        nozzle_mm: Diameter of the nozzle.
        density_pct: Density of the infill.

    Returns:
        (lowest <= 1, highest >= 1): the usual width is always allowed. Both stay inside
        ``SHARE_RANGE``, so that a project file can keep what is chosen.
    """
    narrow, wide = effect.width_mm
    low = min(NARROWEST * nozzle_mm / narrow, 1.0)
    high = min(WIDEST * nozzle_mm / wide, FULLEST * 100.0 / max(density_pct, 1e-9))
    return max(low, SHARE_RANGE[0]), min(max(high, 1.0), SHARE_RANGE[1])


def choose_widths(
    effect: InfillEffect,
    limits: tuple[float, float],
    goal: BalanceGoal,
    target_mm3: float | None = None,
) -> WidthPlan:
    """The widths that balance the part with the least plastic added and left out.

    Args:
        effect: From ``infill_effect``.
        limits: Lowest and highest share, from ``share_limits``.
        goal: What may happen to the weight.
        target_mm3: The volume the part should have, with ``BalanceGoal.WEIGHT``.

    Returns:
        The plan. If the part can't be balanced fully this way, ``corrected`` is below 1
        and the offset and the wobble get smaller by the same share.

    Raises:
        WeightOutOfReach: If the infill can't give the wanted weight.
        BalanceError: If nothing can be done at all.

    Algorithm:
        First finds the largest share ``s`` of the correction that is possible, then the
        cheapest way to get it. Both are linear programs with one unknown for "wider" and
        one for "narrower" at each point of the grid.
    """
    low, high = limits
    down = 0.0 if goal is BalanceGoal.ADD else 1.0 - low
    up = 0.0 if goal is BalanceGoal.REMOVE else high - 1.0
    used = np.flatnonzero(effect.volume > 1e-9 * effect.volume.sum())
    cost = effect.volume[used]
    rows = np.concatenate([effect.moments[used], effect.products[used]], axis=1).T
    need = -effect.base
    change = None
    if goal is BalanceGoal.WEIGHT:
        if target_mm3 is None:
            raise ValueError("a wanted weight needs target_mm3")
        change = target_mm3 - effect.volume_mm3
        least, most = -down * float(cost.sum()), up * float(cost.sum())
        if not least <= change <= most:
            raise WeightOutOfReach(effect.volume_mm3 + least, effect.volume_mm3 + most)
    if up + down <= 0.0:
        raise BalanceError("The infill lines can't get any wider or narrower.")

    # Rows of different units: count each as a share of what it could change at most.
    scale = np.abs(rows).sum(axis=1) * max(up, down)
    scale[scale == 0.0] = 1.0
    rows, need = rows / scale[:, None], need / scale
    both = np.concatenate([rows, -rows], axis=1)
    room = np.concatenate([np.full(len(used), up), np.full(len(used), down)])
    corrected = _most(both, need, room, cost, change)
    if corrected <= 0.0:
        raise BalanceError("The infill can't move the weight the way this part needs it.")
    amount = _cheapest(both, need * corrected, room, cost, change)
    wider, narrower = amount[: len(used)], amount[len(used) :]
    shares = np.ones(effect.field.shares.size)
    shares[used] += wider - narrower
    shares = np.round(shares, SHARE_DIGITS)
    field = WidthField(
        effect.field.origin, effect.field.cell_mm, shares.reshape(effect.field.shares.shape)
    )
    step = shares[used] - 1.0
    return WidthPlan(
        field, corrected, float(cost @ np.maximum(step, 0.0)), float(cost @ np.maximum(-step, 0.0))
    )


def _grid(points: NDArray[np.float64]) -> WidthField:
    """A grid of ones around ``points`` (n, 3), with cells of ``CELL_MM`` or larger."""
    low, high = points.min(axis=0), points.max(axis=0)
    cell = CELL_MM
    while True:
        # Two points at least, and the last one on or beyond the far side.
        count = np.maximum(np.ceil((high - low) / cell - 1e-9).astype(np.int64) + 1, 2)
        if math.prod(count.tolist()) <= MAX_POINTS:
            break
        cell *= 1.1
    origin = (low + high - (count - 1) * cell) / 2.0
    return WidthField(origin, cell, np.ones(tuple(count.tolist())))


def _most(
    rows: NDArray[np.float64],
    need: NDArray[np.float64],
    room: NDArray[np.float64],
    cost: NDArray[np.float64],
    change: float | None,
) -> float:
    """The largest share of ``need`` that is possible, from 0 to 1.

    Args:
        rows: Effect of each unknown on what has to be corrected, float64 (4, 2n).
        need: The full correction, float64 (4,).
        room: Upper limit of each unknown, float64 (2n,); the lower one is 0.
        cost: Volume of each grid point, float64 (n,).
        change: The wanted change of the volume, or None.
    """
    equal = np.concatenate([rows, -need[:, None]], axis=1)
    right = np.zeros(4)
    if change is not None:
        total = cost.sum()
        equal = np.vstack([equal, np.concatenate([cost, -cost, [0.0]]) / total])
        right = np.append(right, change / total)
    aim = np.zeros(equal.shape[1])
    aim[-1] = -1.0
    bounds = np.stack([np.zeros(len(aim)), np.append(room, 1.0)], axis=1)
    best = solve(aim, equal, right, bounds)
    if best is None:
        return 0.0
    share = float(best[-1])
    return 1.0 if share > 1.0 - 1e-6 else max(share, 0.0) * CLOSE_SHARE


def _cheapest(
    rows: NDArray[np.float64],
    need: NDArray[np.float64],
    room: NDArray[np.float64],
    cost: NDArray[np.float64],
    change: float | None,
) -> NDArray[np.float64]:
    """The unknowns that give ``need`` with the least volume moved, float64 (2n,)."""
    total = cost.sum()
    equal, right = rows, need
    if change is not None:
        equal = np.vstack([equal, np.concatenate([cost, -cost]) / total])
        right = np.append(right, change / total)
    bounds = np.stack([np.zeros(len(room)), room], axis=1)
    best = solve(np.concatenate([cost, cost]) / total, equal, right, bounds)
    if best is None:
        raise BalanceError("The infill can't move the weight the way this part needs it.")
    out: NDArray[np.float64] = np.clip(best, 0.0, room)
    return out
