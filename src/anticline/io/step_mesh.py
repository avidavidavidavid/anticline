"""Read B-rep CAD files (STEP, IGES, BREP) and tessellate them with OpenCascade.

Context:
    The viewport draws triangle meshes; CAD files hold B-rep solids and surfaces.
    This module runs OCCT **in the calling process**, so only trusted files may reach
    it directly: the app's start-up test models (SEC-005) and the import worker
    process (``io.import_worker``), which is how every user-chosen file is opened
    (docs/conventions/security.md).

    ``split_bodies`` separates a file into bodies: each solid, then every shell or
    face that is not part of a solid (open surface bodies, the anchor candidates of
    S12). ``tessellate_shape`` meshes one body and records, per triangle, which B-rep
    face it came from, so lay-flat can use the exact CAD face.

Invariants:
    Triangles are wound counter-clockwise seen from outside (face orientation is
    honoured); coordinates are in the file's mm frame.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

import numpy as np
from numpy.typing import NDArray
from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepTools import BRepTools
from OCP.IFSelect import IFSelect_RetDone
from OCP.IGESControl import IGESControl_Reader
from OCP.Poly import Poly_Triangulation
from OCP.STEPControl import STEPControl_Reader
from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED, TopAbs_SHELL, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS, TopoDS_Shape

CAD_SUFFIXES: Final = {
    ".step": "step",
    ".stp": "step",
    ".iges": "iges",
    ".igs": "iges",
    ".brep": "brep",
    ".brp": "brep",
}
"""File extensions OCCT reads, and which reader handles them."""

type BodyKindName = Literal["solid", "surface"]


@dataclass(frozen=True, slots=True, eq=False)
class TriMesh:
    """An indexed triangle mesh.

    Attributes:
        vertices: Vertex positions, mm, float64 (n, 3).
        faces: Vertex indices per triangle, int32 (m, 3).
    """

    vertices: NDArray[np.float64]
    faces: NDArray[np.int32]

    def __eq__(self, other: object) -> bool:
        """Equal if vertices and faces are identical (fast when it is the same object)."""
        if not isinstance(other, TriMesh):
            return NotImplemented
        return self is other or (
            bool(np.array_equal(self.vertices, other.vertices))
            and bool(np.array_equal(self.faces, other.faces))
        )

    __hash__ = None  # type: ignore[assignment]  # numpy content: unhashable

    def bounds(self) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
        """Return the axis-aligned bounding box as (min, max), each float64 (3,)."""
        return self.vertices.min(axis=0), self.vertices.max(axis=0)


class StepReadError(ValueError):
    """A CAD file could not be read or produced no triangles."""


def read_cad_shape(path: Path) -> TopoDS_Shape:
    """Read a STEP, IGES or BREP file into one OCCT shape.

    Raises:
        StepReadError: If the extension is not supported or OCCT cannot read it.
    """
    kind = CAD_SUFFIXES.get(path.suffix.lower())
    if kind == "step":
        reader = STEPControl_Reader()
        if reader.ReadFile(str(path)) != IFSelect_RetDone:
            raise StepReadError(f"{path}: OpenCascade could not read the STEP file")
        reader.TransferRoots()
        return reader.OneShape()
    if kind == "iges":
        iges = IGESControl_Reader()
        if iges.ReadFile(str(path)) != IFSelect_RetDone:
            raise StepReadError(f"{path}: OpenCascade could not read the IGES file")
        iges.TransferRoots()
        return iges.OneShape()
    if kind == "brep":
        shape = TopoDS_Shape()
        if not BRepTools.Read_s(shape, str(path), BRep_Builder()):
            raise StepReadError(f"{path}: OpenCascade could not read the BREP file")
        return shape
    raise StepReadError(f"{path}: not a STEP, IGES or BREP file")


def split_bodies(shape: TopoDS_Shape) -> list[tuple[BodyKindName, TopoDS_Shape]]:
    """Separate a shape into bodies: solids first, then loose shells, then loose faces.

    Returns:
        (kind, shape) per body in file order; "surface" for open geometry.
    """
    out: list[tuple[BodyKindName, TopoDS_Shape]] = []
    explorer = TopExp_Explorer(shape, TopAbs_SOLID)
    while explorer.More():
        out.append(("solid", explorer.Current()))
        explorer.Next()
    explorer = TopExp_Explorer(shape, TopAbs_SHELL, TopAbs_SOLID)
    while explorer.More():
        out.append(("surface", explorer.Current()))
        explorer.Next()
    explorer = TopExp_Explorer(shape, TopAbs_FACE, TopAbs_SHELL)
    while explorer.More():
        out.append(("surface", explorer.Current()))
        explorer.Next()
    return out


def tessellate_shape(
    shape: TopoDS_Shape,
    *,
    linear_deflection_mm: float = 0.02,
    angular_deflection_rad: float = 0.25,
) -> tuple[TriMesh, NDArray[np.int32]]:
    """Mesh every face of a shape.

    Args:
        shape: One body (or a whole file).
        linear_deflection_mm: Largest chord error of the mesh, mm.
        angular_deflection_rad: Largest angle between adjacent facet normals, rad.

    Returns:
        (mesh, face_ids): ``face_ids`` int32 (m,) gives each triangle's B-rep face
        index within ``shape`` (exploration order).

    Raises:
        StepReadError: If no face could be meshed.

    Algorithm:
        BRepMesh_IncrementalMesh, then per face copy the triangulation's nodes (with
        the face location applied) and triangles (reversed for reversed faces).

    Complexity:
        O(triangles); node copying is a per-node Python loop (OCP exposes no array
        view). Acceptable inside the worker process; profile before optimizing.
    """
    BRepMesh_IncrementalMesh(shape, linear_deflection_mm, False, angular_deflection_rad, True)
    vertex_blocks: list[NDArray[np.float64]] = []
    face_blocks: list[NDArray[np.int32]] = []
    id_blocks: list[NDArray[np.int32]] = []
    offset = 0
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    face_index = -1
    while explorer.More():
        face = TopoDS.Face(explorer.Current())
        explorer.Next()
        face_index += 1
        location = TopLoc_Location()
        # A face OCCT could not mesh has a null triangulation, which OCP returns as None.
        poly: Poly_Triangulation | None = BRep_Tool.Triangulation_s(face, location)
        if poly is None:
            continue
        trsf = location.Transformation()
        nodes = np.empty((poly.NbNodes(), 3), dtype=np.float64)
        for i in range(poly.NbNodes()):
            p = poly.Node(i + 1).Transformed(trsf)
            nodes[i] = (p.X(), p.Y(), p.Z())
        tris = np.empty((poly.NbTriangles(), 3), dtype=np.int32)
        for i in range(poly.NbTriangles()):
            a, b, c = poly.Triangle(i + 1).Get()
            tris[i] = (a, b, c)
        tris -= 1
        if face.Orientation() == TopAbs_REVERSED:
            tris = tris[:, ::-1]
        vertex_blocks.append(nodes)
        face_blocks.append(tris + offset)
        id_blocks.append(np.full(len(tris), face_index, dtype=np.int32))
        offset += len(nodes)
    if not face_blocks:
        raise StepReadError("no face could be meshed")
    mesh = TriMesh(
        vertices=np.concatenate(vertex_blocks),
        faces=np.ascontiguousarray(np.concatenate(face_blocks), dtype=np.int32),
    )
    return mesh, np.concatenate(id_blocks)


def tessellate_step(
    path: Path, *, linear_deflection_mm: float = 0.02, angular_deflection_rad: float = 0.25
) -> TriMesh:
    """Read a trusted CAD file and mesh all of it as one mesh (start-up test models).

    Raises:
        StepReadError: If OCCT cannot read the file or no face could be meshed.
    """
    shape = read_cad_shape(path)
    try:
        mesh, _ids = tessellate_shape(
            shape,
            linear_deflection_mm=linear_deflection_mm,
            angular_deflection_rad=angular_deflection_rad,
        )
    except StepReadError as exc:
        raise StepReadError(f"{path}: {exc}") from exc
    return mesh
