"""Unsupported area between two layer footprints (shared by waves and supports).

Context:
    Both wave overhangs (``slicing.waves``, ADR-0014) and supports
    (``slicing.supports``) need the same question answered for each layer: which
    part of this footprint is not reachable from the material below it? On a
    height-function layer that is a plain 2D boolean test, and the answer depends
    only on the two footprints and the lateral reach allowed.

Invariants:
    The result is a subset of ``outline`` and is empty when ``outline`` sits on,
    or inside, the layer below.
"""

from __future__ import annotations

from anticline.slicing.geometry import Region


def detect_overhang(outline: Region, below: Region, reach_mm: float) -> Region:
    """Area of ``outline`` not supported by ``below`` within ``reach_mm``.

    Args:
        outline: The current layer's footprint, mm.
        below: The footprint of the layer under it, mm.
        reach_mm: How far a bead may bridge sideways and still be supported, mm
            (the layer thickness for the usual 45° rule).

    Returns:
        ``outline - offset(below, reach_mm)``. Empty when the layer sits on, or
        inside, the one below.
    """
    if outline.is_empty or below.is_empty:
        return outline
    supported = below.offset(reach_mm, round_joins=True)
    return Region(outline.cross_section - supported.cross_section)
