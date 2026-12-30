"""The axis a part spins about, found from a cylindrical face.

Context:
    Balancing parts that spin (owner, 2026-12-30): click a bore or a shaft, and its center
    line is the axis. The fit uses the triangles, so it works the same for
    STEP and STL. Tessellation puts every corner on the true surface, so the fitted axis
    is as exact as the file.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final

import numpy as np
from numpy.typing import NDArray

from anticline.model.anchors import TriangleAdjacency, triangle_adjacency, world_unit_normals
from anticline.model.body import NO_FACE, Body
from anticline.model.placement import face_region
from anticline.model.transform import Transform

CAD_TOLERANCE_MM: Final = 5e-4
"""Most a corner of a CAD face may lie off the cylinder, mm. Those corners are exact, so
this tells a true arc from a curve that only comes close, such as a letter's."""
MESH_TOLERANCE_MM: Final = 0.01
"""The same for a mesh file, plus ``MESH_TOLERANCE_SHARE`` of the radius: its corners are
rounded, and some programs write few digits."""
MESH_TOLERANCE_SHARE: Final = 1e-3
NEIGHBOUR_COS: Final = math.cos(math.radians(31.0))
"""Most two neighbouring facets of an STL cylinder may turn: a circle of 12 facets or more."""
ALONG_SIN: Final = math.sin(math.radians(1.0))
"""Most a facet may lean from the axis, as the sine of the angle."""
MIN_FACETS: Final = 4
"""Fewer differently facing facets fit a circle whatever their shape is."""
MIN_SPREAD_DEG: Final = 30.0
"""Least the facets have to turn in all; a flatter piece says too little about its axis."""
MESH_SPREAD_DEG: Final = 75.0
"""The same for a mesh without B-rep faces, where a short piece of an oval also fits a circle:
most of a quarter turn."""


class AxisError(ValueError):
    """No axis could be found; ``str()`` is a message for the user."""


@dataclass(frozen=True, slots=True, eq=False)
class Axis:
    """A straight line in space.

    Attributes:
        point: A point on it, mm, float64 (3,).
        direction: Unit vector along it, float64 (3,); of the two choices, the one that
            points up (or along +X, then +Y, if it is level).
    """

    point: NDArray[np.float64]
    direction: NDArray[np.float64]

    def offset_of(self, point: NDArray[np.float64]) -> NDArray[np.float64]:
        """From the axis straight across to ``point``, mm, float64 (3,)."""
        across = np.asarray(point, dtype=np.float64) - self.point
        out: NDArray[np.float64] = across - (across @ self.direction) * self.direction
        return out

    def placed(self, placement: Transform) -> Axis:
        """An axis in a part's own frame, as it lies on the bed with that placement."""
        return _through(placement.apply(self._two_points()))

    def seen_from(self, placement: Transform) -> Axis:
        """The opposite: an axis on the bed, in the frame of a part placed like that."""
        points = np.column_stack([self._two_points(), np.ones(2)])
        return _through(np.linalg.solve(placement.matrix, points.T).T[:, :3])

    def _two_points(self) -> NDArray[np.float64]:
        """Two points on the axis, 1 mm apart, float64 (2, 3)."""
        return np.stack([self.point, self.point + self.direction])

    def across(self) -> NDArray[np.float64]:
        """Two unit vectors across the axis and each other, float64 (2, 3).

        The same two for the same axis.
        """
        return np.stack(_plane_axes(self.direction))


def _through(points: NDArray[np.float64]) -> Axis:
    """The axis through two points (2, 3), at the first."""
    along = points[1] - points[0]
    return Axis(points[0], _upward(along / np.linalg.norm(along)))


@dataclass(frozen=True, slots=True, eq=False)
class Cylinder:
    """A cylindrical face.

    Attributes:
        axis: Its center line; ``axis.point`` is halfway along the face.
        radius_mm: Its radius.
        region: Which triangles of the body it is, bool (m,).
        hole: True for a bore, False for a shaft.
        error_mm: Largest distance of a corner from the fitted cylinder.
    """

    axis: Axis
    radius_mm: float
    region: NDArray[np.bool_]
    hole: bool
    error_mm: float


def cylinder_at(body: Body, triangle: int) -> Cylinder:
    """The cylindrical face at a triangle, placed as the body is on the bed.

    Args:
        body: The part that was clicked.
        triangle: Index of the clicked triangle.

    Raises:
        AxisError: If the face there isn't a cylinder.
        IndexError: If ``triangle`` is out of range.

    Algorithm:
        With B-rep faces (STEP), the face is fitted as a whole. Without (STL), the region
        around the triangle grows ring by ring until it fits a cylinder, and then takes in
        every connected triangle that lies on that cylinder. So a bore that runs smoothly
        into a flat side, like a slot's end, is still found.
    """
    if not 0 <= triangle < len(body.mesh.faces):
        raise IndexError(f"triangle {triangle} is out of range")
    corners = body.world_vertices()[body.mesh.faces]
    normals = world_unit_normals(body)
    if int(body.face_ids[triangle]) != NO_FACE:
        region = face_region(body, triangle)
        found = _fit(corners[region], normals[region], cad=True)
    else:
        region, found = _grow(body, triangle, corners, normals)
    if found is None:
        raise AxisError("This face isn't a cylinder. Click a round hole or a shaft.")
    axis, radius, error = found
    outward = np.einsum("ij,ij->i", normals[region], _across(corners[region].mean(axis=1), axis))
    return Cylinder(axis, radius, region, bool(outward.sum() < 0.0), error)


def _across(points: NDArray[np.float64], axis: Axis) -> NDArray[np.float64]:
    """From the axis straight across to each of the points (n, 3)."""
    d = points - axis.point
    out: NDArray[np.float64] = d - (d @ axis.direction)[:, None] * axis.direction
    return out


def _tolerance(radius: float, *, cad: bool) -> float:
    """Most a corner may lie off a cylinder of this radius, mm."""
    return CAD_TOLERANCE_MM if cad else MESH_TOLERANCE_MM + MESH_TOLERANCE_SHARE * radius


def _fit(
    corners: NDArray[np.float64], normals: NDArray[np.float64], *, cad: bool
) -> tuple[Axis, float, float] | None:
    """The cylinder through triangles (n, 3, 3) with unit normals (n, 3), or None.

    Args:
        corners: Their corners, mm.
        normals: Their unit normals; a triangle without area has none and is left out.
        cad: Whether they come from a CAD face, whose corners are exact.

    Returns:
        (axis, radius, largest distance of a corner from it), mm.

    Algorithm:
        The normals of a cylinder all lie in the plane across its axis, so the axis is the
        direction they vary least in: the eigenvector of ``sum(n n^T)`` with the smallest
        eigenvalue. Seen along it the corners lie on a circle, fitted by linear least
        squares (Kåsa's method, exact for points on a circle).
    """
    good = np.isfinite(normals).all(axis=1) & (np.linalg.norm(normals, axis=1) > 0.5)
    corners, normals = corners[good], normals[good]
    if len(normals) < MIN_FACETS:
        return None
    direction = _upward(_least_varying(normals))
    if np.abs(normals @ direction).max() > ALONG_SIN:
        return None  # a cone, a dome or a flat face with an edge
    if _spread_deg(normals, direction) < MIN_SPREAD_DEG:
        return None
    u, v = _plane_axes(direction)
    points = corners.reshape(-1, 3)
    middle = points.mean(axis=0)
    x, y = (points - middle) @ u, (points - middle) @ v
    system = np.column_stack([x, y, np.ones(len(x))])
    solution, _residual, rank, _s = np.linalg.lstsq(system, x**2 + y**2, rcond=None)
    if rank < 3:
        return None
    a, b = solution[0] / 2.0, solution[1] / 2.0
    radius = math.sqrt(max(solution[2] + a**2 + b**2, 0.0))
    error = float(np.abs(np.hypot(x - a, y - b) - radius).max())
    if radius <= 0.0 or error > _tolerance(radius, cad=cad):
        return None
    along = (points - middle) @ direction
    center = middle + a * u + b * v + (along.min() + along.max()) / 2.0 * direction
    return Axis(center, direction), radius, error


def _least_varying(normals: NDArray[np.float64]) -> NDArray[np.float64]:
    """The unit direction that (n, 3) normals point along least: a cylinder's axis."""
    _values, vectors = np.linalg.eigh(normals.T @ normals)
    out: NDArray[np.float64] = vectors[:, 0]
    return out


def _plane_axes(
    direction: NDArray[np.float64],
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """Two unit vectors at right angles to ``direction`` and to each other."""
    helper = np.eye(3)[int(np.argmin(np.abs(direction)))]
    u = np.cross(direction, helper)
    u /= np.linalg.norm(u)
    return u, np.cross(direction, u)


def _spread_deg(normals: NDArray[np.float64], direction: NDArray[np.float64]) -> float:
    """How far round facets with these normals go about ``direction``, degrees.

    0 if they face fewer than ``MIN_FACETS`` ways, since three points are on some circle
    whatever they belong to.
    """
    u, v = _plane_axes(direction)
    facing = np.degrees(np.arctan2(normals @ v, normals @ u))
    ways = np.unique(np.round(facing, 1))
    if len(ways) < MIN_FACETS:
        return 0.0
    gaps = np.diff(np.append(ways, ways[0] + 360.0))
    return float(360.0 - gaps.max())


def _upward(direction: NDArray[np.float64]) -> NDArray[np.float64]:
    """The unit vector or its opposite: up, or along +X, then +Y, if it is level."""
    unit: NDArray[np.float64] = direction / np.linalg.norm(direction)
    for part in (unit[2], unit[0], unit[1]):
        if abs(part) > 1e-9:
            return unit if part > 0.0 else -unit
    return unit


def _grow(
    body: Body,
    triangle: int,
    corners: NDArray[np.float64],
    normals: NDArray[np.float64],
) -> tuple[NDArray[np.bool_], tuple[Axis, float, float] | None]:
    """The cylinder around a triangle of a mesh without B-rep faces (see ``cylinder_at``).

    Algorithm:
        1. Directions to try for the axis: the clicked triangle's own edges, since CAD
           programs cut a cylinder into strips along its axis; then, for other meshes, the
           direction the normals around the triangle vary least in.
        2. For each, grow over triangles that run along that direction, to both sides or
           to one only (next to a slot's flat side only one side is round), until they
           turn far enough to fit a circle.
        3. Take in every connected triangle on that cylinder. The largest one wins.
    """
    adjacency = triangle_adjacency(body.mesh.faces)
    nothing = np.zeros(len(corners), dtype=bool)
    edges = corners[triangle] - np.roll(corners[triangle], 1, axis=0)
    lengths = np.linalg.norm(edges, axis=1)
    directions = [e / n for e, n in zip(edges, lengths, strict=True) if n > 0.0]
    around = _start(adjacency, triangle, normals, np.ones(len(corners), dtype=bool))
    if around is not None:
        directions.append(_least_varying(normals[around]))
    best, best_spread, best_fit = nothing, MESH_SPREAD_DEG, None
    for direction in directions:
        along = np.abs(normals @ direction) <= ALONG_SIN
        if not along[triangle]:
            continue
        side = np.cross(direction, normals[triangle])
        turned = np.degrees(np.arctan2(normals @ side, normals @ normals[triangle]))
        for allowed in (along, along & (turned > -0.1), along & (turned < 0.1)):
            start = _start(adjacency, triangle, normals, allowed)
            found = _fit(corners[start], normals[start], cad=False) if start is not None else None
            if found is None:
                continue
            axis, radius, _error = found
            distance = np.linalg.norm(_across(corners.reshape(-1, 3), axis), axis=1)
            on = np.abs(distance.reshape(-1, 3) - radius).max(axis=1) <= _tolerance(
                radius, cad=False
            )
            on &= np.abs(normals @ axis.direction) <= ALONG_SIN
            whole = nothing.copy()
            whole[triangle] = True
            ring = np.array([triangle])
            while len(ring):
                ring = _next_ring(adjacency, ring, whole, normals, on)
                whole[ring] = True
            fit = _fit(corners[whole], normals[whole], cad=False)
            spread = _spread_deg(normals[whole], axis.direction)
            if fit is not None and spread > best_spread:
                best, best_spread, best_fit = whole, spread, fit
        if best_fit is not None:
            break
    return best, best_fit


def _start(
    adjacency: TriangleAdjacency,
    triangle: int,
    normals: NDArray[np.float64],
    allowed: NDArray[np.bool_],
) -> NDArray[np.intp] | None:
    """The triangles around one, ring by ring, until they turn enough to fit a circle.

    Returns:
        Their indices, or None if the allowed triangles run out before that.
    """
    region = np.zeros(len(normals), dtype=bool)
    region[triangle] = True
    ring = np.array([triangle])
    seed = normals[triangle]
    turned = 1.0
    enough = math.cos(math.radians(MIN_SPREAD_DEG))
    while turned > enough or _ways(normals[region]) < MIN_FACETS:
        ring = _next_ring(adjacency, ring, region, normals, allowed)
        if not len(ring):
            return None
        region[ring] = True
        turned = min(turned, float((normals[ring] @ seed).min()))
    return np.flatnonzero(region)


def _ways(normals: NDArray[np.float64]) -> int:
    """How many different ways unit normals (n, 3) point, to about 0.1 degrees."""
    return len(np.unique(np.round(normals, 3), axis=0))


def _next_ring(
    adjacency: TriangleAdjacency,
    ring: NDArray[np.intp],
    region: NDArray[np.bool_],
    normals: NDArray[np.float64],
    allowed: NDArray[np.bool_],
) -> NDArray[np.intp]:
    """Allowed triangles next to ``ring``, not in ``region`` yet, across gently turning edges.

    Args:
        adjacency: Which triangles share an edge.
        ring: The triangles added last.
        region: Everything already in, bool (m,).
        normals: Unit normals (m, 3).
        allowed: Which triangles may be taken in, bool (m,).
    """
    counts = adjacency.indptr[ring + 1] - adjacency.indptr[ring]
    source = np.repeat(ring, counts)
    # Position of every neighbour in ``indices``: each triangle's range, end to end.
    before = np.repeat(np.cumsum(counts) - counts, counts)
    beside = adjacency.indices[adjacency.indptr[source] + np.arange(len(source)) - before]
    gentle = np.einsum("ij,ij->i", normals[source], normals[beside]) >= NEIGHBOUR_COS
    out: NDArray[np.intp] = np.unique(beside[gentle & allowed[beside] & ~region[beside]])
    return out
