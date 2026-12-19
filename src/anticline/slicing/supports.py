"""Grid supports for flat layers: columns under overhangs (S25, ADR-0015).

Context:
    The planner (``slicing.planner``) calls ``plan_supports`` once per all-flat
    series when ``support_enabled`` is set. A layer's overhang is the area the
    layer below cannot hold within the threshold angle (``detect_overhang``, shared
    with wave overhangs). Supports are **bed-only** in v1: an overhang is supported
    only if its vertical projection is free of part material all the way down, so
    a shelf above another part of the model is reported as blocked instead of
    printing a column through it.

    The interface is deliberately a stub: the top ``interface_layers`` of every
    column print denser, in the same PLA. Tuning its gap, expansion and spacing is
    Q-10 in ``docs/test-prints/print-quality.md``.

    Each column also gets closed wall loops around it (ADR-0015, owner 2026-12-09):
    the outermost loop's outer edge follows the overhang edge offset by
    ``wall_offset_mm``, and the grid and interface stay inside the innermost wall.

Invariants:
    - A support layer never overlaps the part at the same layer.
    - A column only exists where every layer below it is free of the part.
    - The interface is a subset of the column, and only its top layers.
    - Wall loops are closed and lie inside ``outer``; the fill lies inside the
      innermost wall.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final

import numpy as np
from numpy.typing import NDArray

from anticline.slicing.geometry import Region
from anticline.slicing.overhang import detect_overhang
from anticline.slicing.paths import scanline_fill

XY_EXPANSION_MM: Final = 0.2
"""Support is grown by this much past the overhang edge, mm (so it catches the bead)."""
MIN_SUPPORT_MM2: Final = 0.01
"""Support regions smaller than this are dropped, mm2."""
GRID_ANGLE_RAD: Final = math.pi / 4.0
"""Direction of the support grid's first line set, radians from +X.

The grid runs at 45 and 135 degrees across the bed (owner, 2026-12-12), and the
interface alternates between the same two directions layer by layer.
"""


@dataclass(frozen=True, slots=True)
class SupportLayer:
    """One layer's support.

    Attributes:
        area: Where support is printed, mm2 (inside the walls is not special:
            support is its own material).
        interface: The denser top part of ``area``, mm2 (a subset).
        outer: The region whose boundary the wall follows: the column footprint
            grown by the wall offset, minus the part, mm2. With no wall loops it
            is ``area``.
        hollow: Print only wall loops outside the interface, with no grid
            inside: tree branches (ADR-0017 v2, owner 2026-12-12). OrcaSlicer and
            Bambu Studio print branches the same way by default
            (docs/research/tree-supports-orca-bambu.md).
    """

    area: Region
    interface: Region
    outer: Region
    hollow: bool = False


@dataclass(frozen=True, slots=True)
class SupportPlan:
    """All layers of one series' support, plus what the bed could not reach.

    Attributes:
        layers: One entry per series layer, bottom to top; None when a layer has
            no support.
        blocked_mm2: Overhang area whose projection hits the part below, mm2. It
            gets no support in v1 (bed-only) and is the input for support-on-model.
    """

    layers: tuple[SupportLayer | None, ...]
    blocked_mm2: float = 0.0


def plan_supports(
    outlines: tuple[Region, ...] | list[Region],
    thicknesses: tuple[float, ...] | list[float],
    *,
    threshold_angle_deg: float,
    z_gap_mm: float,
    interface_layers: int,
    xy_expansion_mm: float = XY_EXPANSION_MM,
    xy_distance_mm: float = 0.35,
    wall_offset_mm: float = 0.4,
    wall_loops: int = 1,
) -> SupportPlan:
    """Plan bed-only grid supports for one series of flat layers.

    Args:
        outlines: Each layer's footprint, bottom to top, mm.
        thicknesses: Each layer's thickness, mm (index i is layer i's).
        threshold_angle_deg: The steepest overhang (from horizontal) that prints
            without support, degrees. 45 is the usual default; 90 supports
            everything, 0 supports nothing.
        z_gap_mm: Gap between the support interface and the overhang, mm.
        interface_layers: How many top layers of each column are interface.
        xy_expansion_mm: How far support grows past the overhang edge, mm.
        xy_distance_mm: Horizontal gap kept between the support and the part on
            the same layer, mm; 0 lets the support touch the part.
        wall_offset_mm: How far the wall's outer edge lies outside the overhang
            footprint, mm (ADR-0015: one nozzle diameter, 0.4 on the A1 mini).
        wall_loops: Number of wall loops around each support island; 0 means no
            wall (the old behaviour).

    Returns:
        The per-layer support (with its wall boundary) and the blocked area.

    Algorithm:
        1. For each layer i, overhang = outline_i - offset(outline_{i-1},
           thickness / tan(threshold)). Keep only the part whose projection down
           to the bed is free of the part (bed-only).
        2. Sweep bottom-up: a column exists at layer k if an overhang sits
           ``gap_layers`` layers or more above it. The interface is the top
           ``interface_layers`` of that column.
        3. Grow by ``xy_expansion_mm``, subtract the part, clip the interface to
           the result.
        4. ``outer`` is the unexpanded column grown by ``wall_offset_mm``, minus
           the part; with no wall loops it is the grown area itself.

    Invariants:
        ``interface`` is a subset of ``area``; both are empty on the first layer
        unless an overhang exists above it. ``outer`` contains ``area`` only when
        the wall offset is at least the expansion (the wall never prints inside
        the part).

    Complexity:
        O(layers) region operations, each vectorized in Clipper2.
    """
    count = min(len(outlines), len(thicknesses))
    if count < 2:
        return SupportPlan(tuple(None for _ in range(count)))

    loops = max(int(wall_loops), 0)
    overhangs, blocked = overhang_regions(outlines, thicknesses, threshold_angle_deg)
    gap_layers = support_gap_layers(z_gap_mm, thicknesses)
    keep = max(interface_layers, 1)
    columns: list[Region] = [Region.empty() for _ in range(count)]
    interfaces: list[Region] = [Region.empty() for _ in range(count)]
    active = Region.empty()
    recent: list[Region] = [Region.empty() for _ in range(keep)]
    for k in range(count - 1, -1, -1):
        source = k + gap_layers + 1
        if source < count and not overhangs[source].is_empty:
            active = Region(active.cross_section + overhangs[source].cross_section)
            recent[k % keep] = overhangs[source]
        else:
            recent[k % keep] = Region.empty()
        columns[k] = active
        interfaces[k] = _union(recent)

    layers: list[SupportLayer | None] = []
    for k in range(count):
        if columns[k].is_empty:
            layers.append(None)
            continue
        grown = columns[k].offset(xy_expansion_mm)
        part = outlines[k].offset(xy_distance_mm).cross_section
        area = Region(grown.cross_section - part)
        if area.area < MIN_SUPPORT_MM2:
            layers.append(None)
            continue
        if loops > 0:
            outer = Region(columns[k].offset(wall_offset_mm).cross_section - part)
        else:
            outer = area
        interface = Region(interfaces[k].cross_section ^ area.cross_section)
        layers.append(SupportLayer(area, interface, outer))
    return SupportPlan(tuple(layers), blocked)


def overhang_regions(
    outlines: tuple[Region, ...] | list[Region],
    thicknesses: tuple[float, ...] | list[float],
    threshold_angle_deg: float,
) -> tuple[list[Region], float]:
    """Per-layer overhang reachable from the bed, and the blocked area.

    Args:
        outlines: Each layer's footprint, bottom to top, mm.
        thicknesses: Each layer's thickness, mm.
        threshold_angle_deg: Steepest overhang (from horizontal) printed without
            support, degrees.

    Returns:
        ``(overhangs, blocked_mm2)``: one region per layer (the overhang whose
        projection down to the bed is free), and the overhang area that hits the
        part below instead (no support in the bed-only version).

    Context:
        Shared by the grid and tree methods (ADR-0015, ADR-0017). The first
        layer is always empty.
    """
    count = min(len(outlines), len(thicknesses))
    overhangs: list[Region] = [Region.empty() for _ in range(count)]
    blocked = 0.0
    angle = min(max(threshold_angle_deg, 0.0), 90.0)
    if angle <= 0.0 or count < 2:
        return overhangs, blocked
    below = outlines[0]
    for i in range(1, count):
        reach = thicknesses[i - 1] / math.tan(math.radians(angle))
        over = detect_overhang(outlines[i], outlines[i - 1], reach)
        if not over.is_empty:
            reachable = Region(over.cross_section - below.cross_section)
            blocked += max(over.area - reachable.area, 0.0)
            overhangs[i] = reachable
        below = Region(below.cross_section + outlines[i].cross_section)
    return overhangs, blocked


def layers_from_cuts(
    cuts: list[Region],
    part_outlines: list[Region],
    *,
    gap_layers: int,
    xy_distance_mm: float,
    interface_layers: int,
    wall_offset_mm: float,
    wall_loops: int,
) -> list[SupportLayer | None]:
    """Support layers from a support solid cut with the part's own layers (ADR-0019).

    Args:
        cuts: The support solid (``support_solid``) cut with each of the part's
            layers, bottom to top, mm2.
        part_outlines: The part's own outline at the same layers, mm2.
        gap_layers: Empty layers kept between the support and the part above it
            (the Z gap counted along the field, ADR-0019 decision 4).
        xy_distance_mm: Gap between support and part on the same layer, mm.
        interface_layers: How many layers under the gap print as dense interface.
        wall_offset_mm: How far the wall's outer edge lies outside the support
            footprint (ADR-0015), mm.
        wall_loops: The wall-loop setting; 0 means ``outer`` is ``area``.

    Returns:
        One entry per layer, None where there is no support.

    Raises:
        ValueError: If ``cuts`` and ``part_outlines`` differ in length.

    Algorithm:
        Per layer k: area = cut_k minus the part grown by the XY distance at k,
        minus the part's outlines at layers k .. k + gap (the gap is counted in
        layers, so it follows a curved field). The interface is the area under
        the part's outlines at the next ``interface_layers`` layers above the
        gap. The wall boundary is the area grown by the wall offset, with the
        same subtractions.

    Invariants:
        The interface is a subset of the area; neither overlaps the part grown by
        the XY distance on its own layer.
    """
    count = len(cuts)
    if len(part_outlines) != count:
        raise ValueError(f"{count} cuts but {len(part_outlines)} part outlines")
    gap = max(int(gap_layers), 0)
    keep = max(int(interface_layers), 0)
    layers: list[SupportLayer | None] = []
    for k in range(count):
        cut = cuts[k]
        if cut.is_empty:
            layers.append(None)
            continue
        here = part_outlines[k].offset(xy_distance_mm) if xy_distance_mm > 0.0 else part_outlines[k]
        blocked = _union([here, *part_outlines[k : k + gap + 1]])
        area = Region(cut.cross_section - blocked.cross_section)
        if area.area < MIN_SUPPORT_MM2:
            layers.append(None)
            continue
        roof = _union(part_outlines[k + gap + 1 : k + gap + 1 + keep])
        interface = Region(area.cross_section ^ roof.cross_section)
        if wall_loops > 0 and wall_offset_mm > 0.0:
            outer = Region(area.offset(wall_offset_mm).cross_section - blocked.cross_section)
        else:
            outer = area
        layers.append(SupportLayer(area, interface, outer))
    return layers


def support_gap_layers(z_gap_mm: float, thicknesses: tuple[float, ...] | list[float]) -> int:
    """How many layers the interface is kept below the overhang, for ``z_gap_mm``."""
    if z_gap_mm <= 0.0:
        return 0
    return max(1, math.ceil(z_gap_mm / max(min(thicknesses), 1e-9)))


def support_fill(
    layer: SupportLayer,
    *,
    width_mm: float,
    density_pct: float,
    wall_loops: int,
    layer_index: int = 0,
) -> tuple[list[NDArray[np.float64]], list[NDArray[np.float64]], list[NDArray[np.float64]]]:
    """Grid lines and wall loops for one support layer.

    Args:
        layer: The support area, its interface and the region whose boundary the
            walls follow.
        width_mm: Extrusion width, mm.
        density_pct: Support density, percent (the grid's line coverage).
        wall_loops: Number of wall loops around each support island; 0 prints no
            wall and leaves the fill unchanged.
        layer_index: The layer's index in its series; picks the interface
            direction, which alternates between 45 and 135 degrees.

    Returns:
        Three lists of (k, 2) polylines, mm: the support grid over
        ``area - interface`` clipped to the inside of the walls (two line sets
        at 45 and 135 degrees), the dense interface (one line set at line-width
        spacing) clipped the same way, and the wall loops. Each wall polyline is
        closed, with its first point repeated at the end.

    Context:
        The interface used to be a crossed grid at line-width spacing, which put
        down twice the material a solid layer needs. The surplus bulged into the
        Z gap and fused the interface to the part on the first support coupon
        (ASA on the Qidi Plus 4, 2026-12-12). One direction per layer, crossed
        by the next layer, is a solid surface at the right volume.

    Algorithm:
        Wall loop i (0-based) is the boundary of ``outer`` shrunk by
        ``(i + 0.5) * width_mm``, so the outermost bead's outside edge lies on
        ``outer``. The fill is clipped to ``outer`` shrunk by
        ``wall_loops * width_mm``, the inner edge of the innermost wall.

    Invariants:
        With ``wall_loops == 0`` the fill is exactly what it was before walls
        existed; wall points lie inside ``outer``. A hollow layer has no grid:
        each island of ``outer`` gets ``max(wall_loops, 1)`` loops (one by
        default, a single wall thickness: owner, 2026-12-12), and only the
        interface is filled inside them.
    """
    interface_angle = GRID_ANGLE_RAD + (math.pi / 2.0) * (layer_index % 2)
    if layer.hollow:
        return _hollow_fill(layer, width_mm, wall_loops, interface_angle)
    loops = max(int(wall_loops), 0)
    walls: list[NDArray[np.float64]] = []
    fill_area = layer.area
    if loops > 0:
        fill_area = layer.outer.offset(-loops * width_mm)
        walls = _wall_loops(layer.outer, loops, width_mm)
    normal_area = Region(layer.area.cross_section - layer.interface.cross_section)
    interface_area = layer.interface
    if loops > 0:
        normal_area = Region(normal_area.cross_section ^ fill_area.cross_section)
        interface_area = Region(interface_area.cross_section ^ fill_area.cross_section)
    spacing = width_mm / (max(density_pct, 1.0) / 100.0)
    return (
        _lines(normal_area, spacing, (GRID_ANGLE_RAD, GRID_ANGLE_RAD + math.pi / 2.0)),
        _lines(interface_area, width_mm, (interface_angle,)),
        walls,
    )


def _hollow_fill(
    layer: SupportLayer, width_mm: float, wall_loops: int, interface_angle: float
) -> tuple[list[NDArray[np.float64]], list[NDArray[np.float64]], list[NDArray[np.float64]]]:
    """Wall loops and the interface inside them, no grid (tree branches).

    Args:
        layer: A hollow support layer.
        width_mm: Extrusion width, mm.
        wall_loops: The support wall-loop setting; at least one loop is printed,
            since a hollow branch with no wall would print nothing.
        interface_angle: This layer's interface direction, radians from +X.

    Returns:
        The same three lists as ``support_fill``; the grid list is always empty.

    Context:
        The first v2 added a second loop on islands wider than a 1.5 mm-radius
        disc. Branch tops seeded 1 mm apart merge into one wide island, so the
        coupon got two walls everywhere; the owner wants a single wall thickness
        (2026-12-12).

    Algorithm:
        ``max(wall_loops, 1)`` loops around every island of ``outer``; the
        interface is clipped to ``outer`` shrunk by that many widths.
    """
    loops = max(int(wall_loops), 1)
    walls = _wall_loops(layer.outer, loops, width_mm)
    inside = layer.outer.offset(-loops * width_mm)
    interface_area = Region(layer.interface.cross_section ^ inside.cross_section)
    return [], _lines(interface_area, width_mm, (interface_angle,)), walls


def _wall_loops(outer: Region, loops: int, width_mm: float) -> list[NDArray[np.float64]]:
    """Closed wall loops inside ``outer``: loop i is its boundary shrunk by (i + 0.5) widths.

    The outermost bead's outside edge lies on ``outer``. A loop that does not fit
    (the shrunk region is empty) is dropped. Each polyline repeats its first point
    at the end, mm.
    """
    walls: list[NDArray[np.float64]] = []
    for i in range(loops):
        ring = outer.offset(-(i + 0.5) * width_mm)
        if ring.is_empty:
            continue
        for polygon in ring.polygons():
            if len(polygon) < 3:
                continue
            closed: NDArray[np.float64] = np.concatenate([polygon, polygon[:1]])
            walls.append(closed)
    return walls


def _lines(
    region: Region, spacing_mm: float, angles_rad: tuple[float, ...]
) -> list[NDArray[np.float64]]:
    """Scan lines over ``region`` in each of ``angles_rad``, as (2, 2) segments, mm.

    Two perpendicular angles give the support grid; one angle gives a solid
    interface layer.
    """
    if region.is_empty or spacing_mm <= 0.0:
        return []
    segments = np.vstack([scanline_fill(region, spacing_mm, angle) for angle in angles_rad])
    return [np.asarray(segment, dtype=np.float64) for segment in segments]


def _union(regions: list[Region]) -> Region:
    """Union of a few regions (order does not matter)."""
    total = Region.empty()
    for region in regions:
        if not region.is_empty:
            total = Region(total.cross_section + region.cross_section)
    return total
