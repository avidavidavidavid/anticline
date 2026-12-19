"""Which parts of a free anchor surface lie inside a printable part (S13).

Context:
    PLAN S13 "clip anchors to bodies". Owner decisions (2026-12-05, revised the
    same day):

    - Surface **hanging out past a part is fine**: the layer field only reads the
      anchor over the part, so extra surface does no harm and is not reported.
    - A part **hanging out past its anchor is an error**: where the anchor passes
      through a part, it must cover the part's whole outline at those heights,
      because the per-column field needs a target height in every column
      (partial anchors are post-MVP, PLAN §2.3). ``anchor_spans`` checks this,
      for free anchors and for anchor faces of a part alike.
    - An anchor inside no part is warned about and ignored.

    "Inside" is tested per anchor triangle at its centroid: the point must be
    within the part's height range and inside the part's footprint (its outline
    projected onto the bed). That matches how the field will use anchors: as a
    height T(x, y) over the part's footprint (S15/S16).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

import manifold3d  # type: ignore[import-not-found]  # untyped; see slicing.geometry
import numpy as np
from numpy.typing import NDArray

from anticline.model.body import Body, Role
from anticline.slicing.geometry import GeometryError, Region, Solid

SPAN_TOLERANCE_SHARE: Final = 0.005
"""Uncovered share of a part's outline still accepted (tessellation), 0..1."""
SPAN_TOLERANCE_MM2: Final = 0.05
"""Uncovered area always accepted, mm² (tiny gaps between CAD triangles)."""
SPAN_SECTIONS: Final = 5
"""Cross-sections of the part sampled across the anchor's height range."""
SECTION_OFFSET_MM: Final = 0.01
"""Sections are taken this far inside the part's and the anchor's heights."""
SAMPLE_SPACING_MM: Final = 1.0
"""Spacing of the coverage sample points on an anchor triangle, mm."""
MAX_SPLITS: Final = 64
"""Most splits per triangle edge (64² = 4096 samples on a very large triangle)."""


@dataclass(frozen=True, slots=True)
class AnchorCoverage:
    """How much of a free anchor lies inside parts.

    Attributes:
        inside: Per anchor triangle (m,): True if its centroid is inside a part.
        inside_area_mm2: Area inside parts, mm².
        total_area_mm2: Whole anchor area, mm².
        part_ids: Ids of the parts it passes through, in plate order.
    """

    inside: NDArray[np.bool_]
    inside_area_mm2: float
    total_area_mm2: float
    part_ids: tuple[str, ...]

    @property
    def share(self) -> float:
        """Fraction of the area inside parts, 0..1."""
        return self.inside_area_mm2 / self.total_area_mm2 if self.total_area_mm2 > 0 else 0.0


def anchor_coverage(anchor: Body, parts: Sequence[Body]) -> AnchorCoverage:
    """Find where a free anchor surface lies inside the given parts.

    Args:
        anchor: The anchor body (placed).
        parts: Printable parts (placed); bodies that aren't closed solids are skipped.

    Returns:
        Per-triangle inside flags (True if any of the triangle is inside a part)
        and the inside area.

    Algorithm:
        Each triangle is covered by an even grid of sample points about
        ``SAMPLE_SPACING_MM`` apart (the centroids of its n² equal sub-triangles),
        each standing for an equal share of its area; CAD surfaces often have a
        few large triangles, so one point per triangle would be far too coarse.
        For each part, a sample is inside if its XY is inside the part's footprint
        (the solid's projection onto the bed, even-odd rule) and its Z is within
        the part's height range.
    """
    tri = anchor.world_vertices()[anchor.mesh.faces]
    areas = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1) / 2
    samples, owner, weight = _area_samples(tri, areas)
    sample_inside = np.zeros(len(samples), dtype=bool)
    touched: list[str] = []
    for part in parts:
        try:
            solid = Solid.from_bodies([part])
        except GeometryError:
            continue
        lo, hi = solid.bounds()
        in_height = (samples[:, 2] >= lo[2]) & (samples[:, 2] <= hi[2])
        if not in_height.any():
            continue
        footprint = Region(solid.manifold.project())
        hits = in_height.copy()
        hits[in_height] = points_in_region(samples[in_height, :2], footprint)
        if hits.any():
            sample_inside |= hits
            touched.append(part.id)
    inside = np.zeros(len(tri), dtype=bool)
    inside[owner[sample_inside]] = True
    inside_area = float(weight[sample_inside].sum())
    return AnchorCoverage(inside, inside_area, float(areas.sum()), tuple(touched))


def _area_samples(
    tri: NDArray[np.float64], areas: NDArray[np.float64]
) -> tuple[NDArray[np.float64], NDArray[np.intp], NDArray[np.float64]]:
    """Equal-area sample points on triangles (k, 3, 3), mm.

    Returns:
        ``(points (s, 3), owning triangle (s,), area per point (s,))``: for a
        triangle split n×n into n² equal sub-triangles, the sub-triangle centroids,
        with n from the longest edge / ``SAMPLE_SPACING_MM`` (1..``MAX_SPLITS``).
    """
    edges = np.stack([tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 1], tri[:, 0] - tri[:, 2]], axis=1)
    longest = np.linalg.norm(edges, axis=2).max(axis=1)
    splits = np.clip(np.ceil(longest / SAMPLE_SPACING_MM), 1, MAX_SPLITS).astype(np.intp)
    points: list[NDArray[np.float64]] = []
    owners: list[NDArray[np.intp]] = []
    weights: list[NDArray[np.float64]] = []
    for n in np.unique(splits):
        chosen = np.flatnonzero(splits == n)
        bary = _sub_centroids(int(n))  # (n², 3) barycentric weights
        pts = np.einsum("sb,tbc->tsc", bary, tri[chosen]).reshape(-1, 3)
        points.append(pts)
        owners.append(np.repeat(chosen, len(bary)))
        weights.append(np.repeat(areas[chosen] / len(bary), len(bary)))
    return np.vstack(points), np.concatenate(owners), np.concatenate(weights)


def _sub_centroids(n: int) -> NDArray[np.float64]:
    """Barycentric centroids of the n² sub-triangles of an n-way split (n², 3)."""
    rows = []
    for i in range(n):
        for j in range(n - i):
            rows.append(((i + 1 / 3) / n, (j + 1 / 3) / n))  # upward sub-triangles
            if i + j < n - 1:
                rows.append(((i + 2 / 3) / n, (j + 2 / 3) / n))  # downward ones
    uv = np.array(rows, dtype=np.float64)
    return np.column_stack([1.0 - uv[:, 0] - uv[:, 1], uv[:, 0], uv[:, 1]])


def points_in_region(points: NDArray[np.float64], region: Region) -> NDArray[np.bool_]:
    """Even-odd point-in-region test for points (k, 2), mm; vectorized over edges.

    Complexity:
        O(k × edges) memory and time.
    """
    inside = np.zeros(len(points), dtype=bool)
    if len(points) == 0:
        return inside
    for polygon in region.polygons():
        a = polygon
        b = np.roll(polygon, -1, axis=0)
        x, y = points[:, 0:1], points[:, 1:2]
        crosses = (a[None, :, 1] > y) != (b[None, :, 1] > y)
        with np.errstate(divide="ignore", invalid="ignore"):
            x_at = a[None, :, 0] + (y - a[None, :, 1]) * (b[None, :, 0] - a[None, :, 0]) / (
                b[None, :, 1] - a[None, :, 1]
            )
        flips = crosses & (x < x_at)
        inside ^= (flips.sum(axis=1) % 2).astype(bool)
    return inside


def coverage_card_line(coverage: AnchorCoverage) -> str | None:
    """The info-card line for a free anchor inside no part, or None if it is in one.

    Extra surface outside parts is fine (owner, 2026-12-05), so it isn't reported;
    whether the anchor covers each part it passes through is ``anchor_spans``.
    """
    if not coverage.part_ids:
        return "Warning: not inside any part; ignored when slicing"
    return None


@dataclass(frozen=True, slots=True)
class AnchorSpan:
    """Whether an anchor covers one part's outline where it passes through it.

    Attributes:
        part_id: The part's id.
        part_name: The part's name, for messages.
        required_area_mm2: The part's outline at the anchor's heights, mm².
        uncovered_area_mm2: How much of that the anchor doesn't cover, mm².
    """

    part_id: str
    part_name: str
    required_area_mm2: float
    uncovered_area_mm2: float

    @property
    def uncovered_share(self) -> float:
        """Uncovered fraction of the required outline, 0..1."""
        if self.required_area_mm2 <= 0:
            return 0.0
        return self.uncovered_area_mm2 / self.required_area_mm2

    @property
    def ok(self) -> bool:
        """True if the gap is within tessellation tolerance."""
        allowed = max(SPAN_TOLERANCE_MM2, SPAN_TOLERANCE_SHARE * self.required_area_mm2)
        return self.uncovered_area_mm2 <= allowed


def anchor_outline(anchor: Body) -> Region:
    """The anchor's triangles projected onto the bed, unioned (XY outline).

    Triangles seen edge-on from above (vertical) add nothing and are skipped.
    """
    tri = anchor.world_vertices()[anchor.mesh.faces[anchor.anchor_mask()]][:, :, :2]
    signed = (tri[:, 1, 0] - tri[:, 0, 0]) * (tri[:, 2, 1] - tri[:, 0, 1]) - (
        tri[:, 2, 0] - tri[:, 0, 0]
    ) * (tri[:, 1, 1] - tri[:, 0, 1])
    keep = np.abs(signed) > 1e-12
    oriented = np.where((signed[keep] < 0)[:, None, None], tri[keep][:, ::-1], tri[keep])
    if len(oriented) == 0:
        return Region.empty()
    # Counter-clockwise triangles unioned with the Positive fill rule.
    return Region(manifold3d.CrossSection(list(oriented), manifold3d.FillRule.Positive))


def anchor_spans(anchor: Body, parts: Sequence[Body]) -> list[AnchorSpan]:
    """Check that the anchor covers every part it passes through (see module doc).

    Args:
        anchor: A free anchor (``Role.ANCHOR``) or a part carrying anchor faces.
        parts: The parts to check against. For a part with anchor faces, pass the
            part itself.

    Returns:
        One ``AnchorSpan`` per part the anchor passes through (or carries it).

    Algorithm:
        The required outline is the union of the part's cross-sections at
        ``SPAN_SECTIONS`` heights across the anchor's height range, clipped to
        the part's own height (a hair below the anchor for a flat one, so a
        face lying exactly on a section boundary reads the part beneath it).
        Uncovered = required minus ``anchor_outline``.
    """
    mask = anchor.anchor_mask()
    if not mask.any():
        return []
    z = anchor.world_vertices()[anchor.mesh.faces[mask]][:, :, 2]
    z_lo, z_hi = float(z.min()), float(z.max())
    outline = anchor_outline(anchor)
    own = anchor.role is not Role.ANCHOR
    touched = set(anchor_coverage(anchor, parts).part_ids) if not own else set()
    spans: list[AnchorSpan] = []
    for part in parts:
        if not own and part.id not in touched:
            continue
        try:
            solid = Solid.from_bodies([part])
        except GeometryError:
            continue
        lo, hi = solid.bounds()
        bottom = max(z_lo - SECTION_OFFSET_MM, float(lo[2]) + SECTION_OFFSET_MM)
        top = min(z_hi - SECTION_OFFSET_MM, float(hi[2]) - SECTION_OFFSET_MM)
        heights = np.linspace(bottom, max(bottom, top), SPAN_SECTIONS)
        required = Region.empty()
        for height in heights:
            required = Region(required.cross_section + solid.section(float(height)).cross_section)
        missing = Region(required.cross_section - outline.cross_section)
        spans.append(AnchorSpan(part.id, part.name, required.area, missing.area))
    return spans


def span_card_lines(spans: Sequence[AnchorSpan]) -> list[str]:
    """Info-card lines for the span check: parts the anchor only partly covers (plain text).

    Since ADR-0011 this is a note, not an error: the slicer continues the anchor
    across the rest of the part (``slicing.extension``).
    """
    return [
        f"Note: extended across {100 * s.uncovered_share:.0f}% of {s.part_name} "
        "(the anchor doesn't cover it all)"
        for s in spans
        if not s.ok
    ]
