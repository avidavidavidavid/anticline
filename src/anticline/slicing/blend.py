"""Blend layers from flat to an anchor surface (S15, ADR-0010 §1, §2).

Context:
    Below an anchor, layer k of N follows each column's own interpolation
    S_k(x, y) = z0 + (k / N) · (T(x, y) - z0), from a flat plane z0 (k = 0) to the
    anchor T (k = N). Every column has the same N layers, so a layer is thinner
    where the anchor is low and thicker where it is high: its gap (T - z0) / N.

    Owner rules (PLAN §2.1, ADR-0010): the layer height h is the **maximum** gap,
    layers thin only down to t_min = r · h (``min_layer_ratio``, 0.6 by default),
    and z0 is a boundary between ordinary flat layers. ``size_blend`` picks the
    smallest N (and the lowest such z0) that keeps every gap in [t_min, h], and an
    optional minimum blend height stretches the zone for a gentler transition.
    There is no clamp afterwards: a correct size never needs one, and clamping
    would move the last layer off the anchor (S14 prototype §d).

    Slope needs no work here: S_k's slope is (k / N) times the anchor's, so a layer
    is never steeper than an anchor that passed the S13 angle check.

    Above an anchor (S16, ADR-0010 §4) the same rule runs mirrored: M layers from
    the anchor back up to a flat level Z1 (``blend_to_neutral``), after which flat
    layers continue to the part's top; when Z1 would land above the top, the layers
    fade into the top itself (``fade_to_top``). ``size_above`` picks M and Z1.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final, Protocol

import numpy as np
from numpy.typing import ArrayLike, NDArray

from anticline.slicing.anchor_clip import points_in_region
from anticline.slicing.field import Layer
from anticline.slicing.geometry import Region
from anticline.slicing.surface import AnchorSurface

EPS_MM: Final = 1e-9
"""Heights closer than this count as equal (sizing and boundary tests)."""
EDGE_CHUNK: Final = 1 << 20
"""Edge pairs tested at once in ``anchor_range``, to bound memory."""
CURVED_REFINE_MM: Final = 0.5
"""Edge length the solid is refined to before a curved cut (ADR-0010 §5)."""


class BlendError(ValueError):
    """A blend can't be laid out; ``str()`` says why, for the user."""


@dataclass(frozen=True, slots=True)
class BlendSizing:
    """How a blend zone below an anchor is laid out.

    Attributes:
        count: N, the number of blend layers (the last one is the anchor).
        z0: Height of the flat plane the blend starts from, mm: a boundary between
            ordinary flat layers (``first_layer + flat_layers · h``).
        flat_layers: Ordinary layers of height h between the first layer and z0.
    """

    count: int
    z0: float
    flat_layers: int


def size_fade_from(
    t_lo: float,
    t_hi: float,
    *,
    layer_height: float,
    min_layer: float,
    z0: float,
) -> BlendSizing:
    """A blend from the flat level ``z0`` all the way up to an anchor (fade from bottom).

    Context:
        ADR-0013 *fade from bottom*: the mirror of *fade to top*. Instead of the
        shortest blend (``size_blend``), the zone starts at ``z0`` (the first
        layer's top) so the whole part below bends gradually into the anchor.

    Args:
        t_lo: Lowest anchor height over the part's footprint, mm.
        t_hi: Highest anchor height over the part's footprint, mm.
        layer_height: h, the largest allowed gap, mm.
        min_layer: t_min, the smallest allowed gap, mm.
        z0: The flat level the zone starts from, mm.

    Returns:
        The fewest layers N with every gap (T - z0) / N in [t_min, h]; no flat
        layers below.

    Raises:
        BlendError: If no N fits: the anchor dips too close to ``z0`` for its
            highest point (choose *blend from flat*).
    """
    h, t_min = layer_height, min_layer
    if t_lo - z0 < t_min - EPS_MM:
        raise BlendError(
            f"the anchor comes within {t_lo - z0:.2f} mm of the first layer, too close "
            "to fade from the bottom; choose Blend from flat"
        )
    count = max(1, math.ceil((t_hi - z0) / h - EPS_MM))
    if (t_lo - z0) / count < t_min - EPS_MM:
        raise BlendError(
            f"the anchor's height varies too much ({t_lo:.2f} to {t_hi:.2f} mm) to fade "
            "from the bottom; choose Blend from flat"
        )
    return BlendSizing(count, z0, 0)


def size_blend(
    t_lo: float,
    t_hi: float,
    *,
    layer_height: float,
    min_layer: float,
    first_layer: float,
    min_height: float = 0.0,
) -> BlendSizing:
    """The smallest blend from flat to an anchor whose height runs ``t_lo``..``t_hi``.

    Args:
        t_lo: Lowest anchor height over the part's footprint, mm.
        t_hi: Highest anchor height over the part's footprint, mm.
        layer_height: h, the largest allowed gap, mm (> 0).
        min_layer: t_min, the smallest allowed gap, mm (0 < t_min < h).
        first_layer: Top of the first layer, mm; the blend starts at or above it
            (the first layer is always flat).
        min_height: The zone must be at least this tall (z0 <= t_hi - min_height),
            mm; 0 for the shortest zone (owner, 2026-12-05).

    Returns:
        The smallest N, with the lowest flat-layer boundary z0 that works for it.

    Raises:
        BlendError: If the anchor is too close to the bed for any blend under it,
            or the arguments are inconsistent.

    Algorithm:
        With linear weights every gap in a column is (T - z0) / N, so all gaps lie
        in [t_min, h] exactly when z0 >= t_hi - N·h and z0 <= t_lo - N·t_min. Start
        at N = ceil((t_hi - t_lo) / (h - t_min)) (the closed form of PLAN §2.1) and
        raise N until that window holds a flat-layer boundary first + j·h. Usually
        0 to 3 extra layers (S14 prototype: the angled pillar needs 24, not 22).
        Every step lowers the window's top by t_min, so the search ends once it
        falls below the first layer.

    Example:
        The roof test piece (PLAN §2.1):

        >>> size_blend(4.125, 5.0, layer_height=0.2, min_layer=0.12, first_layer=0.2)
        BlendSizing(count=11, z0=2.8000000000000003, flat_layers=13)
    """
    h, t_min = layer_height, min_layer
    if not (0.0 < t_min < h) or first_layer <= 0.0 or not t_lo <= t_hi + EPS_MM:
        raise BlendError(
            f"inconsistent blend sizing: t_min {t_min}, h {h}, first layer {first_layer}, "
            f"anchor {t_lo}..{t_hi} mm"
        )
    span = max(t_hi - t_lo, 0.0)
    count = max(
        1,
        math.ceil(span / (h - t_min) - EPS_MM),
        math.ceil(max(min_height, 0.0) / h - EPS_MM),
    )
    while True:
        lowest = max(t_hi - count * h, first_layer)
        highest = min(t_lo - count * t_min, t_hi - max(min_height, 0.0))
        if highest < first_layer - EPS_MM:
            # Say why (owner, 2026-12-19: a Benchy rim asked for "374 layers" with no
            # reason given): the count comes from how much the anchor's height varies.
            fit = max(0, math.floor((t_lo - first_layer) / t_min + EPS_MM))
            if span <= 2 * (h - t_min):  # (nearly) level: the anchor is simply too low
                raise BlendError(
                    f"the anchor is too close to the bed: blending to it needs at least "
                    f"{count} layers between {first_layer:.2f} mm and {t_lo:.2f} mm"
                )
            raise BlendError(
                f"the anchor is too close to the bed for how much its height varies: it "
                f"runs from {t_lo:.2f} to {t_hi:.2f} mm across the part, and one layer can "
                f"differ by at most {h - t_min:.2f} mm from side to side ({t_min:.2f} to "
                f"{h:.2f} mm thick), so blending up to it from flat needs at least {count} "
                f"layers, but only {fit} fit below its lowest point. Try an anchor that "
                f"varies less in height, or one higher up"
            )
        j = max(0, math.ceil((lowest - first_layer) / h - EPS_MM))
        z0 = first_layer + j * h
        if z0 <= highest + EPS_MM:
            return BlendSizing(count, z0, j)
        count += 1


@dataclass(frozen=True, slots=True)
class AboveSizing:
    """How the zone above an anchor is laid out.

    Attributes:
        count: M, the number of layers from the anchor up to ``z1``.
        z1: Height of the flat level the zone ends on, mm: a boundary between flat
            layers (``blend_to_neutral``), or the part's top (``fade_to_top``).
        fade: True if the zone ends on the part's top (no flat layers above it).
    """

    count: int
    z1: float
    fade: bool


def size_above(
    t_lo: float,
    t_hi: float,
    *,
    layer_height: float,
    min_layer: float,
    first_layer: float,
    part_top: float,
    min_height: float = 0.0,
    force_fade: bool = False,
) -> AboveSizing:
    """The smallest zone from an anchor (``t_lo``..``t_hi``) back up to flat.

    Args:
        t_lo: Lowest anchor height over the part's footprint, mm.
        t_hi: Highest anchor height over it, mm.
        layer_height: h, mm.
        min_layer: t_min, mm.
        first_layer: Top of the first layer, mm: flat levels are first + j·h.
        part_top: The part's highest point, mm (> t_hi).
        min_height: The zone must be at least this tall (Z1 >= t_lo + min_height), mm.
        force_fade: Always fade into the part's top (the anchor's *fade to top* mode).

    Returns:
        ``blend_to_neutral``: the smallest M with a flat-layer boundary Z1 that keeps
        every gap (Z1 - T) / M in [t_min, h], below the part's top, with the flat
        layers above it at least t_min thick. Otherwise ``fade_to_top``: Z1 is the
        part's top, with the smallest M that fits.

    Raises:
        BlendError: If even a fade can't fit: the top is closer above the anchor's
            highest point than t_min, or the gaps can't all fit in [t_min, h].

    Algorithm:
        The mirror of ``size_blend``: all gaps lie in [t_min, h] exactly when
        t_hi + M·t_min <= Z1 <= t_lo + M·h. Raise M from the closed form until that
        window holds an acceptable boundary; the window's lower end rises by t_min
        each step, so once it passes the part's top, fade instead.
    """
    h, t_min = layer_height, min_layer
    if not (0.0 < t_min < h) or not t_lo <= t_hi + EPS_MM or part_top <= t_hi:
        raise BlendError(
            f"inconsistent sizing above the anchor: t_min {t_min}, h {h}, anchor "
            f"{t_lo}..{t_hi} mm, part top {part_top} mm"
        )
    span = max(t_hi - t_lo, 0.0)
    count = max(
        1,
        math.ceil(span / (h - t_min) - EPS_MM),
        math.ceil(max(min_height, 0.0) / h - EPS_MM),
    )
    while not force_fade:
        lowest = max(t_hi + count * t_min, t_lo + max(min_height, 0.0))
        highest = t_lo + count * h
        if lowest > part_top + EPS_MM:
            break
        j = math.ceil((lowest - first_layer) / h - EPS_MM)
        z1 = first_layer + j * h
        while z1 <= min(highest, part_top) + EPS_MM:
            if _flat_rest_ok(part_top - z1, h, t_min):
                return AboveSizing(count, min(z1, part_top), fade=False)
            z1 += h
        count += 1
    least = max(1, math.ceil((part_top - t_lo) / h - EPS_MM))
    most = math.floor((part_top - t_hi) / t_min + EPS_MM)
    if least > most:
        raise BlendError(
            f"the part's top ({part_top:.2f} mm) is too close above its anchor "
            f"(up to {t_hi:.2f} mm) to blend back to flat"
        )
    return AboveSizing(least, part_top, fade=True)


def _flat_rest_ok(rest: float, h: float, t_min: float) -> bool:
    """True if flat layers of at most h, evenly thinned, can fill ``rest`` mm at >= t_min each.

    No rest at all is fine (the zone ends on the part's top).
    """
    if rest <= EPS_MM:
        return True
    count = math.ceil(rest / h - EPS_MM)
    return rest / count >= t_min - EPS_MM


def anchor_range(anchor: AnchorSurface, region: Region) -> tuple[float, float]:
    """Lowest and highest anchor height over a region of the bed, mm.

    Args:
        anchor: The anchor.
        region: Where to look (a part's footprint).

    Returns:
        (min, max) of T over the region, ignoring places the anchor doesn't cover
        (``check_covers`` reports those).

    Raises:
        BlendError: If the anchor covers none of the region.

    Algorithm:
        T is linear on each anchor triangle, so over a polygon its extremes lie at
        the overlay's corners: anchor vertices inside the region, the region's own
        vertices, and the crossings of anchor edges with region edges. All three
        are evaluated exactly; no sampling.
    """
    polygons = region.polygons()
    if not polygons:
        raise BlendError("the part has no footprint to blend over")
    corners = anchor.triangles[:, :, :2].reshape(-1, 2)
    inside = corners[points_in_region(corners, region)]
    outline = np.concatenate(polygons)
    region_edges = np.concatenate([np.stack([p, np.roll(p, -1, axis=0)], axis=1) for p in polygons])
    anchor_edges = np.stack(
        [anchor.triangles[:, [0, 1, 2], :2], anchor.triangles[:, [1, 2, 0], :2]], axis=2
    ).reshape(-1, 2, 2)
    crossings = _edge_crossings(anchor_edges, region_edges)
    heights = anchor.z(np.concatenate([inside, outline, crossings]))
    if not np.isfinite(heights).any():
        raise BlendError("the anchor doesn't cover the part")
    return float(np.nanmin(heights)), float(np.nanmax(heights))


def _edge_crossings(a: NDArray[np.float64], b: NDArray[np.float64]) -> NDArray[np.float64]:
    """Points where segments ``a`` (p, 2, 2) cross segments ``b`` (q, 2, 2), float64 (k, 2).

    Parallel pairs are skipped (their end points are already candidates).
    """
    found: list[NDArray[np.float64]] = [np.empty((0, 2))]
    step = max(1, EDGE_CHUNK // max(len(b), 1))
    q0, s = b[:, 0], b[:, 1] - b[:, 0]
    for start in range(0, len(a), step):  # chunks of whole arrays, not per edge
        p0 = a[start : start + step, 0][:, None, :]
        r = (a[start : start + step, 1] - a[start : start + step, 0])[:, None, :]
        denom = r[..., 0] * s[None, :, 1] - r[..., 1] * s[None, :, 0]
        qp = q0[None, :, :] - p0
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (qp[..., 0] * s[None, :, 1] - qp[..., 1] * s[None, :, 0]) / denom
            u = (qp[..., 0] * r[..., 1] - qp[..., 1] * r[..., 0]) / denom
        hit = (np.abs(denom) > 1e-15) & (t >= 0) & (t <= 1) & (u >= 0) & (u <= 1)
        rows, cols = np.nonzero(hit)
        found.append(p0[rows, 0] + t[rows, cols][:, None] * r[rows, 0])
    return np.concatenate(found)


def is_single_plane(anchor: AnchorSurface) -> bool:
    """True if every anchor triangle lies in the same plane (the curved cut is then exact)."""
    return bool(np.allclose(anchor.planes, anchor.planes[0], rtol=0.0, atol=1e-9))


class Level(Protocol):
    """One end of a blend zone: a flat plane or an anchor (z and its gradient)."""

    def z(self, xy: ArrayLike) -> NDArray[np.float64]:
        """Height at each point (n, 2) -> (n,), mm."""
        ...

    def gradient(self, xy: ArrayLike) -> NDArray[np.float64]:
        """Gradient at each point (n, 2) -> (n, 2)."""
        ...


@dataclass(frozen=True, slots=True)
class FlatLevel:
    """A flat plane z = ``height`` as a blend-zone end (a ``Level``)."""

    height: float

    def z(self, xy: ArrayLike) -> NDArray[np.float64]:
        """``height`` everywhere, mm."""
        return np.full(len(np.atleast_2d(np.asarray(xy, dtype=np.float64))), self.height)

    def gradient(self, xy: ArrayLike) -> NDArray[np.float64]:
        """Zero everywhere."""
        return np.zeros((len(np.atleast_2d(np.asarray(xy, dtype=np.float64))), 2))


@dataclass(frozen=True, slots=True, eq=False)
class OffsetLevel:
    """A level moved straight up or down: z = ``base`` + ``dz`` (a ``Level``).

    Context:
        The *continue* modes (ADR-0013): a zone from an anchor to the anchor
        shifted by n·h gives n parallel layers, each exactly h thick, that keep the
        anchor's shape.
    """

    base: Level
    dz: float

    def z(self, xy: ArrayLike) -> NDArray[np.float64]:
        """The base's height plus ``dz``, mm."""
        return self.base.z(xy) + self.dz

    def gradient(self, xy: ArrayLike) -> NDArray[np.float64]:
        """The base's slope (a vertical shift doesn't change it)."""
        return self.base.gradient(xy)


@dataclass(frozen=True, slots=True, eq=False)
class ZoneSurface:
    """Layer k of N between two levels: S_k = A + (k / N) · (B - A) (a ``LayerSurface``).

    Attributes:
        lower: A, where the zone starts (k = 0).
        upper: B, where it ends (k = N): landed on exactly.
        k: This layer, 1..count.
        count: N.
    """

    lower: Level
    upper: Level
    k: int
    count: int

    def _at(self, xy: ArrayLike, fraction: float) -> NDArray[np.float64]:
        """A + fraction · (B - A); exactly B at fraction 1."""
        upper = self.upper.z(xy)
        if fraction >= 1.0:
            return upper
        lower = self.lower.z(xy)
        return lower + fraction * (upper - lower)

    def z(self, xy: ArrayLike) -> NDArray[np.float64]:
        """S_k(x, y), mm."""
        return self._at(xy, self.k / self.count)

    def gap(self, xy: ArrayLike) -> NDArray[np.float64]:
        """(B - A) / N, mm."""
        return (self.upper.z(xy) - self.lower.z(xy)) / self.count

    def mid(self, xy: ArrayLike) -> NDArray[np.float64]:
        """Half-way between S_(k-1) and S_k, mm."""
        return self._at(xy, (self.k - 0.5) / self.count)

    def gap_gradient(self, xy: ArrayLike) -> NDArray[np.float64]:
        """(grad B - grad A) / N, float64 (n, 2)."""
        return (self.upper.gradient(xy) - self.lower.gradient(xy)) / self.count


@dataclass(frozen=True, slots=True, eq=False)
class BlendSurface:
    """Blend layer k of N: S_k = z0 + (k / N) · (T - z0) (a ``LayerSurface``).

    Attributes:
        anchor: The anchor T.
        z0: The flat start of the blend, mm.
        k: This layer, 1..count (count is the anchor itself).
        count: N, the number of blend layers.
    """

    anchor: AnchorSurface
    z0: float
    k: int
    count: int

    def _level(self, xy: ArrayLike, fraction: float) -> NDArray[np.float64]:
        """z0 + fraction · (T - z0); exactly T at fraction 1 (lands on the anchor)."""
        t = self.anchor.z(xy)
        if fraction >= 1.0:
            return t
        return self.z0 + fraction * (t - self.z0)

    def z(self, xy: ArrayLike) -> NDArray[np.float64]:
        """S_k(x, y), mm."""
        return self._level(xy, self.k / self.count)

    def gap(self, xy: ArrayLike) -> NDArray[np.float64]:
        """S_k - S_(k-1) = (T - z0) / N, mm."""
        return (self.anchor.z(xy) - self.z0) / self.count

    def mid(self, xy: ArrayLike) -> NDArray[np.float64]:
        """Half-way between S_(k-1) and S_k, mm: where the part is cut for this layer."""
        return self._level(xy, (self.k - 0.5) / self.count)

    def gap_gradient(self, xy: ArrayLike) -> NDArray[np.float64]:
        """Gradient of the gap: the anchor's slope / N, float64 (n, 2)."""
        return self.anchor.gradient(xy) / self.count


@dataclass(frozen=True, slots=True, eq=False)
class BlendedField:
    """Flat layers up to z0, then N layers blending into the anchor (a ``LayerField``).

    Attributes:
        anchor: The anchor the blend lands on.
        sizing: N and z0 (``size_blend``).
        t_lo: Lowest anchor height over the bent part's footprint, mm.
        t_hi: Highest anchor height over it, mm.
        layer_height: h, mm.
        first_layer_height: Thickness of the first layer, mm.
        above: The zone above the anchor (``size_above``), or None when the anchor
            is the part's top (the roof test piece).

    Context:
        S15 blends **below** an anchor; S16 adds the zone above it
        (``blend_to_neutral``, falling back to ``fade_to_top``), then flat layers to
        the part's top. Stacked anchors (``blend_to_next_anchor``) come next
        (ADR-0010 §4).
    """

    anchor: AnchorSurface
    sizing: BlendSizing
    t_lo: float
    t_hi: float
    layer_height: float
    first_layer_height: float
    above: AboveSizing | None = None

    def layers(self, z_top: float) -> list[Layer]:
        """The first layer, ``flat_layers`` flat layers of height h, then the blend.

        Then, with ``above``: M layers from the anchor to Z1, and flat layers
        (evenly thinned, at most h) from Z1 to ``z_top``.

        Args:
            z_top: Height of the highest solid, mm.

        Raises:
            BlendError: If there is solid above the anchor but no ``above`` zone.

        Invariants:
            Flat layers end exactly at z0; blend layer k's largest gap is
            (t_hi - z0) / N <= h, its smallest (t_lo - z0) / N >= t_min; layer N is
            the anchor itself. Above it, gaps (Z1 - T) / M stay in [t_min, h] and
            the last zone layer is the flat level Z1.
        """
        if z_top > self.t_hi + 1e-3 and self.above is None:
            raise BlendError(
                f"the part goes {z_top - self.t_hi:.2f} mm above its anchor, "
                "but no zone above the anchor was sized"
            )
        size = self.sizing
        first = self.first_layer_height
        result = [Layer(0, first, first)]
        for j in range(1, size.flat_layers + 1):
            top = size.z0 if j == size.flat_layers else first + j * self.layer_height
            result.append(Layer(j, top, self.layer_height))
        base = len(result)
        thickest = (self.t_hi - size.z0) / size.count
        for k in range(1, size.count + 1):
            surface = BlendSurface(self.anchor, size.z0, k, size.count)
            top = size.z0 + (k / size.count) * (self.t_hi - size.z0)
            result.append(Layer(base + k - 1, top, thickest, surface))
        if self.above is not None:
            result.extend(self._layers_above(self.above, len(result), z_top))
        return result

    def _layers_above(self, above: AboveSizing, base: int, z_top: float) -> list[Layer]:
        """The zone from the anchor to Z1, then flat layers up to ``z_top``."""
        result: list[Layer] = []
        thickest = (above.z1 - self.t_lo) / above.count
        flat = FlatLevel(above.z1)
        for k in range(1, above.count + 1):
            surface = ZoneSurface(self.anchor, flat, k, above.count)
            top = self.t_hi + (k / above.count) * (above.z1 - self.t_hi)
            result.append(Layer(base + k - 1, top, thickest, surface))
        rest = z_top - above.z1
        if rest > EPS_MM:
            count = math.ceil(rest / self.layer_height - EPS_MM)
            thickness = rest / count
            start = base + above.count
            for j in range(1, count + 1):
                top = z_top if j == count else above.z1 + j * thickness
                result.append(Layer(start + j - 1, top, thickness))
        return result
