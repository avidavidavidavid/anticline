"""Toolhead collision checks against printed material (S10, PLAN §4.4).

Context:
    The safety gate (``toolpath.safety``) keeps every move on the bed. This module
    adds the other half of S10: **the toolhead must not hit what it has already
    printed.** It matters for non-planar printing, where a layer can rise next to
    the nozzle; planar layers always pass (all earlier material is below the
    current layer). Owner decisions (PLAN S6): the measured clearance cone
    (``machine.clearance.ClearanceCone``) is the toolhead; CAD is graphics only.

    Four checks, all reported as ``toolpath.safety.Violation`` so that export is
    blocked the same way as for off-bed moves:

    1. **Cone vs earlier layers.** Layers are taken in print order (by layer
       label). Before layer k, the height map H holds everything from earlier
       layers. A nozzle position p at height z collides if, for some offset d,
       ``H(p + d) > z + C(d)`` (C = cone clearance; d = 0 means the nozzle tip
       itself). Every move of layer k is sampled along its length.
    2. **Slope.** An extrusion move climbing or falling steeper than
       ``cone.max_layer_slope_deg`` (11.5° on the A1 mini) would put the layer
       surface into the cone next to the nozzle. Without a measured cone, any
       extrusion that changes height is refused (non-planar needs the cone).
    3. **Gantry.** Material more than the tip-to-gantry height above the nozzle
       anywhere would hit the X gantry (PLAN S10; mainly a sequential-printing
       concern).
    4. **Head shape vs earlier layers** (ADR-0023). Like check 1, for the parts of a
       measured head that reach below the round cone somewhere, such as the corner
       of a fan duct on a diagonal nobody measured. It only ever adds refusals: the
       cone and slope limits stand as they are.

Algorithm (check 1):
    The comparison is done all at once per layer with a *cone dilation* of H:
    ``G(x) = max_y [H(y) - C(|x - y|)]``; a nozzle at (x, z) collides iff
    ``G(x) > z``. G is computed from distance transforms of height levels:
    for each level L, D_L(x) = distance to the nearest cell with H >= L, and
    ``G(x) = max_L (L + step - C(D_L(x)))``. The "+ step" makes the quantized
    result an over-estimate (never misses a collision). Only levels above the
    lowest nozzle height of the layer matter, so planar layers skip the work.
    Coarse levels (``FIRST_LEVEL_STEP_MM``) are tried first and clear most layers;
    the fine ones run only around the samples the coarse ones can't clear.

Algorithm (check 4):
    A part is replaced by upright boxes at or below its underside
    (``machine.headshape``). A box with underside b collides at (x, z) iff the highest
    material anywhere under it, ``max H(x + d)`` over the box's rectangle, is above
    z + b. That is a sliding-window maximum, separable in X and Y. Boxes that lie
    above the cone, or above everything printed so far, are skipped.

Straight-up moves (S15):
    A move straight up can't hit anything its start point doesn't: raising the
    tip raises the whole toolhead, so it only moves away from material. Its start
    is the end of the move before, which is already checked. Such lifts are
    skipped. This matters on curved layers: the lift that leaves a layer carries
    the next layer's label, so the layer it just printed would otherwise count as
    "earlier". On a slope, that material reads up to about 0.05 mm above the
    nozzle under the cautious bead model, a false alarm.

Limits (documented, MVP):
    Material of the *current* layer is not in H while that layer is checked;
    within a layer, the slope check (2) stands in. Bead tops are taken at nozzle
    height over the bead width (conservative).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Final

import numpy as np

# scipy ships without type stubs; only distance_transform_edt and maximum_filter1d are used.
import scipy.ndimage  # type: ignore[import-untyped]
from numpy.typing import NDArray

from anticline.machine.clearance import ClearanceCone, ClearanceError
from anticline.machine.config import HeadPart, MachineConfig
from anticline.machine.configfile import head_shape
from anticline.machine.headshape import HeadBox, head_boxes, uncovered_boxes
from anticline.sim.heightfield import DEFAULT_CELL_MM, Heightfield
from anticline.toolpath.ir import Feature, Toolpath
from anticline.toolpath.safety import MAX_REPORTED, SafetyReport, Violation, check_toolpath

TOLERANCE_MM: Final = 0.05
"""Material may come this close to the toolhead before it counts as a hit, mm."""
MAX_LEVELS: Final = 128
"""Most height bands per layer for the cone dilation (each is one distance transform)."""
MIN_LEVEL_STEP_MM: Final = 0.02
"""Heights are rounded up to this before banding, mm: the over-estimate when every
band is kept, well under ``TOLERANCE_MM``."""
FIRST_LEVEL_STEP_MM: Final = 0.08
"""Coarser rounding tried first, mm. It over-estimates more, so a layer it clears is
clear; only the others need the fine levels (a quarter of the distance transforms)."""
SLOPE_TOLERANCE_DEG: Final = 0.05
"""Slopes this far over the limit are still accepted (rounding), degrees."""
FLAT_RISE_MM: Final = 1e-6
"""An extrusion rising less than this is flat."""
SAME_XY_MM: Final = 1e-6
"""A move whose XY changes less than this is straight up or down."""


def check_collisions(
    toolpath: Toolpath,
    cone: ClearanceCone | None,
    *,
    shape: Sequence[HeadPart] = (),
    cell: float = DEFAULT_CELL_MM,
) -> SafetyReport:
    """Find moves where the toolhead would hit printed material, or climb too steeply.

    Args:
        toolpath: The planned moves (machine coordinates, mm).
        cone: The toolhead's measured clearance cone, or None if not measured (then
            only flat extrusion is allowed).
        shape: The head's measured parts (``ExtruderToolhead.shape``), tested as well
            as the cone. Ignored without a cone: nothing but flat extrusion passes then.
        cell: Height-map cell size, mm.

    Returns:
        The violations (row = the toolpath row ending the offending move), in
        toolpath order, at most ``MAX_REPORTED`` listed.

    Complexity:
        Planar layers: O(layer moves) plus one deposit per layer. Non-planar
        layers: up to ``MAX_LEVELS`` distance transforms of the window around the
        layer, plus two linear passes per head box that could reach the material.
    """
    n = len(toolpath)
    if n < 2:
        return SafetyReport((), 0)
    bad_rows: dict[int, str] = {}
    _check_slopes(toolpath, cone, bad_rows)
    if cone is not None:
        boxes = uncovered_boxes(head_boxes(shape), cone)
        _check_against_earlier_layers(toolpath, cone, boxes, cell, bad_rows)
    rows = sorted(bad_rows)
    listed = tuple(
        Violation(r, tuple(float(c) for c in toolpath.pos[r]), bad_rows[r])  # type: ignore[arg-type]
        for r in rows[:MAX_REPORTED]
    )
    return SafetyReport(listed, len(rows))


def _check_slopes(toolpath: Toolpath, cone: ClearanceCone | None, bad_rows: dict[int, str]) -> None:
    """Check 2: extrusion moves no steeper than the cone allows (see module doc)."""
    delta = np.diff(toolpath.pos, axis=0)
    rise = np.abs(delta[:, 2])
    run = np.linalg.norm(delta[:, :2], axis=1)
    sloped = toolpath.extruding & (rise > FLAT_RISE_MM)
    if cone is None:
        for k in np.flatnonzero(sloped)[: MAX_REPORTED * 4]:
            bad_rows.setdefault(
                int(k) + 1,
                "non-planar extrusion, but the toolhead's relief angle isn't measured",
            )
        return
    limit = math.radians(cone.max_layer_slope_deg + SLOPE_TOLERANCE_DEG)
    angle = np.arctan2(rise, run)
    for k in np.flatnonzero(sloped & (angle > limit)):
        bad_rows.setdefault(
            int(k) + 1,
            f"extrusion slopes {math.degrees(float(angle[k])):.1f}°, steeper than the "
            f"toolhead allows ({cone.max_layer_slope_deg:g}°)",
        )


def _moves_by_label(move_layer: NDArray[np.float64]) -> dict[float, NDArray[np.int64]]:
    """The moves of each label, ascending, grouped in one pass.

    Review finding 8: ``np.flatnonzero(move_layer == label)`` per label was
    O(labels x moves). A stable sort keeps each group's indices in print order,
    the same as the per-label scan.
    """
    if len(move_layer) == 0:
        return {}
    sort = np.argsort(move_layer, kind="stable")
    ordered = move_layer[sort]
    cuts = np.flatnonzero(np.diff(ordered)) + 1
    starts = np.concatenate([[0], cuts])
    ends = np.concatenate([cuts, [len(ordered)]])
    return {
        float(ordered[a]): sort[a:b].astype(np.int64)
        for a, b in zip(starts.tolist(), ends.tolist(), strict=True)
    }


def _layer_order(labels: NDArray[np.float32]) -> NDArray[np.float64]:
    """Per row, the layer it belongs to; unlabelled rows join the next labelled one.

    Algorithm:
        Back-fill: each NaN row takes the label of the nearest labelled row after
        it (a running minimum of labelled row numbers, taken from the end). Rows
        after the last label have none after them, so they forward-fill from the
        nearest labelled row before them (a running maximum). Vectorised (S20): a
        Python loop over every row cost about 2 s on the lattice test part.

    Complexity:
        O(N).
    """
    values = labels.astype(np.float64)
    labelled = ~np.isnan(values)
    if not labelled.any():
        return np.zeros(len(values))
    rows = np.arange(len(values))
    # Smallest labelled row >= i (len(values) where there is none).
    after = np.minimum.accumulate(np.where(labelled, rows, len(values))[::-1])[::-1]
    # Largest labelled row <= i (-1 where there is none).
    before = np.maximum.accumulate(np.where(labelled, rows, -1))
    source = np.where(after < len(values), after, before)
    out: NDArray[np.float64] = values[source]
    return out


def _check_against_earlier_layers(
    toolpath: Toolpath,
    cone: ClearanceCone,
    boxes: Sequence[HeadBox],
    cell: float,
    bad_rows: dict[int, str],
) -> None:
    """Checks 1, 3 and 4: every move of a layer against material from earlier layers."""
    pos = toolpath.pos
    layer = _layer_order(toolpath.layer)
    z_span = float(pos[:, 2].max() - pos[:, 2].min())
    reach = cone.radius_at(min(z_span, cone.height_to_rod_mm)) + cell
    lo = pos[:, :2].min(axis=0) - reach
    hi = pos[:, :2].max(axis=0) + reach
    field = Heightfield.covering(np.append(lo, 0.0), np.append(hi, 0.0), cell)
    tan_a = math.tan(math.radians(cone.relief_angle_deg))
    order = list(dict.fromkeys(layer.tolist()))  # print order of first appearance
    move_layer = layer[1:]
    extruding = toolpath.extruding
    groups = _moves_by_label(move_layer)
    no_moves = np.zeros(0, dtype=np.int64)
    for label in order:
        moves = groups.get(label, no_moves)  # move k goes from row k to k+1
        if len(moves) == 0:
            continue
        starts, ends = pos[moves], pos[moves + 1]
        z_floor = float(min(starts[:, 2].min(), ends[:, 2].min()))
        h_max = field.max_height
        if h_max > z_floor + cone.height_to_rod_mm:
            for k in moves[:MAX_REPORTED]:
                bad_rows.setdefault(
                    int(k) + 1, "printed material is taller than the gantry clearance"
                )
        lifts = (np.linalg.norm((ends - starts)[:, :2], axis=1) < SAME_XY_MM) & (
            ends[:, 2] > starts[:, 2]
        )
        if h_max > z_floor + TOLERANCE_MM and not lifts.all():
            keep = ~lifts
            _check_layer(
                field, cone, boxes, tan_a, starts[keep], ends[keep], moves[keep], z_floor, bad_rows
            )
        printing = moves[extruding[moves]]
        if len(printing):
            field.deposit(
                pos[printing], pos[printing + 1], toolpath.width[printing + 1].astype(np.float64)
            )


def _check_layer(
    field: Heightfield,
    cone: ClearanceCone,
    boxes: Sequence[HeadBox],
    tan_a: float,
    starts: NDArray[np.float64],
    ends: NDArray[np.float64],
    moves: NDArray[np.intp],
    z_floor: float,
    bad_rows: dict[int, str],
) -> None:
    """Sample the layer's moves and compare with the cone dilation G of H near them."""
    step = field.cell / 2.0
    lengths = np.linalg.norm((ends - starts)[:, :2], axis=1)
    # At least both ends: a move straight down has no XY length, but its end can
    # still be inside material.
    counts = np.maximum(np.ceil(lengths / step).astype(np.intp) + 1, 2)
    move_of = np.repeat(np.arange(len(starts)), counts)
    first = np.repeat(np.cumsum(counts) - counts, counts)
    t = (np.arange(len(move_of)) - first) / np.maximum(counts[move_of] - 1, 1)
    points = starts[move_of] + (ends[move_of] - starts[move_of]) * t[:, None]
    iy, ix = field.cell_of(points[:, :2])
    # Coarse levels first: they never read lower than the fine ones, so what they clear
    # is clear. Only the samples they can't clear are looked at again, more finely.
    excess = np.full(len(points), -np.inf)
    unsure = np.arange(len(points))
    for level_step in (FIRST_LEVEL_STEP_MM, MIN_LEVEL_STEP_MM):
        at_y, at_x = iy[unsure], ix[unsure]
        rows, cols = _window(field, cone, tan_a, z_floor, at_y, at_x)
        g = _cone_dilation(field, cone, tan_a, z_floor, (rows, cols), level_step)
        excess[unsure] = g[at_y - rows.start, at_x - cols.start] - points[unsure, 2]
        unsure = np.flatnonzero(excess > TOLERANCE_MM)
        if len(unsure) == 0:
            break
    # Report each move once, with its worst overlap.
    worst = np.full(len(starts), -np.inf)
    np.maximum.at(worst, move_of, excess)
    for index in np.flatnonzero(worst > TOLERANCE_MM):
        row = int(moves[index]) + 1
        bad_rows.setdefault(
            row,
            f"the toolhead would hit printed material ({float(worst[index]):.2f} mm too low)",
        )
    for box in boxes:
        if field.max_height <= z_floor + box.bottom_mm + TOLERANCE_MM:
            continue  # nothing printed so far reaches up to this box
        excess = _highest_under(field, box, iy, ix) - box.bottom_mm - points[:, 2]
        worst = np.full(len(starts), -np.inf)
        np.maximum.at(worst, move_of, excess)
        for index in np.flatnonzero(worst > TOLERANCE_MM):
            bad_rows.setdefault(
                int(moves[index]) + 1,
                f"the print head's {box.name.replace('_', ' ')} would hit printed material "
                f"({float(worst[index]):.2f} mm too low)",
            )


def _highest_under(
    field: Heightfield, box: HeadBox, iy: NDArray[np.intp], ix: NDArray[np.intp]
) -> NDArray[np.float64]:
    """Highest material under a head box, per nozzle position (check 4).

    Args:
        field: The height map, mm.
        box: The box, relative to the nozzle tip.
        iy: Row of the height map under each nozzle position (k,).
        ix: Column (k,).

    Returns:
        ``max H`` over the box's rectangle around each position, mm, float64 (k,);
        -inf where the rectangle is off the map (nothing is printed there).

    Algorithm:
        In cells, the rectangle spans offsets [lo, hi] on each axis, widened so that a
        nozzle and material anywhere in their cells are still caught (up to one cell
        too much, never too little). Only the map around the positions is used. The
        sliding maximum of a centred window at j covers j - n//2 .. j - n//2 + n - 1,
        so the window starting at i is read at i + n//2.

    Complexity:
        O(cells in reach + k), independent of the box's size.
    """

    def span(low_mm: float, high_mm: float) -> tuple[int, int]:
        return math.ceil(low_mm / field.cell - 1.0), math.floor(high_mm / field.cell + 1.0)

    (row_lo, row_hi), (col_lo, col_hi) = span(box.y0_mm, box.y1_mm), span(box.x0_mm, box.x1_mm)
    row0, col0 = int(iy.min()) + row_lo, int(ix.min()) + col_lo
    row1, col1 = int(iy.max()) + row_hi + 1, int(ix.max()) + col_hi + 1
    area = np.full((row1 - row0, col1 - col0), -np.inf, dtype=np.float32)
    top, left = max(row0, 0), max(col0, 0)
    inside = field.heights[top : max(row1, 0), left : max(col1, 0)]
    if inside.size:
        area[
            top - row0 : top - row0 + inside.shape[0], left - col0 : left - col0 + inside.shape[1]
        ] = inside
    for axis, size in ((0, row_hi - row_lo + 1), (1, col_hi - col_lo + 1)):
        area = scipy.ndimage.maximum_filter1d(area, size, axis=axis, mode="constant", cval=-np.inf)
    rows = iy - int(iy.min()) + (row_hi - row_lo + 1) // 2
    cols = ix - int(ix.min()) + (col_hi - col_lo + 1) // 2
    return area[rows, cols].astype(np.float64)


def _window(
    field: Heightfield,
    cone: ClearanceCone,
    tan_a: float,
    z_floor: float,
    iy: NDArray[np.intp],
    ix: NDArray[np.intp],
) -> tuple[slice, slice]:
    """The part of the height map that can reach a layer's sample cells (iy, ix).

    Context:
        Material more than r0 + (H_max - z_floor) / tan(a) away from every nozzle
        position is below the cone there, because the cone rises faster than the
        height difference allows. So only a window that far around the layer's
        moves is dilated, not the whole plate: about 10 mm for a 2 mm high blend,
        against the ~28 mm full cone reach. This took the ramps' check from 14 s to
        well under that (S15). When material is taller than the rod height above
        the layer, the gantry can reach anywhere, so the whole map is used.
    """
    rise = field.max_height - z_floor
    ny, nx = field.shape
    if rise >= cone.height_to_rod_mm:
        return slice(0, ny), slice(0, nx)
    margin = math.ceil((cone.start_radius_mm + max(rise, 0.0) / tan_a) / field.cell) + 1
    return (
        slice(max(int(iy.min()) - margin, 0), min(int(iy.max()) + margin + 1, ny)),
        slice(max(int(ix.min()) - margin, 0), min(int(ix.max()) + margin + 1, nx)),
    )


def _cone_dilation(
    field: Heightfield,
    cone: ClearanceCone,
    tan_a: float,
    z_floor: float,
    window: tuple[slice, slice] | None = None,
    level_step: float = MIN_LEVEL_STEP_MM,
) -> NDArray[np.float64]:
    """G(x) = max_y [H(y) - C(|x - y|)], never under-estimated.

    With ``window`` (rows, columns of the height map), G is computed for that
    window only, from the material inside it (see ``_window`` for why that is
    enough); the result then has the window's shape.

    Algorithm:
        The heights above ``z_floor`` are rounded *up* to ``level_step``;
        their distinct values are the band tops (thinned evenly to at most
        ``MAX_LEVELS``, always keeping the highest). For band (lower, top], the
        cells with H > lower get the value ``top`` (an over-estimate of at most
        the band width), and their distance transform gives
        ``top - C(distance)``. The maximum over all bands is G. With every band
        kept, G is high by at most ``level_step``.
    """
    h = field.heights if window is None else field.heights[window]
    g = np.full(h.shape, -np.inf)
    above = h[h > z_floor]
    if above.size == 0:
        return g
    q = level_step
    tops = np.unique(np.ceil(above.astype(np.float64) / q - 1e-9) * q)
    if len(tops) > MAX_LEVELS:
        picks = np.unique(np.linspace(0, len(tops) - 1, MAX_LEVELS).round().astype(np.intp))
        tops = tops[picks]
    lower = z_floor
    for top in tops:
        mask = h > lower
        if not mask.any():
            break
        distance = scipy.ndimage.distance_transform_edt(~mask) * field.cell
        clearance = np.minimum(
            np.maximum(distance - cone.start_radius_mm, 0.0) * tan_a, cone.height_to_rod_mm
        )
        np.maximum(g, float(top) - clearance, out=g)
        lower = float(top)
    return g


def first_extrusion_feature(toolpath: Toolpath) -> Feature | None:
    """The feature of the first extrusion (helper for reports); None if none."""
    moves = np.flatnonzero(toolpath.extruding)
    return Feature(int(toolpath.feature[moves[0] + 1])) if len(moves) else None


def machine_cone(machine: MachineConfig) -> ClearanceCone | None:
    """The first toolhead's cone, or None if its relief angle isn't set.

    The cone may be assumed (``Clearance.measured`` False): slicing uses it for the
    slope limit, but ``check_print`` doesn't (``gate_cone``).
    """
    try:
        return ClearanceCone.of(machine.toolheads[0])
    except ClearanceError:
        return None


def gate_cone(machine: MachineConfig) -> ClearanceCone | None:
    """The cone the export gate trusts: the machine's, only if it was measured.

    Context:
        Review finding 3 (SEC-038): the P1S's cone values are placeholders until
        the owner measures the toolhead. Without a trusted cone the collision check
        lets only flat extrusion through, so non-planar P1S prints can be sliced
        and previewed but not exported.
    """
    if not machine.toolheads[0].clearance.measured:
        return None
    return machine_cone(machine)


_last_check: tuple[Toolpath, MachineConfig, tuple[float, ...], SafetyReport] | None = None
"""The last ``check_print`` result, reused for the same toolpath and machine (S20)."""


def check_print(toolpath: Toolpath, machine: MachineConfig) -> SafetyReport:
    """Everything that blocks an export: bed bounds first, then collisions (S10).

    Context:
        The single gate the G-code writer and the Preview run. Bounds problems are
        reported on their own (a path off the bed needs fixing first); otherwise
        the collision, slope and gantry checks of ``check_collisions`` run with the
        machine's measured cone (or without one: then only flat extrusion passes)
        and its head shape (ADR-0023).

        S20: Slice runs the gate, then Export (the G-code writer) runs it again on
        the same toolpath: about half the export time on a large part. The last
        result is kept and reused when the toolpath is the same object, the machine
        is equal, and a checksum of the toolpath's arrays still matches (so a
        toolpath edited in place is checked again).
    """
    global _last_check
    signature = _signature(toolpath)
    cached = _last_check
    if (
        cached is not None
        and cached[0] is toolpath
        and (cached[1] is machine or cached[1] == machine)
        and cached[2] == signature
    ):
        return cached[3]
    bounds = check_toolpath(toolpath, machine)
    report = (
        bounds
        if not bounds.ok
        else check_collisions(toolpath, gate_cone(machine), shape=head_shape(machine))
    )
    _last_check = (toolpath, machine, signature, report)
    return report


def _signature(toolpath: Toolpath) -> tuple[float, ...]:
    """A cheap checksum of the arrays the gate reads (sums; O(rows)).

    Includes the layer labels, which the collision check groups by (security
    audit F9, SEC-034). The arrays are read-only once a ``Toolpath`` is built, so
    this only guards against a toolpath rebuilt in place by unusual code.
    """
    return (
        float(len(toolpath)),
        float(np.sum(toolpath.pos)),
        float(np.sum(toolpath.width)),
        float(np.sum(toolpath.height)),
        float(np.sum(toolpath.feature, dtype=np.int64)),
        float(np.sum(toolpath.feed)),
        float(np.nansum(toolpath.layer)),
    )
