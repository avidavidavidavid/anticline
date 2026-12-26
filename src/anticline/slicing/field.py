"""The layer field: where the layers are (ADR-0005).

Context:
    Every layer is an iso-surface of a scalar field L(x, y, z). Planar slicing is
    the special case L = z, implemented by ``PlanarField``; blended and volumetric
    fields come later (S12 onwards) behind the same ``LayerField`` protocol, so the
    stages after the field don't change.

    A curved layer (S15, ADR-0010 §9) carries a ``LayerSurface``: its height,
    thickness and middle at any (x, y), evaluated in closed form at the toolpath
    points. Stages after the field use the surface whenever ``planar`` is False.

    Layer height is the nominal **maximum** vertical gap (PLAN §2.1, §4.3). Layers
    only get thinner than it, never thicker; ``PlanarField`` thins all layers above
    the first evenly so the top layer lands exactly on the part's top.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final, Protocol

import numpy as np
from numpy.typing import ArrayLike, NDArray

TOP_TOLERANCE_MM: Final = 1e-6
"""Heights closer than this to a layer boundary count as on it, mm."""


class LayerSurface(Protocol):
    """A curved layer's top surface z = S_k(x, y), with its thickness and middle.

    Every method takes points on the bed, float (n, 2), mm, and returns float64
    (n,), mm. Points the layer doesn't cover give NaN.
    """

    def z(self, xy: ArrayLike) -> NDArray[np.float64]:
        """Height of the layer's top, S_k(x, y): where the nozzle tip runs."""
        ...

    def gap(self, xy: ArrayLike) -> NDArray[np.float64]:
        """Vertical thickness S_k - S_(k-1): the bead height to deposit there."""
        ...

    def mid(self, xy: ArrayLike) -> NDArray[np.float64]:
        """Half-way between this layer's top and the one below: where to cut the part."""
        ...

    def mid_range(self) -> tuple[float, float]:
        """Heights between which all of ``mid`` lies, mm (it may reach less far)."""
        ...

    def gap_gradient(self, xy: ArrayLike) -> NDArray[np.float64]:
        """Gradient of ``gap``, float64 (n, 2): lines across it keep a constant gap."""
        ...


@dataclass(frozen=True, slots=True)
class Layer:
    """One layer surface S_k, as a field reports it.

    Attributes:
        index: Position in print order, 0 = first layer.
        top_z: Height of the layer's top, mm: the plane's height for a planar
            layer (the nozzle tip runs there), the highest point for a curved one.
        thickness: Vertical gap to the layer below (or the bed), mm: the largest
            gap for a curved layer (at most the layer height).
        surface: None for a flat layer; the curved top surface otherwise (S15).
    """

    index: int
    top_z: float
    thickness: float
    surface: LayerSurface | None = None

    @property
    def planar(self) -> bool:
        """True if the layer surface is the plane ``z = top_z``."""
        return self.surface is None

    @property
    def section_z(self) -> float:
        """Height to cut a flat layer at: the middle of the layer, mm.

        Curved layers are cut along ``surface.mid`` instead.

        Cutting mid-layer (as other slicers do) makes each layer's outline the
        average of the part's outline over the layer's thickness.
        """
        return self.top_z - self.thickness / 2.0


class LayerField(Protocol):
    """Anything that can lay out the layers for a part of a given height."""

    def layers(self, z_top: float) -> list[Layer]:
        """The layers, bottom to top, for solids spanning z = 0 to ``z_top``, mm."""
        ...


@dataclass(frozen=True, slots=True)
class PlanarField:
    """Flat layers: L = z.

    Attributes:
        layer_height: Maximum layer thickness above the first layer, mm (> 0).
        first_layer_height: Thickness of the first layer, mm (> 0).

    Example:
        >>> [round(l.top_z, 3) for l in PlanarField(0.2, 0.2).layers(1.0)]
        [0.2, 0.4, 0.6, 0.8, 1.0]
        >>> [round(l.thickness, 4) for l in PlanarField(0.2, 0.2).layers(0.9)]
        [0.2, 0.175, 0.175, 0.175, 0.175]
    """

    layer_height: float
    first_layer_height: float

    def __post_init__(self) -> None:
        """Refuse non-positive or non-finite heights."""
        for name in ("layer_height", "first_layer_height"):
            value = getattr(self, name)
            if not math.isfinite(value) or value <= 0.0:
                raise ValueError(f"{name} must be a positive number of mm, got {value!r}")

    def layers(self, z_top: float) -> list[Layer]:
        """Lay out flat layers from the bed up to ``z_top``.

        Args:
            z_top: Height of the highest solid, mm. Nothing is produced for
                ``z_top <= 0``.

        Returns:
            Layers bottom to top. The first is ``first_layer_height`` thick (or
            ``z_top`` if the part is thinner). Above it, ``n = ceil(rest / h)``
            layers of equal thickness ``rest / n <= h`` end exactly at ``z_top``.

        Invariants:
            ``top_z`` increases strictly; every thickness above the first is
            ``<= layer_height``; the last ``top_z == z_top``; thicknesses sum to
            ``z_top``.
        """
        if not math.isfinite(z_top) or z_top <= TOP_TOLERANCE_MM:
            return []
        first = min(self.first_layer_height, z_top)
        rest = z_top - first
        if rest <= TOP_TOLERANCE_MM:
            # A part (almost) exactly one first layer tall: that layer ends on its top.
            return [Layer(0, z_top, z_top)]
        result = [Layer(0, first, first)]
        count = math.ceil(rest / self.layer_height - TOP_TOLERANCE_MM)
        thickness = rest / count
        for k in range(1, count + 1):
            top = z_top if k == count else first + k * thickness
            result.append(Layer(k, top, thickness))
        return result
