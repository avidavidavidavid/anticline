"""Typed adapter over ``manifold3d``: solids, planar sections and 2D offsets.

Context:
    ``manifold3d`` (vetted dependency; Clipper2 inside) does the robust geometry for
    planar slicing: it turns closed meshes into a watertight solid, cuts it with a
    plane, and offsets the resulting outlines (for walls). It is untyped, so this
    module wraps it once (docs/conventions/code.md) and the rest of the slicer only
    sees ``Solid``, ``Region`` and numpy arrays.

    Coordinates are machine/world mm (ADR-0004). ``manifold3d`` stores vertices as
    float32, which is about 1e-5 mm at bed scale: far below a printer's resolution.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Final

# No stubs ship with this compiled module; this file is its typed adapter (code.md).
import manifold3d  # type: ignore[import-not-found]
import numpy as np

# scipy ships without type stubs; only sparse graph components are used here.
import scipy.sparse  # type: ignore[import-untyped]
import scipy.sparse.csgraph  # type: ignore[import-untyped]
from numpy.typing import NDArray

from anticline.model.body import Body
from anticline.model.transform import BedMove

MERGE_DECIMALS: Final = 5
"""Vertices equal after rounding to this many decimals (1e-5 mm) are merged."""
MITER_LIMIT: Final = 2.0
"""How far a mitred corner may stick out, in multiples of the offset distance."""


class GeometryError(ValueError):
    """The geometry can't be sliced (e.g. a part that isn't a closed solid)."""


@dataclass(frozen=True, slots=True, eq=False)
class Region:
    """An area in the XY plane: any number of outlines, with holes.

    Context:
        Wraps a ``manifold3d.CrossSection``. Regions come from ``Solid.section`` and
        are shrunk with ``offset`` to place walls and fill.

    Attributes:
        cross_section: The wrapped ``manifold3d.CrossSection`` (treat as opaque).
    """

    cross_section: Any

    @staticmethod
    def empty() -> Region:
        """A region with no area."""
        return Region(manifold3d.CrossSection())

    @staticmethod
    def union_of(polygons: Sequence[NDArray[np.float64]]) -> Region:
        """The union of counter-clockwise outlines (k, 2), mm, in one call.

        Overlaps add up instead of cancelling (positive fill), so many discs merge
        at once: tree branches (2026-12-12; one union per disc cost seconds).
        """
        if not polygons:
            return Region.empty()
        rings = [np.asarray(p, dtype=np.float64).reshape(-1, 2) for p in polygons]
        return Region(manifold3d.CrossSection(rings, manifold3d.FillRule.Positive))

    @staticmethod
    def from_polygons(polygons: Sequence[NDArray[np.float64]]) -> Region:
        """Build a region from closed outlines (k, 2), mm; even-odd filled.

        Counter-clockwise outlines add area, and outlines inside them cut holes.
        """
        if not polygons:
            return Region.empty()
        rings = [np.asarray(p, dtype=np.float64).reshape(-1, 2) for p in polygons]
        return Region(manifold3d.CrossSection(rings, manifold3d.FillRule.EvenOdd))

    @property
    def area(self) -> float:
        """Enclosed area, mm² (holes subtracted)."""
        return float(self.cross_section.area())

    @property
    def is_empty(self) -> bool:
        """True if the region has no outlines."""
        return bool(self.cross_section.is_empty())

    def offset(self, delta_mm: float, *, round_joins: bool = False) -> Region:
        """Grow (positive) or shrink (negative) every outline by ``delta_mm``.

        Context:
            Walls are inward offsets of a layer's outline. Mitred joins keep the
            corners sharp, the way a printed corner should be; ``MITER_LIMIT`` stops
            very sharp spikes from shooting out. Shrinking can split a region into
            several islands or make it vanish (a wall that doesn't fit).

        Args:
            delta_mm: Distance to grow (positive) or shrink (negative), mm.
            round_joins: Use circular joins instead of mitred ones. Wave-overhang
                fronts propagate like a circle, so they need round joins
                (``slicing.waves``, ADR-0014).
        """
        join = manifold3d.JoinType.Round if round_joins else manifold3d.JoinType.Miter
        result = self.cross_section.offset(delta_mm, join, MITER_LIMIT)
        return Region(result)

    def moved(self, move: BedMove | None) -> Region:
        """The region after a turn and a shift along the bed; None changes nothing."""
        if move is None:
            return self
        matrix = np.array(
            [[move.cos, -move.sin, move.shift[0]], [move.sin, move.cos, move.shift[1]]]
        )
        return Region(self.cross_section.transform(matrix))

    def simplify(self, tolerance_mm: float) -> Region:
        """Drop vertices that move the outline by less than ``tolerance_mm``.

        Tessellated CAD leaves collinear points along straight edges; removing them
        keeps paths short without changing the shape.
        """
        return Region(self.cross_section.simplify(tolerance_mm))

    def same_outline(self, other: Region) -> bool:
        """True if both have exactly the same polygons, corner for corner."""
        mine, theirs = self.polygons(), other.polygons()
        return len(mine) == len(theirs) and all(map(np.array_equal, mine, theirs))

    def islands(self) -> list[Region]:
        """Split into separate pieces (each an outline with its own holes)."""
        return [Region(cs) for cs in self.cross_section.decompose()]

    def polygons(self) -> list[NDArray[np.float64]]:
        """The outlines as float64 (k, 2) arrays, mm, without repeating the first point.

        Outer outlines run counter-clockwise and holes clockwise (``manifold3d``'s
        convention), so walls printed in this order go the same way round.
        """
        return [np.asarray(p, dtype=np.float64) for p in self.cross_section.to_polygons()]

    def contains(self, points: NDArray[np.float64]) -> NDArray[np.bool_]:
        """Per point, True when it is inside this region (even-odd across outlines).

        Args:
            points: Points in the region's plane, mm (n, 2).

        Returns:
            (n,) bool. A point exactly on an outline is not guaranteed either way
            (the ray cast is half-open).

        Algorithm:
            Ray casting to +X against every outline edge, vectorized over points;
            an outline inside another counts as a hole (even-odd).
        """
        pts = np.asarray(points, dtype=np.float64).reshape(-1, 2)
        inside = np.zeros(len(pts), dtype=bool)
        if not len(pts):
            return inside
        x = pts[:, 0][:, None]
        y = pts[:, 1][:, None]
        for polygon in self.polygons():
            if len(polygon) < 3:
                continue
            x1 = polygon[:, 0][None, :]
            y1 = polygon[:, 1][None, :]
            x2 = np.roll(polygon[:, 0], -1)[None, :]
            y2 = np.roll(polygon[:, 1], -1)[None, :]
            crosses = (y1 > y) != (y2 > y)
            # Only crossed edges matter, and for those y2 != y1.
            x_hit = x1 + (y - y1) * (x2 - x1) / np.where(y2 == y1, 1.0, y2 - y1)
            hits = np.count_nonzero(crosses & (x < x_hit), axis=1) % 2 == 1
            inside ^= hits
        return inside


@dataclass(frozen=True, slots=True, eq=False)
class Solid:
    """A watertight solid in world coordinates (the union of the plate's parts).

    Attributes:
        manifold: The wrapped ``manifold3d.Manifold`` (treat as opaque).
    """

    manifold: Any

    @staticmethod
    def from_bodies(bodies: Sequence[Body]) -> Solid:
        """Union the given bodies, as placed, into one solid.

        Args:
            bodies: Closed solid bodies (``BodyKind.SOLID``).

        Returns:
            Their union in world coordinates; empty if ``bodies`` is empty.

        Raises:
            GeometryError: Naming the first body that isn't a closed, manifold solid.

        Algorithm:
            CAD tessellation gives each B-rep face its own vertices, so coincident
            vertices are merged first (rounded to ``MERGE_DECIMALS``); then each body
            becomes a ``manifold3d.Manifold`` and they are unioned in one batch.
        """
        solids = [_manifold(body) for body in bodies]
        if not solids:
            return Solid(manifold3d.Manifold())
        if len(solids) == 1:
            return Solid(solids[0])
        return Solid(manifold3d.Manifold.batch_boolean(solids, manifold3d.OpType.Add))

    @property
    def volume(self) -> float:
        """Enclosed volume, mm³."""
        return float(self.manifold.volume())

    @property
    def is_empty(self) -> bool:
        """True if there is no solid at all."""
        return bool(self.manifold.is_empty())

    def bounds(self) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
        """(min corner, max corner), mm, float64 (3,) each."""
        box = self.manifold.bounding_box()
        return np.array(box[:3], dtype=np.float64), np.array(box[3:], dtype=np.float64)

    def section(self, z_mm: float) -> Region:
        """The solid's cross-section on the plane z = ``z_mm``."""
        return Region(self.manifold.slice(z_mm))

    def moved(self, move: BedMove | None) -> Solid:
        """The solid after a turn and a shift along the bed; None changes nothing."""
        if move is None:
            return self
        matrix = np.eye(3, 4)
        matrix[:2, :2] = [[move.cos, -move.sin], [move.sin, move.cos]]
        matrix[:2, 3] = move.shift
        return Solid(self.manifold.transform(matrix))

    def trimmed(self, z_lo: float | None = None, z_hi: float | None = None) -> Solid:
        """The part of the solid between the planes z = ``z_lo`` and z = ``z_hi``, mm.

        Either bound may be None (no cut on that side). Used to limit a blend zone's
        work to its height range (ADR-0010 §8).
        """
        result = self.manifold
        if z_lo is not None:
            result = result.trim_by_plane((0.0, 0.0, 1.0), z_lo)
        if z_hi is not None:
            result = result.trim_by_plane((0.0, 0.0, -1.0), -z_hi)
        return Solid(result)

    def pieces(self) -> list[Solid]:
        """The solid's separate pieces (connected components)."""
        return [Solid(m) for m in self.manifold.decompose()]

    @staticmethod
    def union(solids: Sequence[Solid]) -> Solid:
        """All of ``solids`` together (empty if none)."""
        if not solids:
            return Solid(manifold3d.Manifold())
        if len(solids) == 1:
            return solids[0]
        return Solid(
            manifold3d.Manifold.batch_boolean([s.manifold for s in solids], manifold3d.OpType.Add)
        )

    def intersection(self, other: Solid) -> Solid:
        """The solid both share (empty if they don't overlap)."""
        return Solid(self.manifold ^ other.manifold)

    @staticmethod
    def extruded(region: Region, z_lo: float, z_hi: float) -> Solid:
        """``region`` extruded straight up from z = ``z_lo`` to ``z_hi``, mm (fin footprints)."""
        if region.is_empty or z_hi <= z_lo:
            return Solid(manifold3d.Manifold())
        body = manifold3d.Manifold.extrude(region.cross_section, z_hi - z_lo)
        return Solid(body.translate((0.0, 0.0, z_lo)))

    def minus(self, other: Solid) -> Solid:
        """This solid with ``other`` cut away (ADR-0019: support minus the part)."""
        return Solid(self.manifold - other.manifold)

    def triangles(self) -> NDArray[np.float64]:
        """The surface triangles, machine mm, float64 (k, 3, 3), outward-wound."""
        mesh = self.manifold.to_mesh()
        vertices = np.asarray(mesh.vert_properties, dtype=np.float64)[:, :3]
        faces = np.asarray(mesh.tri_verts, dtype=np.int64)
        if len(faces) == 0:
            return np.zeros((0, 3, 3))
        result: NDArray[np.float64] = vertices[faces]
        return result

    @staticmethod
    def prisms_to_bed(triangles: NDArray[np.float64]) -> Solid:
        """The union of the prisms between each triangle and its shadow on z = 0.

        Args:
            triangles: float64 (k, 3, 3), mm; every corner at or above z = 0.

        Returns:
            One solid (empty for no triangles). Each prism is the convex hull of
            the triangle and its projection, so a sloped face gets a sloped top.
            Used for support columns under overhangs (ADR-0019).
        """
        if len(triangles) == 0:
            return Solid(manifold3d.Manifold())
        floor = triangles.copy()
        floor[:, :, 2] = 0.0
        prisms = [
            manifold3d.Manifold.hull_points(np.vstack([top, bottom]))
            for top, bottom in zip(triangles, floor, strict=True)
        ]
        return Solid(manifold3d.Manifold.batch_boolean(prisms, manifold3d.OpType.Add))

    @property
    def triangle_count(self) -> int:
        """Number of surface triangles."""
        return int(self.manifold.num_tri())

    def refined(self, length_mm: float) -> Solid:
        """The same solid with its edges split to about ``length_mm``.

        Done once per blend zone before many curved cuts (``section_along``), so the
        straight edges between vertices follow a curved cutting surface closely.
        """
        return Solid(self.manifold.refine_to_length(length_mm))

    def footprint(self) -> Region:
        """The solid's shadow on the bed: every (x, y) that has solid above or below it."""
        shadow = self.manifold.project()
        return Region(manifold3d.CrossSection(shadow.to_polygons(), manifold3d.FillRule.Positive))

    def section_along(
        self,
        height: Callable[[NDArray[np.float64]], NDArray[np.float64]],
        refine_mm: float | None = None,
    ) -> Region:
        """The solid cut along the curved surface z = ``height(x, y)``, seen from above.

        Args:
            height: The cutting surface: float64 (n, 2) points → (n,) heights, mm.
                It must be defined (not NaN) over the solid's whole footprint.
            refine_mm: Split the solid's edges to about this length first, so a
                curved surface is followed between vertices; None skips it (exact
                when ``height`` is a single plane).

        Returns:
            Every (x, y) where (x, y, height(x, y)) is inside the solid. Lift a point
            back onto the surface with ``height`` itself.

        Raises:
            GeometryError: If ``height`` is NaN at a vertex of the solid.

        Context:
            ADR-0010 §5. manifold3d can only cut along planes, so the solid is
            shifted instead: each point moves straight down by the surface's height
            above it, z' = z - height(x, y), and the shifted solid is cut flat at
            z' = 0. The shift keeps x and y and keeps the order of points along every
            vertical line, so nothing folds and the outline is exactly the curved
            cut's, up to how well straight edges follow the surface between vertices
            (hence ``refine_mm``).
        """
        source = self.manifold if refine_mm is None else self.manifold.refine_to_length(refine_mm)

        def shift(points: NDArray[np.float64]) -> NDArray[np.float64]:
            moved = np.array(points, dtype=np.float64)
            below = height(moved[:, :2])
            if not np.isfinite(below).all():
                raise GeometryError("the cutting surface doesn't cover the whole part")
            moved[:, 2] -= below
            return moved

        try:
            warped = source.warp_batch(shift)
        except GeometryError:
            raise
        except Exception as exc:  # manifold3d re-raises callback errors as its own types
            if isinstance(exc.__cause__, GeometryError):
                raise exc.__cause__ from exc
            raise GeometryError(f"cutting along the surface failed: {exc}") from exc
        return Region(warped.slice(0.0))


def _manifold(body: Body) -> Any:
    """One body as a ``manifold3d.Manifold`` in world coordinates (see ``from_bodies``)."""
    vertices = np.round(body.world_vertices(), MERGE_DECIMALS)
    unique, inverse = np.unique(vertices, axis=0, return_inverse=True)
    triangles = inverse.reshape(-1)[body.mesh.faces].astype(np.uint32)
    # Triangles that collapse when vertices merge carry no area; drop them.
    keep = (
        (triangles[:, 0] != triangles[:, 1])
        & (triangles[:, 1] != triangles[:, 2])
        & (triangles[:, 0] != triangles[:, 2])
    )
    mesh = manifold3d.Mesh(
        vert_properties=unique.astype(np.float32), tri_verts=triangles[keep].copy()
    )
    solid = manifold3d.Manifold(mesh)
    if solid.status() == manifold3d.Error.NoError:
        return solid
    shells = _shells(unique, triangles[keep])
    if shells is not None:
        return shells
    raise GeometryError(
        f"{body.name}: not a closed solid ({solid.status().name}); it can't be sliced"
    )


def _shells(vertices: NDArray[np.float64], triangles: NDArray[np.uint32]) -> Any | None:
    """A closed mesh whose shells touch along edges, as the union of its shells.

    Context:
        manifold3d only takes 2-manifold meshes, so a closed model with an edge shared
        by four or more triangles (two shells touching, as in 3DBenchy) is refused.
        Splitting the mesh into shells that are joined only across ordinary edges
        (exactly two triangles) gives manifold pieces; their union is the model.

    Returns:
        The union as a ``manifold3d.Manifold``, or None if a piece still isn't a
        closed manifold (then the model really is broken).

    Algorithm:
        Triangles sharing an edge used by exactly two triangles are neighbours;
        connected components of that graph (scipy) are the shells. Each shell gets
        its own vertex numbering and becomes a Manifold; the shells are unioned in
        one batch.
    """
    edges = np.sort(triangles[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2).astype(np.int64), axis=1)
    owner = np.repeat(np.arange(len(triangles)), 3)
    key = edges[:, 0] * (int(edges.max()) + 1) + edges[:, 1]
    order = np.argsort(key, kind="stable")
    key, owner = key[order], owner[order]
    starts = np.flatnonzero(np.concatenate([[True], key[1:] != key[:-1]]))
    counts = np.diff(np.concatenate([starts, [len(key)]]))
    pairs = starts[counts == 2]
    graph = scipy.sparse.coo_matrix(
        (np.ones(len(pairs)), (owner[pairs], owner[pairs + 1])),
        shape=(len(triangles), len(triangles)),
    )
    count, labels = scipy.sparse.csgraph.connected_components(graph, directed=False)
    pieces = []
    for label in range(count):  # one Manifold per shell (few shells)
        tris = triangles[labels == label]
        used, local = np.unique(tris.reshape(-1), return_inverse=True)
        mesh = manifold3d.Mesh(
            vert_properties=vertices[used].astype(np.float32),
            tri_verts=local.reshape(-1, 3).astype(np.uint32),
        )
        piece = manifold3d.Manifold(mesh)
        if piece.status() != manifold3d.Error.NoError:
            return None
        pieces.append(piece)
    if not pieces:
        return None
    return manifold3d.Manifold.batch_boolean(pieces, manifold3d.OpType.Add)
