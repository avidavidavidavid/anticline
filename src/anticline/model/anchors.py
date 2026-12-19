"""Anchors: the surfaces the non-planar layer field will follow (S12).

Context:
    PLAN S12 (approach agreed with the owner, 2026-12-05). An **anchor** is either

    - a whole body with ``Role.ANCHOR``: an imported open surface such as
      ``angled_surface`` or ``wave_surface`` (they get that role on import), or a
      body switched to it with the Role dropdown; or
    - **faces of a part** marked with the "Anchor face" tool, such as the roof
      face of the roof test piece. These stay attached to the part
      (``Body.anchor_faces`` for CAD faces, ``Body.anchor_triangles`` for the flat
      region picked on an STL), so they move, rotate and scale with it.

    This module edits those markings and measures anchors for the info card: the
    area and the steepest slope, compared with the toolhead's slope limit (S6) as
    an early taste of the S13 validation. Nothing here changes slicing yet; the
    blended field (S15) is where anchors start shaping layers.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from anticline.model.body import NO_FACE, AnchorBeforeMode, AnchorMode, Body, Role
from anticline.model.placement import face_region


def set_role(body: Body, role: Role) -> Body:
    """The body with another role (Part, Anchor, ...); anchor faces are kept."""
    return dataclasses.replace(body, role=role)


def set_anchor_mode(body: Body, mode: AnchorMode) -> Body:
    """The body with another anchor mode: what its layers do above the anchor (S16)."""
    return dataclasses.replace(body, anchor_mode=mode)


def set_anchor_before_mode(body: Body, mode: AnchorBeforeMode) -> Body:
    """The body with another before-anchor mode: what its layers do below the anchor."""
    return dataclasses.replace(body, anchor_before_mode=mode)


def set_modifier_infill(body: Body, density_pct: float | None, pattern: str | None) -> Body:
    """The body with modifier infill overrides (S19); None keeps the plate's setting."""
    return dataclasses.replace(body, infill_density_pct=density_pct, infill_pattern=pattern)


def set_modifier_walls(body: Body, wall_loops: int | None) -> Body:
    """The body with a modifier wall count (S19); None keeps the plate's setting."""
    return dataclasses.replace(body, wall_loops=wall_loops)


def toggle_anchor_face(body: Body, triangle: int) -> Body:
    """Mark the face under ``triangle`` as an anchor, or unmark it if it already is.

    Args:
        body: The body that was clicked.
        triangle: Index of the clicked triangle (from viewport picking).

    Returns:
        The body with the face added to or removed from its anchors: the whole
        B-rep face when the mesh has face ids (STEP), otherwise the flat region
        around the triangle (STL, as Lay flat picks it).

    Raises:
        IndexError: If ``triangle`` is out of range.
    """
    face_id = int(body.face_ids[triangle]) if 0 <= triangle < len(body.face_ids) else NO_FACE
    if not 0 <= triangle < len(body.mesh.faces):
        raise IndexError(f"triangle {triangle} is out of range")
    if face_id != NO_FACE:
        faces = set(body.anchor_faces)
        faces.symmetric_difference_update({face_id})
        return dataclasses.replace(body, anchor_faces=frozenset(faces))
    region = {int(i) for i in np.flatnonzero(face_region(body, triangle))}
    current = set(body.anchor_triangles)
    updated = current - region if region <= current else current | region
    return dataclasses.replace(body, anchor_triangles=frozenset(updated))


@dataclass(frozen=True, slots=True)
class AnchorStats:
    """What an anchor looks like, for the info card.

    Attributes:
        area_mm2: Anchor area as placed, mm².
        max_slope_deg: Steepest anchor triangle against the bed plane, degrees.
        steep_area_mm2: Area steeper than the slope limit, mm² (0 if none).
        limit_deg: The slope limit compared against, degrees (None if unknown).
    """

    area_mm2: float
    max_slope_deg: float
    steep_area_mm2: float
    limit_deg: float | None


def triangle_slopes(body: Body) -> NDArray[np.float64]:
    """Slope of every triangle as placed, degrees (m,): 0 flat, 90 vertical, up to 180.

    Context:
        S13 (owner, 2026-12-05): an anchor that folds back over itself (an
        overhang) can't be printed on a 3-axis machine, so it must **fail the
        angle check** rather than be a separate kind of error. Slopes are
        therefore *signed* by the side the surface faces: a triangle facing the
        surface's "up" side has slope arccos(n_z) in 0..90°; one facing the other
        way (a fold) gets more than 90°, which no slope limit allows.

        Which side is "up": for a body with ``Role.ANCHOR`` (an open imported
        surface, whose normals may point either way), the side most of its area
        faces (area-weighted sign of n_z); for anchor faces of a solid part, the
        outward normal (a top face faces up). Zero-area triangles get NaN.

    Returns:
        float64 (m,), degrees.
    """
    v = body.world_vertices()
    tri = v[body.mesh.faces]
    normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    double_area = np.linalg.norm(normals, axis=1)
    nz = np.divide(
        normals[:, 2], double_area, out=np.full(len(tri), np.nan), where=double_area > 1e-12
    )
    if body.role is Role.ANCHOR:
        flip = -1.0 if float(np.nansum(normals[:, 2])) < 0.0 else 1.0
        nz = nz * flip
    slopes: NDArray[np.float64] = np.degrees(np.arccos(np.clip(nz, -1.0, 1.0)))
    return slopes


def steep_anchor_mask(body: Body, limit_deg: float | None) -> NDArray[np.bool_]:
    """Per triangle (m,): True where an anchor is steeper than ``limit_deg`` or folds.

    With no measured limit, only folds (over 90°) are marked. Drawn in salmon.
    """
    anchors = body.anchor_mask()
    if not anchors.any():
        return anchors
    slopes = triangle_slopes(body)
    limit = 90.0 if limit_deg is None else limit_deg
    bad: NDArray[np.bool_] = anchors & (slopes > limit)
    return bad


def anchor_stats(body: Body, limit_deg: float | None) -> AnchorStats | None:
    """Area and slope of the body's anchor triangles as placed, or None if it has none.

    Args:
        body: The body.
        limit_deg: The toolhead slope limit (``ClearanceCone.max_layer_slope_deg``),
            or None when the relief angle isn't measured.

    Algorithm:
        Signed triangle slopes (``triangle_slopes``): folds count as steeper than
        90°. Degenerate (zero-area) triangles are ignored.
    """
    mask = body.anchor_mask()
    if not mask.any():
        return None
    v = body.world_vertices()
    tri = v[body.mesh.faces[mask]]
    double_area = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
    slopes = triangle_slopes(body)[mask]
    keep = (double_area > 1e-12) & np.isfinite(slopes)
    if not keep.any():
        return AnchorStats(0.0, 0.0, 0.0, limit_deg)
    area = double_area[keep] / 2.0
    slope = slopes[keep]
    limit = 90.0 if limit_deg is None else limit_deg
    steep = float(area[slope > limit].sum())
    return AnchorStats(float(area.sum()), float(slope.max()), steep, limit_deg)


def anchor_card_lines(stats: AnchorStats) -> list[str]:
    """Info-card lines for an anchor (plain text; the viewport font is limited)."""
    folds = stats.max_slope_deg > 90.0
    steepest = "folds back (overhang)" if folds else f"steepest {stats.max_slope_deg:.1f} deg"
    lines = [f"Anchor: {stats.area_mm2:,.1f} mm2, {steepest}"]
    if stats.steep_area_mm2 > 0:
        share = 100.0 * stats.steep_area_mm2 / max(stats.area_mm2, 1e-12)
        limit = "90 deg (folds)" if stats.limit_deg is None else f"{stats.limit_deg:g} deg limit"
        lines.append(f"Too steep: {share:.0f}% over the {limit} (salmon)")
    elif stats.limit_deg is None:
        lines.append("Toolhead slope limit not measured")
    else:
        lines.append(f"Within the {stats.limit_deg:g} deg slope limit")
    return lines
