"""Balance one part of a plate: slice it, choose the changes, slice it again, measure.

Context:
    What "Balance..." runs (owner, 2026-12-30; ADR-0030), and what a script calls. The
    numbers it reports come from the second slice, never from the plan, so they are those
    of the lines that will be printed.

    The part is sliced by itself, with the anchors and modifiers of the plate that shape
    it. The slicer prints a balanced part with the same lines on any plate.

Conventions:
    mm and mm³, machine coordinates (ADR-0004).
"""

from __future__ import annotations

import dataclasses
import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

import numpy as np

from anticline.balance.axis import Axis
from anticline.balance.mass import part_of_moves
from anticline.balance.spin import Spin, spin_of
from anticline.balance.widths import (
    BalanceError,
    WidthPlan,
    choose_widths,
    infill_effect,
    share_limits,
)
from anticline.model.balance import Balance, BalanceGoal
from anticline.model.body import Body, Role
from anticline.model.project import Plate
from anticline.model.transform import BedMove
from anticline.slicing.planner import SliceSettings, slice_plate
from anticline.toolpath.ir import Toolpath

_NOT_IN_LINES: Final = frozenset(
    {
        "outer_wall_speed_mm_s",
        "inner_wall_speed_mm_s",
        "solid_infill_speed_mm_s",
        "initial_layer_speed_mm_s",
        "travel_speed_mm_s",
        "max_volumetric_speed_mm3_s",
        "sparse_infill_speed_mm_s",
        "top_surface_speed_mm_s",
        "internal_bridge_speed_mm_s",
        "support_speed_mm_s",
        "support_interface_speed_mm_s",
        "z_hop_mm",
        "retraction_min_travel_mm",
        "reduce_infill_retraction",
        "brim_type",
        "brim_width_mm",
        "brim_object_gap_mm",
    }
)
"""Settings that don't change where a part's plastic goes. Any other one, also one added
later, makes a balance out of date."""
_DIGITS: Final = 6
"""Placements are compared to this many decimals: moving a part back and forth rounds."""
_NEAR_MM: Final = 1e-3
"""An anchor or a modifier this far from a part's bounding box still counts as touching it."""


@dataclass(frozen=True, slots=True, eq=False)
class Balanced:
    """What balancing a part gave.

    Attributes:
        body: The part with its ``balance``, where it was.
        before: Offset and wobble with the usual infill.
        after: The same, measured on the part sliced again with the chosen changes.
        plan: The chosen line widths, with how much was added and taken away.
    """

    body: Body
    before: Spin
    after: Spin
    plan: WidthPlan


def measure_part(
    plate: Plate,
    part: Body,
    axis: Axis,
    settings: SliceSettings,
    *,
    slope_limit_deg: float | None = None,
    cancel: Callable[[], bool] | None = None,
) -> Spin:
    """Offset and wobble of a part as it is, with its balance if it has one.

    Args:
        plate: The plate it is on, for the anchors and modifiers that shape it.
        part: The part.
        axis: What it spins about, machine coordinates.
        settings: As for ``slice_plate``, with the printer's limits applied.
        slope_limit_deg: As for ``slice_plate``.
        cancel: As for ``slice_plate``.

    Raises:
        BalanceError: If nothing of it is printed.
        SliceError: If the part can't be sliced.
        SliceCancelled: If ``cancel`` returned True.
    """
    toolpath = slice_plate(
        _alone(plate, part), settings, slope_limit_deg=slope_limit_deg, cancel=cancel
    ).toolpath
    spin = spin_of(toolpath, part_of_moves(toolpath, [part]) == 0, axis)
    if spin is None:
        raise BalanceError(f"Nothing of {part.name} is printed.")
    return spin


def balance_part(
    plate: Plate,
    part: Body,
    axis: Axis,
    settings: SliceSettings,
    *,
    nozzle_mm: float,
    goal: BalanceGoal = BalanceGoal.EITHER,
    target_g: float | None = None,
    grams_per_mm3: float = 0.0,
    slope_limit_deg: float | None = None,
    cancel: Callable[[], bool] | None = None,
) -> Balanced:
    """Balance ``part`` about ``axis`` with the line width of its infill.

    Args:
        plate: The plate it is on, for the anchors and modifiers that shape it.
        part: The part. If it was balanced before, that is forgotten first.
        axis: What it spins about, machine coordinates.
        settings: As for ``slice_plate``, with the printer's limits applied.
        nozzle_mm: Diameter of the nozzle.
        goal: What may happen to its weight.
        target_g: The weight it should get, with ``BalanceGoal.WEIGHT``.
        grams_per_mm3: What the plastic weighs, with the flow ratio; only for that.
        slope_limit_deg: As for ``slice_plate``.
        cancel: As for ``slice_plate``.

    Raises:
        ValueError: If a wanted weight is given without what the plastic weighs, or the
            other way round.
        BalanceError: If it can't be done; the message is for the user.
        SliceError: If the part can't be sliced.
        SliceCancelled: If ``cancel`` returned True.
    """
    target_mm3 = None
    if goal is BalanceGoal.WEIGHT:
        if target_g is None or grams_per_mm3 <= 0.0:
            raise ValueError("a wanted weight needs target_g and grams_per_mm3")
        target_mm3 = target_g / grams_per_mm3
    elif target_g is not None:
        raise ValueError("target_g is only for BalanceGoal.WEIGHT")

    def sliced(body: Body) -> Toolpath:
        alone = _alone(plate, body)
        return slice_plate(alone, settings, slope_limit_deg=slope_limit_deg, cancel=cancel).toolpath

    plain = dataclasses.replace(part, balance=None)
    toolpath = sliced(plain)
    moves = part_of_moves(toolpath, [plain]) == 0
    before = spin_of(toolpath, moves, axis)
    effect = infill_effect(toolpath, moves, axis)
    if before is None or effect is None:
        raise BalanceError(
            f"{part.name} has no sparse infill to change. Lower the infill density, or check "
            "that the part is thick enough to have infill."
        )
    densities = [b.infill_density_pct for b in plate.bodies if b.role is Role.MODIFIER]
    densest = max([settings.sparse_infill_density_pct, *(d for d in densities if d is not None)])
    plan = choose_widths(effect, share_limits(effect, nozzle_mm, densest), goal, target_mm3)
    own = axis.seen_from(part.transform)
    changed = dataclasses.replace(
        plain,
        balance=Balance(
            part.transform,
            own.point,
            own.direction,
            goal,
            plan.field,
            target_g,
            fingerprint(plate, plain, settings),
        ),
    )
    toolpath = sliced(changed)
    after = spin_of(toolpath, part_of_moves(toolpath, [changed]) == 0, axis)
    if after is None:
        raise BalanceError(f"{part.name} can't be measured.")
    return Balanced(changed, before, after, plan)


def fingerprint(plate: Plate, part: Body, settings: SliceSettings) -> str:
    """A hash of everything the lines of a part depend on.

    Two are equal if the part has the same shape, tilt, scale and height, the same anchors
    and modifiers in the same places in it, and the same settings. Its name, the other parts
    and the speeds don't matter. Where a balanced part lies on the bed doesn't either, since
    its lines move with it; the infill of any other part depends on that.

    Args:
        plate: The plate the part is on.
        part: The part. If it is balanced, "around it" is seen from where that was done.
        settings: As for ``slice_plate``, with the printer's limits applied.
    """
    digest = hashlib.sha256()
    for field in dataclasses.fields(settings):
        if field.name not in _NOT_IN_LINES:
            digest.update(f"{field.name}={getattr(settings, field.name)!r};".encode())
    move = None
    if part.balance is not None:
        move = BedMove.between(part.balance.home, part.transform)
    home = part if part.balance is None or move is None else part.with_transform(part.balance.home)
    low, high = home.world_bounds()
    bodies = [home]
    for other in plate.bodies:
        if other.visible and other.role in (Role.ANCHOR, Role.MODIFIER):
            if move is not None:
                other = other.with_transform(move.undo_placement(other.transform))
            lo, hi = other.world_bounds()
            if (lo <= high + _NEAR_MM).all() and (hi >= low - _NEAR_MM).all():
                bodies.append(other)  # the others can't shape this part
    for body in bodies:
        digest.update(body.mesh.vertices.tobytes())
        digest.update(body.mesh.faces.tobytes())
        digest.update((np.round(body.transform.matrix, _DIGITS) + 0.0).tobytes())
        rest = (
            body.role,
            sorted(body.anchor_faces),
            sorted(body.anchor_triangles),
            body.anchor_mode,
            body.anchor_before_mode,
            body.infill_density_pct,
            body.infill_pattern,
            body.wall_loops,
        )
        digest.update(repr(rest).encode())
    return digest.hexdigest()


def out_of_date(plate: Plate, part: Body, settings: SliceSettings) -> bool:
    """Whether a balanced part has to be balanced again to be sure of it."""
    return part.balance is not None and part.balance.fingerprint != fingerprint(
        plate, part, settings
    )


def _alone(plate: Plate, part: Body) -> Plate:
    """The plate without the other parts."""
    others = tuple(b for b in plate.bodies if b.role is not Role.PART and b.id != part.id)
    return dataclasses.replace(plate, bodies=(part, *others))
