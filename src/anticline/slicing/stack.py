"""A part's layer stack with any number of anchors, bottom-up (S16, ADR-0010 §4, §8).

Context:
    One part can carry several anchors stacked above each other: its own anchor
    faces and free anchor surfaces passing through it. The layers are laid out
    bottom-up as a sequence of segments:

    - flat layers from the first layer up to z0;
    - a **zone** blending from flat into the first anchor (``size_blend``), or, with
      *fade from bottom* (ADR-0013), from the first layer itself (``size_fade_from``);
    - after each anchor, by its mode (``AnchorMode``):
      - *blend to next anchor*: a zone straight into the anchor above, sized on
        the gap between the two (``size_between``);
      - *blend to flat*: a zone back up to a flat level Z1 (``size_above``), flat
        layers, then the next anchor's blend from flat;
      - after the last anchor, *blend to flat* falls back to a fade into the
        part's top when there's no room, and *fade to top* always fades.

    Every zone is per-column interpolation between its two ends (ADR-0010 §1),
    so every gap stays in [t_min, h] by its sizing and layers never cross an
    anchor (owner, §8: nothing below can be bent into an anchor above).

    *Fade to top* on an anchor that has another anchor above it means "bend all
    the way into what's above", which is that anchor, so it is treated as *blend
    to next anchor*. Before-anchor modes mirror this (ADR-0013): two anchors join
    if the lower says *blend to next anchor* or the upper says *blend from last
    anchor*, and *fade from bottom* above another anchor means *blend from last
    anchor*.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final

import numpy as np
from numpy.typing import NDArray

from anticline.model.body import AnchorBeforeMode, AnchorMode
from anticline.slicing.anchor_clip import points_in_region
from anticline.slicing.blend import (
    EPS_MM,
    BlendError,
    BlendSizing,
    FlatLevel,
    Level,
    OffsetLevel,
    ZoneSurface,
    anchor_range,
    size_above,
    size_blend,
    size_fade_from,
)
from anticline.slicing.field import Layer
from anticline.slicing.geometry import Region
from anticline.slicing.overlay import edge_crossings
from anticline.slicing.surface import AnchorSurface

ABOVE_MM: Final = 1e-3
"""A part whose top is more than this above its last anchor gets a zone above it."""


@dataclass(frozen=True, slots=True, eq=False)
class StackAnchor:
    """One anchor of a part's stack.

    Attributes:
        surface: The anchor, extended across the part (ADR-0011).
        mode: What the layers do above it.
        name: For messages.
        before: What the layers do below it (ADR-0013).
    """

    surface: AnchorSurface
    mode: AnchorMode
    name: str
    before: AnchorBeforeMode = AnchorBeforeMode.BLEND_FROM_FLAT


@dataclass(frozen=True, slots=True, eq=False)
class Zone:
    """``count`` layers blending from ``lower`` to ``upper`` (landing on ``upper``).

    Attributes:
        lower: Where the zone starts (a flat level or an anchor).
        upper: Where it ends.
        count: Number of layers.
        top: Highest point of ``upper`` over the part, mm.
        lower_top: Highest point of ``lower`` over the part, mm.
        max_gap: Largest gap in the zone, mm (at most h).
    """

    lower: Level
    upper: Level
    count: int
    top: float
    lower_top: float
    max_gap: float


@dataclass(frozen=True, slots=True)
class FlatRun:
    """``count`` flat layers from ``start`` to ``end``, evenly thick (at most h).

    Attributes:
        start: Height of the run's bottom (a layer boundary), mm.
        end: Height of its top, mm.
        count: Number of layers.
    """

    start: float
    end: float
    count: int


@dataclass(frozen=True, slots=True, eq=False)
class StackedField:
    """A part's layers: the first layer, then the segments in order (a ``LayerField``).

    Attributes:
        first_layer_height: Thickness of the first layer, mm.
        segments: Flat runs and zones, bottom to top, starting at the first layer's
            top.
    """

    first_layer_height: float
    segments: tuple[FlatRun | Zone, ...]

    @property
    def zone_range(self) -> tuple[float, float] | None:
        """(bottom, top) of the curved part of the stack, mm, or None without zones.

        From the first zone's flat start to the last zone's highest point (or the
        flat level it ends on).
        """
        zones = [s for s in self.segments if isinstance(s, Zone)]
        if not zones:
            return None
        return zones[0].lower_top, zones[-1].top

    def layers(self, z_top: float) -> list[Layer]:
        """Every layer, bottom to top; ``z_top`` is ignored (the segments decide)."""
        first = self.first_layer_height
        result = [Layer(0, first, first)]
        for segment in self.segments:
            base = len(result)
            if isinstance(segment, FlatRun):
                thickness = (segment.end - segment.start) / segment.count
                for j in range(1, segment.count + 1):
                    top = segment.end if j == segment.count else segment.start + j * thickness
                    result.append(Layer(base + j - 1, top, thickness))
            else:
                for k in range(1, segment.count + 1):
                    surface = ZoneSurface(segment.lower, segment.upper, k, segment.count)
                    top = segment.lower_top + (k / segment.count) * (
                        segment.top - segment.lower_top
                    )
                    result.append(Layer(base + k - 1, top, segment.max_gap, surface))
        return result


def difference_range(
    lower: AnchorSurface, upper: AnchorSurface, region: Region
) -> tuple[float, float]:
    """Smallest and largest ``upper - lower`` over a region, mm.

    Both are piecewise linear, so the extremes lie at the corners of their overlay:
    each anchor's vertices inside the region, the region's own vertices, crossings
    of either anchor's edges with the region's edges, and crossings of the two
    anchors' edges inside the region.

    Raises:
        BlendError: If the anchors don't both cover any of the region.
    """
    polygons = region.polygons()
    if not polygons:
        raise BlendError("the part has no footprint between its anchors")
    region_edges = np.concatenate([np.stack([p, np.roll(p, -1, axis=0)], axis=1) for p in polygons])

    def edges(anchor: AnchorSurface) -> NDArray[np.float64]:
        edge_pairs: NDArray[np.float64] = np.stack(
            [anchor.triangles[:, [0, 1, 2], :2], anchor.triangles[:, [1, 2, 0], :2]], axis=2
        ).reshape(-1, 2, 2)
        return edge_pairs

    corners = np.concatenate(
        [lower.triangles[:, :, :2].reshape(-1, 2), upper.triangles[:, :, :2].reshape(-1, 2)]
    )
    across = edge_crossings(edges(lower), edges(upper))
    inner = np.concatenate([corners, across])
    candidates = np.concatenate(
        [
            inner[points_in_region(inner, region)],
            np.concatenate(polygons),
            edge_crossings(edges(lower), region_edges),
            edge_crossings(edges(upper), region_edges),
        ]
    )
    gaps = upper.z(candidates) - lower.z(candidates)
    if not np.isfinite(gaps).any():
        raise BlendError("the anchors don't both cover the part")
    return float(np.nanmin(gaps)), float(np.nanmax(gaps))


def size_between(d_lo: float, d_hi: float, *, layer_height: float, min_layer: float) -> int:
    """Layers for a zone straight from one anchor to the next (gap ``d_lo``..``d_hi``).

    Returns:
        The smallest N with every gap (B - A) / N in [t_min, h]: the thickest layers.

    Raises:
        BlendError: If the anchors touch or cross, come closer than t_min somewhere
            (no layer that thin is allowed), or their gap varies too much for one
            blend (more than h / t_min = 1 / r across the part).
    """
    h, t_min = layer_height, min_layer
    if d_lo <= EPS_MM:
        raise BlendError("two anchors touch or cross inside the part")
    if d_lo < t_min - EPS_MM:
        raise BlendError(
            f"two anchors come within {d_lo:.2f} mm of each other, closer than the thinnest "
            f"layer allowed ({t_min:.2f} mm); move them apart"
        )
    least = max(1, math.ceil(d_hi / h - EPS_MM))
    most = math.floor(d_lo / t_min + EPS_MM)
    if least > most:
        raise BlendError(
            f"the gap between two anchors varies from {d_lo:.2f} to {d_hi:.2f} mm, too much "
            f"for one blend (at most {h / t_min:.2f} times); move them apart or flatten one"
        )
    return least


def build_stack(
    anchors: list[StackAnchor],
    shadow: Region,
    part_top: float,
    *,
    layer_height: float,
    min_layer: float,
    first_layer: float,
    min_height: float = 0.0,
) -> StackedField:
    """Lay out a part's segments for anchors given bottom to top (see module doc).

    Args:
        anchors: The part's anchors, sorted bottom to top, each extended across
            ``shadow``.
        shadow: The part's shadow over the stack's height range.
        part_top: The part's highest point, mm.
        layer_height: h, mm.
        min_layer: t_min, mm.
        first_layer: Top of the first layer, mm (flat levels are first + j·h).
        min_height: Minimum blend height for zones to and from flat, mm.

    Raises:
        BlendError: With a message naming the anchors, if a zone can't fit.
    """
    h, t_min = layer_height, min_layer
    segments: list[FlatRun | Zone] = []
    floor = first_layer
    ranges = [anchor_range(a.surface, shadow) for a in anchors]
    for i, anchor in enumerate(anchors):
        t_lo, t_hi = ranges[i]
        joined = i > 0 and _joined(anchors, i - 1)
        if joined:
            previous = anchors[i - 1]
            d_lo, d_hi = difference_range(previous.surface, anchor.surface, shadow)
            count = size_between(d_lo, d_hi, layer_height=h, min_layer=t_min)
            segments.append(
                Zone(previous.surface, anchor.surface, count, t_hi, ranges[i - 1][1], d_hi / count)
            )
        else:
            shift = 0  # layers of the anchor's own shape below it (continue from bottom)
            try:
                before = _before(anchors, i)
                if before is AnchorBeforeMode.FADE_FROM_BOTTOM:
                    sizing = size_fade_from(
                        t_lo, t_hi, layer_height=h, min_layer=t_min, z0=floor
                    )  # fmt: skip
                elif before is AnchorBeforeMode.CONTINUE_FROM_BOTTOM:
                    sizing, shift = _continue_from_bottom(
                        t_lo, t_hi, layer_height=h, min_layer=t_min, floor=floor,
                        min_height=min_height,
                    )  # fmt: skip
                else:
                    sizing = size_blend(
                        t_lo, t_hi, layer_height=h, min_layer=t_min, first_layer=floor,
                        min_height=min_height,
                    )  # fmt: skip
            except BlendError as exc:
                if i == 0:
                    raise
                raise BlendError(
                    f"{anchors[i - 1].name} and {anchor.name} are too close for layers to "
                    f"blend back to flat between them; choose Blend to next anchor ({exc})"
                ) from exc
            if sizing.flat_layers:
                segments.append(FlatRun(floor, sizing.z0, sizing.flat_layers))
            # Continue from bottom: blend from flat into the anchor lowered by
            # shift·h, then shift parallel layers of its shape up to the anchor.
            target: Level = OffsetLevel(anchor.surface, -shift * h) if shift else anchor.surface
            target_top = t_hi - shift * h
            gap = (target_top - sizing.z0) / sizing.count
            segments.append(
                Zone(FlatLevel(sizing.z0), target, sizing.count, target_top, sizing.z0, gap)
            )
            if shift:
                segments.append(Zone(target, anchor.surface, shift, t_hi, target_top, h))
        last = i == len(anchors) - 1
        if not last and _joined(anchors, i):
            continue
        ceiling = part_top if last else ranges[i + 1][0]
        if last and part_top <= t_hi + ABOVE_MM:
            break  # the anchor is the part's top (the roof)
        if last and anchor.mode is AnchorMode.CONTINUE_TO_TOP:
            # Continue to top (ADR-0013): parallel layers of the anchor's shape, each
            # exactly h, until even its lowest point is past the part's top. The top
            # layers are partial where the shape leaves the part (the owner's intent).
            count = max(1, math.ceil((part_top - t_lo) / h - EPS_MM))
            raised = OffsetLevel(anchor.surface, count * h)
            segments.append(Zone(anchor.surface, raised, count, t_hi + count * h, t_hi, h))
            break
        try:
            above = size_above(
                t_lo, t_hi, layer_height=h, min_layer=t_min, first_layer=first_layer,
                part_top=ceiling, min_height=min_height,
            )  # fmt: skip
        except BlendError as exc:
            if last:
                raise
            raise BlendError(
                f"{anchor.name} and {anchors[i + 1].name} are too close for layers to blend "
                "back to flat between them; choose Blend to next anchor"
            ) from exc
        fade = above.fade or (last and anchor.mode is AnchorMode.FADE_TO_TOP)
        if fade and not last:
            raise BlendError(
                f"{anchor.name} and {anchors[i + 1].name} are too close for layers to blend "
                "back to flat between them; choose Blend to next anchor"
            )
        if fade and not above.fade:
            above = size_above(
                t_lo, t_hi, layer_height=h, min_layer=t_min, first_layer=first_layer,
                part_top=part_top, force_fade=True,
            )  # fmt: skip
        segments.append(
            Zone(anchor.surface, FlatLevel(above.z1), above.count, above.z1, t_hi,
                 (above.z1 - t_lo) / above.count)
        )  # fmt: skip
        floor = above.z1
        if last and part_top - above.z1 > EPS_MM:
            rest = part_top - above.z1
            segments.append(FlatRun(above.z1, part_top, math.ceil(rest / h - EPS_MM)))
    return StackedField(first_layer, tuple(segments))


def _continue_from_bottom(
    t_lo: float,
    t_hi: float,
    *,
    layer_height: float,
    min_layer: float,
    floor: float,
    min_height: float,
) -> tuple[BlendSizing, int]:
    """Continue from bottom (ADR-0013): the lowest blend from flat into the anchor's shape.

    Returns the blend into the lowest copy of the anchor that fits, and how many
    layer heights that copy is below the anchor. The anchor is lowered by m·h for
    the largest m whose copy a blend from flat (``size_blend``) can still reach
    above ``floor``; the m layers above are the anchor's own shape.

    Raises:
        BlendError: If not even the anchor itself can be blended into (too close
            to the bed).
    """
    h = layer_height
    shift = max(0, math.floor((t_lo - floor) / h))
    while True:
        try:
            sizing = size_blend(
                t_lo - shift * h, t_hi - shift * h, layer_height=h, min_layer=min_layer,
                first_layer=floor, min_height=min_height,
            )  # fmt: skip
            return sizing, shift
        except BlendError:
            if shift == 0:
                raise
            shift -= 1


def _before(anchors: list[StackAnchor], i: int) -> AnchorBeforeMode:
    """Anchor i's before-mode, read in context (ADR-0013).

    *Fade from bottom* or *continue from bottom* above another anchor means "keep
    going down to what's below", which is that anchor: *blend from last anchor*
    (the mirror of ``_mode``). *Blend from last anchor* on the lowest anchor has
    nothing below: *blend from flat*.
    """
    mode = anchors[i].before
    bottom_modes = (AnchorBeforeMode.FADE_FROM_BOTTOM, AnchorBeforeMode.CONTINUE_FROM_BOTTOM)
    if mode in bottom_modes and i > 0:
        return AnchorBeforeMode.FROM_LAST_ANCHOR
    if mode is AnchorBeforeMode.FROM_LAST_ANCHOR and i == 0:
        return AnchorBeforeMode.BLEND_FROM_FLAT
    return mode


def _joined(anchors: list[StackAnchor], i: int) -> bool:
    """Anchors i and i + 1 blend straight into each other: either one asks for it.

    *Blend to next anchor* on the lower one and *blend from last anchor* on the
    upper one describe the same zone (ADR-0013), so either is enough.
    """
    return (
        _mode(anchors, i) is AnchorMode.NEXT_ANCHOR
        or _before(anchors, i + 1) is AnchorBeforeMode.FROM_LAST_ANCHOR
    )


def _mode(anchors: list[StackAnchor], i: int) -> AnchorMode:
    """Anchor i's mode; *fade to top* or *continue to top* below another is *next anchor*."""
    mode = anchors[i].mode
    if mode in (AnchorMode.FADE_TO_TOP, AnchorMode.CONTINUE_TO_TOP) and i < len(anchors) - 1:
        return AnchorMode.NEXT_ANCHOR
    return mode
