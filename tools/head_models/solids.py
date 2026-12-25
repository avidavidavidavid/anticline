"""Small solid-modelling helpers on OpenCascade, for the print-head models.

Frame: mm from the nozzle tip; +X right, +Y to the back, +Z up. Every helper returns a
``TopoDS_Shape``. Axes are named "x", "y" or "z".
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Iterator, Sequence
from typing import Any

import numpy as np
from numpy.typing import NDArray
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBuilderAPI import (
    BRepBuilderAPI_MakeFace,
    BRepBuilderAPI_MakePolygon,
    BRepBuilderAPI_Transform,
)
from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections
from OCP.BRepPrimAPI import (
    BRepPrimAPI_MakeBox,
    BRepPrimAPI_MakeCone,
    BRepPrimAPI_MakeCylinder,
    BRepPrimAPI_MakePrism,
    BRepPrimAPI_MakeSphere,
)
from OCP.collections import List_TopoDS_Shape
from OCP.gp import gp_Ax1, gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_REVERSED
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS

Shape = Any
"""A ``TopoDS_Shape`` (OCP's stubs don't cover everything used here)."""
Part = tuple[str, Shape, str]
"""One piece of a head: name, solid, colour ("#rrggbb")."""
Point2 = tuple[float, float]

DIRECTION = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}
ARC_STEP_DEG = 9.0
"""Rounded corners of outlines are drawn with one short edge per this many degrees."""
FUZZY_MM = 1e-5
"""Tolerance of the boolean operations, so touching faces merge."""
WELD_DECIMALS = 3
"""Mesh corners closer than 0.001 mm are the same corner."""

# --- primitives -----------------------------------------------------------------------


def box(x0: float, x1: float, y0: float, y1: float, z0: float, z1: float) -> Shape:
    """An upright box between two corners."""
    return BRepPrimAPI_MakeBox(gp_Pnt(x0, y0, z0), gp_Pnt(x1, y1, z1)).Shape()


def _axis_at(base: Sequence[float], axis: str, sign: float) -> gp_Ax2:
    direction = [sign * v for v in DIRECTION[axis]]
    return gp_Ax2(gp_Pnt(*map(float, base)), gp_Dir(*direction))


def cylinder(base: Sequence[float], axis: str, radius: float, height: float) -> Shape:
    """A cylinder from ``base`` along ``axis``; a negative height goes the other way."""
    ax = _axis_at(base, axis, math.copysign(1.0, height))
    return BRepPrimAPI_MakeCylinder(ax, radius, abs(height)).Shape()


def cone(base: Sequence[float], axis: str, r0: float, r1: float, height: float) -> Shape:
    """A cone frustum: radius ``r0`` at ``base``, ``r1`` at the other end."""
    ax = _axis_at(base, axis, math.copysign(1.0, height))
    return BRepPrimAPI_MakeCone(ax, r0, r1, abs(height)).Shape()


def sphere(centre: Sequence[float], radius: float) -> Shape:
    """A ball."""
    return BRepPrimAPI_MakeSphere(gp_Pnt(*map(float, centre)), radius).Shape()


# --- outlines (lists of 2D points) ----------------------------------------------------


def rounded(points: Sequence[Point2], radii: float | Sequence[float]) -> list[Point2]:
    """A polygon with its corners rounded.

    Args:
        points: The corners in order.
        radii: One radius for all corners, or one per corner (0 keeps it sharp). A
            radius too big for its edges is reduced to fit.
    """
    n = len(points)
    each = [float(radii)] * n if isinstance(radii, int | float) else list(radii)
    out: list[Point2] = []
    for i in range(n):
        corner, before, after = (
            np.array(p, dtype=np.float64) for p in (points[i], points[i - 1], points[(i + 1) % n])
        )
        u, v = before - corner, after - corner
        len_u, len_v = float(np.linalg.norm(u)), float(np.linalg.norm(v))
        u, v = u / len_u, v / len_v
        half = math.acos(float(np.clip(u @ v, -1.0, 1.0))) / 2.0
        if each[i] <= 0.0 or half > math.pi / 2.0 - 0.01:
            out.append((float(corner[0]), float(corner[1])))
            continue
        # The arc starts and ends ``setback`` from the corner, on the two edges.
        setback = min(each[i] / math.tan(half), 0.499 * len_u, 0.499 * len_v)
        radius = setback * math.tan(half)
        centre = corner + (u + v) / np.linalg.norm(u + v) * (radius / math.sin(half))
        start, end = corner + u * setback - centre, corner + v * setback - centre
        a0 = math.atan2(start[1], start[0])
        sweep = (math.atan2(end[1], end[0]) - a0 + math.pi) % (2.0 * math.pi) - math.pi
        steps = max(int(abs(math.degrees(sweep)) / ARC_STEP_DEG), 2)
        for k in range(steps + 1):
            a = a0 + sweep * k / steps
            out.append(
                (float(centre[0] + radius * math.cos(a)), float(centre[1] + radius * math.sin(a)))
            )
    return out


def rectangle(x0: float, x1: float, y0: float, y1: float, radius: float) -> list[Point2]:
    """A rectangle with rounded corners."""
    return rounded([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], radius)


def ellipse_arc(
    centre: Point2, a: float, b: float, start_deg: float, end_deg: float, count: int = 14
) -> list[Point2]:
    """Points along an ellipse from one angle to another."""
    angles = np.radians(np.linspace(start_deg, end_deg, count)).tolist()
    return [(centre[0] + a * math.cos(t), centre[1] + b * math.sin(t)) for t in angles]


def hexagon(x: float, y: float, radius: float) -> list[Point2]:
    """A hexagon around (x, y), for nuts and socket screws."""
    turns = [math.pi / 3.0 * k for k in range(6)]
    return [(x + radius * math.cos(a), y + radius * math.sin(a)) for a in turns]


# --- solids from outlines -------------------------------------------------------------


def _wire(points: Iterable[Sequence[float]]) -> Shape:
    polygon = BRepBuilderAPI_MakePolygon()
    for p in points:
        polygon.Add(gp_Pnt(*map(float, p)))
    polygon.Close()
    return polygon.Wire()


def prism(axis: str, start: float, end: float, outline: Sequence[Point2]) -> Shape:
    """An outline pushed from ``start`` to ``end`` along ``axis``.

    The outline is in (y, z) for "x", (x, z) for "y" and (x, y) for "z".
    """
    lift: dict[str, Callable[[Point2], tuple[float, float, float]]] = {
        "x": lambda p: (start, p[0], p[1]),
        "y": lambda p: (p[0], start, p[1]),
        "z": lambda p: (p[0], p[1], start),
    }
    face = BRepBuilderAPI_MakeFace(_wire(map(lift[axis], outline))).Face()
    push = gp_Vec(*[(end - start) * v for v in DIRECTION[axis]])
    return BRepPrimAPI_MakePrism(face, push).Shape()


def loft(sections: Sequence[Sequence[Sequence[float]]]) -> Shape:
    """A solid with flat sides through closed 3D polygons with equally many corners."""
    through = BRepOffsetAPI_ThruSections(True, True, FUZZY_MM)
    for section in sections:
        through.AddWire(_wire(section))
    through.Build()
    return through.Shape()


# --- combining and moving -------------------------------------------------------------


def _boolean(operation: Any, first: Shape, others: Iterable[Shape]) -> Shape:
    arguments, tools = List_TopoDS_Shape(), List_TopoDS_Shape()
    arguments.Append(first)
    for shape in others:
        tools.Append(shape)
    op = operation()
    op.SetArguments(arguments)
    op.SetTools(tools)
    op.SetFuzzyValue(FUZZY_MM)
    op.Build()
    if not op.IsDone():
        raise RuntimeError(f"{operation.__name__} failed")
    return op.Shape()


def cut(shape: Shape, *tools: Shape) -> Shape:
    """``shape`` without the tools."""
    return _boolean(BRepAlgoAPI_Cut, shape, tools)


def fuse(shape: Shape, *others: Shape) -> Shape:
    """All shapes as one."""
    return _boolean(BRepAlgoAPI_Fuse, shape, others)


def common(shape: Shape, *others: Shape) -> Shape:
    """What all shapes share."""
    for other in others:
        shape = _boolean(BRepAlgoAPI_Common, shape, [other])
    return shape


def move(shape: Shape, x: float = 0.0, y: float = 0.0, z: float = 0.0) -> Shape:
    """A shifted copy."""
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(x, y, z))
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def turn(shape: Shape, centre: Sequence[float], axis: str, degrees: float) -> Shape:
    """A copy turned about an axis through ``centre``."""
    t = gp_Trsf()
    t.SetRotation(
        gp_Ax1(gp_Pnt(*map(float, centre)), gp_Dir(*DIRECTION[axis])), math.radians(degrees)
    )
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def _edges(shape: Shape) -> Iterator[Any]:
    explorer, seen = TopExp_Explorer(shape, TopAbs_EDGE), set()
    while explorer.More():
        edge = TopoDS.Edge(explorer.Current())
        if hash(edge) not in seen:
            seen.add(hash(edge))
            yield edge
        explorer.Next()


def fillet(
    shape: Shape,
    radius: float,
    pick: Callable[[NDArray[np.float64], NDArray[np.float64]], bool] = lambda a, b: True,
) -> Shape:
    """Round the edges whose two end points satisfy ``pick``.

    Raises:
        RuntimeError: If no edge matches or OpenCascade can't build the rounding.
    """
    maker, count = BRepFilletAPI_MakeFillet(shape), 0
    for edge in _edges(shape):
        curve = BRepAdaptor_Curve(edge)
        a, b = (
            np.array([p.X(), p.Y(), p.Z()])
            for p in (curve.Value(curve.FirstParameter()), curve.Value(curve.LastParameter()))
        )
        if pick(a, b):
            maker.Add(radius, edge)
            count += 1
    if count == 0:
        raise RuntimeError("no edge to round")
    maker.Build()
    if not maker.IsDone():
        raise RuntimeError(f"can't round {count} edges by {radius} mm")
    return maker.Shape()


# --- lettering ------------------------------------------------------------------------

GLYPHS: dict[str, list[tuple[int, int, int, int]]] = {
    "C": [(0, 0, 1, 5), (0, 4, 3, 5), (0, 0, 3, 1)],
    "A": [(0, 0, 1, 5), (2, 0, 3, 5), (0, 4, 3, 5), (0, 2, 3, 3)],
    "U": [(0, 0, 1, 5), (2, 0, 3, 5), (0, 0, 3, 1)],
    "T": [(1, 0, 2, 5), (0, 4, 3, 5)],
    "I": [(1, 0, 2, 5)],
    "O": [(0, 0, 1, 5), (2, 0, 3, 5), (0, 4, 3, 5), (0, 0, 3, 1)],
    "N": [(0, 0, 1, 5), (2, 0, 3, 5), (0, 4, 3, 5)],
    "H": [(0, 0, 1, 5), (2, 0, 3, 5), (0, 2, 3, 3)],
    "0": [(0, 0, 1, 5), (2, 0, 3, 5), (0, 4, 3, 5), (0, 0, 3, 1)],
    "4": [(0, 2, 1, 5), (2, 0, 3, 5), (0, 2, 3, 3)],
    ".": [(1, 0, 2, 1)],
    " ": [],
}
"""Block letters: strokes (left, bottom, right, top) on a grid 3 wide and 5 high."""


def lettering(text: str, x: float, z: float, y0: float, y1: float, unit: float) -> list[Shape]:
    """Raised letters facing the front: centred on ``x``, standing on ``z``.

    Args:
        text: Characters from ``GLYPHS``.
        x: Middle of the text, mm.
        z: Bottom of the letters, mm.
        y0: Front of the strokes, mm.
        y1: Back of the strokes, mm.
        unit: Grid size, mm; letters are 5 units high and 4 apart.
    """
    left = x - (4 * len(text) - 1) * unit / 2.0
    return [
        box(
            left + (4 * i + x0) * unit,
            left + (4 * i + x1) * unit,
            y0,
            y1,
            z + z0 * unit,
            z + z1 * unit,
        )
        for i, letter in enumerate(text)
        for x0, z0, x1, z1 in GLYPHS[letter]
    ]


# --- triangles ------------------------------------------------------------------------


def triangles(
    shape: Shape, deflection: float = 0.12, angle: float = 0.35
) -> tuple[NDArray[np.float64], NDArray[np.int64]]:
    """The surface as triangles, counter-clockwise seen from outside.

    Args:
        shape: The solid.
        deflection: Largest gap between triangle and surface, mm.
        angle: Largest turn between neighbouring triangles on a curve, radians.

    Returns:
        ``(vertices, faces)``: (n, 3) mm and (m, 3) indices. Neighbouring CAD faces
        don't share vertices yet; ``shade`` welds them.
    """
    BRepMesh_IncrementalMesh(shape, deflection, False, angle, False)
    all_vertices, all_faces, offset = [], [], 0
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        face, location = TopoDS.Face(explorer.Current()), TopLoc_Location()
        explorer.Next()
        mesh = BRep_Tool.Triangulation_s(face, location)
        if mesh is None:
            continue
        placement = location.Transformation()
        nodes = [mesh.Node(i + 1).Transformed(placement) for i in range(mesh.NbNodes())]
        faces = np.array([mesh.Triangle(i + 1).Get() for i in range(mesh.NbTriangles())]) - 1
        if face.Orientation() == TopAbs_REVERSED:
            faces = faces[:, [0, 2, 1]]
        all_vertices.append(np.array([[p.X(), p.Y(), p.Z()] for p in nodes]))
        all_faces.append(faces + offset)
        offset += len(nodes)
    return np.concatenate(all_vertices), np.concatenate(all_faces)


def shade(
    vertices: NDArray[np.float64], faces: NDArray[np.int64], crease_deg: float = 33.0
) -> tuple[NDArray[np.float64], NDArray[np.int64], NDArray[np.float64]]:
    """Normals for drawing: smooth over curves, crisp at edges.

    Returns:
        ``(vertices, faces, normals)``. A corner whose triangles meet at more than
        ``crease_deg`` is split into one vertex per side.

    Algorithm:
        Weld equal corners. For each corner of each triangle, average the normals of the
        triangles around it that are within the crease angle, weighted by their angle at
        the corner.
    """
    welded, index = np.unique(np.round(vertices, WELD_DECIMALS), axis=0, return_inverse=True)
    tri = index.reshape(-1)[faces]
    cross = np.cross(welded[tri[:, 1]] - welded[tri[:, 0]], welded[tri[:, 2]] - welded[tri[:, 0]])
    area = np.linalg.norm(cross, axis=1)
    keep = area > 1e-9  # triangles that collapsed when their corners were welded
    tri, unit = tri[keep], cross[keep] / area[keep][:, None]

    angle = np.zeros(tri.shape)
    for k in range(3):
        a = welded[tri[:, (k + 1) % 3]] - welded[tri[:, k]]
        b = welded[tri[:, (k + 2) % 3]] - welded[tri[:, k]]
        cosine = (a * b).sum(axis=1) / (np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1))
        angle[:, k] = np.arccos(np.clip(cosine, -1.0, 1.0))

    around: list[list[tuple[int, int]]] = [[] for _ in welded]
    for t, corners in enumerate(tri.tolist()):
        for k, vertex in enumerate(corners):
            around[vertex].append((t, k))

    out_vertices, out_normals = [], []
    out_faces = np.zeros_like(tri)
    made: dict[tuple[float, ...], int] = {}
    limit = math.cos(math.radians(crease_deg))
    for vertex, uses in enumerate(around):
        if not uses:
            continue
        t, k = np.array(uses).T
        near = (unit[t] @ unit[t].T > limit) * angle[t, k][None]
        normals = near @ unit[t]
        normals /= np.linalg.norm(normals, axis=1, keepdims=True) + 1e-12
        for (row, column), normal in zip(uses, normals, strict=True):
            key = (vertex, *np.round(normal, 2).tolist())
            if key not in made:
                made[key] = len(out_vertices)
                out_vertices.append(welded[vertex])
                out_normals.append(normal)
            out_faces[row, column] = made[key]
    return np.array(out_vertices), out_faces, np.array(out_normals)
