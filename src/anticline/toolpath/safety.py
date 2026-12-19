"""Safety checks on a toolpath before it becomes G-code (S10-lite).

Context:
    Bambu's start G-code turns the printer's soft endstops off for the whole print
    (``M211 X0 Y0 Z0``; research bambu-a1-mini.md §7.5), so **this module is the only
    guard** against moves off the bed or into it. The fast path to the first print
    (PLAN, agreed 2026-12-05) puts it before any export:

    - ``check_toolpath`` lists every move outside the build volume (X/Y on the bed,
      0 <= Z <= Z max), inside a keep-out box, or with impossible values. Export is
      blocked while the list is not empty.
    - ``capped_feeds`` lowers each move's feed so that no axis exceeds its speed
      limit. This is the S10 "feed cap from Z speed" rule (v_xy <= v_z,max / tan θ,
      travel included) generalised to every axis; the post-processor always writes
      the capped feeds, so the printer never has to clamp.

    Purge and wipe moves outside the bed belong to the start/end templates, which
    are not part of the toolpath and are checked separately (golden tests).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

import numpy as np
from numpy.typing import NDArray

from anticline.machine.config import MachineConfig
from anticline.toolpath.ir import Toolpath

EDGE_TOLERANCE_MM: Final = 1e-6
"""Positions this close outside a limit still count as inside (rounding)."""
MAX_WIDTH_NOZZLES: Final = 3.0
"""An extrusion wider than this many nozzle diameters is refused (no slicer setting
asks for it; a NaN or absurd value from a bug or a crafted project would)."""
MAX_REPORTED: Final = 50
"""At most this many violations are listed; the total is still counted."""


@dataclass(frozen=True, slots=True)
class Violation:
    """One unsafe vertex.

    Attributes:
        row: Toolpath row (vertex) index.
        position: The vertex, mm (x, y, z).
        reason: What is wrong, for the user.
    """

    row: int
    position: tuple[float, float, float]
    reason: str


@dataclass(frozen=True, slots=True)
class SafetyReport:
    """The result of ``check_toolpath``.

    Attributes:
        violations: The first ``MAX_REPORTED`` problems, in toolpath order.
        total: How many vertices failed in all.
    """

    violations: tuple[Violation, ...]
    total: int

    @property
    def ok(self) -> bool:
        """True if the toolpath may be exported."""
        return self.total == 0

    def summary(self) -> str:
        """A short, readable description of the problems (empty if ``ok``)."""
        if self.ok:
            return ""
        lines = [f"{self.total} move(s) are unsafe; the first:"]
        for v in self.violations[:5]:
            x, y, z = v.position
            lines.append(f"  move {v.row}: {v.reason} at X{x:.2f} Y{y:.2f} Z{z:.2f}")
        return "\n".join(lines)


def check_toolpath(toolpath: Toolpath, machine: MachineConfig) -> SafetyReport:
    """Find every vertex the printer must not be sent to.

    Args:
        toolpath: The planned moves (machine coordinates, mm).
        machine: The target machine (build volume, keep-outs).

    Returns:
        The violations, in toolpath order.

    Algorithm:
        Vectorized per-vertex tests: X in [0, build X], Y in [0, build Y],
        Z in [0, build Z] (the printable box; the bed origin is its front-left
        corner, ADR-0004). Keep-out boxes are tested per **move** (the segment
        ending at each row, ``moves_through_box``), so a move whose ends are both
        outside a box but which crosses it is caught (security audit F2, review
        finding 5). For extrusion moves the width must be finite, positive and at
        most ``MAX_WIDTH_NOZZLES`` nozzles, and the height finite, positive and at
        most the larger of the machine's largest layer height and its nozzle
        diameter; every move's feed must be finite and positive (audit F6). That
        bound is an anti-garbage limit on untrusted files, not the planar layer
        height: a wave-overhang band is a deliberate monolayer at the nozzle
        diameter (ADR-0014), and planar slices are already held to the machine's
        layer range by the slicer.
    """
    pos = toolpath.pos
    n = len(pos)
    reasons: list[NDArray[np.bool_]] = []
    labels: list[str] = []
    volume = machine.build_volume
    tol = EDGE_TOLERANCE_MM
    for axis, size, name in ((0, volume.x_mm, "X"), (1, volume.y_mm, "Y")):
        reasons.append((pos[:, axis] < -tol) | (pos[:, axis] > size + tol))
        labels.append(f"{name} is off the bed (0 to {size:g} mm)")
    reasons.append(pos[:, 2] < -tol)
    labels.append("Z is below the bed")
    reasons.append(pos[:, 2] > volume.z_mm + tol)
    labels.append(f"Z is above the build height ({volume.z_mm:g} mm)")
    for box in machine.keepouts:
        lo, hi = np.asarray(box.min_mm), np.asarray(box.max_mm)
        inside = np.all((pos > lo) & (pos < hi), axis=1)
        if n > 1:
            inside[1:] |= moves_through_box(pos[:-1], pos[1:], lo, hi)
        reasons.append(inside)
        labels.append(f"inside the keep-out zone {box.name!r}")
    if n > 1:
        extruding = np.concatenate([[False], toolpath.extruding])
        width = toolpath.width.astype(np.float64)
        height = toolpath.height.astype(np.float64)
        max_width = MAX_WIDTH_NOZZLES * machine.toolheads[0].nozzle_diameter_mm
        max_height = max(machine.layer_height.max_mm, machine.toolheads[0].nozzle_diameter_mm) + tol
        # NaN fails every comparison, so "not (0 < v <= max)" also catches it.
        bad_width = ~((width > 0) & (width <= max_width))
        bad_height = ~((height > 0) & (height <= max_height))
        reasons.append(extruding & (bad_width | bad_height))
        labels.append("extrusion width or height out of range")
        moving = np.concatenate([[False], np.ones(n - 1, dtype=bool)])
        feed = toolpath.feed.astype(np.float64)
        reasons.append(moving & ~((feed > 0) & np.isfinite(feed)))
        labels.append("move with no valid speed")
    bad = np.zeros(n, dtype=bool)
    for mask in reasons:
        bad |= mask
    rows = np.flatnonzero(bad)
    found: list[Violation] = []
    for row in rows[:MAX_REPORTED]:
        reason = next(label for mask, label in zip(reasons, labels, strict=True) if mask[row])
        x, y, z = (float(c) for c in pos[row])
        found.append(Violation(int(row), (x, y, z), reason))
    return SafetyReport(tuple(found), len(rows))


def moves_through_box(
    start: NDArray[np.float64],
    end: NDArray[np.float64],
    lo: NDArray[np.float64],
    hi: NDArray[np.float64],
) -> NDArray[np.bool_]:
    """Which straight moves pass through the inside of an axis-aligned box.

    Args:
        start: Move start points, mm, float64 (k, 3).
        end: Move end points, mm, float64 (k, 3).
        lo: The box's minimum corner, mm (3,).
        hi: The box's maximum corner, mm (3,).

    Returns:
        bool (k,): True where some stretch of the move of positive length lies
        strictly inside the box (touching its surface doesn't count, as for
        vertices).

    Algorithm:
        Slab test (Kay and Kajiya): along each axis the move is inside the slab
        for parameters t between (lo - p0)/d and (hi - p0)/d; the move is inside
        the box where all three intervals and [0, 1] overlap. A move parallel to a
        slab is inside it for all t if it starts strictly inside, else never.

    Complexity:
        O(k).
    """
    d = end - start
    t_in = np.zeros(len(start))
    t_out = np.ones(len(start))
    flat = np.abs(d) < 1e-12
    with np.errstate(divide="ignore", invalid="ignore"):
        t1 = (lo - start) / d
        t2 = (hi - start) / d
    for axis in range(3):
        f = flat[:, axis]
        enter = np.where(f, -np.inf, np.minimum(t1[:, axis], t2[:, axis]))
        leave = np.where(f, np.inf, np.maximum(t1[:, axis], t2[:, axis]))
        outside = f & ~((start[:, axis] > lo[axis]) & (start[:, axis] < hi[axis]))
        enter = np.where(outside, np.inf, enter)
        t_in = np.maximum(t_in, enter)
        t_out = np.minimum(t_out, leave)
    length = np.linalg.norm(d, axis=1)
    # A positive stretch inside: more than a micrometre along the move. A zero-length
    # move outside gives inf * 0 = NaN here, which compares False (not a hit).
    with np.errstate(invalid="ignore"):
        hit: NDArray[np.bool_] = (t_out - t_in) * length > 1e-3
    return hit


def capped_feeds(toolpath: Toolpath, machine: MachineConfig) -> NDArray[np.float64]:
    """Feed rate of every vertex's move, lowered to respect each axis's speed limit.

    Args:
        toolpath: The planned moves.
        machine: Supplies ``max_speed_mm_s`` for the x, y and z axes.

    Returns:
        float64 (N,), mm/s: ``feed[i]`` capped so that, for the move from row
        ``i-1`` to row ``i``, each axis component of the velocity stays at or below
        that axis's limit. Row 0 (no move) keeps its feed.

    Algorithm:
        For a move of length L with axis component |d_a|, the axis speed is
        feed · |d_a| / L, so feed <= limit_a · L / |d_a| for every axis a. On a 5°
        slope with the A1 mini's 30 mm/s Z limit this gives 343 mm/s (PLAN S10).
    """
    feeds = toolpath.feed.astype(np.float64)
    if len(toolpath) < 2:
        return feeds
    limits: dict[str, float] = {axis.name: axis.max_speed_mm_s for axis in machine.axes}
    delta = np.abs(np.diff(toolpath.pos, axis=0))
    length = np.linalg.norm(delta, axis=1)
    capped = feeds[1:].copy()
    for index, name in enumerate(("x", "y", "z")):
        limit = limits.get(name)
        if limit is None:
            continue
        moving = delta[:, index] > 0
        allowed = np.full(len(capped), np.inf)
        # A subnormal component overflows the ratio to inf, which correctly
        # means "no limit from this axis" (Hypothesis, 2026-12-12 and -15).
        # A threshold instead would skip tiny moves that do break the limit.
        with np.errstate(over="ignore"):
            allowed[moving] = limit * length[moving] / delta[moving, index]
        capped = np.minimum(capped, allowed)
    feeds[1:] = capped
    return feeds
