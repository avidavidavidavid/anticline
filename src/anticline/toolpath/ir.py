"""Toolpath IR: struct-of-arrays numpy, one row per path vertex (PLAN §4.3).

Context:
    ADR-0005 makes the toolpath **one ordered sequence of moves**. Nothing groups by
    layer; a layer number is only an optional label (``layer``, may be fractional).
    The planner (``slicing.planner``) builds a ``Toolpath`` with ``ToolpathBuilder``;
    the preview, the safety validator and the G-code post-processor read it.

Row conventions (decided in S7, 2026-12-05; documented here and in PLAN §4.3):
    - Row ``i`` is a vertex the nozzle reaches. Row 0 is the start position.
    - ``feature[i]`` and ``feed[i]`` describe the **move that ends at row i** (from
      row ``i-1``). ``feature[0]`` is ``TRAVEL``.
    - ``width[i]`` and ``height[i]`` are the **bead size at vertex i**. An extrusion
      move from ``i-1`` to ``i`` deposits ``L * (A[i-1] + A[i]) / 2`` mm³, with
      ``A = bead_area(width, height)`` (the trapezoid rule of PLAN §4.3, so a
      thickness that varies along a non-planar path is integrated properly).
      Because of that, the vertex where a travel ends and an extrusion starts carries
      the extrusion's starting bead size, even though its own move is a travel. The
      builder takes care of this.
    - ``height`` is the local layer thickness Δz (vertical gap to the layer below);
      ``width`` the extrusion width; both mm. Travel-only vertices have 0 / 0.
    - Extrusion amounts (E) are **never stored**: the post-processor derives them,
      so flow conservation stays testable.

Units: mm, mm/s; positions float64 in machine coordinates (ADR-0004: bed origin at
the front-left, Z up); bulk per-vertex attributes float32; enums uint8.
"""

from __future__ import annotations

import contextlib
import math
from collections.abc import Iterator
from dataclasses import dataclass
from enum import IntEnum
from typing import Any, Final

import numpy as np
from numpy.typing import ArrayLike, NDArray

from anticline.model.transform import BedMove

STADIUM_LOSS: Final = 1.0 - math.pi / 4.0
"""Cross-section lost to the rounded bead ends, per unit height² (Slic3r stadium)."""


class Feature(IntEnum):
    """What a move is for; stored as uint8 in ``Toolpath.feature``.

    The values are part of the IR format: append new members, never renumber.
    """

    TRAVEL = 0
    """Non-printing move (no extrusion)."""
    OUTER_WALL = 1
    """The outermost perimeter: the visible surface of the part."""
    INNER_WALL = 2
    """Perimeters inside the outer wall."""
    SOLID_INFILL = 3
    """100 % rectilinear fill inside the walls."""
    TOP_SURFACE = 4
    """Solid fill on an upward-facing surface (reserved; S19)."""
    BOTTOM_SURFACE = 5
    """Solid fill on a downward-facing surface (reserved; S19)."""
    SPARSE_INFILL = 6
    """Partial-density infill (reserved; S19)."""
    BRIDGE = 7
    """Unsupported span (reserved)."""
    WAVE_OVERHANG = 8
    """Wave-overhang ring: a thick bead grown from a supported edge (ADR-0014)."""
    SUPPORT = 9
    """Support material under an overhang (ADR-0015)."""
    SUPPORT_INTERFACE = 10
    """The dense top layers of a support column, under the overhang (ADR-0015)."""
    SUPPORT_WALL = 11
    """The closed wall loop around a support column (ADR-0015)."""
    BRIM = 12
    """Brim loops around the first layer for bed adhesion (2026-12-12)."""


def bead_area(width: ArrayLike, height: ArrayLike) -> NDArray[np.float64]:
    """Cross-section area of an extruded bead, mm².

    Context:
        The Slic3r "stadium" model used throughout the IR (PLAN §4.3): a rectangle
        ``width x height`` with semicircular ends of diameter ``height``. Line
        spacing ``width - height * STADIUM_LOSS`` then fills an area exactly once.

    Args:
        width: Extrusion width(s), mm; any shape.
        height: Layer thickness(es), mm; broadcastable with ``width``.

    Returns:
        ``height * (width - height * (1 - pi/4))``, clipped at 0, float64.
    """
    w = np.asarray(width, dtype=np.float64)
    h = np.asarray(height, dtype=np.float64)
    area: NDArray[np.float64] = np.maximum(h * (w - h * STADIUM_LOSS), 0.0)
    return area


@dataclass(frozen=True, slots=True, eq=False)
class Toolpath:
    """An ordered sequence of moves (see the module docstring for row conventions).

    Attributes:
        pos: Vertex positions, machine coordinates, mm, float64 (N, 3).
        tool_axis: Tool direction per vertex, unit vectors, float32 (N, 3). Always
            (0, 0, 1) on a 3-axis printer; reserved for 5-axis and robots.
        width: Bead width at each vertex, mm, float32 (N,). 0 where not printing.
        height: Local layer thickness at each vertex, mm, float32 (N,).
        feed: Feed rate of the move ending at each vertex, mm/s, float32 (N,).
        feature: ``Feature`` of the move ending at each vertex, uint8 (N,).
        tool_id: Tool (extruder) number, uint8 (N,). Always 0 for now.
        region_id: Region for per-region settings, int32 (N,). Always 0 for now.
        layer: Optional layer label, float32 (N,); NaN where there is none.

    Invariants:
        All arrays have N rows and are read-only; positions are finite.
    """

    pos: NDArray[np.float64]
    tool_axis: NDArray[np.float32]
    width: NDArray[np.float32]
    height: NDArray[np.float32]
    feed: NDArray[np.float32]
    feature: NDArray[np.uint8]
    tool_id: NDArray[np.uint8]
    region_id: NDArray[np.int32]
    layer: NDArray[np.float32]

    def __post_init__(self) -> None:
        """Check shapes and dtypes, then freeze the arrays (they are shared freely)."""
        n = len(self.pos)
        expected = {
            "pos": (np.float64, (n, 3)),
            "tool_axis": (np.float32, (n, 3)),
            "width": (np.float32, (n,)),
            "height": (np.float32, (n,)),
            "feed": (np.float32, (n,)),
            "feature": (np.uint8, (n,)),
            "tool_id": (np.uint8, (n,)),
            "region_id": (np.int32, (n,)),
            "layer": (np.float32, (n,)),
        }
        for name, (dtype, shape) in expected.items():
            array = getattr(self, name)
            if not isinstance(array, np.ndarray) or array.dtype != dtype or array.shape != shape:
                got = getattr(array, "dtype", type(array).__name__), getattr(array, "shape", "?")
                raise ValueError(f"Toolpath.{name} must be {np.dtype(dtype)} {shape}, got {got}")
            array.setflags(write=False)
        if not np.all(np.isfinite(self.pos)):
            raise ValueError("Toolpath.pos must be finite")

    def __len__(self) -> int:
        """Number of vertices (rows)."""
        return len(self.pos)

    @classmethod
    def empty(cls) -> Toolpath:
        """A toolpath with no vertices."""
        return ToolpathBuilder().build()

    @property
    def extruding(self) -> NDArray[np.bool_]:
        """Per move (N-1,): True where the move from row i to i+1 deposits material."""
        mask: NDArray[np.bool_] = self.feature[1:] != Feature.TRAVEL
        return mask

    def segment_lengths(self) -> NDArray[np.float64]:
        """3D length of each move, mm, float64 (N-1,). Uses the true 3D distance."""
        lengths: NDArray[np.float64] = np.linalg.norm(np.diff(self.pos, axis=0), axis=1)
        return lengths

    def segment_volumes(self) -> NDArray[np.float64]:
        """Material deposited by each move, mm³, float64 (N-1,); 0 for travel.

        Algorithm:
            ``V_i = L_i * (A_i + A_{i+1}) / 2`` with ``A = bead_area(width, height)``
            (trapezoid rule along the move; PLAN §4.3).
        """
        if len(self) < 2:
            return np.zeros(0, dtype=np.float64)
        area = bead_area(self.width, self.height)
        volumes: NDArray[np.float64] = (
            self.segment_lengths() * (area[:-1] + area[1:]) / 2.0 * self.extruding
        )
        return volumes

    def deposited_volume(self) -> float:
        """Total material deposited, mm³."""
        return float(self.segment_volumes().sum())

    @staticmethod
    def concat(parts: list[Toolpath]) -> Toolpath:
        """Join toolpaths end to end (the first row of each part becomes a travel)."""
        if not parts:
            return Toolpath.empty()
        fields = Toolpath.__dataclass_fields__
        joined = {name: np.concatenate([getattr(p, name) for p in parts]) for name in fields}
        return Toolpath(**joined)


class ToolpathBuilder:
    """Accumulates moves cheaply, then freezes them into a ``Toolpath``.

    Context:
        The planner adds whole polylines at a time (a wall loop, a fill line), so the
        builder stores numpy chunks and concatenates once in ``build``. It enforces
        the row conventions: every extrusion starts with a travel to its first point
        (skipped when already there), and that travel's end vertex carries the
        extrusion's starting bead size.

    Example:
        >>> b = ToolpathBuilder()
        >>> b.extrude([[0, 0, 0.2], [10, 0, 0.2]], width=0.42, height=0.2, feed=50,
        ...           feature=Feature.OUTER_WALL, layer=0)
        >>> path = b.build()
        >>> len(path), round(path.deposited_volume(), 4)
        (2, 0.7542)
    """

    #: Two points closer than this are "the same place" (no travel needed), mm.
    SAME_POINT_MM: Final = 1e-6

    def __init__(self) -> None:
        # S20: one call per wall loop or fill line adds up to millions of calls on a
        # big print, so a call stores only its points and Python scalars; the
        # per-row arrays are made once, in ``build``.
        self._pos: list[NDArray[np.float64]] = []
        self._counts: list[int] = []
        self._feed: list[float] = []
        self._feature: list[int] = []
        self._region: list[int] = []
        self._layer: list[float] = []
        # Bead size per chunk: a scalar (NaN when the chunk has per-row values,
        # which go in the varying list with the chunk's first row).
        self._width: list[float] = []
        self._height: list[float] = []
        self._varying: list[tuple[int, NDArray[np.float32], NDArray[np.float32]]] = []
        # Start-vertex sizes set after the fact: (row, width, height).
        self._fixes: list[tuple[int, float, float]] = []
        self._rows = 0
        self._last: tuple[float, float, float] | None = None
        # The last row's feature and bead size, for the continue-straight-on check.
        self._last_feature = int(Feature.TRAVEL)
        self._last_size = (0.0, 0.0)
        self._move: BedMove | None = None  # see ``moved``

    @contextlib.contextmanager
    def moved(self, move: BedMove | None) -> Iterator[None]:
        """Within this, points are given and ``position`` is read as before ``move``.

        Context:
            A balanced part is planned where it was balanced, and its lines go where the
            part is now (ADR-0030). None changes nothing.
        """
        before, self._move = self._move, move
        try:
            yield
        finally:
            self._move = before

    def _placed(self, points: ArrayLike) -> NDArray[np.float64]:
        """``points`` checked, and moved to where they are printed."""
        pts = _as_points(points)
        return pts if self._move is None or not len(pts) else self._move.apply(pts)

    @property
    def position(self) -> NDArray[np.float64] | None:
        """Where the nozzle is after the moves so far (None before the first move)."""
        if self._last is None:
            return None
        here = np.array(self._last, dtype=np.float64)
        if self._move is not None:
            here = self._move.undo(here[None])[0]
        return here

    @property
    def rows(self) -> int:
        """How many rows the toolpath has so far."""
        return self._rows

    @property
    def last_layer(self) -> float:
        """The layer label of the last move added (NaN before the first, or unlabelled)."""
        return self._layer[-1] if self._layer else math.nan

    def _append(
        self,
        points: NDArray[np.float64],
        *,
        width: NDArray[np.float32] | float,
        height: NDArray[np.float32] | float,
        feed: float,
        feature: Feature,
        layer: float,
        region_id: int,
    ) -> None:
        """Add rows for ``points`` with the given per-move attributes."""
        n = len(points)
        if np.ndim(width) == 0 and np.ndim(height) == 0:
            w_last = float(np.float32(width))
            h_last = float(np.float32(height))
            self._width.append(w_last)
            self._height.append(h_last)
        else:
            w = np.broadcast_to(np.asarray(width, dtype=np.float32), (n,))
            h = np.broadcast_to(np.asarray(height, dtype=np.float32), (n,))
            self._width.append(math.nan)
            self._height.append(math.nan)
            self._varying.append((self._rows, w, h))
            w_last, h_last = float(w[-1]), float(h[-1])
        self._pos.append(points)
        self._counts.append(n)
        self._feed.append(feed)
        self._feature.append(int(feature))
        self._region.append(region_id)
        self._layer.append(layer)
        self._rows += n
        x, y, z = points[-1].tolist()
        self._last = (x, y, z)
        self._last_feature = int(feature)
        self._last_size = (w_last, h_last)

    def travel_to(self, points: ArrayLike, *, feed: float, layer: float = math.nan) -> None:
        """Move without extruding through ``points`` (k, 3), mm, at ``feed`` mm/s.

        Several points make a multi-leg travel (e.g. lift, move, lower for a Z-hop).
        """
        self._travel_to(self._placed(points), feed, layer)

    def _travel_to(self, pts: NDArray[np.float64], feed: float, layer: float) -> None:
        """``travel_to`` for points that are where they are printed already."""
        if len(pts) == 0:
            return
        self._append(
            pts,
            width=0.0,
            height=0.0,
            feed=feed,
            feature=Feature.TRAVEL,
            layer=layer,
            region_id=0,
        )

    def extrude(
        self,
        points: ArrayLike,
        *,
        width: float | ArrayLike,
        height: float | ArrayLike,
        feed: float,
        feature: Feature,
        layer: float = math.nan,
        region_id: int = 0,
        travel_feed: float | None = None,
    ) -> None:
        """Extrude along the polyline ``points`` (k >= 2, 3), mm.

        Args:
            points: Polyline vertices in order, mm (k, 3).
            width: Bead width, mm: one value or one per vertex (k,).
            height: Layer thickness, mm: one value or one per vertex (k,).
            feed: Feed rate of the extrusion moves, mm/s.
            feature: What the extrusion is (must not be ``TRAVEL``).
            layer: Optional layer label.
            region_id: Region number for per-region settings.
            travel_feed: Feed for the travel to the first point, if one is needed;
                defaults to ``feed``. Callers that plan their own travels (Z-hop)
                move there first, so no travel is added.

        Raises:
            ValueError: If ``feature`` is ``TRAVEL`` or there are fewer than 2 points.
        """
        if feature is Feature.TRAVEL:
            raise ValueError("use travel_to for travel moves")
        pts = self._placed(points)
        n = len(pts)
        if n < 2:
            raise ValueError(f"an extrusion needs at least 2 points, got {n}")
        w = np.asarray(width, dtype=np.float32)
        h = np.asarray(height, dtype=np.float32)
        scalar = w.ndim == 0 and h.ndim == 0
        if not scalar:
            w = np.broadcast_to(w, (n,))
            h = np.broadcast_to(h, (n,))
        w0, h0 = float(w.flat[0]), float(h.flat[0])
        start = pts[0].tolist()
        elsewhere = self._last is None or math.dist(self._last, start) > self.SAME_POINT_MM
        # Continuing straight on from an extrusion that ended with another bead size:
        # its end vertex must keep that size (it is part of the earlier move's
        # volume), so the new size goes on a zero-length travel row at the same point.
        resized = (
            not elsewhere and self._last_feature != Feature.TRAVEL and self._last_size != (w0, h0)
        )
        if elsewhere or resized:
            self._travel_to(pts[:1], travel_feed if travel_feed is not None else feed, layer)
        # The vertex we start from (a travel's end) carries the extrusion's start size.
        self._fixes.append((self._rows - 1, w0, h0))
        self._append(
            pts[1:],
            width=w0 if scalar else w[1:],
            height=h0 if scalar else h[1:],
            feed=feed,
            feature=feature,
            layer=layer,
            region_id=region_id,
        )

    def build(self) -> Toolpath:
        """Freeze everything added so far into a ``Toolpath``.

        Algorithm:
            Concatenate the points; repeat each chunk's scalars over its rows; copy
            the per-row bead sizes into place; then apply the start-vertex sizes in
            the order they were set.
        """
        if not self._pos:
            zeros3 = np.zeros((0, 3))
            return Toolpath(
                pos=zeros3,
                tool_axis=zeros3.astype(np.float32),
                width=np.zeros(0, np.float32),
                height=np.zeros(0, np.float32),
                feed=np.zeros(0, np.float32),
                feature=np.zeros(0, np.uint8),
                tool_id=np.zeros(0, np.uint8),
                region_id=np.zeros(0, np.int32),
                layer=np.zeros(0, np.float32),
            )
        counts = np.array(self._counts, dtype=np.int64)
        n = int(counts.sum())

        def spread(values: list[float] | list[int], dtype: type[np.generic]) -> NDArray[Any]:
            return np.repeat(np.array(values, dtype=dtype), counts)

        width = spread(self._width, np.float32)
        height = spread(self._height, np.float32)
        if self._varying:
            firsts = np.array([first for first, _, _ in self._varying], dtype=np.int64)
            lengths = np.array([len(w) for _, w, _ in self._varying], dtype=np.int64)
            # Row of each per-row value: its chunk's first row plus its offset.
            offsets = np.arange(int(lengths.sum())) - np.repeat(
                np.cumsum(lengths) - lengths, lengths
            )
            rows = np.repeat(firsts, lengths) + offsets
            width[rows] = np.concatenate([w for _, w, _ in self._varying])
            height[rows] = np.concatenate([h for _, _, h in self._varying])
        # Start-vertex sizes, in order (one row is never fixed twice: each fix is
        # followed by at least one appended row).
        if self._fixes:
            fixes = np.array(self._fixes, dtype=np.float64)
            fix_rows = fixes[:, 0].astype(np.int64)
            width[fix_rows] = fixes[:, 1].astype(np.float32)
            height[fix_rows] = fixes[:, 2].astype(np.float32)
        axis = np.zeros((n, 3), dtype=np.float32)
        axis[:, 2] = 1.0  # 3-axis printer: the tool always points straight down the Z axis
        feature = spread(self._feature, np.uint8)
        feature[0] = Feature.TRAVEL  # row 0 is the start position, reached by a travel
        return Toolpath(
            pos=np.concatenate(self._pos).astype(np.float64),
            tool_axis=axis,
            width=width,
            height=height,
            feed=spread(self._feed, np.float32),
            feature=feature,
            tool_id=np.zeros(n, dtype=np.uint8),
            region_id=spread(self._region, np.int32),
            layer=spread(self._layer, np.float32),
        )


def _as_points(points: ArrayLike) -> NDArray[np.float64]:
    """``points`` as a float64 (k, 3) array (a copy), checked to be finite."""
    pts = np.array(points, dtype=np.float64, copy=True).reshape(-1, 3)
    if not np.all(np.isfinite(pts)):
        raise ValueError("toolpath points must be finite")
    return pts
