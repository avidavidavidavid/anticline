"""Placement operations: drop, centre, move, rotate, scale and lay flat.

Context:
    Pure functions from a ``Body`` to a new ``Body`` (S5). The panel's placement
    fields, the plate toolbar and the on-canvas handles all call these, so the rules
    live in one place:

    - rotating or scaling keeps the body's footprint centre and, by default, keeps it
      resting on the plate (``keep_on_plate``), like Bambu Studio;
    - **lay flat** turns the clicked face to point straight down and drops the body.
      With a CAD face (``face_ids``) the whole B-rep face defines the normal; without
      one (STL) the coplanar region around the clicked triangle does (owner: agreed).

Invariants:
    Every function returns a new body; the input is unchanged.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Final

import numpy as np
from numpy.typing import NDArray

from anticline.model.body import NO_FACE, Body
from anticline.model.transform import Transform

COPLANAR_ANGLE_DEG: Final = 1.0
"""Triangles within this angle of the clicked one count as the same flat face (STL)."""
COPLANAR_DIST_MM: Final = 0.01
"""...and within this distance of its plane."""


def drop_to_plate(body: Body) -> Body:
    """Move the body vertically so its lowest point sits at z = 0."""
    lo, _hi = body.world_bounds()
    return body.with_transform(body.transform.translated((0.0, 0.0, -float(lo[2]))))


def footprint_centre(body: Body) -> tuple[float, float]:
    """(x, y) mm of the centre of the placed body's bounding box."""
    lo, hi = body.world_bounds()
    return float((lo[0] + hi[0]) / 2), float((lo[1] + hi[1]) / 2)


def centre_at(body: Body, x_mm: float, y_mm: float) -> Body:
    """Move the body so its footprint centre is at (x, y); height unchanged."""
    cx, cy = footprint_centre(body)
    return body.with_transform(body.transform.translated((x_mm - cx, y_mm - cy, 0.0)))


def _settle(body: Body, centre: tuple[float, float], keep_on_plate: bool) -> Body:
    moved = centre_at(body, *centre)
    return drop_to_plate(moved) if keep_on_plate else moved


def set_rotation(body: Body, rotation_deg: Sequence[float], *, keep_on_plate: bool = True) -> Body:
    """Set absolute (Rx, Ry, Rz) degrees, keeping the footprint centre.

    Args:
        body: The body.
        rotation_deg: New angles, ADR-0004 order (fixed bed axes, X then Y then Z).
        keep_on_plate: Drop to z = 0 afterwards.
    """
    centre = footprint_centre(body)
    return _settle(
        body.with_transform(body.transform.with_rotation_deg(rotation_deg)), centre, keep_on_plate
    )


def set_scale(body: Body, scale: Sequence[float], *, keep_on_plate: bool = True) -> Body:
    """Set absolute scale factors (own frame), keeping the footprint centre.

    Raises:
        ValueError: If a factor is not strictly positive.
    """
    centre = footprint_centre(body)
    return _settle(body.with_transform(body.transform.with_scale(scale)), centre, keep_on_plate)


def set_position(body: Body, x_mm: float, y_mm: float, z_mm: float | None = None) -> Body:
    """Move the footprint centre to (x, y); with ``z_mm``, lift the lowest point to it."""
    moved = centre_at(body, x_mm, y_mm)
    if z_mm is None:
        return moved
    lo, _hi = moved.world_bounds()
    return moved.with_transform(moved.transform.translated((0.0, 0.0, z_mm - float(lo[2]))))


def _triangle_normals(
    vertices: NDArray[np.float64], faces: NDArray[np.int32]
) -> NDArray[np.float64]:
    """Area-weighted (unnormalized) normals, float64 (m, 3): half the cross product."""
    tri = vertices[faces]
    n: NDArray[np.float64] = 0.5 * np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    return n


def face_region(body: Body, triangle: int) -> NDArray[np.bool_]:
    """Triangles that belong to the same flat face as ``triangle``.

    Args:
        body: The body.
        triangle: Index of the clicked triangle.

    Returns:
        bool (m,): the whole B-rep face when ``face_ids`` has one, otherwise every
        triangle coplanar with the clicked one (``COPLANAR_ANGLE_DEG``,
        ``COPLANAR_DIST_MM``).

    Raises:
        IndexError: If ``triangle`` is out of range.

    Complexity:
        O(m), vectorized.
    """
    faces = body.mesh.faces
    if not 0 <= triangle < len(faces):
        raise IndexError(f"triangle {triangle} is out of range (0..{len(faces) - 1})")
    face_id = int(body.face_ids[triangle])
    if face_id != NO_FACE:
        mask: NDArray[np.bool_] = body.face_ids == face_id
        return mask
    v = body.mesh.vertices
    n = _triangle_normals(v, faces)
    length = np.linalg.norm(n, axis=1)
    unit = np.divide(n, length[:, None], out=np.zeros_like(n), where=length[:, None] > 0)
    ref = unit[triangle]
    origin = v[faces[triangle, 0]]
    same_dir = unit @ ref >= math.cos(math.radians(COPLANAR_ANGLE_DEG))
    on_plane = np.abs((v[faces[:, 0]] - origin) @ ref) <= COPLANAR_DIST_MM
    region: NDArray[np.bool_] = same_dir & on_plane
    return region


def face_normal_world(body: Body, triangle: int) -> NDArray[np.float64]:
    """Outward unit normal (bed frame) of the flat face containing ``triangle``.

    Returns:
        float64 (3,); area-weighted over the face region, then placed with the
        body's transform (normals use the inverse-transpose of the linear part).

    Raises:
        IndexError: If ``triangle`` is out of range.
        ValueError: If the face has no area.
    """
    mask = face_region(body, triangle)
    local = _triangle_normals(body.mesh.vertices, body.mesh.faces[mask]).sum(axis=0)
    linear = body.transform.matrix[:3, :3]
    world = np.linalg.inv(linear).T @ local
    length = float(np.linalg.norm(world))
    if length == 0.0:
        raise ValueError("the picked face has no area")
    result: NDArray[np.float64] = world / length
    return result


def rotation_between(a: NDArray[np.float64], b: NDArray[np.float64]) -> NDArray[np.float64]:
    """The smallest rotation taking unit vector ``a`` onto unit vector ``b`` (3x3).

    Algorithm:
        Axis-angle: axis ``a × b``, angle ``atan2(|a × b|, a · b)``, then Rodrigues'
        rotation formula. Stable at every angle, including nearly equal and nearly
        opposite vectors; for exactly opposite vectors the axis is any perpendicular.
    """
    cross = np.cross(a, b)
    sin = float(np.linalg.norm(cross))
    cos = float(np.dot(a, b))
    angle = math.atan2(sin, cos)
    if sin > 1e-15:
        axis = cross / sin
    elif cos > 0.0:
        return np.eye(3)
    else:
        helper = np.array([1.0, 0.0, 0.0]) if abs(a[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
        axis = np.cross(a, helper)
        axis /= np.linalg.norm(axis)
    k = np.array(
        [[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]], dtype=np.float64
    )
    r: NDArray[np.float64] = np.eye(3) + math.sin(angle) * k + (1.0 - math.cos(angle)) * (k @ k)
    return r


def lay_flat(body: Body, triangle: int) -> Body:
    """Rotate so the face containing ``triangle`` points straight down, then drop.

    Args:
        body: The body.
        triangle: Index of the clicked triangle (``Body.mesh.faces`` order).

    Returns:
        The body resting on that face at z = 0, footprint centre unchanged.

    Raises:
        IndexError: If ``triangle`` is out of range.
        ValueError: If the face has no area.

    Invariants:
        ``face_normal_world(result, triangle) ≈ (0, 0, -1)``.
    """
    centre = footprint_centre(body)
    align = rotation_between(face_normal_world(body, triangle), np.array([0.0, 0.0, -1.0]))
    m = np.array(body.transform.matrix)
    m[:3, :3] = align @ m[:3, :3]
    m[:3, 3] = align @ m[:3, 3]
    return _settle(body.with_transform(Transform(m)), centre, keep_on_plate=True)


def place_group(bodies: Sequence[Body], x_mm: float, y_mm: float) -> list[Body]:
    """Move bodies together so their joint footprint centre is at (x, y) on the plate.

    Context:
        Bodies imported from one file keep their relative positions (an assembly stays
        assembled); the group is centred and its lowest point rests at z = 0.

    Returns:
        The moved bodies, in order (empty input gives an empty list).
    """
    if not bodies:
        return []
    lows, highs = zip(*(b.world_bounds() for b in bodies), strict=True)
    lo = np.min(np.stack(lows), axis=0)
    hi = np.max(np.stack(highs), axis=0)
    delta = (x_mm - (lo[0] + hi[0]) / 2, y_mm - (lo[1] + hi[1]) / 2, -lo[2])
    return [b.with_transform(b.transform.translated(delta)) for b in bodies]
