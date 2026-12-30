"""The 3D viewport: a pygfx scene on a screen-present rendercanvas (ADR-0003).

Context:
    The only module that touches pygfx, wgpu and rendercanvas, which ship without
    type information; it wraps them in a small typed surface (docs/conventions/code.md:
    "wrap an untyped API once"). The scene follows ui-spec "Viewport":

    - the machine's build plate with a 10 mm grid, outline and a flat label hanging
      7 mm off the front edge, and a bed-frame triad at the origin; the other plates of
      the project lie dimmed beside it (ADR-0027);
    - a perspective camera from the front-left at about 33 degrees elevation;
    - meshes for the objects on the plate;
    - an always-on GPU / fps / frame-time readout in the bottom-right corner, drawn
      by the renderer (no Qt widget over the canvas, ADR-0003).

    S5 replaces the default orbit controls with the SolidWorks mouse mapping and adds
    the view cube and placement.
"""

from __future__ import annotations

import itertools
import math
import os
import time
from collections import deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

import numpy as np
from numpy.typing import NDArray

os.environ.setdefault("RENDERCANVAS_FORCE_QT_LIB", "pyside6")

import pygfx as gfx
import wgpu
from PySide6 import QtWidgets
from rendercanvas.qt import QRenderWidget

from anticline.io.step_mesh import TriMesh
from anticline.machine.config import MachineConfig
from anticline.model.anchors import steep_anchor_mask
from anticline.model.body import Body
from anticline.model.plate_layout import PlateLayout
from anticline.toolpath.flow import move_flows, move_heights
from anticline.toolpath.ir import Feature, Toolpath
from anticline.ui.confetti import ConfettiBurst
from anticline.ui.head_look import HeadLook
from anticline.ui.theme import TOKENS, Tokens

CAMERA_AZIMUTH_DEG: Final = -22.0
"""Default view: rotated this far from straight-on front (negative = from the left)."""
CAMERA_ELEVATION_DEG: Final = 33.0
CAMERA_DISTANCE_MM: Final = 300.0
FRAMED_SHARE: Final = 0.85
"""How much of the free view several plates fill when they are framed; the rest is margin."""
MAX_COVERED_SHARE: Final = 0.6
"""Most of the view's width that framing leaves to the floating panel (tiny windows)."""
CAMERA_FOV_DEG: Final = 38.0
PLATE_LABEL_OFFSET_MM: Final = 7.0
FPS_WINDOW_FRAMES: Final = 30
"""Frames averaged (median) for the fps readout."""
READOUT_INTERVAL_S: Final = 0.25
"""How often the readout text is refreshed."""
HOVER_INTERVAL_S: Final = 1 / 15
"""Hover picking reads a GPU pixel back, so it is throttled."""
CLICK_SLOP_PX: Final = 4.0
"""A left press and release closer than this is a click, not a drag."""
BODY_COLOR: Final = "#B8BEC6"
SELECTED_COLOR: Final = "#7FD6AE"
ANCHOR_COLOR: Final = "#CB8718"
"""Anchors (S12): the amber/orange of the Anticline logo (owner choice, 2026-12-05)."""
BAD_ANCHOR_COLOR: Final = "#FA8072"
"""Anchor areas too steep for the toolhead, or folding back (S13): salmon, a paler red
(owner choice, 2026-12-05)."""
ANCHOR_PREVIEW_COLOR: Final = "#F3DDB4"
"""What a click with the anchor-face tool would toggle, under the pointer: a pale
version of the anchor amber (owner request, 2026-12-20)."""


DIMMED_SHARE: Final = 0.35
"""How much of their own colour parts on the other plates keep; the rest is the plate's."""


def dimmed(colors: NDArray[np.float32], tokens: Tokens = TOKENS) -> NDArray[np.float32]:
    """RGBA colours (n, 4) faded towards the plate's, for parts on plates that aren't active."""
    plate = np.array(gfx.Color(tokens.plate).rgba, np.float32)
    faded: NDArray[np.float32] = colors * DIMMED_SHARE + plate * (1.0 - DIMMED_SHARE)
    faded[:, 3] = colors[:, 3]
    return faded


def body_vertex_colors(
    body: Body,
    selected: bool,
    bad: NDArray[np.bool_] | None = None,
    preview: NDArray[np.bool_] | None = None,
) -> NDArray[np.float32]:
    """Per-vertex RGBA for a flat-shaded body: base (or selected) colour, anchors amber.

    Context:
        Bodies are drawn un-indexed (``flat_shaded``: 3 vertices per triangle), so
        colouring the 3 vertices of a triangle colours that triangle. Anchor faces
        of a part (S12) show in the logo's amber; a whole anchor body (an
        imported surface) is amber all over. Selection tints the rest.

        ``bad`` (per triangle) marks anchor areas that fail the slope check
        (S13); they are drawn in salmon instead of amber.

        ``preview`` (per triangle) marks the region the anchor-face tool would
        toggle on a click; it is drawn pale amber over everything else.

    Returns:
        float32 (3m, 4) colours in 0..1, in ``flat_shaded`` vertex order.
    """
    base = np.array(gfx.Color(SELECTED_COLOR if selected else BODY_COLOR).rgba, np.float32)
    amber = np.array(gfx.Color(ANCHOR_COLOR).rgba, np.float32)
    per_triangle = np.tile(base, (len(body.mesh.faces), 1))
    per_triangle[body.anchor_mask()] = amber
    if bad is not None:
        per_triangle[bad] = np.array(gfx.Color(BAD_ANCHOR_COLOR).rgba, np.float32)
    if preview is not None:
        per_triangle[preview] = np.array(gfx.Color(ANCHOR_PREVIEW_COLOR).rgba, np.float32)
    colors: NDArray[np.float32] = np.repeat(per_triangle, 3, axis=0)
    return colors


FEATURE_COLORS: Final[dict[int, tuple[float, float, float, float]]] = {
    Feature.OUTER_WALL: (1.00, 0.62, 0.20, 1.0),  # orange: the visible surface
    Feature.INNER_WALL: (1.00, 0.86, 0.35, 1.0),  # yellow
    Feature.SOLID_INFILL: (0.62, 0.45, 0.95, 1.0),  # violet
    Feature.TOP_SURFACE: (0.95, 0.35, 0.35, 1.0),
    Feature.BOTTOM_SURFACE: (0.40, 0.75, 0.95, 1.0),
    Feature.SPARSE_INFILL: (0.75, 0.50, 0.30, 1.0),
    Feature.BRIDGE: (0.30, 0.85, 0.85, 1.0),
    Feature.WAVE_OVERHANG: (0.35, 0.90, 0.45, 1.0),  # green: supportless rings
    Feature.SUPPORT: (0.55, 0.65, 0.85, 1.0),  # blue-grey: support
    Feature.SUPPORT_INTERFACE: (0.80, 0.80, 0.95, 1.0),  # pale: interface
    Feature.SUPPORT_WALL: (0.55, 0.65, 0.85, 1.0),  # blue-grey: support wall
    Feature.BRIM: (0.45, 0.80, 0.55, 1.0),  # green: brim (Bambu Studio's skirt colour)
}
"""Preview colour per extrusion feature, RGBA 0..1 (S8-lite; travel is not drawn)."""
UNKNOWN_FEATURE_COLOR: Final = (0.8, 0.8, 0.8, 1.0)
TOOLPATH_THICKNESS_PX: Final = 2.0
"""Former fixed line width, px (S8-lite); kept for reference, lines now use bead width."""
BEAD_WIDTH_SHARE: Final = 0.85
"""Preview beads are drawn this share of their width, so neighbours stay apart
(owner, 2026-12-06)."""
BEAD_HEIGHT_SHARE: Final = 0.85
"""...and this share of their height, so layers stay apart in a side view."""
BEAD_MESH_MAX_SEGMENTS: Final = 600_000
"""Above this many segments Preview falls back to flat lines (``width_groups``):
a bead mesh costs about 300 bytes of GPU memory per segment."""
WIDTH_STEP_MM: Final = 0.01
"""Bead widths are drawn to the nearest 0.01 mm: one line object per width (pygfx
has no per-vertex line thickness), a handful per plate."""
KEEPOUT_COLOR: Final = (0.95, 0.30, 0.25)
"""Keep-out zones on the bed (P1S load line, bed exclusions): translucent red."""
KEEPOUT_OPACITY: Final = 0.28
KEEPOUT_BED_MM: Final = 1.0
"""A keep-out box starting at most this high is drawn on the bed (it affects parts)."""
STOP_LINK_TEXT: Final = "[stop slicing]"
STOP_LINK_COLOR: Final = (0.95, 0.45, 0.40, 1.0)
STOP_LINK_GAP_PX: Final = 12.0
"""Space between the stop link and the "Slicing…" card, px."""
ESTIMATE_MARGIN_PX: Final = 14.0
"""Gap between the estimate box and the viewport's top-right corner, px."""
ESTIMATE_PAD_PX: Final = 9.0
"""Space between the estimate box's border and its text, px."""
VIOLATION_COLOR: Final = (1.0, 0.15, 0.15)
VIOLATION_SIZE_PX: Final = 9.0
"""Unsafe spots in Preview (S10): bright red dots, drawn over the toolpath."""
CENTER_SIZE_PX: Final = 20.0
"""Size of a part's center-of-mass mark, logical px; the whole plate's is larger."""
PLATE_CENTER_SIZE_PX: Final = 32.0
BODY_ROOM_MM: Final = 15.0
"""Space around a part that is looked at alone (``frame_body``)."""
CENTER_COLOR: Final = (1.0, 1.0, 1.0)
"""The light quarters of a part's mark."""
PLATE_CENTER_COLOR: Final = (0.25, 0.65, 1.0)
"""The same for the whole plate: blue, so it isn't taken for a part's (owner, 2026-12-30)."""
CENTER_LINE_COLOR: Final = (1.0, 0.75, 0.2, 0.9)
"""The line from a center of mass straight down to the bed."""
WARMUP_POSITION: Final = (0.0, 0.0, -100_000.0)
"""Where the print head is drawn while warming up: far outside any view, mm."""
TOOLHEAD_COLOR: Final = (0.72, 0.78, 0.86)
TOOLHEAD_OPACITY: Final = 0.23  # owner, 2026-12-05: two-thirds of the first 0.35
HEAD_LOOK_OPACITY: Final = 0.5
"""Realistic print heads (ADR-0024). Less see-through than the plain ones: only the
nearest surface is drawn, so the toolpath shows through one layer instead of many."""
HEAD_GLASS_OPACITY: Final = 0.2
"""See-through covers of a realistic head (the H2D's smoked front cover)."""
CONE_COLOR: Final = (0.35, 0.66, 0.90)
CONE_OPACITY: Final = 0.35
"""Print head (graphics only) and clearance cone in Preview: see-through, so the
toolpath under them stays visible (S6)."""


GIZMO_VIEW_SHARE: Final = 0.18
"""The on-canvas handles span about this share of the viewport's height."""
GIZMO_MIN_PX: Final = 80.0
"""Smallest handle size in logical pixels, so they stay usable in a small window."""
COLOR_MODES: Final = ("feature", "height", "flow")
"""What Preview colours the toolpath by (S17): its feature, bead height, or flow."""
RAMP_STOPS: Final = np.array(
    [
        [0.267, 0.005, 0.329, 1.0],
        [0.229, 0.322, 0.546, 1.0],
        [0.128, 0.567, 0.551, 1.0],
        [0.369, 0.789, 0.383, 1.0],
        [0.993, 0.906, 0.144, 1.0],
    ],
    dtype=np.float32,
)
"""Viridis, low (dark purple) to high (yellow): even steps look even, and it reads
for colour-blind viewers too."""


def ramp_colors(values: NDArray[np.float64], low: float, high: float) -> NDArray[np.float32]:
    """RGBA (n, 4) for ``values`` on the viridis ramp from ``low`` to ``high``.

    Values outside the range clamp to its ends; a range of (almost) zero width
    shows the middle colour.
    """
    if high - low < 1e-12:
        t = np.full(len(values), 0.5)
    else:
        t = np.clip((values - low) / (high - low), 0.0, 1.0)
    position = t * (len(RAMP_STOPS) - 1)
    index = np.minimum(position.astype(np.intp), len(RAMP_STOPS) - 2)
    frac = (position - index)[:, None].astype(np.float32)
    colors: NDArray[np.float32] = RAMP_STOPS[index] * (1 - frac) + RAMP_STOPS[index + 1] * frac
    return colors


def color_range(toolpaths: Iterable[Toolpath], color_by: str) -> tuple[float, float] | None:
    """The values between which the colour ramp runs, over all of ``toolpaths``.

    Context:
        Preview shows every sliced plate at once, so a colour has to mean the same bead
        height (or flow) on all of them.

    Args:
        toolpaths: The toolpaths that are shown together.
        color_by: One of ``COLOR_MODES``.

    Returns:
        The lowest and highest bead height (mm) or flow (mm3/s); None when colouring by
        feature, or if nothing extrudes.

    Raises:
        ValueError: For an unknown ``color_by``.
    """
    if color_by not in COLOR_MODES:
        raise ValueError(f"unknown colour mode {color_by!r}")
    if color_by == "feature":
        return None
    ends = []
    for toolpath in toolpaths:
        if segment_count(toolpath) == 0:
            continue
        values = move_heights(toolpath) if color_by == "height" else move_flows(toolpath)
        ends += [values.start, values.end]
    if not ends:
        return None
    return min(float(e.min()) for e in ends), max(float(e.max()) for e in ends)


def center_of_mass_symbol(
    size: int = 64, color: tuple[float, float, float] = CENTER_COLOR
) -> NDArray[np.uint8]:
    """The usual center-of-mass mark, a circle in black and white quarters.

    Args:
        size: Width and height, px.
        color: What the white quarters are filled with instead, RGB 0..1.

    Returns:
        RGBA, uint8 (size, size, 4), see-through outside the circle, with smooth edges.
    """
    axis = np.arange(size) + 0.5 - size / 2.0
    x, y = np.meshgrid(axis, axis)
    radius = np.hypot(x, y)
    outer = size / 2.0 - 1.0
    # Within one pixel of an edge the value goes evenly from 0 to 1.
    white = np.clip(x + 0.5, 0.0, 1.0) * np.clip(y + 0.5, 0.0, 1.0)
    white += np.clip(0.5 - x, 0.0, 1.0) * np.clip(0.5 - y, 0.0, 1.0)
    ring = np.clip(radius - 0.86 * outer + 0.5, 0.0, 1.0)  # a dark rim around it all
    image = np.zeros((size, size, 4), dtype=np.uint8)
    light = (white * (1.0 - ring))[..., None]
    image[..., :3] = np.rint(255.0 * (0.06 + (np.asarray(color) - 0.06) * light))
    image[..., 3] = np.rint(255.0 * np.clip(outer - radius + 0.5, 0.0, 1.0))
    return image


def _center_points(
    points: NDArray[np.float64], size_px: float, color: tuple[float, float, float]
) -> Any:
    """Center of mass marks at ``points`` (n, 3), drawn over everything."""
    sprite = gfx.Texture(center_of_mass_symbol(color=color), dim=2)
    return gfx.Points(
        gfx.Geometry(positions=points.astype(np.float32)),
        gfx.PointsSpriteMaterial(sprite=sprite, size=size_px, depth_test=False),
        render_order=6,
    )


def segment_count(toolpath: Toolpath) -> int:
    """Number of segments ``toolpath_segments`` draws: the moves that extrude."""
    return int(np.count_nonzero(toolpath.extruding)) if len(toolpath) >= 2 else 0


def toolpath_segments(
    toolpath: Toolpath,
    color_by: str = "feature",
    value_range: tuple[float, float] | None = None,
) -> tuple[NDArray[np.float32], NDArray[np.float32]]:
    """The extrusion moves of ``toolpath`` as line segments for the GPU.

    Context:
        S8-lite preview (fast path, owner 2026-12-05): every extruding move becomes
        one line segment coloured by its feature; travel moves are left out. The
        segments stay in print order, so drawing only the first ``k`` of them shows
        the print "up to" a point in the sequence (ADR-0005: scrub by sequence).

        S17 adds colour modes: ``"height"`` (bead height) and ``"flow"`` (mm3/s),
        coloured per endpoint on the viridis ramp, so a thickness change along a line
        shows as a gradient along it.

    Args:
        toolpath: The planned moves.
        color_by: One of ``COLOR_MODES``.
        value_range: The values at the ends of the ramp (``color_range``); None takes
            the toolpath's own.

    Returns:
        ``(positions, colors)``: float32 (2k, 3) segment endpoints in mm (pairs:
        start, end), and float32 (2k, 4) RGBA per endpoint.

    Raises:
        ValueError: For an unknown ``color_by``.
    """
    if color_by not in COLOR_MODES:
        raise ValueError(f"unknown colour mode {color_by!r}")
    if len(toolpath) < 2:
        return np.zeros((0, 3), np.float32), np.zeros((0, 4), np.float32)
    moves = np.flatnonzero(toolpath.extruding)
    positions = np.empty((2 * len(moves), 3), dtype=np.float32)
    positions[0::2] = toolpath.pos[moves]
    positions[1::2] = toolpath.pos[moves + 1]
    if color_by == "feature":
        palette = np.array(
            [FEATURE_COLORS.get(i, UNKNOWN_FEATURE_COLOR) for i in range(256)], dtype=np.float32
        )
        per_move = palette[toolpath.feature[moves + 1]]
        return positions, np.repeat(per_move, 2, axis=0)
    values = move_heights(toolpath) if color_by == "height" else move_flows(toolpath)
    low, high = value_range or color_range([toolpath], color_by) or (0.0, 0.0)
    colors = np.empty((2 * len(moves), 4), dtype=np.float32)
    colors[0::2] = ramp_colors(values.start, low, high)
    colors[1::2] = ramp_colors(values.end, low, high)
    return positions, colors


def segment_widths(toolpath: Toolpath) -> NDArray[np.float64]:
    """Bead width of each segment ``toolpath_segments`` draws, mm (k,), print order.

    A move's width is the mean of its two vertices' widths (the IR keeps the bead
    size per vertex; the trapezoid rule of PLAN §4.3 averages them the same way).
    """
    if len(toolpath) < 2:
        return np.zeros(0, dtype=np.float64)
    moves = np.flatnonzero(toolpath.extruding)
    width = toolpath.width.astype(np.float64)
    widths: NDArray[np.float64] = (width[moves] + width[moves + 1]) / 2.0
    return widths


def segment_sizes(
    toolpath: Toolpath,
) -> tuple[NDArray[np.float32], NDArray[np.float32]]:
    """Bead width and height at both ends of each drawn segment, mm: two (k, 2) arrays.

    Same segments and order as ``toolpath_segments``; column 0 is the start.
    """
    if len(toolpath) < 2:
        empty = np.zeros((0, 2), dtype=np.float32)
        return empty, empty.copy()
    moves = np.flatnonzero(toolpath.extruding)
    widths = np.stack([toolpath.width[moves], toolpath.width[moves + 1]], axis=1)
    heights = np.stack([toolpath.height[moves], toolpath.height[moves + 1]], axis=1)
    return widths.astype(np.float32), heights.astype(np.float32)


def bead_mesh(
    positions: NDArray[np.float32],
    colors: NDArray[np.float32],
    widths: NDArray[np.float32],
    heights: NDArray[np.float32],
    *,
    width_share: float = BEAD_WIDTH_SHARE,
    height_share: float = BEAD_HEIGHT_SHARE,
    continues: NDArray[np.bool_] | None = None,
) -> tuple[NDArray[np.float32], NDArray[np.float32], NDArray[np.int32]]:
    """Segments as 3D bead strips: a top face and two side faces each.

    ``continues`` (k,), from ``segment_continues``, marks segments that start where
    the previous one ended (no travel between). Their shared corners are mitred,
    so a run of segments is one smooth strip with no gaps or overlaps at the bends
    (owner, 2026-12-06). None treats every segment as separate.

    Context:
        Owner (2026-12-06): flat lines at full bead width merged into solid walls,
        and a line can't show its height changing. Each segment becomes a strip
        ``width_share`` of its bead width wide and ``height_share`` of its bead
        height tall, hanging below the nozzle path (the vertex is the bead's top).
        The sides taper where the height changes along the move, and flat shading
        (``MeshPhongMaterial(flat_shading=True)``) gives top and sides different
        brightness, so beads read as separate.

    Args:
        positions: Segment endpoints from ``toolpath_segments``, float32 (2k, 3), mm.
        colors: Their RGBA colours, float32 (2k, 4).
        widths: Bead width at each segment's start and end, (k, 2), mm.
        heights: Bead height likewise, (k, 2), mm.
        width_share: Drawn share of the width.
        height_share: Drawn share of the height.
        continues: Per segment, True where it continues the previous one
            (``segment_continues``); None for no joints.

    Returns:
        ``(vertices, vertex_colors, faces)``: float32 (8k, 3), float32 (8k, 4) and
        int32 (6k, 3). Segment i owns faces ``6i .. 6i + 5``, so drawing the first
        ``6n`` faces shows the first ``n`` segments.

    Algorithm:
        Per segment, the horizontal normal of its direction (any for a vertical
        move) offsets the two top corners by half the drawn width at each end; the
        bottom corners sit the drawn height below them. Vectorised over segments.

    Complexity:
        O(k) time and memory.
    """
    k = len(positions) // 2
    if k == 0:
        return (
            np.zeros((0, 3), np.float32),
            np.zeros((0, 4), np.float32),
            np.zeros((0, 3), np.int32),
        )
    ends = positions.reshape(k, 2, 3).astype(np.float64)
    step = ends[:, 1, :2] - ends[:, 0, :2]
    length = np.hypot(step[:, 0], step[:, 1])
    flat = length > 1e-9
    direction = np.zeros((k, 2))
    direction[flat] = step[flat] / length[flat, None]
    direction[~flat] = (1.0, 0.0)  # a vertical move: any horizontal side will do
    normal = np.zeros((k, 3))
    normal[:, 0], normal[:, 1] = -direction[:, 1], direction[:, 0]
    # Side offset at each end: the segment's own normal, or at a joint with the
    # neighbouring segment the mitre (the normals' bisector, lengthened so the
    # strip keeps its width along both segments, capped at MITER_LIMIT).
    side = np.stack([normal, normal], axis=1)  # (k, 2, 3)
    if continues is not None and k > 1:
        joint = np.asarray(continues[1:], dtype=bool)  # between segment i-1 and i
        mitre = _mitre(normal[:-1], normal[1:])
        side[1:, 0][joint] = mitre[joint]
        side[:-1, 1][joint] = mitre[joint]
    half = (width_share / 2.0) * widths.astype(np.float64)  # (k, 2)
    drop = height_share * heights.astype(np.float64)
    vertices = np.empty((k, 8, 3))
    for end in (0, 1):
        top_left = ends[:, end] + side[:, end] * half[:, end, None]
        top_right = ends[:, end] - side[:, end] * half[:, end, None]
        base = 4 * end
        vertices[:, base + 0] = top_left
        vertices[:, base + 1] = top_right
        vertices[:, base + 2] = top_left
        vertices[:, base + 3] = top_right
        vertices[:, base + 2, 2] -= drop[:, end]
        vertices[:, base + 3, 2] -= drop[:, end]
    # Corners: 0/1 top left/right at the start, 2/3 below them; 4..7 at the end.
    local = np.array(
        [[0, 1, 5], [0, 5, 4], [0, 4, 6], [0, 6, 2], [1, 3, 7], [1, 7, 5]], dtype=np.int32
    )
    faces = (local[None] + 8 * np.arange(k, dtype=np.int32)[:, None, None]).reshape(-1, 3)
    pair = colors.reshape(k, 2, 4)
    vertex_colors = np.repeat(pair, 4, axis=1)  # corners 0..3 take the start colour
    return (
        vertices.reshape(-1, 3).astype(np.float32),
        vertex_colors.reshape(-1, 4).astype(np.float32),
        faces,
    )


MITER_LIMIT: Final = 2.0
"""A mitred corner is at most this many half-widths from the path (sharp turns)."""
CAP_SEGMENTS: Final = 6
"""Straight pieces in a rounded bead end (a half circle)."""


def _bead_object(
    vertices: NDArray[np.float32], colors: NDArray[np.float32], faces: NDArray[np.int32]
) -> Any:
    """A flat-shaded, vertex-coloured mesh for bead strips or caps."""
    return gfx.Mesh(
        gfx.Geometry(
            positions=vertices,
            normals=np.zeros_like(vertices),  # unused: flat shading
            indices=faces,
            colors=colors,
        ),
        gfx.MeshPhongMaterial(
            color_mode="vertex", flat_shading=True, side="both", shininess=10, pick_write=True
        ),
    )


def segment_continues(toolpath: Toolpath) -> NDArray[np.bool_]:
    """Per drawn segment, True if it continues the previous one (no travel between).

    Same segments and order as ``toolpath_segments``; the first is always False.
    """
    if len(toolpath) < 2:
        return np.zeros(0, dtype=bool)
    moves = np.flatnonzero(toolpath.extruding)
    out: NDArray[np.bool_] = np.zeros(len(moves), dtype=bool)
    out[1:] = moves[1:] == moves[:-1] + 1
    return out


def _mitre(a: NDArray[np.float64], b: NDArray[np.float64]) -> NDArray[np.float64]:
    """The mitre vector between unit normals ``a`` and ``b`` (n, 3), per row.

    Its direction bisects them and its length is 1 / cos(half the turn), so offsetting
    by it keeps the strip's width on both sides of the corner; capped at
    ``MITER_LIMIT``. A full reversal (no bisector) falls back to ``b``.
    """
    m = a + b
    norm = np.linalg.norm(m, axis=1)
    out = b.copy()
    ok = norm > 1e-6
    unit = m[ok] / norm[ok, None]
    cos_half = np.einsum("ij,ij->i", unit, b[ok])
    out[ok] = unit / np.maximum(cos_half, 1.0 / MITER_LIMIT)[:, None]
    return out


def bead_caps(
    positions: NDArray[np.float32],
    colors: NDArray[np.float32],
    widths: NDArray[np.float32],
    heights: NDArray[np.float32],
    continues: NDArray[np.bool_],
    *,
    width_share: float = BEAD_WIDTH_SHARE,
    height_share: float = BEAD_HEIGHT_SHARE,
) -> tuple[NDArray[np.float32], NDArray[np.float32], NDArray[np.int32], NDArray[np.int64]]:
    """Rounded ends for runs of bead strips: a half disc with a curved side at each end.

    Context:
        Owner (2026-12-06): strips ended in sharp, square cut-offs where a travel
        follows. A run starts at a segment that doesn't continue the previous one
        and ends where the next doesn't continue it; each end gets a half disc of
        the drawn bead width on top, with a curved side down to the bead's bottom.

    Returns:
        ``(vertices, vertex_colors, faces, keys)``: one cap per run end, in segment
        order. ``keys[c]`` is the segment the cap belongs to, so Show-up-to draws
        the caps whose key is below the segment count. Each cap has
        ``2 * CAP_SEGMENTS + 3`` vertices and ``3 * CAP_SEGMENTS`` faces.
    """
    k = len(positions) // 2
    if k == 0:
        return (
            np.zeros((0, 3), np.float32),
            np.zeros((0, 4), np.float32),
            np.zeros((0, 3), np.int32),
            np.zeros(0, np.int64),
        )
    ends = positions.reshape(k, 2, 3).astype(np.float64)
    cont = np.asarray(continues, dtype=bool)
    starts = np.flatnonzero(~cont)  # runs start here
    stops = np.flatnonzero(~np.append(cont[1:], False))  # and end here
    seg = np.concatenate([starts, stops])
    end = np.concatenate([np.zeros(len(starts), int), np.ones(len(stops), int)])
    order = np.argsort(seg, kind="stable")
    seg, end = seg[order], end[order]
    step = ends[seg, 1, :2] - ends[seg, 0, :2]
    length = np.hypot(step[:, 0], step[:, 1])
    direction = np.where(
        length[:, None] > 1e-9, step / np.maximum(length, 1e-12)[:, None], [1.0, 0.0]
    )
    # Outward: backwards at a run's start, forwards at its end.
    outward = np.where(end[:, None] == 0, -direction, direction)
    normal = np.stack([-direction[:, 1], direction[:, 0]], axis=1)
    centre = ends[seg, end]
    radius = (width_share / 2.0) * widths[seg, end].astype(np.float64)
    drop = height_share * heights[seg, end].astype(np.float64)
    n = CAP_SEGMENTS
    t = np.linspace(-np.pi / 2.0, np.pi / 2.0, n + 1)  # from one side, round the end, to the other
    rim_xy = centre[:, None, :2] + radius[:, None, None] * (
        np.cos(t)[None, :, None] * outward[:, None, :]
        + np.sin(t)[None, :, None] * normal[:, None, :]
    )
    caps = len(seg)
    vertices = np.empty((caps, 2 * n + 3, 3))
    vertices[:, 0] = centre
    vertices[:, 1 : n + 2, :2] = rim_xy
    vertices[:, 1 : n + 2, 2] = centre[:, None, 2]
    vertices[:, n + 2 :, :2] = rim_xy
    vertices[:, n + 2 :, 2] = (centre[:, 2] - drop)[:, None]
    i = np.arange(n)
    top = np.stack([np.zeros(n, int), 1 + i, 2 + i], axis=1)
    side_a = np.stack([1 + i, n + 2 + i, n + 3 + i], axis=1)
    side_b = np.stack([1 + i, n + 3 + i, 2 + i], axis=1)
    local = np.concatenate([top, side_a, side_b]).astype(np.int32)
    faces = (local[None] + (2 * n + 3) * np.arange(caps, dtype=np.int32)[:, None, None]).reshape(
        -1, 3
    )
    pair = colors.reshape(k, 2, 4)
    vertex_colors = np.repeat(pair[seg, end][:, None, :], 2 * n + 3, axis=1)
    return (
        vertices.reshape(-1, 3).astype(np.float32),
        vertex_colors.reshape(-1, 4).astype(np.float32),
        faces,
        seg.astype(np.int64),
    )


def width_groups(
    widths: NDArray[np.float64], step_mm: float = WIDTH_STEP_MM
) -> list[tuple[float, NDArray[np.int64]]]:
    """Segments grouped by bead width rounded to ``step_mm``: (width, segment indices).

    Context:
        Owner wishlist (2026-12-06): Preview draws lines at the true bead width.
        pygfx lines have one thickness per object, so each width gets its own line;
        the indices (ascending, print order) let ``show_up_to`` cut every group at
        the same point in the sequence.

    Returns:
        One entry per distinct rounded width, widest last; widths are in mm and at
        least ``step_mm`` (a zero-width segment still draws thinly).
    """
    if len(widths) == 0:
        return []
    keys = np.maximum(np.rint(widths / step_mm), 1).astype(np.int64)
    order = np.argsort(keys, kind="stable")  # stable: indices stay in print order
    keys_sorted = keys[order]
    cuts = np.flatnonzero(np.diff(keys_sorted)) + 1
    groups: list[tuple[float, NDArray[np.int64]]] = []
    for part in np.split(np.arange(len(order)), cuts):
        indices = order[part].astype(np.int64)
        groups.append((float(keys_sorted[part[0]]) * step_mm, indices))
    return groups


def keepout_rectangles(machine: MachineConfig) -> list[tuple[str, float, float, float, float]]:
    """The machine's keep-out boxes that reach the bed, as (name, x0, y0, x1, y1), mm.

    Context:
        Owner (2026-12-06): mark where parts can't go (the P1S load line and its
        front-left exclusion). Only boxes starting within ``KEEPOUT_BED_MM`` of the
        bed are drawn; the export gate checks every box.
    """
    return [
        (box.name, box.min_mm[0], box.min_mm[1], box.max_mm[0], box.max_mm[1])
        for box in machine.keepouts
        if box.min_mm[2] <= KEEPOUT_BED_MM
    ]


def keepout_zone_objects(machine: MachineConfig) -> list[Any]:
    """Translucent red rectangles with an outline and a name for ``keepout_rectangles``."""
    objects: list[Any] = []
    for name, x0, y0, x1, y1 in keepout_rectangles(machine):
        w, h = x1 - x0, y1 - y0
        fill = gfx.Mesh(
            gfx.plane_geometry(w, h),
            gfx.MeshBasicMaterial(
                color=(*KEEPOUT_COLOR, KEEPOUT_OPACITY), alpha_mode="blend", depth_write=False
            ),
        )
        fill.local.position = (x0 + w / 2, y0 + h / 2, 0.03)
        corners = np.array(
            [[x0, y0, 0.04], [x1, y0, 0.04], [x1, y1, 0.04], [x0, y1, 0.04], [x0, y0, 0.04]],
            np.float32,
        )
        edge = gfx.Line(
            gfx.Geometry(positions=corners), gfx.LineMaterial(thickness=1.5, color=KEEPOUT_COLOR)
        )
        label = gfx.Text(
            text=name.replace("_", " "),
            font_size=min(3.0, 0.6 * h),
            anchor="middle-center",
            screen_space=False,
            material=gfx.TextMaterial(color=KEEPOUT_COLOR),
        )
        label.local.position = (x0 + w / 2, y0 + h / 2, 0.06)
        objects += [fill, edge, label]
    return objects


def _ids(selection: str | Sequence[str] | None) -> tuple[str, ...]:
    """A selection (one id, several, or None) as a tuple of ids."""
    if selection is None:
        return ()
    if isinstance(selection, str):
        return (selection,)
    return tuple(selection)


def layer_stops(toolpath: Toolpath) -> NDArray[np.int64]:
    """Where each run of one layer label ends, counted in ``toolpath_segments``.

    Context:
        Owner wishlist (2026-12-06): the mouse wheel scrubs Preview a layer at a
        time. ADR-0005 keeps the toolpath one sequence with layer numbers as labels
        only, so a "layer" here is a run of extrusion moves with the same label, in
        print order; a label that comes back later (stacked parts) is another run.

    Args:
        toolpath: The planned moves.

    Returns:
        Ascending segment counts, int64 (k,): drawing the first ``stops[i]``
        segments shows the print up to the end of run ``i``. The last stop is the
        number of segments. Empty if nothing extrudes.
    """
    if len(toolpath) < 2:
        return np.zeros(0, dtype=np.int64)
    moves = np.flatnonzero(toolpath.extruding)
    if len(moves) == 0:
        return np.zeros(0, dtype=np.int64)
    labels = toolpath.layer[moves + 1]
    # NaN never equals NaN, so compare with NaN made equal to itself.
    same = (labels[1:] == labels[:-1]) | (np.isnan(labels[1:]) & np.isnan(labels[:-1]))
    ends = np.flatnonzero(~same) + 1
    stops: NDArray[np.int64] = np.append(ends, len(moves)).astype(np.int64)
    return stops


SOLIDWORKS_CONTROLS: Final[dict[str, tuple[str, str, float | tuple[float, float]]]] = {
    "mouse3": ("rotate", "drag", (0.005, 0.005)),
    "control+mouse3": ("pan", "drag", (1.0, 1.0)),
    "shift+mouse3": ("zoom", "drag", (0.005, -0.005)),
}
"""SolidWorks mapping (PLAN S5): middle-drag rotates, Ctrl+middle pans, Shift+middle
zooms. The wheel is handled by ``Viewport`` itself so it zooms about the cursor (pygfx's
orbit controller has ``zoom_to_point`` but no binding for it). The left button is left
for selection and the view cube."""

WHEEL_ZOOM_PER_NOTCH: Final = 0.0015
"""Zoom exponent per wheel delta unit: one notch (dy 100) scales the view by 2^0.15."""

VIEW_CUBE_SIZE_PX: Final = 84
VIEW_CUBE_LEFT_PX: Final = 402
"""Left edge of the view cube: just right of the floating panel (ui-spec, mockup)."""
VIEW_CUBE_BOTTOM_PX: Final = 10
VIEW_PREFIX: Final = "view:"
"""Name prefix of the view-cube faces; a click on one jumps to that view."""

PLATE_PREFIX: Final = "plate:"
"""Name prefix of the other plates' beds; a click on one makes that plate active. Body
ids can't contain a colon, so the names never clash."""

_CUBE_FACES: Final = (
    # (view, letter, outward normal, rotation of a +Z plane onto that face, colour)
    ("top", "T", (0.0, 0.0, 1.0), ((1, 0, 0), (0, 1, 0), (0, 0, 1)), "#4A525B"),
    ("bottom", "bot", (0.0, 0.0, -1.0), ((1, 0, 0), (0, -1, 0), (0, 0, -1)), "#2B3036"),
    ("front", "F", (0.0, -1.0, 0.0), ((1, 0, 0), (0, 0, 1), (0, -1, 0)), "#3E444C"),
    ("back", "B", (0.0, 1.0, 0.0), ((-1, 0, 0), (0, 0, 1), (0, 1, 0)), "#30353B"),
    ("left", "L", (-1.0, 0.0, 0.0), ((0, -1, 0), (0, 0, 1), (-1, 0, 0)), "#353B42"),
    ("right", "R", (1.0, 0.0, 0.0), ((0, 1, 0), (0, 0, 1), (1, 0, 0)), "#353B42"),
)
"""The three vectors are where the plane's local X (text right), Y (text up) and Z
(outward normal) go; they are the rotation matrix's columns."""

STANDARD_VIEWS: Final[dict[str, tuple[tuple[float, float, float], tuple[float, float, float]]]] = {
    "front": ((0.0, -1.0, 0.0), (0.0, 0.0, 1.0)),
    "back": ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
    "left": ((-1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    "right": ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    "top": ((0.0, 0.0, 1.0), (0.0, 1.0, 0.0)),
    "bottom": ((0.0, 0.0, -1.0), (0.0, -1.0, 0.0)),
}
"""Direction from the plate centre to the eye, and the camera's up vector."""


def select_gpu() -> str:
    """Pick the high-performance GPU for pygfx and return a short label for the readout.

    Returns:
        The adapter's device name, e.g. "NVIDIA GeForce RTX 3070".
    """
    adapter: Any = wgpu.gpu.request_adapter_sync(power_preference="high-performance")
    gfx.renderers.wgpu.select_adapter(adapter)
    return str(adapter.info.get("device") or "GPU")


def default_camera_eye(target: Sequence[float]) -> tuple[float, float, float]:
    """Return the default camera position for a look-at ``target`` (mm, bed frame).

    Args:
        target: The point the camera looks at, (x, y, z) mm.

    Returns:
        The eye position, ``CAMERA_DISTANCE_MM`` from the target, front-left of it at
        ``CAMERA_ELEVATION_DEG`` (same camera as the mockup, ui-spec "Viewport").
    """
    az, el = math.radians(CAMERA_AZIMUTH_DEG), math.radians(CAMERA_ELEVATION_DEG)
    to_eye = (math.cos(el) * math.sin(az), -math.cos(el) * math.cos(az), math.sin(el))
    return (
        target[0] + CAMERA_DISTANCE_MM * to_eye[0],
        target[1] + CAMERA_DISTANCE_MM * to_eye[1],
        target[2] + CAMERA_DISTANCE_MM * to_eye[2],
    )


def framing_camera(
    low: NDArray[np.float64],
    high: NDArray[np.float64],
    half_view: tuple[float, float],
    covered: float = 0.0,
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """Where the camera has to be to show a rectangle on the bed or a box, as large as fits.

    Context:
        Several plates don't fit in the default view, and the settings panel floats over
        the left part of the canvas (ADR-0027).

    Args:
        low: The rectangle's front-left corner (x, y), mm, or a box's lowest one (x, y, z).
        high: Its back-right corner (x, y), mm, or the box's highest one (x, y, z).
        half_view: Half the view's width and height at distance 1 from the camera.
        covered: The share of the view's width that is hidden on the left; at most
            ``MAX_COVERED_SHARE`` is taken into account.

    Returns:
        The eye and the point it looks at, (3,) float64 mm each, in the default direction.

    Algorithm:
        Seen from the middle, a corner lies (r, u, a) to the right, up and
        ahead. The camera looks at the middle from distance d, then steps
        ``covered * w * d`` to the left (w, h: ``half_view``), which moves the middle to
        the centre of the free part. The corner is then at
        ``(r + covered * w * d) / (w * (d + a))`` across the view, from -1 to 1, and at
        ``u / (h * (d + a))`` up. Both have to stay within the free part's share, which
        gives the smallest d for each corner and side; the largest of them is used.
    """
    if len(low) == 2:
        low, high = np.append(low, 0.0), np.append(high, 0.0)
    middle = (low + high) / 2.0
    x, y, z = middle
    ahead = middle - np.array(default_camera_eye((x, y, z)))
    ahead /= np.linalg.norm(ahead)
    right = np.cross(ahead, (0.0, 0.0, 1.0))
    right /= np.linalg.norm(right)
    covered = min(max(covered, 0.0), MAX_COVERED_SHARE)
    corners = np.array(list(itertools.product(*zip(low, high, strict=True))))
    r, u, a = np.array([right, np.cross(right, ahead), ahead]) @ (corners - middle).T
    across, upward = r / half_view[0], u / half_view[1]
    free = (1.0 - covered) * FRAMED_SHARE  # half the width the corners may use
    distance = float(
        np.max(
            [
                (across - (covered + free) * a) / free,  # the free part's right edge
                (-across + (covered - free) * a) / free,  # its left edge
                np.abs(upward) / FRAMED_SHARE - a,
            ]
        )
    )
    target = middle - right * (covered * half_view[0] * distance)
    return target - ahead * distance, target


def flat_shaded(mesh: TriMesh) -> tuple[NDArray[np.float32], NDArray[np.float32]]:
    """Un-index a mesh so every triangle gets its own face normal (crisp CAD edges).

    Args:
        mesh: Indexed triangles, mm.

    Returns:
        (positions, normals), each float32 (3m, 3) for m triangles.

    Complexity:
        O(m), vectorized.
    """
    tri = mesh.vertices[mesh.faces]  # (m, 3, 3)
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    length = np.linalg.norm(n, axis=1, keepdims=True)
    n = np.divide(n, length, out=np.zeros_like(n), where=length > 0)
    positions = tri.reshape(-1, 3).astype(np.float32)
    normals = np.repeat(n, 3, axis=0).astype(np.float32)
    return positions, normals


def orbit_centre(state: dict[str, Any], forward: Sequence[float]) -> NDArray[np.float64]:
    """The point a pygfx orbit camera turns about: ``position + forward * distance``.

    Args:
        state: ``camera.get_state()``: needs "position", "width" and "fov" (degrees).
        forward: The camera's unit view direction.
    """
    distance = 0.5 * float(state["width"]) / math.tan(math.radians(float(state["fov"])) / 2.0)
    centre: NDArray[np.float64] = np.asarray(
        state["position"], dtype=np.float64
    ) + distance * np.asarray(forward, dtype=np.float64)
    return centre


def zoom_about(state: dict[str, Any], point: NDArray[np.float64], factor: float) -> dict[str, Any]:
    """Camera state zoomed by ``factor`` about a world point (SolidWorks wheel zoom).

    Context:
        pygfx's orbit camera rotates about ``position + forward * distance(width)``.
        Scaling both the position (about ``point``) and the view width by ``factor``
        moves that orbit centre the same way, so rotating afterwards still feels right.

    Args:
        state: ``camera.get_state()``: needs "position", "width", "height".
        point: The world point to keep under the cursor (``orbit_centre`` when the
            cursor is over empty space).
        factor: < 1 zooms in, > 1 zooms out.

    Returns:
        The changed state entries, for ``camera.set_state``.
    """
    position = np.asarray(state["position"], dtype=np.float64)
    width, height = float(state["width"]), float(state["height"])
    new_position = point + (position - point) * factor
    return {
        "position": tuple(float(v) for v in new_position),
        "width": width * factor,
        "height": height * factor,
    }


VIEW_CUBE_CAMERA_DISTANCE: Final = 6.0
"""Distance of the cube's own camera from the cube's centre (cube half-size 1)."""


def face_matrix(
    normal: Sequence[float], columns: Sequence[Sequence[float]], offset: float
) -> NDArray[np.float64]:
    """4x4 placing a +Z-facing plane on a cube face.

    Args:
        normal: The face's outward unit normal.
        columns: Where the plane's local X, Y and Z go (the rotation's columns).
        offset: Distance of the face from the cube centre.
    """
    m = np.eye(4)
    m[:3, :3] = np.asarray(columns, dtype=np.float64).T
    m[:3, 3] = np.asarray(normal, dtype=np.float64) * offset
    return m


def build_view_cube(tokens: Tokens = TOKENS) -> tuple[Any, Any]:
    """The view cube with flat face letters and an XYZ triad (ui-spec "Viewport").

    Context:
        Drawn by the renderer into a small rectangle (no Qt widget over the canvas,
        ADR-0003). Each face is a pickable mesh named ``view:<name>``; clicking it
        jumps to that standard view. Letters lie flat on their faces (T, F, L, R, B,
        and "bot"), as the owner asked for in the mockup.

    Returns:
        (scene, orthographic camera); the camera is turned with the main view.
    """
    scene = gfx.Scene()
    for view, letter, normal, columns, colour in _CUBE_FACES:
        face = gfx.Mesh(
            gfx.plane_geometry(2, 2), gfx.MeshBasicMaterial(color=colour, pick_write=True)
        )
        face.name = VIEW_PREFIX + view
        face.local.matrix = face_matrix(normal, columns, 1.0)
        label = gfx.Text(
            text=letter,
            font_size=0.6 if letter == "bot" else 0.95,
            anchor="middle-center",
            screen_space=False,
            material=gfx.TextMaterial(color=tokens.heading),
        )
        label.local.matrix = face_matrix(normal, columns, 1.01)
        scene.add(face, label)
    corner = np.array([-1.3, -1.3, -1.3], dtype=np.float32)
    for axis, colour in ((0, tokens.axis_x), (1, tokens.axis_y), (2, tokens.axis_z)):
        end = corner.copy()
        end[axis] += 2.9
        line = gfx.Line(
            gfx.Geometry(positions=np.stack([corner, end])),
            gfx.LineMaterial(thickness=2.0, color=colour),
        )
        scene.add(line)
    camera = gfx.OrthographicCamera(4.6, 4.6)
    return scene, camera


@dataclass(frozen=True, slots=True)
class ToolpathStyle:
    """How a toolpath is drawn; another style needs new geometry.

    Attributes:
        color_by: One of ``COLOR_MODES``.
        value_range: The ends of the colour ramp (``color_range``), or None.
        solid: True for beads as 3D strips, False for flat lines, which need about a
            fifth of the graphics memory.
    """

    color_by: str = "feature"
    value_range: tuple[float, float] | None = None
    solid: bool = True


class ToolpathDrawing:
    """One plate's toolpath, uploaded once and then only cut short or moved.

    Context:
        The geometry is in the plate's own bed coordinates; ``group`` puts it at the
        plate's place in the scene (ADR-0027). Making another plate active therefore
        moves the drawings that exist instead of building them again.

    Args:
        toolpath: The planned moves.
        style: Colours, and strips or lines.
    """

    def __init__(self, toolpath: Toolpath, style: ToolpathStyle) -> None:
        self.toolpath = toolpath
        self.style = style
        self.group: Any = gfx.Group()
        # Every segment's endpoints in print order, for the print head's position.
        self.positions, colors = toolpath_segments(toolpath, style.color_by, style.value_range)
        self.segment_count = len(self.positions) // 2
        self._mesh: Any = None  # bead strips (bead_mesh)
        self._caps: Any = None  # rounded run ends (bead_caps)
        self._cap_keys: NDArray[np.int64] = np.zeros(0, dtype=np.int64)
        # Flat lines, one per bead width (width_groups), each with the global
        # print-order indices of its segments.
        self._lines: list[tuple[Any, NDArray[np.int64]]] = []
        if self.segment_count == 0:
            return
        if style.solid:
            # Owner (2026-12-06): beads as 3D strips at their width and height.
            widths, heights = segment_sizes(toolpath)
            continues = segment_continues(toolpath)
            self._mesh = _bead_object(
                *bead_mesh(self.positions, colors, widths, heights, continues=continues)
            )
            self.group.add(self._mesh)
            cap_vertices, cap_colors, cap_faces, self._cap_keys = bead_caps(
                self.positions, colors, widths, heights, continues
            )
            if len(cap_faces):
                self._caps = _bead_object(cap_vertices, cap_colors, cap_faces)
                self.group.add(self._caps)
            return
        # Too big for strips: flat lines at the true bead width, in mm (world space).
        for width, indices in width_groups(segment_widths(toolpath)):
            rows = np.stack([2 * indices, 2 * indices + 1], axis=1).reshape(-1)
            line = gfx.Line(
                gfx.Geometry(positions=self.positions[rows], colors=colors[rows]),
                gfx.LineSegmentMaterial(
                    thickness=width, thickness_space="world", color_mode="vertex", pick_write=True
                ),
            )
            self.group.add(line)
            self._lines.append((line, indices))

    def put(self, name: str, left: float, front: float) -> None:
        """Place it at a plate's front-left corner; a click on it finds ``name``."""
        self.group.local.position = (left, front, 0.0)
        for part in self.group.children:
            part.name = name

    def show_up_to(self, segments: int) -> int:
        """Draw only the first ``segments`` segments; returns the number after clamping."""
        count = max(0, min(segments, self.segment_count))
        if self._mesh is not None:
            self._mesh.geometry.indices.draw_range = (0, 6 * count)
        if self._caps is not None:
            caps = int(np.searchsorted(self._cap_keys, count, side="left"))
            self._caps.geometry.indices.draw_range = (0, 3 * CAP_SEGMENTS * caps)
        for line, indices in self._lines:
            shown = int(np.searchsorted(indices, count))  # this width's segments before count
            line.geometry.positions.draw_range = (0, 2 * shown)
        return count


class Viewport:
    """Owns the canvas widget, renderer, scenes and the fps readout.

    Args:
        parent: Qt parent of the canvas widget.
        machine: The selected machine; its build volume sizes the plate.
        plate_label: Text of the plate label, e.g. "Bambu Lab A1 mini · Textured PEI plate".
        gpu_label: Adapter name for the readout (``select_gpu``).
        tokens: Design tokens.
    """

    def __init__(
        self,
        parent: QtWidgets.QWidget,
        machine: MachineConfig,
        plate_label: str,
        gpu_label: str,
        tokens: Tokens = TOKENS,
    ) -> None:
        self._t = tokens
        self._gpu_label = gpu_label
        self._canvas: Any = QRenderWidget(
            parent=parent,
            update_mode="continuous",
            max_fps=240,
            vsync=True,
            present_method="screen",
        )
        self._renderer: Any = gfx.WgpuRenderer(self._canvas)
        self._scene: Any = gfx.Scene()
        self._plate_group: Any = gfx.Group()
        self._objects: Any = gfx.Group()
        self._toolpath_group: Any = gfx.Group()
        self._toolpath_group.visible = False
        # The active plate's toolpath, which "Show up to" cuts short and the print head
        # follows, and the complete ones of the other plates by plate index.
        self._drawing: ToolpathDrawing | None = None
        self._other_drawings: dict[int, ToolpathDrawing] = {}
        self._violation_points: Any = None
        self._center_marks: Any = None  # centers of mass in Preview (set_centers)
        self._axis_marks: Any = None  # the axis of the part being balanced (set_axis)
        # The print head and its clearance cone (S6): a group whose origin is the
        # nozzle tip, moved to the "Show up to" point in Preview.
        self._toolhead_group: Any = gfx.Group()
        self._toolhead_group.visible = False
        self._toolhead_enabled = False
        self._preview_on = False
        self._warmup_frames = 0
        self._scene.add(
            gfx.Background(
                None, gfx.BackgroundMaterial(tokens.viewport_bottom, tokens.viewport_top)
            ),
            gfx.AmbientLight(intensity=0.55),
            self._plate_group,
            self._objects,
            self._toolpath_group,
            self._toolhead_group,
        )
        self._camera: Any = gfx.PerspectiveCamera(CAMERA_FOV_DEG, 16 / 9)
        self._camera.add(gfx.DirectionalLight(intensity=2.2))  # light follows the view
        self._scene.add(self._camera)
        self._controller: Any = gfx.OrbitController(self._camera, register_events=self._renderer)
        self._controller.controls.clear()
        self._controller.controls.update(SOLIDWORKS_CONTROLS)
        self._target: tuple[float, float, float] = (0.0, 0.0, 0.0)
        self._machine = machine
        self._plates: tuple[tuple[str, ...], int] = ((plate_label,), 0)  # labels, active
        self._neighbours: list[tuple[int, Sequence[Body]]] = []
        self._body_objects: dict[str, Any] = {}
        self._body_color_keys: dict[str, tuple[object, ...]] = {}
        self._body_meshes: dict[str, TriMesh] = {}
        self.on_pick: Callable[[str | None, int | None], None] | None = None
        """Called after a left click (not a drag) with the body id and triangle, or Nones."""
        self.on_hover: Callable[[str | None], None] | None = None
        """Called (throttled) with the body under the idle pointer, or None."""
        self.on_hover_face: Callable[[str | None, int | None], None] | None = None
        """Like ``on_hover``, with the triangle under the pointer too (anchor preview)."""
        self.on_pick_plate: Callable[[int], None] | None = None
        """Called after a left click on the empty bed of a plate that isn't active."""
        self.on_menu: Callable[[str | None, int | None, float, float], None] | None = None
        """Called after a right click (not a drag) with the body id and triangle, or Nones,
        and the place in the canvas, logical px. On the bed of another plate,
        ``on_pick_plate`` comes first."""
        self._anchor_preview: tuple[str, NDArray[np.bool_]] | None = None
        self._anchor_preview_token = 0
        self._last_bodies: tuple[Sequence[Body], str | Sequence[str] | None, float | None] = (
            (),
            None,
            None,
        )
        self._press: tuple[float, float] | None = None
        self._menu_press: tuple[float, float] | None = None  # the same, right button
        self._last_hover = 0.0
        self._renderer.add_event_handler(
            self._pointer, "pointer_down", "pointer_up", "pointer_move", "wheel"
        )
        self._cube_scene, self._cube_camera = build_view_cube(tokens)
        # On-canvas handles (pygfx's gizmo: move arrows and planes, rotate spheres,
        # scale cubes and centre). Shown for the selected part when enabled.
        self._gizmo: Any = gfx.TransformGizmo(None, screen_size=110)
        self._gizmo.add_default_event_handlers(self._renderer, self._camera)
        self._watch_gizmo_release()
        self._gizmo_body: str | None = None
        self._body_matrices: dict[str, NDArray[np.float64]] = {}
        self.on_transformed: Callable[[str, NDArray[np.float64]], None] | None = None
        # Multi-select (owner wishlist, 2026-12-06): with several bodies selected the
        # handles drive an invisible pivot at their combined centre, and every frame
        # the bodies follow the pivot's motion since the selection was made.
        self._handle_ids: tuple[str, ...] = ()  # what set_handles was asked for
        self._gizmo_group: tuple[str, ...] = ()
        self._pivot: Any = gfx.WorldObject()
        self._pivot_start = np.eye(4)
        self._group_start: dict[str, NDArray[np.float64]] = {}
        self._group_delta = np.eye(4)
        self.on_group_transformed: Callable[[dict[str, NDArray[np.float64]]], None] | None = None
        # Shift+click adds a body to the selection or takes it out (the window decides).
        self.on_pick_extend: Callable[[str | None, int | None], None] | None = None
        """Called after a handle drag with the body id and its new 4x4 placement."""
        self.set_machine(machine, plate_label)

        self._overlay_scene: Any = gfx.Scene()
        self._overlay_camera: Any = gfx.ScreenCoordsCamera()
        # The first-non-planar-slice confetti (ui.confetti), while a burst runs.
        self._confetti: ConfettiBurst | None = None
        self._confetti_points: Any = None
        self._confetti_t0 = 0.0
        self._readout: Any = gfx.Text(
            text=f"{gpu_label} · -- fps · -- ms",
            font_size=11,
            anchor="bottom-right",
            text_align="right",
            material=gfx.TextMaterial(color=(0.79, 0.81, 0.83, 0.6)),
        )
        self._info: Any = gfx.Text(
            text=" ",
            font_size=12,
            anchor="bottom-right",
            text_align="right",
            material=gfx.TextMaterial(color=tokens.text),
        )
        self._info.visible = False
        # "[stop slicing]" (owner, 2026-12-06): an underlined link drawn next to the
        # "Slicing…" card while a slice runs. It lives on the canvas, like the card
        # (no widgets over the canvas, ADR-0003), and clicks on it are hit-tested
        # in ``_pointer``.
        self._stop_link: Any = gfx.Text(
            text=STOP_LINK_TEXT,
            font_size=12,
            anchor="bottom-right",
            text_align="right",
            material=gfx.TextMaterial(color=STOP_LINK_COLOR),
        )
        self._stop_underline: Any = gfx.Line(
            gfx.Geometry(positions=np.zeros((2, 3), np.float32)),
            gfx.LineMaterial(thickness=1.0, color=STOP_LINK_COLOR),
        )
        self._stop_link.visible = self._stop_underline.visible = False
        self.on_stop: Callable[[], None] | None = None
        # Time and filament estimate (owner wishlist, 2026-12-06): a boxed card in the
        # top-right corner, shown in Preview after a slice. Canvas drawing like the
        # info card (ADR-0003); the box is drawn first and the text over it.
        self._estimate_lines: tuple[str, ...] = ()
        # Distance from the viewport's top to the box; the window lowers it below the
        # floating Preview bar, which covered the box's first line on narrow screens.
        self._estimate_top_px = ESTIMATE_MARGIN_PX
        self._estimate: Any = gfx.Text(
            text=" ",
            font_size=12,
            anchor="top-right",
            text_align="left",
            material=gfx.TextMaterial(color=tokens.text, depth_test=False),
            render_order=2,
        )
        self._estimate_box: Any = gfx.Mesh(
            gfx.plane_geometry(1, 1),
            gfx.MeshBasicMaterial(color=tokens.surface, depth_test=False),
            render_order=1,
        )
        self._estimate_edge: Any = gfx.Line(
            gfx.Geometry(positions=np.zeros((5, 3), np.float32)),
            gfx.LineMaterial(thickness=1.0, color=tokens.border, depth_test=False),
            render_order=1,
        )
        self._set_estimate_visible(False)
        self._overlay_scene.add(
            self._estimate_box,
            self._estimate_edge,
            self._estimate,
            self._readout,
            self._info,
            self._stop_link,
            self._stop_underline,
        )
        self._frame_ms: deque[float] = deque(maxlen=FPS_WINDOW_FRAMES)
        self._last_frame: float | None = None
        self._last_readout = 0.0
        self._canvas.request_draw(self._draw)

    @property
    def widget(self) -> QtWidgets.QWidget:
        """The canvas widget to put in a layout."""
        widget: QtWidgets.QWidget = self._canvas
        return widget

    def set_machine(
        self, machine: MachineConfig, labels: str | Sequence[str], active: int = 0
    ) -> None:
        """Rebuild the plates for ``machine`` and reset the camera to the default view.

        Args:
            machine: The printer; its build volume sizes the plates.
            labels: The text under the plate, or under each of them.
            active: Which plate is active.
        """
        self._machine = machine
        self._plates = ((labels,) if isinstance(labels, str) else tuple(labels), active)
        self._neighbours = []  # placed for the old bed size until set_bodies
        self._draw_plates()
        volume = machine.build_volume
        self._target = (volume.x_mm / 2, volume.y_mm / 2, 4.0)
        self.set_view("iso")

    def set_plates(self, labels: Sequence[str], active: int = 0) -> None:
        """Lay out the project's plates, with the active one at the origin (ADR-0027).

        Context:
            The scene uses the active plate's bed coordinates, like everything that
            slices or checks a plate. Making another plate active therefore moves the
            whole scene; the camera moves along, so on screen only the highlight changes.

        Args:
            labels: The text under each plate.
            active: Which of them is active.
        """
        plates = (tuple(labels), active)
        if plates == self._plates:
            return
        (old_labels, old_active), old_layout = self._plates, self._layout
        self._plates = plates
        self._draw_plates()
        if active == old_active:
            return
        # Keep the plate that was active where it is on screen. If the last plate was
        # removed and was the active one, there is nothing left to keep in place.
        if old_active < len(labels):
            left, front = self._layout.offset(old_active, active)
        else:
            left, front = old_layout.offset(old_active, min(active, len(old_labels) - 1))
        x, y, z = self._camera.local.position
        self._camera.local.position = (x + left, y + front, z)

    @property
    def _layout(self) -> PlateLayout:
        volume = self._machine.build_volume
        return PlateLayout((volume.x_mm, volume.y_mm), len(self._plates[0]))

    def _draw_plates(self) -> None:
        """Rebuild every bed: the active one in full, the others plainer and clickable."""
        self._plate_group.clear()
        labels, active = self._plates
        for index, label in enumerate(labels):
            bed = gfx.Group()
            left, front = self._layout.offset(index, active)
            bed.local.position = (left, front, 0.0)
            bed.add(*self._bed_objects(label, index, index == active))
            self._plate_group.add(bed)

    def _bed_objects(self, text: str, index: int, active: bool) -> list[Any]:
        """One plate's surface, grid, outline and label, in its own bed coordinates."""
        t = self._t
        sx, sy = self._machine.build_volume.x_mm, self._machine.build_volume.y_mm
        plate = gfx.Mesh(
            gfx.plane_geometry(sx, sy),
            gfx.MeshBasicMaterial(color=t.plate),
        )
        plate.local.position = (sx / 2, sy / 2, -0.05)
        grid = gfx.Grid(
            None,
            gfx.GridMaterial(
                major_step=(10, 10),
                minor_step=(0, 0),
                infinite=False,
                major_thickness=1.0,
                axis_thickness=0.0,
                major_color=t.grid,
                minor_color=t.grid,
            ),
            orientation="xy",
        )
        grid.local.scale = (sx, sy, 1)
        grid.local.position = (0.0, 0.0, 0.01)  # pygfx's grid quad spans 0..1, not -0.5..0.5
        corners = np.array([[0, 0, 0], [sx, 0, 0], [sx, sy, 0], [0, sy, 0], [0, 0, 0]], np.float32)
        outline = gfx.Line(
            gfx.Geometry(positions=corners),
            gfx.LineMaterial(thickness=1.5, color=t.accent if active else t.border),
        )
        outline.local.position = (0.0, 0.0, 0.2)  # clear of the grid, also from far away
        label = gfx.Text(
            text=text,
            font_size=4.0,
            anchor="top-center",
            screen_space=False,
            material=gfx.TextMaterial(color=t.text_muted),
        )
        label.local.position = (sx / 2, -PLATE_LABEL_OFFSET_MM + 2.0, 0.05)
        objects = [plate, grid, outline, label]
        if not active:
            # A click anywhere on it activates the plate (``on_pick_plate``). The grid
            # lines too: they hide the surface below them from the picking.
            for part in objects:
                part.name = f"{PLATE_PREFIX}{index}"
                part.material.pick_write = True
        else:
            objects.append(gfx.AxesHelper(size=20, thickness=3))
            objects += keepout_zone_objects(self._machine)
        return objects

    def frame_plates(self, covered_px: float = 0.0) -> None:
        """Look at all plates together, from the default direction.

        Args:
            covered_px: How much of the canvas the settings panel hides on the left,
                logical px; the plates are centred in the part that is free.
        """
        layout, active = self._layout, self._plates[1]
        fronts = np.array([layout.offset(i, active) for i in range(layout.count)])
        low, high = fronts.min(axis=0), fronts.max(axis=0) + np.array(layout.size_mm)
        low[1] -= PLATE_LABEL_OFFSET_MM  # the label lies in front of the bed
        self._frame(low, high, covered_px)

    def frame_body(self, body: Body, covered_px: float = 0.0) -> None:
        """Look at one body, from the default direction, with some room around it.

        Args:
            body: Which one; it has to be on the active plate.
            covered_px: As for ``frame_plates``.
        """
        low, high = body.world_bounds()
        self._frame(low - BODY_ROOM_MM, high + BODY_ROOM_MM, covered_px)

    @property
    def camera_state(self) -> dict[str, Any]:
        """Where the camera is, for ``restore_camera``."""
        state: dict[str, Any] = self._camera.get_state()
        return state

    def restore_camera(self, state: dict[str, Any]) -> None:
        """Go back to where the camera was."""
        self._camera.set_state(state)

    def _frame(
        self, low: NDArray[np.float64], high: NDArray[np.float64], covered_px: float
    ) -> None:
        """Look at a rectangle on the bed or at a box (``framing_camera``)."""
        width, height = self._canvas.get_logical_size()
        self._camera.aspect = max(width, 1) / max(height, 1)
        projection = np.asarray(self._camera.projection_matrix, dtype=np.float64)
        eye, target = framing_camera(
            low,
            high,
            (1.0 / projection[0, 0], 1.0 / projection[1, 1]),
            covered_px / max(width, 1),
        )
        self._camera.local.position = tuple(eye)
        self._camera.show_pos(tuple(target), up=(0.0, 0.0, 1.0))

    # ------------------------------------------------------------------ bodies
    def set_bodies(
        self,
        bodies: Sequence[Body],
        selected: str | Sequence[str] | None = None,
        slope_limit_deg: float | None = None,
        others: Mapping[int, Sequence[Body]] | None = None,
    ) -> None:
        """Show ``bodies`` at their placements; the ``selected`` one(s) are tinted.

        Context:
            Called after every project edit. GPU geometry is rebuilt only for bodies
            whose mesh object changed; placement, visibility and tint are cheap.
            ``selected`` is one body id or several (multi-select).

        Args:
            bodies: The active plate's bodies.
            selected: Which of them are selected.
            slope_limit_deg: The toolhead's limit; steeper anchor areas are marked.
            others: The bodies on the other plates by plate index, drawn dimmed on
                their plates (``set_plates``); None keeps the ones shown now.
        """
        chosen = set(_ids(selected))
        self._last_bodies = (bodies, selected, slope_limit_deg)
        if others is not None:
            self._neighbours = list(others.items())
        preview = self._anchor_preview
        seen: set[str] = set()
        for body, placed, active in self._placed_bodies(bodies):
            obj = self._body_objects.get(body.id)
            if obj is None or self._body_meshes.get(body.id) is not body.mesh:
                if obj is not None:
                    self._objects.remove(obj)
                positions, normals = flat_shaded(body.mesh)
                indices = np.arange(len(positions), dtype=np.int32).reshape(-1, 3)
                colors = body_vertex_colors(body, body.id in chosen, None)
                obj = gfx.Mesh(
                    gfx.Geometry(
                        positions=positions, normals=normals, indices=indices, colors=colors
                    ),
                    gfx.MeshPhongMaterial(color_mode="vertex", shininess=20, pick_write=True),
                )
                self._body_color_keys.pop(body.id, None)
                obj.name = body.id
                self._objects.add(obj)
                self._body_objects[body.id] = obj
                self._body_meshes[body.id] = body.mesh
            obj.local.matrix = placed
            self._body_matrices[body.id] = placed
            obj.visible = body.visible
            previewed = (
                preview[1]
                if preview is not None
                and preview[0] == body.id
                and len(preview[1]) == len(body.mesh.faces)
                else None
            )
            # Recolour only when selection, anchors or the anchor preview changed (S12).
            # Slopes change when the body turns, so anchors key on the placement too.
            key = (
                body.id in chosen,
                body.role,
                body.anchor_faces,
                body.anchor_triangles,
                body.transform.matrix.tobytes() if body.has_anchors else b"",
                slope_limit_deg,
                self._anchor_preview_token if previewed is not None else 0,
                active,
            )
            if self._body_color_keys.get(body.id) != key:
                bad = steep_anchor_mask(body, slope_limit_deg) if body.has_anchors else None
                colors = body_vertex_colors(body, body.id in chosen, bad, previewed)
                obj.geometry.colors.data[:] = colors if active else dimmed(colors, self._t)
                obj.geometry.colors.update_full()
                self._body_color_keys[body.id] = key
            seen.add(body.id)
        for gone in set(self._body_objects) - seen:
            self._objects.remove(self._body_objects.pop(gone))
            self._body_color_keys.pop(gone, None)
            self._body_meshes.pop(gone, None)
            self._body_matrices.pop(gone, None)
        if self._handle_ids:
            # Re-attach (objects may have been rebuilt or moved) or drop the handles.
            self.set_handles(self._handle_ids)

    def _placed_bodies(
        self, bodies: Sequence[Body]
    ) -> Iterable[tuple[Body, NDArray[np.float64], bool]]:
        """Every body to draw, its placement in the scene, and if it's on the active plate."""
        for body in bodies:
            yield body, np.array(body.transform.matrix, dtype=np.float64), True
        for index, there in self._neighbours:
            left, front = self._layout.offset(index, self._plates[1])
            for body in there:
                matrix = np.array(body.transform.matrix, dtype=np.float64)
                matrix[:2, 3] += (left, front)
                yield body, matrix, False

    @property
    def _gizmo_shown(self) -> bool:
        return self._gizmo_body is not None or bool(self._gizmo_group)

    def set_handles(self, selection: str | Sequence[str] | None) -> None:
        """Show the on-canvas handles on a body or a group of bodies, or hide them (None).

        Context:
            One body: the handles sit on its own frame and move it. Several (owner
            wishlist, 2026-12-06): they sit on a pivot at the centre of the bodies'
            combined bounding box; moving, turning or scaling the pivot does the
            same to every body about that centre (``_follow_pivot``), and the drag
            is reported once through ``on_group_transformed``.
        """
        self._handle_ids = _ids(selection)
        present = tuple(i for i in self._handle_ids if i in self._body_objects)
        self._gizmo_group = ()
        self._gizmo_body = None
        if len(present) <= 1:
            obj = self._body_objects[present[0]] if present else None
            self._gizmo_body = present[0] if present else None
            self._gizmo.set_object(obj)
            return
        boxes = [self._body_objects[i].get_world_bounding_box() for i in present]
        boxes = [b for b in boxes if b is not None]
        if not boxes:
            self._gizmo.set_object(None)
            return
        lo = np.min([b[0] for b in boxes], axis=0)
        hi = np.max([b[1] for b in boxes], axis=0)
        start = np.eye(4)
        start[:3, 3] = (lo + hi) / 2.0
        self._pivot.local.matrix = start
        self._pivot_start = start
        self._group_start = {i: self._body_matrices[i].copy() for i in present}
        self._group_delta = np.eye(4)
        self._gizmo_group = present
        self._gizmo.set_object(self._pivot)

    def _pivot_delta(self) -> NDArray[np.float64]:
        """How the pivot moved since the group was selected (a 4 x 4 world transform)."""
        delta: NDArray[np.float64] = np.array(self._pivot.local.matrix, dtype=np.float64) @ (
            np.linalg.inv(self._pivot_start)
        )
        return delta

    def _follow_pivot(self) -> None:
        """Move the grouped bodies with the pivot (called every frame while grouped)."""
        delta = self._pivot_delta()
        if np.allclose(delta, self._group_delta):
            return
        self._group_delta = delta
        for body_id, start in self._group_start.items():
            obj = self._body_objects.get(body_id)
            if obj is not None:
                obj.local.matrix = delta @ start

    def _part_of_gizmo(self, obj: Any) -> bool:
        while obj is not None:
            if obj is self._gizmo:
                return True
            obj = getattr(obj, "parent", None)
        return False

    def _watch_gizmo_release(self) -> None:
        """Report a handle drag when the mouse is released on the handles.

        Context:
            pygfx's gizmo captures the pointer when a handle is pressed, so the
            release is retargeted to the gizmo and never bubbles up to the
            renderer-level ``_pointer`` handler. The new placement used to reach
            the window only on the next click, usually the deselect (owner bug,
            2026-12-12). A handler on the gizmo itself sees every release.
        """
        self._gizmo.add_event_handler(self._gizmo_released, "pointer_up")

    def _gizmo_released(self, event: Any) -> None:
        """Left button released after pressing a handle: commit the placement now."""
        if getattr(event, "button", 1) == 1:
            self._report_handle_drag()

    def _report_handle_drag(self) -> None:
        """After a drag, tell the window if the handled body's (or group's) placement changed."""
        if self._gizmo_group:
            delta = self._pivot_delta()
            if np.allclose(delta, np.eye(4)) or self.on_group_transformed is None:
                return
            moved = {i: delta @ start for i, start in self._group_start.items()}
            known = self._body_matrices
            if all(i in known and np.allclose(m, known[i]) for i, m in moved.items()):
                return  # already reported (on release; the next click must not repeat it)
            self._body_matrices.update(moved)
            self.on_group_transformed(moved)
            return
        body_id = self._gizmo_body
        if body_id is None or self.on_transformed is None:
            return
        obj = self._body_objects.get(body_id)
        if obj is None:
            return
        matrix = np.array(obj.local.matrix, dtype=np.float64)
        before = self._body_matrices.get(body_id)
        if before is None or not np.allclose(matrix, before):
            self._body_matrices[body_id] = matrix
            self.on_transformed(body_id, matrix)

    # ------------------------------------------------------------------ preview (S8-lite)
    def set_toolpath(
        self,
        toolpath: Toolpath | None,
        color_by: str = "feature",
        others: Mapping[int, Toolpath] | None = None,
        value_range: tuple[float, float] | None = None,
    ) -> None:
        """Show the active plate's toolpath in Preview, and those of the other plates.

        Context:
            Owner (2026-12-28): Preview shows every plate that is sliced, not only the
            active one. The geometry is uploaded once: a toolpath that was already shown
            the same way, on whichever plate, is only moved, and ``show_up_to`` only
            changes how much of it is drawn (PLAN §4.4). Everything is shown complete
            until ``show_up_to`` is called.

        Args:
            toolpath: The active plate's planned moves, or None if it isn't sliced.
            color_by: The colouring (``COLOR_MODES``), for all plates.
            others: The other sliced plates' toolpaths by plate index (``set_plates``).
            value_range: The ends of the colour ramp (``color_range``), for all plates;
                None gives each toolpath its own.
        """
        active = self._plates[1]
        wanted = {} if toolpath is None else {active: toolpath}
        wanted |= {i: path for i, path in (others or {}).items() if i != active}
        # 3D strips while there is room, the active plate first; lines for the rest.
        styles: dict[int, ToolpathStyle] = {}
        room = BEAD_MESH_MAX_SEGMENTS
        for index, path in wanted.items():
            count = segment_count(path)
            styles[index] = ToolpathStyle(color_by, value_range, solid=count <= room)
            room -= count if count <= room else 0
        spare = list(self._other_drawings.values())
        if self._drawing is not None:
            spare.append(self._drawing)
        kept: dict[int, ToolpathDrawing] = {}
        for index, path in wanted.items():
            match = next(
                (d for d in spare if d.toolpath is path and d.style == styles[index]), None
            )
            if match is not None:
                spare.remove(match)
                kept[index] = match
        while spare:  # before building new ones, to free the graphics memory
            self._toolpath_group.remove(spare.pop().group)
        self._drawing, self._other_drawings = None, {}
        for index, path in wanted.items():
            new = kept.get(index)
            if new is None:
                new = ToolpathDrawing(path, styles[index])
                self._toolpath_group.add(new.group)
            # A click on another plate's toolpath activates it, like one on its bed.
            name = "" if index == active else f"{PLATE_PREFIX}{index}"
            new.put(name, *self._layout.offset(index, active))
            new.show_up_to(new.segment_count)
            if index == active:
                self._drawing = new
            else:
                self._other_drawings[index] = new
        self._place_toolhead(self.toolpath_segment_count)
        self._update_toolhead_visibility()

    @property
    def toolpath_segment_count(self) -> int:
        """Number of extrusion segments on the active plate (0 without a toolpath)."""
        return 0 if self._drawing is None else self._drawing.segment_count

    def show_up_to(self, segments: int) -> None:
        """Draw only the active plate's first ``segments`` extrusion segments (clamped)."""
        if self._drawing is not None:
            self._place_toolhead(self._drawing.show_up_to(segments))

    def set_violations(
        self,
        points: NDArray[np.float64],
        others: Mapping[int, NDArray[np.float64]] | None = None,
    ) -> None:
        """Mark unsafe spots (S10) as red dots in Preview; empty arrays clear them.

        Args:
            points: Positions of unsafe vertices on the active plate, mm (k, 3).
            others: The same for the other plates by plate index, each in its own bed
                coordinates.
        """
        if self._violation_points is not None:
            self._toolpath_group.remove(self._violation_points)
            self._violation_points = None
        placed = [np.asarray(points, dtype=np.float64).reshape(-1, 3)]
        for index, there in (others or {}).items():
            left, front = self._layout.offset(index, self._plates[1])
            dots = np.asarray(there, dtype=np.float64).reshape(-1, 3)
            placed.append(dots + np.array([left, front, 0.0]))
        dots = np.concatenate(placed)
        if len(dots) == 0:
            return
        self._violation_points = gfx.Points(
            gfx.Geometry(positions=dots.astype(np.float32)),
            gfx.PointsMaterial(color=VIOLATION_COLOR, size=VIOLATION_SIZE_PX),
        )
        self._toolpath_group.add(self._violation_points)

    def set_axis(
        self,
        line: NDArray[np.float64] | None,
        center: NDArray[np.float64] | None = None,
    ) -> None:
        """Show the axis a part spins about, and where its center of mass is.

        Context:
            The view for balancing one part (ADR-0030). Both are drawn over the part,
            because they are inside it.

        Args:
            line: The two ends of the axis, mm, bed coordinates (2, 3); None shows nothing.
            center: The center of mass, (3,), or None while it isn't known.
        """
        if self._axis_marks is not None:
            self._scene.remove(self._axis_marks)
            self._axis_marks = None
        if line is None:
            return
        group = gfx.Group()
        group.add(
            gfx.Line(
                gfx.Geometry(positions=np.asarray(line, dtype=np.float32)),
                gfx.LineMaterial(thickness=2.5, color=self._t.accent, depth_test=False),
                render_order=5,
            )
        )
        if center is not None:
            point = np.asarray(center, dtype=np.float64).reshape(1, 3)
            group.add(_center_points(point, PLATE_CENTER_SIZE_PX, CENTER_COLOR))
        self._axis_marks = group
        self._scene.add(group)

    def set_centers(
        self, parts: NDArray[np.float64], plate: NDArray[np.float64] | None = None
    ) -> None:
        """Mark centers of mass on the active plate in Preview; no points clear them.

        Context:
            Owner, 2026-12-30: the first step of balancing parts. The marks are the usual
            quartered circle, drawn over everything because a center of mass is inside
            its part (or in a hole of it). A line down to the bed shows where it is.

        Args:
            parts: Each part's center, mm, bed coordinates (k, 3).
            plate: The center of all parts together, drawn larger and in blue; None leaves
                it out.
        """
        if self._center_marks is not None:
            self._toolpath_group.remove(self._center_marks)
            self._center_marks = None
        sets = [(np.asarray(parts, dtype=np.float64).reshape(-1, 3), CENTER_SIZE_PX, CENTER_COLOR)]
        if plate is not None:
            whole = np.asarray(plate, dtype=np.float64).reshape(-1, 3)
            sets.append((whole, PLATE_CENTER_SIZE_PX, PLATE_CENTER_COLOR))
        sets = [entry for entry in sets if len(entry[0])]
        if not sets:
            return
        group = gfx.Group()
        points = np.concatenate([p for p, _size, _color in sets])
        lines = np.repeat(points, 2, axis=0)
        lines[1::2, 2] = 0.0
        group.add(
            gfx.Line(
                gfx.Geometry(positions=lines.astype(np.float32)),
                gfx.LineSegmentMaterial(thickness=1.5, color=CENTER_LINE_COLOR, depth_test=False),
                render_order=5,
            )
        )
        for marks, size, color in sets:
            group.add(_center_points(marks, size, color))
        self._center_marks = group
        self._toolpath_group.add(group)

    def set_toolhead(
        self,
        model: Sequence[TriMesh] | HeadLook,
        cone: tuple[NDArray[np.float32], NDArray[np.int32]] | None,
    ) -> None:
        """Set the print-head graphic: the head and its cone, tips at the origin.

        Args:
            model: A realistic head in its own colours, or plain meshes, which are all
                drawn in one colour.
            cone: The clearance cone's ``(vertices, faces)``, or None if not measured.

        Context:
            Graphics only (owner decision, PLAN S6): the cone shows the measured
            clearance; the head is just there to recognise it.
        """
        for child in list(self._toolhead_group.children):
            self._toolhead_group.remove(child)
        if isinstance(model, HeadLook):
            self._add_head_look(model)
        else:
            self._add_plain_head(model)
        if cone is not None:
            vertices, faces = cone
            self._toolhead_group.add(
                gfx.Mesh(
                    gfx.Geometry(positions=vertices, indices=faces),
                    gfx.MeshBasicMaterial(
                        color=CONE_COLOR,
                        opacity=CONE_OPACITY,
                        alpha_mode="blend",
                        depth_write=False,
                        side="both",
                        pick_write=False,
                    ),
                    render_order=4,
                )
            )
        self._update_toolhead_visibility()

    def _add_plain_head(self, meshes: Sequence[TriMesh]) -> None:
        """Draw meshes as one-coloured ghosts, every surface see-through."""
        for mesh in meshes:
            positions, normals = flat_shaded(mesh)
            indices = np.arange(len(positions), dtype=np.int32).reshape(-1, 3)
            self._toolhead_group.add(
                gfx.Mesh(
                    gfx.Geometry(positions=positions, normals=normals, indices=indices),
                    gfx.MeshPhongMaterial(
                        color=TOOLHEAD_COLOR,
                        opacity=TOOLHEAD_OPACITY,
                        alpha_mode="blend",
                        depth_write=False,
                        pick_write=False,
                    ),
                )
            )

    def _add_head_look(self, look: HeadLook) -> None:
        """Draw a realistic head so that only its nearest surface is see-through.

        Algorithm:
            A detailed head has many surfaces behind each other. Blended all together
            they are a blur, so it is drawn twice: first only into the depth buffer
            (nothing visible), then in colour where it is the nearest surface. The print
            is opaque and drawn before both, so it still shows through. See-through
            covers come last and leave the depth alone, so what is behind them shows.
        """

        def add(faces: NDArray[np.int32], material: Any, order: int) -> None:
            if len(faces) == 0:
                return
            geometry = gfx.Geometry(
                positions=look.vertices, normals=look.normals, colors=look.colors, indices=faces
            )
            self._toolhead_group.add(gfx.Mesh(geometry, material, render_order=order))

        def colored(opacity: float, depth_compare: str) -> Any:
            return gfx.MeshPhongMaterial(
                color_mode="vertex",
                opacity=opacity,
                alpha_mode="blend",
                depth_write=False,
                depth_compare=depth_compare,
                pick_write=False,
            )

        depth_only = gfx.MeshBasicMaterial(
            opacity=0.0, alpha_mode="blend", depth_write=True, pick_write=False
        )
        add(look.solid, depth_only, 1)
        add(look.solid, colored(HEAD_LOOK_OPACITY, "<="), 2)
        add(look.glass, colored(HEAD_GLASS_OPACITY, "<"), 3)

    def warm_up_toolhead(self, frames: int = 3) -> None:
        """Draw the print head a few frames far out of view, to build its GPU state.

        Context:
            The first draw of a new material (the see-through head and cone)
            compiles shaders and uploads buffers, which stalls a frame noticeably
            (owner, 2026-12-05). Doing it right after the start-up preload, out of
            sight, makes the Toolhead toggle instant later.
        """
        self._warmup_frames = max(self._warmup_frames, frames)

    def set_toolhead_enabled(self, on: bool) -> None:
        """Show (or hide) the print head and cone in Preview."""
        self._toolhead_enabled = on
        self._update_toolhead_visibility()

    def _update_toolhead_visibility(self) -> None:
        self._toolhead_group.visible = (
            self._toolhead_enabled and self._preview_on and self.toolpath_segment_count > 0
        )

    def _place_toolhead(self, count: int) -> None:
        """Put the nozzle tip at the end of the last drawn segment (or the first start)."""
        if self._drawing is None or self._drawing.segment_count == 0:
            return
        positions = self._drawing.positions
        tip = positions[2 * count - 1] if count > 0 else positions[0]
        self._toolhead_group.local.position = (float(tip[0]), float(tip[1]), float(tip[2]))

    def set_preview(self, on: bool) -> None:
        """Preview mode shows the toolpath instead of the parts (and no handles)."""
        self._preview_on = on
        self._toolpath_group.visible = on
        self._set_estimate_visible(bool(self._estimate_lines) and on)
        self._objects.visible = not on
        self._update_toolhead_visibility()
        if on:
            self._gizmo.set_object(None)
        else:
            self.set_handles(self._handle_ids)

    def _place_stop_link(self, width: float) -> None:
        """Put the stop link left of the info card's first line, underlined."""
        card = self._info.get_world_bounding_box() if self._info.visible else None
        right = (float(card[0][0]) if card is not None else width - 14) - STOP_LINK_GAP_PX
        self._stop_link.local.position = (right, 30, 0)
        box = self._stop_link.get_world_bounding_box()
        if box is not None:
            (x0, y0, _), (x1, _y1, _) = box
            self._stop_underline.geometry.positions.data[:] = [[x0, y0 - 2, 0], [x1, y0 - 2, 0]]
            self._stop_underline.geometry.positions.update_full()

    def set_stop_link(self, visible: bool) -> None:
        """Show or hide the clickable "[stop slicing]" link next to the info card."""
        self._stop_link.visible = self._stop_underline.visible = visible

    def _stop_link_rect(self) -> tuple[float, float, float, float] | None:
        """The stop link's box in pointer coordinates (x0, y0, x1, y1), or None if hidden."""
        if not self._stop_link.visible:
            return None
        box = self._stop_link.get_world_bounding_box()
        if box is None:
            return None
        _width, height = self._canvas.get_logical_size()
        (x0, y0, _), (x1, y1, _) = box
        pad = 3.0  # a little slack around the text makes it easier to hit
        # Overlay coordinates have y up from the bottom; pointer events y down.
        return (x0 - pad, height - y1 - pad, x1 + pad, height - y0 + pad)

    def set_estimate(self, lines: Sequence[str] | None) -> None:
        """Set the estimate box's text (top-right corner, Preview only), or clear it.

        Args:
            lines: The box's lines, a heading first; None or empty hides the box.
        """
        self._estimate_lines = tuple(lines or ())
        self._estimate.set_text("\n".join(self._estimate_lines) or " ")
        self._set_estimate_visible(bool(self._estimate_lines) and self._preview_on)

    @property
    def estimate_lines(self) -> tuple[str, ...]:
        """The estimate box's current lines (empty when there is no estimate)."""
        return self._estimate_lines

    @property
    def estimate_visible(self) -> bool:
        """True while the estimate box is drawn."""
        return bool(self._estimate.visible)

    def _set_estimate_visible(self, visible: bool) -> None:
        self._estimate.visible = self._estimate_box.visible = visible
        self._estimate_edge.visible = visible

    def celebrate(self) -> None:
        """Rain confetti over the view for a moment (first non-planar slice, owner 2026-12-19).

        Context:
            Drawn in the screen-space overlay like the estimate box (ADR-0003); the
            motion is ``ui.confetti.ConfettiBurst``. A second call restarts the burst.
        """
        width, height = self._canvas.get_logical_size()
        burst = ConfettiBurst.make(max(float(width), 1.0), max(float(height), 1.0))
        if self._confetti_points is not None:
            self._overlay_scene.remove(self._confetti_points)
        self._confetti_points = gfx.Points(
            gfx.Geometry(positions=burst.positions(0.0), colors=burst.colors(0.0)),
            gfx.PointsMaterial(size=7, color_mode="vertex", depth_test=False),
            render_order=3,
        )
        self._overlay_scene.add(self._confetti_points)
        self._confetti, self._confetti_t0 = burst, time.perf_counter()

    def _step_confetti(self, now: float) -> None:
        """Move the running burst to ``now``, or remove it once it is over."""
        burst, points = self._confetti, self._confetti_points
        if burst is None or points is None:
            return
        t = now - self._confetti_t0
        if burst.done(t):
            self._overlay_scene.remove(points)
            self._confetti = self._confetti_points = None
            return
        points.geometry.positions.data[:] = burst.positions(t)
        points.geometry.positions.update_full()
        points.geometry.colors.data[:] = burst.colors(t)
        points.geometry.colors.update_full()

    def set_estimate_top(self, top_px: float) -> None:
        """Keep the estimate box at least ``top_px`` below the viewport's top edge.

        Context:
            The Preview bar is a separate floating window at the viewport's top centre
            (ADR-0003: no widgets over the canvas), so the canvas can't see it. On a
            narrow or scaled screen the bar reaches the top-right corner and hid the
            box's first line ("Estimate"); the window passes the bar's bottom edge here.

        Args:
            top_px (float, logical px): Gap from the viewport's top to the box's top.
                Values below ``ESTIMATE_MARGIN_PX`` are raised to it.
        """
        self._estimate_top_px = max(float(top_px), ESTIMATE_MARGIN_PX)

    def _place_estimate(self, width: float, height: float) -> None:
        """Pin the estimate text to the top-right corner and fit the box around it."""
        pad = ESTIMATE_PAD_PX
        right, top = width - ESTIMATE_MARGIN_PX - pad, height - self._estimate_top_px - pad
        self._estimate.local.position = (right, top, 0)
        box = self._estimate.get_world_bounding_box()
        if box is None:
            return
        (x0, y0, _), (x1, y1, _) = box
        x0, y0, x1, y1 = x0 - pad, y0 - pad, x1 + pad, y1 + pad
        self._estimate_box.local.position = ((x0 + x1) / 2, (y0 + y1) / 2, 0)
        self._estimate_box.local.scale = (max(x1 - x0, 1.0), max(y1 - y0, 1.0), 1)
        edge = self._estimate_edge.geometry.positions
        edge.data[:] = [[x0, y0, 0], [x1, y0, 0], [x1, y1, 0], [x0, y1, 0], [x0, y0, 0]]
        edge.update_full()

    def set_info(self, lines: Sequence[str] | None) -> None:
        """Show the selection info card (bottom-right, above the fps readout), or hide it."""
        self._info.visible = bool(lines)
        self._info.set_text("\n".join(lines) if lines else " ")

    # ------------------------------------------------------------------ views
    def set_view(self, name: str) -> None:
        """Jump to a standard view: front, back, left, right, top, bottom or iso.

        Raises:
            KeyError: For an unknown view name.
        """
        target = self._target
        if name == "iso":
            eye, up = default_camera_eye(target), (0.0, 0.0, 1.0)
        else:
            direction, up = STANDARD_VIEWS[name]
            eye = (
                target[0] + CAMERA_DISTANCE_MM * direction[0],
                target[1] + CAMERA_DISTANCE_MM * direction[1],
                target[2] + CAMERA_DISTANCE_MM * direction[2],
            )
        self._camera.local.position = eye
        self._camera.show_pos(target, up=up)

    def set_anchor_preview(self, body_id: str | None, region: NDArray[np.bool_] | None) -> None:
        """Tint the triangles a click with the anchor-face tool would toggle, or clear.

        Args:
            body_id: The hovered body, or None to clear the preview.
            region: bool (m,) per triangle of that body, or None to clear.

        Context:
            Owner request (2026-12-20): while the tool is armed, hovering shows the
            whole region a click picks, grown and capped. Recolours only the bodies
            whose preview changed (via ``set_bodies``' colour keys).
        """
        new = None if body_id is None or region is None else (body_id, region)
        old = self._anchor_preview
        if old is None and new is None:
            return
        if (
            old is not None
            and new is not None
            and old[0] == new[0]
            and np.array_equal(old[1], new[1])
        ):
            return
        self._anchor_preview = new
        self._anchor_preview_token += 1
        bodies, selected, slope = self._last_bodies
        self.set_bodies(bodies, selected, slope)

    # ------------------------------------------------------------------ picking
    def _pick_raw(self, x: float, y: float) -> tuple[str | None, int | None]:
        """Name of the object under a canvas point and its triangle index, if any."""
        info = self._renderer.get_pick_info((x, y))
        obj = info.get("world_object")
        if obj is None:
            return None, None
        face = info.get("face_index")
        name = getattr(obj, "name", None)
        return (str(name) if name else None), (int(face) if face is not None else None)

    def pick(self, x: float, y: float) -> tuple[str | None, int | None]:
        """The body id and triangle index under a canvas point (logical px), if any."""
        name, face = self._pick_raw(x, y)
        if name is None or name not in self._body_objects:
            return None, None
        return name, face

    def cube_rect(self) -> tuple[float, float, float, float]:
        """Where the view cube is drawn: (x, y, width, height) in logical px."""
        _width, height = self._canvas.get_logical_size()
        size = float(VIEW_CUBE_SIZE_PX)
        return float(VIEW_CUBE_LEFT_PX), height - VIEW_CUBE_BOTTOM_PX - size, size, size

    def _in_cube(self, x: float, y: float) -> bool:
        cx, cy, w, h = self.cube_rect()
        return cx <= x <= cx + w and cy <= y <= cy + h

    def _point_under(self, x: float, y: float) -> NDArray[np.float64] | None:
        """World point under a canvas point: the surface hit, else the plate plane z = 0."""
        info = self._renderer.get_pick_info((x, y))
        ndc = info.get("ndc")
        if ndc is None:
            return None
        inverse = np.linalg.inv(np.asarray(self._camera.camera_matrix, dtype=np.float64))

        def unproject(depth: float) -> NDArray[np.float64]:
            p = inverse @ np.array([ndc[0], ndc[1], depth, 1.0])
            result: NDArray[np.float64] = p[:3] / p[3]
            return result

        if info.get("world_object") is not None:
            return unproject(float(ndc[2]))
        near, far = unproject(0.0), unproject(1.0)
        direction = far - near
        if abs(direction[2]) < 1e-12:
            return None
        t = -near[2] / direction[2]
        return near + t * direction if t > 0 else None

    def _wheel(self, event: Any) -> None:
        """Zoom about the point under the cursor (SolidWorks behaviour)."""
        if event.modifiers:
            return
        factor = 2.0 ** (WHEEL_ZOOM_PER_NOTCH * float(event.dy))
        state = self._camera.get_state()
        point = self._point_under(float(event.x), float(event.y))
        if point is None:
            point = orbit_centre(state, self._camera.local.forward)
        self._camera.set_state(zoom_about(state, point, factor))

    def _pointer(self, event: Any) -> None:
        kind = event.type
        if kind == "wheel":
            self._wheel(event)
            return
        x, y = float(event.x), float(event.y)
        if kind == "pointer_down" and event.button == 1:
            self._press = (x, y)
        elif kind == "pointer_up" and event.button == 1 and self._press is not None:
            dx, dy = x - self._press[0], y - self._press[1]
            self._press = None
            self._report_handle_drag()
            if dx * dx + dy * dy > CLICK_SLOP_PX * CLICK_SLOP_PX:
                return
            stop = self._stop_link_rect()
            if stop is not None and stop[0] <= x <= stop[2] and stop[1] <= y <= stop[3]:
                if self.on_stop is not None:
                    self.on_stop()
                return
            if self._in_cube(x, y):
                name, _face = self._pick_raw(x, y)
                if name is not None and name.startswith(VIEW_PREFIX):
                    self.set_view(name.removeprefix(VIEW_PREFIX))
                return
            if self._gizmo_shown:
                info = self._renderer.get_pick_info((x, y))
                if self._part_of_gizmo(info.get("world_object")):
                    return  # a click on the handles (e.g. its frame toggle), not a selection
            name, _face = self._pick_raw(x, y)
            if name is not None and name.startswith(PLATE_PREFIX):
                if self.on_pick_plate is not None:
                    self.on_pick_plate(int(name.removeprefix(PLATE_PREFIX)))
                return
            if "Shift" in (getattr(event, "modifiers", None) or ()) and self.on_pick_extend:
                self.on_pick_extend(*self.pick(x, y))  # Shift+click: add or remove
            elif self.on_pick is not None:
                self.on_pick(*self.pick(x, y))
        elif kind == "pointer_down" and event.button == 2:
            self._menu_press = (x, y)
        elif kind == "pointer_up" and event.button == 2 and self._menu_press is not None:
            dx, dy = x - self._menu_press[0], y - self._menu_press[1]
            self._menu_press = None
            if dx * dx + dy * dy <= CLICK_SLOP_PX * CLICK_SLOP_PX and not self._in_cube(x, y):
                self._right_click(x, y)
        elif kind == "pointer_move" and self.on_hover is not None and not event.buttons:
            now = time.perf_counter()
            if now - self._last_hover >= HOVER_INTERVAL_S:
                self._last_hover = now
                body_id, face = self.pick(x, y)
                self.on_hover(body_id)
                if self.on_hover_face is not None:
                    self.on_hover_face(body_id, face)

    def _right_click(self, x: float, y: float) -> None:
        """Report what is under a right click (``on_menu``).

        A click on the handles counts as one on the part they belong to, because they
        are drawn over it.
        """
        if self.on_menu is None:
            return
        if self._gizmo_shown and self._handle_ids:
            info = self._renderer.get_pick_info((x, y))
            if self._part_of_gizmo(info.get("world_object")):
                self.on_menu(self._handle_ids[-1], None, x, y)
                return
        name, _face = self._pick_raw(x, y)
        if name is not None and name.startswith(PLATE_PREFIX) and self.on_pick_plate is not None:
            self.on_pick_plate(int(name.removeprefix(PLATE_PREFIX)))
        self.on_menu(*self.pick(x, y), x, y)

    def _draw(self) -> None:
        now = time.perf_counter()
        if self._last_frame is not None:
            self._frame_ms.append((now - self._last_frame) * 1000.0)
        self._last_frame = now
        width, height = self._canvas.get_logical_size()
        self._camera.aspect = max(width, 1) / max(height, 1)
        warming = self._warmup_frames > 0 and not self._toolhead_group.visible
        if warming:
            # Out of sight, far below the bed (see warm_up_toolhead).
            self._warmup_frames -= 1
            parked = tuple(self._toolhead_group.local.position)
            self._toolhead_group.local.position = WARMUP_POSITION
            self._toolhead_group.visible = True
        if self._gizmo_group:
            self._follow_pivot()
        self._renderer.render(self._scene, self._camera, flush=False)
        if warming:
            self._toolhead_group.visible = False
            self._toolhead_group.local.position = parked
        if self._gizmo_shown:
            # Owner (2026-12-06): the handles keep about the same share of the view at
            # any window size (pygfx keeps a fixed pixel size; it has no public setter),
            # and they draw over every model: clear the depth first, so nothing hides
            # them and they can always be grabbed.
            self._gizmo._screen_size = max(GIZMO_MIN_PX, GIZMO_VIEW_SHARE * height)
            self._renderer.clear(depth=True)
            self._renderer.render(self._gizmo, self._camera, flush=False)
        if self._frame_ms and now - self._last_readout >= READOUT_INTERVAL_S:
            self._last_readout = now
            ms = float(np.median(self._frame_ms))
            self._readout.set_text(f"{self._gpu_label} · {1000.0 / ms:.0f} fps · {ms:.1f} ms")
        self._readout.local.position = (width - 14, 10, 0)
        self._info.local.position = (width - 14, 30, 0)
        if self._estimate.visible:
            self._place_estimate(width, height)
        if self._stop_link.visible:
            self._place_stop_link(width)
        # The view cube turns with the main camera: same rotation, looking at the origin.
        self._cube_camera.local.rotation = self._camera.local.rotation
        self._cube_camera.local.position = tuple(
            -VIEW_CUBE_CAMERA_DISTANCE * c for c in self._camera.local.forward
        )
        self._renderer.render(
            self._cube_scene, self._cube_camera, rect=self.cube_rect(), flush=False
        )
        if self._confetti is not None:
            self._step_confetti(now)
        self._renderer.render(self._overlay_scene, self._overlay_camera, flush=True)
