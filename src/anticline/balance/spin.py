"""How well a part is balanced about an axis: offset and wobble, from its toolpath.

Context:
    Balancing parts that spin (owner, 2026-12-30; ADR-0030). A spinning part shakes for two
    reasons. Its center of mass can lie beside the axis (the offset), which pulls sideways.
    And weight on opposite sides can sit at different heights, which tilts the axis to and
    fro even without an offset (the wobble).

Theory:
    For a unit axis direction ``d`` every bit of plastic ``dm`` has a position ``t`` along
    the axis, counted from the center of mass, and a vector ``r`` straight across from the
    axis. The offset is ``sum(r dm) / m``. The wobble is ``sum(t r dm)``: for an upright
    axis its parts are the products of inertia Ixz and Iyz. Both are vectors across the
    axis that turn with the part, and at the angular speed w they load the bearings with
    the force ``m w² offset`` and the couple ``w² wobble``. A part is balanced when both
    are zero.

Conventions:
    mm and mm³, machine coordinates (ADR-0004). Volumes stand in for weights, so multiply
    by the density (and the flow ratio) for grams.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from anticline.balance.axis import Axis
from anticline.balance.mass import move_masses
from anticline.toolpath.ir import Toolpath


@dataclass(frozen=True, slots=True, eq=False)
class Spin:
    """How a part sits about an axis.

    Attributes:
        volume_mm3: Volume of its printed lines (before the flow ratio).
        offset_mm: From the axis straight across to the center of mass, float64 (3,).
        wobble_mm5: Products of inertia about the axis, mm³ of plastic times mm², as a
            vector across the axis, float64 (3,).
        center_mm: The center of mass, machine coordinates, float64 (3,).
    """

    volume_mm3: float
    offset_mm: NDArray[np.float64]
    wobble_mm5: NDArray[np.float64]
    center_mm: NDArray[np.float64]

    def force_n(self, rpm: float, density_g_cm3: float, flow_ratio: float = 1.0) -> float:
        """Sideways pull on the axle at a speed, N."""
        kilograms = self.volume_mm3 * flow_ratio * density_g_cm3 * 1e-6
        return kilograms * float(np.linalg.norm(self.offset_mm)) * 1e-3 * _per_second(rpm) ** 2

    def couple_n_mm(self, rpm: float, density_g_cm3: float, flow_ratio: float = 1.0) -> float:
        """Tilting couple on the axle at a speed, N mm."""
        kg_mm2 = float(np.linalg.norm(self.wobble_mm5)) * flow_ratio * density_g_cm3 * 1e-6
        return kg_mm2 * 1e-3 * _per_second(rpm) ** 2


def spin_of(toolpath: Toolpath, moves: NDArray[np.bool_], axis: Axis) -> Spin | None:
    """Offset and wobble of the chosen moves about ``axis``; None if they print nothing.

    Args:
        toolpath: The slice of a plate.
        moves: Which moves belong to the part, bool (n,), such as
            ``part_of_moves(toolpath, bodies) == i``.
        axis: What the part spins about, machine coordinates.
    """
    volumes, centers = move_masses(toolpath)
    lengths = np.diff(toolpath.pos, axis=0)
    return spin_of_beads(volumes[moves], centers[moves], lengths[moves], axis)


def spin_of_beads(
    volumes: NDArray[np.float64],
    centers: NDArray[np.float64],
    lengths: NDArray[np.float64],
    axis: Axis,
) -> Spin | None:
    """The same for beads given by volume (n,), center (n, 3) and end minus start (n, 3).

    Algorithm:
        Sums over the beads. A bead isn't a point: if it runs both along and across the
        axis, its own length adds ``v dt dr / 12`` to the wobble (an even bead; one that
        changes its cross-section differs by a hair).
    """
    volume = float(volumes.sum())
    if volume <= 0.0:
        return None
    share = volumes / volume
    d = axis.direction
    from_axis = centers - axis.point
    along = from_axis @ d
    across = from_axis - along[:, None] * d
    offset = share @ across
    along = along - share @ along
    run = lengths @ d
    sideways = lengths - run[:, None] * d
    wobble = (volumes * along) @ across + (volumes * run / 12.0) @ sideways
    return Spin(volume, offset, wobble, share @ centers)


def _per_second(rpm: float) -> float:
    """Angular speed, rad/s."""
    return rpm * 2.0 * math.pi / 60.0
