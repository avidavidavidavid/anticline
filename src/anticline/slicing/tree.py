"""Tree supports: branches that descend from an overhang and merge (ADR-0017).

Context:
    The planner (``slicing.planner``) calls ``plan_tree_supports`` when the support
    pattern is ``tree``. Where grid support keeps one column per overhang area,
    tree support drops a set of round branches from the overhang, lets nearby
    branches pull together and merge into thicker trunks, and prints only those
    cross-sections. The result is the same ``SupportPlan`` the grid method returns,
    so the planner and the post-processor do not care which method made it.

    Each branch layer is marked ``hollow``: it prints as wall loops (two on wide or
    merged trunks) with no grid inside, like OrcaSlicer's and Bambu Studio's
    default trees (ADR-0017 v2, owner 2026-12-12). Only the interface is filled.

    Branches only exist in columns that are free of the part down to the bed
    (``supports.overhang_regions``), so a branch never has to tunnel through the
    model in v1. Merging is slope-limited: a branch moves at most one layer's
    worth of lateral distance per layer (``tan(max slope) * thickness``).

Invariants:
    - Every branch centre is outside the part at its layer.
    - A branch never moves more than the slope limit between layers.
    - Merging only ever reduces the number of branches going down.
    - A support region never overlaps the part; it is clipped to ``outline - part``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final

import numpy as np
import scipy.sparse  # type: ignore[import-untyped]
import scipy.sparse.csgraph  # type: ignore[import-untyped]
from numpy.typing import NDArray
from scipy.spatial import cKDTree  # type: ignore[import-untyped]

from anticline.slicing.geometry import Region
from anticline.slicing.supports import (
    MIN_SUPPORT_MM2,
    SupportLayer,
    SupportPlan,
    overhang_regions,
    support_gap_layers,
)

BRANCH_RADIUS_MM: Final = 0.8
"""Starting branch radius, mm."""
MERGE_DISTANCE_MM: Final = 1.2
"""Branches closer than this start pulling together, mm."""
MAX_SLOPE_DEG: Final = 45.0
"""Steepest branch, degrees from vertical (the usual printable limit)."""
SEED_SPACING_MM: Final = 1.0
"""Spacing of the seed branches under an overhang, mm (at most the merge distance)."""
RADIUS_GROWTH_MM: Final = 0.02
"""Radius added per layer as a branch descends, mm."""
MAX_RADIUS_MM: Final = 2.0
"""A merged trunk stops growing at this radius, mm."""
DISC_SEGMENTS: Final = 16
"""Segments of one branch's circular cross-section."""
CLEARANCE_MM2: Final = 1e-6
"""Disc/part intersections below this count as clear, mm2 (float noise at bed scale)."""


@dataclass(frozen=True, slots=True)
class BranchNode:
    """One branch cross-section at one layer.

    Attributes:
        xy: Centre in bed XY, mm (2,).
        radius: Branch radius, mm.
        top: Layer index where this branch's interface begins.
    """

    xy: NDArray[np.float64]
    radius: float
    top: int


@dataclass(frozen=True, slots=True)
class TreePlan:
    """One series' tree skeleton.

    Attributes:
        layers: One tuple of branch cross-sections per layer, bottom to top.
        blocked_mm2: Overhang area with no path to the bed, mm2.
    """

    layers: tuple[tuple[BranchNode, ...], ...]
    blocked_mm2: float = 0.0


@dataclass(slots=True)
class _Node:
    """A branch while it grows down (mutable: it moves and thickens)."""

    xy: NDArray[np.float64]
    radius: float
    top: int


def plan_tree(
    outlines: tuple[Region, ...] | list[Region],
    thicknesses: tuple[float, ...] | list[float],
    *,
    threshold_angle_deg: float,
    z_gap_mm: float,
    branch_radius_mm: float = BRANCH_RADIUS_MM,
    max_radius_mm: float = MAX_RADIUS_MM,
    merge_mm: float = MERGE_DISTANCE_MM,
    slope_deg: float = MAX_SLOPE_DEG,
    seed_spacing_mm: float = SEED_SPACING_MM,
) -> TreePlan:
    """Grow tree branches down from each layer's overhang.

    Args:
        outlines: Each layer's footprint, bottom to top, mm.
        thicknesses: Each layer's thickness, mm.
        threshold_angle_deg: Steepest overhang printed without support, degrees.
        z_gap_mm: Gap between the interface and the overhang, mm.
        branch_radius_mm: Starting radius of one branch, mm.
        max_radius_mm: A trunk stops growing at this radius, mm.
        merge_mm: Branches closer than this pull together, mm.
        slope_deg: Steepest branch, degrees from vertical.
        seed_spacing_mm: Spacing of the seeds under an overhang, mm.

    Returns:
        The branch cross-sections per layer and the blocked overhang area.

    Algorithm:
        Seeds are placed on a grid inside each overhang, one gap below it. Layers
        are visited top to bottom: existing branches grow, nearby branches pull
        toward their cluster's area-weighted centre by at most the slope step, and
        branches that meet combine (area sum, capped radius). Seeds added at a
        layer keep their starting radius until the next layer down. Each branch is
        recorded at every layer it passes.

    Complexity:
        O(layers * nodes^2) distance checks and O(nodes) region operations per
        layer (each vectorized in Clipper2); nodes are merged aggressively.
    """
    count = min(len(outlines), len(thicknesses))
    if count < 2:
        return TreePlan(tuple(() for _ in range(count)))
    overhangs, blocked = overhang_regions(outlines, thicknesses, threshold_angle_deg)
    gap = support_gap_layers(z_gap_mm, thicknesses)
    starts: dict[int, list[_Node]] = {}
    for i, over in enumerate(overhangs):
        if over.is_empty:
            continue
        start = i - gap - 1
        if start < 0:
            continue
        for xy in _seed_points(over, seed_spacing_mm):
            starts.setdefault(start, []).append(
                _Node(xy=np.asarray(xy, dtype=np.float64), radius=branch_radius_mm, top=start)
            )

    active: list[_Node] = []
    recorded: list[list[BranchNode]] = [[] for _ in range(count)]
    for k in range(count - 1, -1, -1):
        # Only branches that came from above grow this layer; a new seed keeps
        # exactly ``branch_radius_mm`` on its first layer (review fix 3).
        for node in active:
            node.radius = min(node.radius + RADIUS_GROWTH_MM, max_radius_mm)
        if active:
            max_step = thicknesses[k] * math.tan(math.radians(slope_deg))
            _merge(
                active,
                outlines[k],
                merge_mm=merge_mm,
                max_step=max_step,
                max_radius_mm=max_radius_mm,
            )
        active.extend(starts.get(k, []))
        if not active:
            continue
        for node in active:
            recorded[k].append(BranchNode(node.xy.copy(), node.radius, node.top))
    return TreePlan(tuple(tuple(nodes) for nodes in recorded), blocked)


def plan_tree_supports(
    outlines: tuple[Region, ...] | list[Region],
    thicknesses: tuple[float, ...] | list[float],
    *,
    threshold_angle_deg: float,
    z_gap_mm: float,
    interface_layers: int,
    branch_radius_mm: float = BRANCH_RADIUS_MM,
    max_radius_mm: float = MAX_RADIUS_MM,
    merge_mm: float = MERGE_DISTANCE_MM,
    slope_deg: float = MAX_SLOPE_DEG,
    seed_spacing_mm: float = SEED_SPACING_MM,
    xy_distance_mm: float = 0.35,
    wall_offset_mm: float = 0.4,
    wall_loops: int = 1,
) -> SupportPlan:
    """Tree support as the planner's per-layer ``SupportPlan`` (ADR-0017).

    Args:
        outlines: Each layer's footprint, bottom to top, mm.
        thicknesses: Each layer's thickness, mm.
        threshold_angle_deg: Steepest overhang printed without support, degrees.
        z_gap_mm: Gap between the interface and the overhang, mm.
        interface_layers: How many top layers of a branch are interface.
        branch_radius_mm: Starting branch radius, mm.
        max_radius_mm: A trunk stops growing at this radius, mm.
        merge_mm: Branches closer than this pull together, mm.
        slope_deg: Steepest branch, degrees from vertical.
        seed_spacing_mm: Spacing of the seeds under an overhang, mm.
        xy_distance_mm: Horizontal gap kept between the support and the part on
            the same layer, mm; 0 lets the support touch the part.
        wall_offset_mm: How far the wall's outer edge lies outside the branch
            discs, mm (ADR-0015: one nozzle diameter, 0.4 on the A1 mini).
        wall_loops: Number of wall loops around each branch island; 0 means no
            wall (``outer`` is then ``area``).

    Returns:
        The per-layer support (union of branch discs, interface and wall
        boundary) plus the blocked overhang area.

    Algorithm:
        ``plan_tree`` gives the discs; each layer unions them into one region,
        clips it to the part, and derives the interface from the branches whose
        top is within ``interface_layers``. With walls, ``outer`` is the disc
        union grown by ``wall_offset_mm`` and clipped to the part.

    Invariants:
        ``interface`` is a subset of ``area``; neither ``area`` nor ``outer``
        overlaps the part at the same layer.

    Complexity:
        O(layers * nodes) region operations, each vectorized in Clipper2.
    """
    tree = plan_tree(
        outlines,
        thicknesses,
        threshold_angle_deg=threshold_angle_deg,
        z_gap_mm=z_gap_mm,
        branch_radius_mm=branch_radius_mm,
        max_radius_mm=max_radius_mm,
        merge_mm=merge_mm,
        slope_deg=slope_deg,
        seed_spacing_mm=seed_spacing_mm,
    )
    keep = max(interface_layers, 1)
    loops = max(int(wall_loops), 0)
    layers: list[SupportLayer | None] = []
    for k, nodes in enumerate(tree.layers):
        if not nodes:
            layers.append(None)
            continue
        discs = _union_discs(nodes)
        part = outlines[k].offset(xy_distance_mm).cross_section
        area = Region(discs.cross_section - part)
        if area.area < MIN_SUPPORT_MM2:
            layers.append(None)
            continue
        interface_nodes = [node for node in nodes if k > node.top - keep]
        interface = _union_discs(interface_nodes) if interface_nodes else Region.empty()
        interface = Region(interface.cross_section ^ area.cross_section)
        if loops > 0:
            grown = _union_discs(nodes, extra_mm=wall_offset_mm)
            outer = Region(grown.cross_section - part)
        else:
            outer = area
        # Branches print as wall loops only, no grid inside (ADR-0017 v2).
        layers.append(SupportLayer(area, interface, outer, hollow=True))
    return SupportPlan(tuple(layers), tree.blocked_mm2)


def _merge(
    nodes: list[_Node],
    part: Region,
    *,
    merge_mm: float,
    max_step: float,
    max_radius_mm: float,
) -> None:
    """Pull nearby branches together and combine the ones that meet, in place.

    Args:
        nodes: Branch cross-sections at this layer; modified in place.
        part: The part's outline at this layer, mm.
        merge_mm: Branches closer than this form one cluster, mm.
        max_step: Most a branch may move this layer, mm.
        max_radius_mm: Cap for a merged trunk's radius, mm.

    Context:
        Clusters are connected components: two branches belong together when a
        chain of pairwise distances at most ``merge_mm`` links them (review fix
        4). Each branch moves toward its cluster's area-weighted centre by at
        most ``max_step`` and only onto free space.

    Complexity:
        O(nodes^2) distance checks and O(nodes) disc/part tests per layer.
    """
    if len(nodes) < 2:
        return
    out: list[_Node] = []
    for cluster in _components(nodes, merge_mm):
        if len(cluster) == 1:
            out.append(cluster[0])
            continue
        weight = sum(node.radius**2 for node in cluster)
        target = sum((node.xy * node.radius**2 for node in cluster), np.zeros(2)) / weight
        for node in cluster:
            delta = target - node.xy
            distance = float(np.linalg.norm(delta))
            if distance > max_step:
                delta = delta * (max_step / distance)
            candidate = node.xy + delta
            if _free(candidate, node.radius, part):
                node.xy = candidate
        out.extend(_combine(cluster, max_step, part, max_radius_mm))
    nodes[:] = out


def _combine(
    cluster: list[_Node],
    tolerance_mm: float,
    part: Region,
    max_radius_mm: float,
) -> list[_Node]:
    """One node per group of branches that are now within ``tolerance_mm``.

    Args:
        cluster: Branches that pulled together this layer.
        tolerance_mm: Branches closer than this may combine, mm.
        part: The part's outline at this layer, mm.
        max_radius_mm: Cap for a merged trunk's radius, mm.

    Returns:
        The combined node for each group, or the group's members unchanged when
        the merged disc would overlap the part (review fix 1).

    Algorithm:
        The merged disc is centred on the area-weighted centre with radius
        ``min(sqrt(sum r^2), max_radius_mm)``. If that overlaps the part, retry
        at the largest member radius; if it still overlaps, keep the branches
        separate this layer.
    """
    combined: list[_Node] = []
    for group in _components(cluster, tolerance_mm):
        if len(group) == 1:
            combined.append(group[0])
            continue
        area = sum(item.radius**2 for item in group)
        xy = sum((item.xy * item.radius**2 for item in group), np.zeros(2)) / area
        radius = min(math.sqrt(area), max_radius_mm)
        top = min(item.top for item in group)
        if _free(xy, radius, part):
            combined.append(_Node(xy=xy, radius=radius, top=top))
            continue
        capped = min(radius, max(item.radius for item in group))
        if capped < radius and _free(xy, capped, part):
            combined.append(_Node(xy=xy, radius=capped, top=top))
            continue
        combined.extend(group)
    return combined


def _components(nodes: list[_Node], distance_mm: float) -> list[list[_Node]]:
    """Split ``nodes`` into connected components at ``distance_mm``.

    Args:
        nodes: Branch cross-sections, mm.
        distance_mm: Two branches are linked when their centres are at most this
            far apart, mm.

    Returns:
        One list per component, ordered by each component's first node; nodes keep
        their input order inside it; every node appears once.

    Algorithm:
        A k-d tree finds every pair within ``distance_mm``; the pairs form a sparse
        graph whose connected components are the merge groups. It replaced a
        pairwise Python loop that took 49 of 57 s on the owner's fin coupon
        (2026-12-12).

    Complexity:
        About O(n log n + pairs), vectorized in scipy.
    """
    count = len(nodes)
    if count < 2:
        return [list(nodes)] if nodes else []
    centres = np.array([node.xy for node in nodes], dtype=np.float64)
    pairs = cKDTree(centres).query_pairs(distance_mm, output_type="ndarray")
    graph = scipy.sparse.coo_matrix(
        (np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(count, count)
    )
    _n, labels = scipy.sparse.csgraph.connected_components(graph, directed=False)
    groups: dict[int, list[_Node]] = {}
    for index, label in enumerate(labels.tolist()):
        groups.setdefault(label, []).append(nodes[index])
    return list(groups.values())


def _free(xy: NDArray[np.float64], radius: float, part: Region) -> bool:
    """True when the branch's disc does not overlap the part at this layer.

    Args:
        xy: Disc centre in bed XY, mm (2,).
        radius: Disc radius, mm.
        part: The part's outline at this layer, mm.

    Context:
        Sampling the disc's centre and 16 ring points missed thin walls that ran
        between the samples (review fix 2). The disc region is intersected with
        the part instead, so any overlap is found.
    """
    if part.is_empty:
        return True
    overlap = Region(_disc(xy, radius).cross_section ^ part.cross_section)
    return overlap.area < CLEARANCE_MM2


def _seed_points(region: Region, spacing_mm: float) -> list[NDArray[np.float64]]:
    """A grid of points inside ``region``, ``spacing_mm`` apart.

    Args:
        region: The reachable overhang at one layer, mm2.
        spacing_mm: Grid spacing, mm.

    Returns:
        Seed centres, mm. When the grid has no point (a narrow overhang), one
        representative interior point of the region is returned so the overhang
        still gets a branch (review fix 5); no point lies on a polygon vertex.
    """
    x0, y0, x1, y1 = (float(v) for v in region.cross_section.bounds())
    xs = np.arange(x0 + spacing_mm / 2.0, x1, spacing_mm)
    ys = np.arange(y0 + spacing_mm / 2.0, y1, spacing_mm)
    if len(xs) and len(ys):
        grid = np.stack(np.meshgrid(xs, ys), axis=-1).reshape(-1, 2)
        kept = grid[region.contains(grid)]
        if len(kept):
            return list(kept)
    point = _interior_point(region)
    return [point] if point is not None else []


def _interior_point(region: Region) -> NDArray[np.float64] | None:
    """A representative point strictly inside ``region``, or None when it is empty.

    Args:
        region: An area in the XY plane, mm2.

    Returns:
        A point (2,) in mm inside the region, or None for an empty region.

    Algorithm:
        The area centroid of the outer ring, then the first vertex of the
        region shrunk by 1e-3 mm (strictly inside), then the bounding-box centre
        if it is contained.
    """
    polygons = region.polygons()
    if polygons:
        ring = polygons[0]
        if len(ring) >= 3:
            x = ring[:, 0]
            y = ring[:, 1]
            cross = x * np.roll(y, -1) - np.roll(x, -1) * y
            twice_area = float(cross.sum())
            if twice_area != 0.0:
                centroid = np.array(
                    [
                        float(((x + np.roll(x, -1)) * cross).sum() / (3.0 * twice_area)),
                        float(((y + np.roll(y, -1)) * cross).sum() / (3.0 * twice_area)),
                    ]
                )
                if bool(region.contains(centroid[None, :])[0]):
                    return centroid
    inner = region.offset(-1e-3)
    for polygon in inner.polygons():
        if len(polygon):
            return np.asarray(polygon[0], dtype=np.float64)
    x0, y0, x1, y1 = (float(v) for v in region.cross_section.bounds())
    centre = np.array([(x0 + x1) / 2.0, (y0 + y1) / 2.0])
    return centre if bool(region.contains(centre[None, :])[0]) else None


def _union_discs(
    nodes: list[BranchNode] | tuple[BranchNode, ...], *, extra_mm: float = 0.0
) -> Region:
    """Union of the branches' circular cross-sections as one region.

    Args:
        nodes: Branch cross-sections, mm.
        extra_mm: Added to every radius before the union, mm (the wall offset).
    """
    if not nodes:
        return Region.empty()
    angles = np.linspace(0.0, 2.0 * math.pi, DISC_SEGMENTS, endpoint=False)
    unit = np.column_stack([np.cos(angles), np.sin(angles)])  # counter-clockwise
    centres = np.array([node.xy for node in nodes], dtype=np.float64)
    radii = np.array([node.radius + extra_mm for node in nodes], dtype=np.float64)
    rings = centres[:, None, :] + radii[:, None, None] * unit[None, :, :]
    return Region.union_of(list(rings))


def _disc(xy: NDArray[np.float64], radius: float) -> Region:
    """A regular polygon approximating a circle, mm."""
    angles = np.linspace(0.0, 2.0 * math.pi, DISC_SEGMENTS, endpoint=False)
    ring = xy[None, :] + radius * np.column_stack([np.cos(angles), np.sin(angles)])
    return Region.from_polygons([ring])
