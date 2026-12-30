"""Paths for one island of one layer: wall loops, rectilinear fill, ordering (S7).

Context:
    The planner (``slicing.planner``) cuts a layer's outline, splits it into islands
    and calls ``island_paths`` for each. Everything here is 2D (bed XY, mm); the
    planner adds the layer height. Owner decisions for the first prints (PLAN, fast
    path, 2026-12-05): walls are printed **inner walls first, then the outer wall**,
    and everything inside the walls is **100 % solid rectilinear fill** at ±45°.

    Spacing between neighbouring beads is ``width - height * (1 - pi/4)`` (the
    stadium bead model, ``toolpath.bead_area``), so beads of that spacing cover the
    area exactly once and the deposited volume matches the part.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Final

import numpy as np
from numpy.typing import NDArray

from anticline.slicing.geometry import Region
from anticline.toolpath.ir import STADIUM_LOSS

FILL_WALL_OVERLAP: Final = 0.15
"""Fill reaches this fraction of a line width into the innermost wall, so they bond."""
MIN_SEGMENT_MM: Final = 1e-3
"""Fill segments shorter than this are dropped (they would only make a blob)."""


def bead_spacing(width_mm: float, height_mm: float) -> float:
    """Centre-to-centre distance of neighbouring beads that just touch, mm.

    ``width - height * (1 - pi/4)``: the flat part of the stadium bead. With this
    spacing, ``bead_area / spacing == height``, i.e. one layer of material.
    """
    return width_mm - height_mm * STADIUM_LOSS


@dataclass(frozen=True, slots=True)
class Loop:
    """One wall loop, or a piece of one.

    Attributes:
        points: Vertices, mm, float64 (k, 2). A closed loop joins its last point to
            its first (not repeated); an open piece runs from first to last.
        wall: 0 for the outer wall, 1 for the next one in, and so on.
        closed: False for a piece of a loop that a modifier zone cuts off
            (``zoned_walls``): it starts and ends at the zone's edge.
    """

    points: NDArray[np.float64]
    wall: int
    closed: bool = True


@dataclass(frozen=True, slots=True)
class IslandPaths:
    """Everything to print for one island, before ordering.

    Attributes:
        loops: Wall loops, outermost (``wall`` 0) first.
        fill: Fill segments, mm, float64 (n, 2, 2): start and end point of each.
    """

    loops: list[Loop]
    fill: NDArray[np.float64]


def island_paths(
    island: Region, *, walls: int, width_mm: float, height_mm: float, fill_angle_rad: float
) -> IslandPaths:
    """Walls and fill for one island.

    Args:
        island: One connected piece of a layer's outline (may have holes).
        walls: Number of wall loops wanted (``wall_loops`` setting); fewer are made
            where the island is too thin.
        width_mm: Extrusion width, mm.
        height_mm: Layer thickness, mm (sets the bead spacing).
        fill_angle_rad: Direction of the fill lines, radians from +X.

    Returns:
        The loops and the fill segments.

    Algorithm:
        Wall ``i`` runs along the outline offset inward by ``width/2 + i*spacing``
        (its bead's outer edge then touches the outline). Fill lines end where the
        innermost wall's bead ends: half a spacing inside that wall's centre line,
        less ``FILL_WALL_OVERLAP * width`` so the fill bonds to it. Each fill line
        then covers a band of one spacing exactly, and the volume adds up.
    """
    loops, fill_region = island_walls(island, walls=walls, width_mm=width_mm, height_mm=height_mm)
    spacing = bead_spacing(width_mm, height_mm)
    return IslandPaths(loops, scanline_fill(fill_region, spacing, fill_angle_rad))


def island_walls(
    island: Region, *, walls: int, width_mm: float, height_mm: float
) -> tuple[list[Loop], Region]:
    """Wall loops for one island, and the region left inside them for fill.

    Same rules as ``island_paths`` (which uses it): wall ``i`` along the outline
    offset by ``width/2 + i*spacing``; the fill region reaches
    ``FILL_WALL_OVERLAP * width`` into the innermost wall's bead. With no wall that
    fits, the fill region is the island shrunk by half a width.
    """
    spacing = bead_spacing(width_mm, height_mm)
    loops: list[Loop] = []
    inset = width_mm / 2.0
    for wall in range(walls):
        ring = island.offset(-(width_mm / 2.0 + wall * spacing))
        if ring.is_empty:
            break  # too thin for another wall
        loops.extend(Loop(points, wall) for points in ring.polygons())
        inset = width_mm / 2.0 + wall * spacing + spacing / 2.0
    if loops:
        return loops, island.offset(-(inset - FILL_WALL_OVERLAP * width_mm))
    return loops, island.offset(-width_mm / 2.0)


WALL_CLIP_STEP_MM: Final = 0.25
"""Loops are split at most this far apart before being cut at a zone edge."""
JOIN_REACH: Final = 2.5
"""Open wall pieces on neighbouring walls are joined when their ends are within this
many wall spacings (a modifier edge crossing the walls at an angle spreads them)."""


def zoned_walls(
    island: Region,
    *,
    walls: int,
    zones: list[tuple[Region, int]],
    width_mm: float,
    height_mm: float,
) -> tuple[list[Loop], Region]:
    """Walls whose count changes by zone, without a wall along any zone edge (S19).

    Args:
        island: One connected piece of a layer's outline.
        walls: The wall count outside every zone (the plate's ``wall_loops``).
        zones: (area, wall count) of modifier zones, first listed first: where
            zones overlap, the first wins.
        width_mm: Line width, mm.
        height_mm: Layer thickness, mm.

    Returns:
        (loops, fill region). Loop i is kept closed where every zone along it asks
        for more than i walls, and is cut into open pieces where only some do, so
        extra inner walls appear only inside a zone that wants them (and missing
        ones only inside a zone that wants fewer). The fill region is, in each zone,
        what is left inside that zone's own innermost wall.

    Context:
        Owner (2026-12-06): Orca and Bambu give a modifier its own closed walls,
        which leaves a seam inside the part along the modifier's edge. Here the
        loops are the island's own offsets for every count, so a zone only decides
        which stretches of them are printed.
    """
    if not zones or all(count == walls for _area, count in zones):
        return island_walls(island, walls=walls, width_mm=width_mm, height_mm=height_mm)
    pieces: list[tuple[Region, int]] = []
    rest = island
    for area, count in zones:
        inside = Region(rest.cross_section ^ area.cross_section)
        if not inside.is_empty:
            pieces.append((inside, count))
            rest = Region(rest.cross_section - inside.cross_section)
    pieces.append((rest, walls))
    most = max(count for _area, count in pieces)
    spacing = bead_spacing(width_mm, height_mm)
    loops: list[Loop] = []
    for wall in range(most):
        ring = island.offset(-(width_mm / 2.0 + wall * spacing))
        if ring.is_empty:
            break
        wanted = [area for area, count in pieces if count > wall and not area.is_empty]
        if len(wanted) == len([a for a, _c in pieces if not a.is_empty]):
            loops.extend(Loop(points, wall) for points in ring.polygons())
            continue
        if not wanted:
            continue
        keep = wanted[0]
        for area in wanted[1:]:
            keep = Region(keep.cross_section + area.cross_section)
        for points in ring.polygons():
            loops.extend(_clip_loop(points, keep, wall))
    loops = _join_open_pieces(loops, spacing)
    fill = Region.empty()
    for area, count in pieces:
        if area.is_empty:
            continue
        _loops, inner = island_walls(island, walls=count, width_mm=width_mm, height_mm=height_mm)
        fill = Region(fill.cross_section + (inner.cross_section ^ area.cross_section))
    return loops, fill


def _join_open_pieces(loops: list[Loop], spacing: float) -> list[Loop]:
    """Join open inner-wall pieces end to end with short U-turns at a zone edge (S19).

    Context:
        Owner (2026-12-06): a wall that stops at a modifier's edge should not just
        end. Pieces on neighbouring walls whose ends meet at the edge are joined
        into one path: the turn between them is a short bead (about one wall
        spacing) that caps the band, and the path has no free ends there. That means
        fewer start/stop blobs and no travel between the pieces. It applies to zones
        with more walls and with fewer. The outer wall (0) is never joined, so it
        keeps its own speed and is still printed last.

    Algorithm:
        Candidate pairs are ends of pieces on walls i and i + 1 no further apart
        than ``JOIN_REACH`` spacings. They are taken nearest first, each end at most
        once and never closing a cycle (union-find). The joined pieces are then
        walked from a free end into single open paths, each labelled with the
        lowest wall index it contains.

    Complexity:
        O(e²) over the e open-piece ends of one island (few).
    """
    open_inner = [k for k, lp in enumerate(loops) if not lp.closed and lp.wall > 0]
    if len(open_inner) < 2:
        return loops
    ends: list[tuple[int, int, NDArray[np.float64]]] = []  # (piece, 0=start/1=end, point)
    for k in open_inner:
        ends.append((k, 0, loops[k].points[0]))
        ends.append((k, 1, loops[k].points[-1]))
    reach = JOIN_REACH * spacing
    pairs: list[tuple[float, int, int]] = []
    for a in range(len(ends)):
        for b in range(a + 1, len(ends)):
            ka, kb = ends[a][0], ends[b][0]
            if ka == kb or abs(loops[ka].wall - loops[kb].wall) != 1:
                continue
            distance = float(np.linalg.norm(ends[a][2] - ends[b][2]))
            if distance <= reach:
                pairs.append((distance, a, b))
    pairs.sort()
    parent = {k: k for k in open_inner}

    def root(k: int) -> int:
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    used: set[int] = set()
    link: dict[int, int] = {}  # end index -> joined end index
    for _distance, a, b in pairs:
        if a in used or b in used:
            continue
        ra, rb = root(ends[a][0]), root(ends[b][0])
        if ra == rb:
            continue  # would close a ring of pieces
        parent[ra] = rb
        used.update((a, b))
        link[a], link[b] = b, a
    if not link:
        return loops
    end_of = {(k, side): i for i, (k, side, _p) in enumerate(ends)}
    joined: list[Loop] = []
    done: set[int] = set()
    for k in open_inner:
        if k in done:
            continue
        # Walk to a free end of this chain, then along it.
        start_piece, start_side = k, 0
        seen: set[int] = set()
        while True:
            seen.add(start_piece)
            e = end_of[(start_piece, start_side)]
            if e not in link:
                break
            other = ends[link[e]]
            if other[0] in seen:
                break
            start_piece, start_side = other[0], 1 - other[1]
        points: list[NDArray[np.float64]] = []
        walls: list[int] = []
        piece, side = start_piece, start_side
        while True:
            done.add(piece)
            run = loops[piece].points if side == 0 else loops[piece].points[::-1]
            points.append(run)
            walls.append(loops[piece].wall)
            exit_end = end_of[(piece, 1 - side)]
            if exit_end not in link:
                break
            nxt = ends[link[exit_end]]
            if nxt[0] in done:
                break
            piece, side = nxt[0], nxt[1]
        joined.append(Loop(np.vstack(points), min(walls), closed=False))
    rest = [lp for k, lp in enumerate(loops) if k not in set(open_inner)]
    return rest + joined


def _clip_loop(points: NDArray[np.float64], keep: Region, wall: int) -> list[Loop]:
    """The stretches of a closed loop that lie inside ``keep``, as loops or open pieces.

    Algorithm:
        Split the loop's edges to at most ``WALL_CLIP_STEP_MM``, test each piece's
        midpoint against ``keep`` (even-odd), and join consecutive kept pieces into
        runs, joining the last run to the first across the loop's start. A loop
        kept all the way round stays closed.
    """
    ring = np.vstack([points, points[:1]])
    start, end = ring[:-1], ring[1:]
    pieces = np.maximum(1, np.ceil(np.linalg.norm(end - start, axis=1) / WALL_CLIP_STEP_MM))
    counts = pieces.astype(np.int64)
    edge = np.repeat(np.arange(len(counts)), counts)
    step = np.arange(int(counts.sum())) - np.repeat(np.cumsum(counts) - counts, counts)
    t0 = (step / counts[edge])[:, None]
    t1 = ((step + 1) / counts[edge])[:, None]
    a = start[edge] + t0 * (end[edge] - start[edge])
    b = start[edge] + t1 * (end[edge] - start[edge])
    inside = _points_in((a + b) / 2.0, keep.polygons())
    if inside.all():
        return [Loop(points, wall)]
    if not inside.any():
        return []
    # Rotate so the sequence starts just after an excluded piece; then runs don't wrap.
    first_out = int(np.flatnonzero(~inside)[0])
    order = np.roll(np.arange(len(inside)), -first_out)
    a, b, inside = a[order], b[order], inside[order]
    # Run boundaries: where ``inside`` switches on (start) and off (end).
    switches = np.flatnonzero(np.diff(np.concatenate([[0], inside.astype(np.int8), [0]])))
    starts, ends = switches[0::2], switches[1::2]
    return [
        Loop(np.vstack([a[k:j], b[j - 1 : j]]), wall, closed=False)
        for k, j in zip(starts.tolist(), ends.tolist(), strict=True)
    ]


SPARSE_PATTERNS: Final = ("cubic", "grid", "rectilinear", "gyroid")
"""Sparse infill patterns the catalog offers. Cubic is in ``slicing.cubic``, gyroid is
``gyroid_paths``."""
GYROID_LENGTH_PER_AREA: Final = 2.75
"""Length of a gyroid slice's zero lines per unit area at period 1 (measured, varies
about ±14% with height). Line width × length / area = density, so the period for a
density d is 2.75 · w / d."""
GYROID_CELL_SHARE: Final = 0.5
"""Grid cell for tracing gyroid lines, as a share of the line width."""
HOP_SLACK_MM: Final = 0.1
"""How far a hop inside the infill may reach into the innermost wall, mm: a quarter of its
width, so a hop along the edge of the infill still counts as inside."""
HOP_CHUNK: Final = 256
"""Hops tested against the outlines at a time, to bound the memory."""


def sparse_fill(
    region: Region,
    *,
    width_mm: float,
    density: float,
    pattern: str,
    angle_rad: float,
    layer_index: int,
) -> NDArray[np.float64]:
    """Sparse infill lines for ``region`` (S19).

    Args:
        region: Where sparse infill goes (inside the walls, outside solid shells).
        width_mm: Line width, mm.
        density: Share of the area filled, 0..1 (0 gives no lines).
        pattern: ``"rectilinear"`` (one direction per layer, turning 90° each
            layer) or ``"grid"`` (both directions every layer). ``"cubic"`` and
            ``"gyroid"`` depend on the layer's height and are drawn by
            ``cubic_paths`` and ``gyroid_paths``; here they fall back to grid.
        angle_rad: The layer's base direction, radians from +X.
        layer_index: The layer's index in its field; turns rectilinear lines.

    Returns:
        Segments, float64 (n, 2, 2), mm.

    Raises:
        ValueError: For an unknown pattern.

    Algorithm:
        One direction of lines at spacing w / density covers ``density`` of the
        area. Grid draws two crossing directions, each at 2 · w / density, so the
        total is the same.
    """
    if pattern not in SPARSE_PATTERNS:
        raise ValueError(f"unknown sparse infill pattern {pattern!r}")
    if density <= 0.0 or region.is_empty:
        return np.zeros((0, 2, 2))
    density = min(density, 1.0)
    if pattern == "rectilinear":
        turn = math.pi / 2.0 if layer_index % 2 else 0.0
        return scanline_fill(region, width_mm / density, angle_rad + turn)
    spacing = 2.0 * width_mm / density
    first = scanline_fill(region, spacing, angle_rad)
    second = scanline_fill(region, spacing, angle_rad + math.pi / 2.0)
    return np.concatenate([first, second])


def scanline_fill(
    region: Region, spacing_mm: float, angle_rad: float, *, offset_mm: float = 0.0
) -> NDArray[np.float64]:
    """Parallel fill lines clipped to ``region``.

    Args:
        region: Where fill centre lines may run.
        spacing_mm: Distance between neighbouring lines, mm (> 0).
        angle_rad: Line direction, radians from +X.
        offset_mm: Moves all lines sideways, to the left of their direction, mm.

    Returns:
        Segments, mm, float64 (n, 2, 2), ordered line by line. Lines sit at
        multiples of ``spacing_mm`` across the direction (measured from the
        origin) plus ``offset_mm``, so layers with the same angle line up.

    Algorithm:
        Rotate the outlines by ``-angle`` so the lines are horizontal. For every
        scanline y and every edge, the half-open test ``lo <= y < hi`` finds the
        crossings (each closed outline is crossed an even number of times, and
        horizontal edges never). Sorting crossings by (line, x) and pairing them
        gives the inside spans (even-odd rule, so holes are skipped). Rotate back.

    Complexity:
        O(lines x edges) memory and time, vectorized.
    """
    if spacing_mm <= 0.0 or not math.isfinite(spacing_mm):
        raise ValueError(f"fill spacing must be positive, got {spacing_mm!r}")
    polygons = region.polygons()
    if not polygons:
        return np.zeros((0, 2, 2))
    cos_a, sin_a = math.cos(angle_rad), math.sin(angle_rad)
    to_local = np.array([[cos_a, sin_a], [-sin_a, cos_a]])  # rotation by -angle
    starts = np.concatenate([p @ to_local.T for p in polygons])
    ends = np.concatenate([np.roll(p, -1, axis=0) @ to_local.T for p in polygons])
    lo = np.minimum(starts[:, 1], ends[:, 1])
    hi = np.maximum(starts[:, 1], ends[:, 1])
    first = math.ceil((lo.min() - offset_mm) / spacing_mm)
    last = math.floor((hi.max() - offset_mm) / spacing_mm)
    if last < first:
        return np.zeros((0, 2, 2))
    ys = np.arange(first, last + 1) * spacing_mm + offset_mm
    crosses = (ys[:, None] >= lo[None, :]) & (ys[:, None] < hi[None, :])
    line, edge = np.nonzero(crosses)
    if len(line) == 0:
        return np.zeros((0, 2, 2))
    y = ys[line]
    x0, y0 = starts[edge, 0], starts[edge, 1]
    x1, y1 = ends[edge, 0], ends[edge, 1]
    x = x0 + (y - y0) * (x1 - x0) / (y1 - y0)
    order = np.lexsort((x, line))
    x, y = x[order], y[order]
    spans_x = x.reshape(-1, 2)
    spans_y = y.reshape(-1, 2)[:, 0]
    keep = spans_x[:, 1] - spans_x[:, 0] > MIN_SEGMENT_MM
    local = np.stack(
        [
            np.stack([spans_x[keep, 0], spans_y[keep]], axis=1),
            np.stack([spans_x[keep, 1], spans_y[keep]], axis=1),
        ],
        axis=1,
    )
    segments: NDArray[np.float64] = local @ to_local  # rotate back by +angle
    return segments


def start_loop_near(points: NDArray[np.float64], near: NDArray[np.float64]) -> NDArray[np.float64]:
    """The loop as an open polyline that starts and ends at the vertex nearest ``near``.

    Args:
        points: Closed loop vertices, mm (k, 2), first point not repeated.
        near: Where the nozzle is, mm (2,).

    Returns:
        (k + 1, 2): rotated so the nearest vertex comes first, and closed by
        repeating it at the end. The seam (where the loop starts and ends) is
        therefore next to the previous move: a "nearest" seam.
    """
    start = int(np.argmin(np.linalg.norm(points - near[None, :], axis=1)))
    rolled = np.roll(points, -start, axis=0)
    closed: NDArray[np.float64] = np.vstack([rolled, rolled[:1]])
    return closed


def order_segments(
    segments: NDArray[np.float64], start: NDArray[np.float64]
) -> NDArray[np.float64]:
    """Greedy nearest-neighbour order for fill segments, flipping them as needed.

    Args:
        segments: (n, 2, 2) segments, mm.
        start: Nozzle position before the first one, mm (2,).

    Returns:
        (n, 2, 2): the same segments, each printed from its nearer end, in the
        order that always goes to the closest unprinted end next.

    Complexity:
        O(n²) numpy work; fine for the few hundred lines of one island's layer.
    """
    n = len(segments)
    if n == 0:
        return segments.copy()
    remaining = np.ones(n, dtype=bool)
    ordered = np.empty_like(segments)
    here = np.asarray(start, dtype=np.float64)
    for k in range(n):
        d_start = np.linalg.norm(segments[:, 0] - here, axis=1)
        d_end = np.linalg.norm(segments[:, 1] - here, axis=1)
        d = np.where(remaining, np.minimum(d_start, d_end), np.inf)
        i = int(np.argmin(d))
        seg = segments[i] if d_start[i] <= d_end[i] else segments[i, ::-1]
        ordered[k] = seg
        here = seg[1]
        remaining[i] = False
    return ordered


def hops_inside(
    region: Region, starts: NDArray[np.float64], ends: NDArray[np.float64]
) -> NDArray[np.bool_]:
    """Which straight hops stay inside ``region`` all the way, bool (n,).

    Args:
        region: The area to stay in.
        starts: Where each hop starts, float64 (n, 2), mm.
        ends: Where it ends, float64 (n, 2), mm.

    Context:
        The nozzle needn't retract or lift on its way to the next infill line if it
        doesn't cross a wall.

    Algorithm:
        A hop whose start is inside stays inside if it crosses no outline. The region is
        grown by ``HOP_SLACK_MM`` first, because infill lines end exactly on its edge.

    Complexity:
        O(hops x outline edges), vectorized; edges outside the hops' common box are
        dropped first.
    """
    inside = np.zeros(len(starts), dtype=bool)
    if region.is_empty or not len(starts):
        return inside
    grown = region.offset(HOP_SLACK_MM)
    outlines = grown.polygons()
    p = np.concatenate(outlines)
    q = np.concatenate([np.roll(outline, -1, axis=0) for outline in outlines])
    lo = np.minimum(starts.min(axis=0), ends.min(axis=0))
    hi = np.maximum(starts.max(axis=0), ends.max(axis=0))
    near = np.all((np.maximum(p, q) >= lo) & (np.minimum(p, q) <= hi), axis=1)
    p, q = p[near], q[near]
    for k in range(0, len(starts), HOP_CHUNK):
        a, b = starts[k : k + HOP_CHUNK, None], ends[k : k + HOP_CHUNK, None]
        crossed = (_side(a, b, p) != _side(a, b, q)) & (_side(p, q, a) != _side(p, q, b))
        inside[k : k + HOP_CHUNK] = ~crossed.any(axis=1)
    return inside & grown.contains(starts)


def _side(
    a: NDArray[np.float64], b: NDArray[np.float64], c: NDArray[np.float64]
) -> NDArray[np.bool_]:
    """Whether ``c`` lies to the left of the line from ``a`` to ``b`` (broadcast, (..., 2))."""
    left: NDArray[np.bool_] = (b[..., 0] - a[..., 0]) * (c[..., 1] - a[..., 1]) - (
        b[..., 1] - a[..., 1]
    ) * (c[..., 0] - a[..., 0]) > 0.0
    return left


def order_paths(
    paths: list[NDArray[np.float64]], start: NDArray[np.float64]
) -> list[NDArray[np.float64]]:
    """Greedy nearest-neighbour order for polylines (k, 2), flipping them as needed.

    The polyline version of ``order_segments`` (used for gyroid lines).

    Complexity:
        O(n²) numpy work over n polylines.
    """
    n = len(paths)
    if n == 0:
        return []
    heads = np.array([p[0] for p in paths])
    tails = np.array([p[-1] for p in paths])
    remaining = np.ones(n, dtype=bool)
    ordered: list[NDArray[np.float64]] = []
    here = np.asarray(start, dtype=np.float64)
    for _ in range(n):  # one pick per polyline; each pick is a numpy argmin
        d_head = np.linalg.norm(heads - here, axis=1)
        d_tail = np.linalg.norm(tails - here, axis=1)
        d = np.where(remaining, np.minimum(d_head, d_tail), np.inf)
        i = int(np.argmin(d))
        path = paths[i] if d_head[i] <= d_tail[i] else paths[i][::-1]
        ordered.append(path)
        here = path[-1]
        remaining[i] = False
    return ordered


def gyroid_paths(
    region: Region,
    *,
    width_mm: float,
    density: float,
    z_of: Callable[[NDArray[np.float64]], NDArray[np.float64]],
) -> list[NDArray[np.float64]]:
    """Gyroid infill lines for ``region`` (S19), as polylines float64 (k, 2).

    Args:
        region: Where sparse infill goes.
        width_mm: Line width, mm.
        density: Share of the area filled, 0..1.
        z_of: The layer's height at points (n, 2) -> (n,), mm. On a curved layer
            this is the layer surface, so the gyroid is cut where the layer really
            is and stays continuous from layer to layer through blend zones.

    Algorithm:
        The gyroid sin X cos Y + sin Y cos Z + sin Z cos X = 0, with X = 2πx/P
        (likewise Y, Z) and period P = ``GYROID_LENGTH_PER_AREA`` · w / density, is
        evaluated at the layer's height, and its ``zero_lines`` are traced on cells of
        ``GYROID_CELL_SHARE`` · w.
    """
    if density <= 0.0 or region.is_empty:
        return []
    a = 2.0 * math.pi / (GYROID_LENGTH_PER_AREA * width_mm / min(density, 1.0))

    def field(nodes: NDArray[np.float64]) -> list[NDArray[np.float64]]:
        return [_gyroid(a * nodes[:, 0], a * nodes[:, 1], a * finite_heights(z_of(nodes)))]

    return zero_lines(region, cell_mm=GYROID_CELL_SHARE * width_mm, fields=field)


def finite_heights(z: NDArray[np.float64]) -> NDArray[np.float64]:
    """Heights with those that aren't known replaced by the mean of the rest (0 if none is).

    A curved layer has no height outside its own surface, but the sampling grid of
    ``zero_lines`` reaches a little past the area. Lines there are dropped anyway.
    """
    z = np.asarray(z, dtype=np.float64)
    known = np.isfinite(z)
    filled: NDArray[np.float64] = np.where(known, z, float(z[known].mean()) if known.any() else 0.0)
    return filled


def zero_lines(
    region: Region,
    *,
    cell_mm: float,
    fields: Callable[[NDArray[np.float64]], Sequence[NDArray[np.float64]]],
) -> list[NDArray[np.float64]]:
    """The lines inside ``region`` on which a function is zero, as polylines float64 (k, 2).

    Context:
        How infill that is defined in 3D (gyroid, cubic) is drawn on a layer: the
        function is evaluated at the layer's own height, flat or curved, so the
        pattern goes on without a jump from one layer to the next.

    Args:
        region: Where lines may run.
        cell_mm: Size of the sampling grid's cells, mm. Two lines closer than that
            are not told apart.
        fields: Values at points (n, 2) -> one array (n,) per function. Several
            functions share the grid, but their lines are traced separately, so
            they may cross.

    Algorithm:
        Marching squares on a grid over the region (saddles split by the sign at the
        cell's centre). Pieces whose middle lies outside the region are dropped, so
        a line can end up to half a cell past the edge. The rest are joined at
        shared cell edges into polylines.

    Complexity:
        O(cells) per function, vectorized; the joining walks each piece once.
    """
    polygons = region.polygons()
    if not polygons:
        return []
    corners = np.concatenate(polygons)
    lo, hi = corners.min(axis=0), corners.max(axis=0)
    nx = max(2, int(np.ceil((hi[0] - lo[0]) / cell_mm)) + 1)
    ny = max(2, int(np.ceil((hi[1] - lo[1]) / cell_mm)) + 1)
    xs = lo[0] + cell_mm * np.arange(nx)
    ys = lo[1] + cell_mm * np.arange(ny)
    gx, gy = np.meshgrid(xs, ys)  # (ny, nx)
    lines: list[NDArray[np.float64]] = []
    for values in fields(np.column_stack([gx.ravel(), gy.ravel()])):
        segments, ends = _march(values.reshape(ny, nx), xs, ys)
        if len(segments):
            keep = _points_in(segments.mean(axis=1), polygons)
            lines += _chain(segments[keep], ends[keep])
    return lines


def _gyroid(
    x: NDArray[np.float64], y: NDArray[np.float64], z: NDArray[np.float64]
) -> NDArray[np.float64]:
    """The gyroid function sin x cos y + sin y cos z + sin z cos x."""
    value: NDArray[np.float64] = (
        np.sin(x) * np.cos(y) + np.sin(y) * np.cos(z) + np.sin(z) * np.cos(x)
    )
    return value


def _march(
    f: NDArray[np.float64], xs: NDArray[np.float64], ys: NDArray[np.float64]
) -> tuple[NDArray[np.float64], NDArray[np.int64]]:
    """Zero-line pieces of ``f`` (ny, nx) on the grid ``xs``, ``ys`` (marching squares).

    Returns:
        (pieces float64 (m, 2, 2), the ids of the cell edges each piece ends on,
        int64 (m, 2)). Edge ids are shared by neighbouring cells, so pieces join.
    """
    ny, nx = f.shape

    # Edge points: horizontal edges (between (i, j) and (i, j+1)), then vertical.
    def cross(f0: NDArray[np.float64], f1: NDArray[np.float64]) -> NDArray[np.float64]:
        with np.errstate(divide="ignore", invalid="ignore"):
            t = f0 / (f0 - f1)
        result: NDArray[np.float64] = np.clip(np.nan_to_num(t, nan=0.5), 0.0, 1.0)
        return result

    th = cross(f[:, :-1], f[:, 1:])  # (ny, nx-1)
    tv = cross(f[:-1, :], f[1:, :])  # (ny-1, nx)
    hx = xs[:-1][None, :] + th * (xs[1] - xs[0])
    hy = np.broadcast_to(ys[:, None], th.shape)
    vx = np.broadcast_to(xs[None, :], tv.shape)
    vy = ys[:-1][:, None] + tv * (ys[1] - ys[0])
    points = np.concatenate(
        [np.column_stack([hx.ravel(), hy.ravel()]), np.column_stack([vx.ravel(), vy.ravel()])]
    )
    n_h = th.size

    def h_id(i: NDArray[np.intp], j: NDArray[np.intp]) -> NDArray[np.int64]:
        ids: NDArray[np.int64] = (i * (nx - 1) + j).astype(np.int64)
        return ids

    def v_id(i: NDArray[np.intp], j: NDArray[np.intp]) -> NDArray[np.int64]:
        ids: NDArray[np.int64] = (n_h + i * nx + j).astype(np.int64)
        return ids

    rows, cols = np.meshgrid(np.arange(ny - 1), np.arange(nx - 1), indexing="ij")
    i: NDArray[np.intp] = rows.ravel()
    j: NDArray[np.intp] = cols.ravel()
    s00, s01 = f[i, j] > 0, f[i, j + 1] > 0
    s11, s10 = f[i + 1, j + 1] > 0, f[i + 1, j] > 0
    # Cell edges in order: bottom (i, j)-(i, j+1), right, top, left.
    edges = np.stack([h_id(i, j), v_id(i, j + 1), h_id(i + 1, j), v_id(i, j)], axis=1)
    crossed = np.stack([s00 != s01, s01 != s11, s10 != s11, s00 != s10], axis=1)
    count = crossed.sum(axis=1)
    pairs: list[NDArray[np.int64]] = []
    two = count == 2
    if two.any():
        which = np.nonzero(crossed[two])[1].reshape(-1, 2)
        pairs.append(np.take_along_axis(edges[two], which, axis=1))
    four = count == 4
    if four.any():
        centre = (f[i, j] + f[i, j + 1] + f[i + 1, j + 1] + f[i + 1, j])[four] > 0
        e = edges[four]
        same = centre == s00[four]  # corner 00 joins the centre: cut it off on its own
        first = np.where(same[:, None], e[:, [0, 1]], e[:, [0, 3]])
        second = np.where(same[:, None], e[:, [2, 3]], e[:, [2, 1]])
        pairs += [first, second]
    if not pairs:
        return np.zeros((0, 2, 2)), np.zeros((0, 2), dtype=np.int64)
    ends = np.concatenate(pairs)
    return points[ends], ends


def _points_in(
    points: NDArray[np.float64], polygons: list[NDArray[np.float64]]
) -> NDArray[np.bool_]:
    """Even-odd point-in-polygons test (k, 2), as ``anchor_clip.points_in_region``."""
    inside = np.zeros(len(points), dtype=bool)
    for a in polygons:
        b = np.roll(a, -1, axis=0)
        x, y = points[:, 0:1], points[:, 1:2]
        crosses = (a[None, :, 1] > y) != (b[None, :, 1] > y)
        with np.errstate(divide="ignore", invalid="ignore"):
            x_at = a[None, :, 0] + (y - a[None, :, 1]) * (b[None, :, 0] - a[None, :, 0]) / (
                b[None, :, 1] - a[None, :, 1]
            )
        inside ^= ((crosses & (x < x_at)).sum(axis=1) % 2).astype(bool)
    return inside


def _chain(pieces: NDArray[np.float64], ends: NDArray[np.int64]) -> list[NDArray[np.float64]]:
    """Join pieces (m, 2, 2) that share an edge id (``ends`` (m, 2)) into polylines."""
    touching: dict[int, list[int]] = {}
    for k, (a, b) in enumerate(ends.tolist()):  # one pass over pieces to index them
        touching.setdefault(a, []).append(k)
        touching.setdefault(b, []).append(k)
    used = np.zeros(len(pieces), dtype=bool)
    lines: list[NDArray[np.float64]] = []
    for start in range(len(pieces)):
        if used[start]:
            continue
        used[start] = True
        chain = [int(ends[start, 0]), int(ends[start, 1])]
        points = [pieces[start, 0], pieces[start, 1]]
        for direction in (1, 0):  # grow forwards, then backwards
            tip = chain[-1] if direction else chain[0]
            while True:
                nxt = next((k for k in touching.get(tip, []) if not used[k]), None)
                if nxt is None:
                    break
                used[nxt] = True
                a, b = int(ends[nxt, 0]), int(ends[nxt, 1])
                far, far_point = (b, pieces[nxt, 1]) if a == tip else (a, pieces[nxt, 0])
                if direction:
                    chain.append(far)
                    points.append(far_point)
                else:
                    chain.insert(0, far)
                    points.insert(0, far_point)
                tip = far
        lines.append(np.array(points))
    return lines
