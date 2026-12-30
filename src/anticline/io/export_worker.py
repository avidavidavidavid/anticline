"""Export worker: writes a plate's CAD parts as one STEP file in a separate process.

Context:
    An exact STEP file needs the original CAD shapes, so the files the parts came from
    are opened again. Those are untrusted, like at import, so OpenCascade reads them in a
    contained process of its own (docs/conventions/security.md, SEC-013).
    ``io.model_export`` starts this module as ``<job.json> <out_dir>`` (no shell). It
    writes ``models.step`` into ``out_dir``, or ``error.json`` and exit code 2.

Algorithm:
    Each source file is read once and split into bodies the same way as at import, so
    ``body_index`` means the same body. Every part is moved to its place on the bed and
    added to one document under its own name.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Final, Literal

import msgspec
import numpy as np
from numpy.typing import NDArray

from anticline.io.import_worker import ErrorReport

if TYPE_CHECKING:
    from OCP.TopoDS import TopoDS_Shape

EXPORT_SCHEMA_VERSION: Final = 1
STEP_NAME: Final = "models.step"
"""The file the worker writes into its output folder."""
MAX_JOB_BYTES: Final = 16 << 20
"""Largest job description the worker reads."""

type Matrix = Annotated[tuple[float, ...], msgspec.Meta(min_length=16, max_length=16)]


class PartJob(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    """One part of the export.

    Attributes:
        name: Name of the part in the STEP file.
        source: The CAD file it came from.
        body_index: Which body of that file (0-based, as at import).
        matrix: The part's placement on the bed, 4x4 row by row, applied to the file's
            own coordinates (the up axis is already in it).
    """

    name: str
    source: str
    body_index: Annotated[int, msgspec.Meta(ge=0)]
    matrix: Matrix


class ExportJob(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    """Everything the worker has to write."""

    schema_version: Literal[1]
    parts: Annotated[tuple[PartJob, ...], msgspec.Meta(min_length=1)]


def placed_shape(shape: TopoDS_Shape, matrix: NDArray[np.float64]) -> TopoDS_Shape:
    """``shape`` moved, turned and scaled by a 4x4 matrix.

    Context:
        OpenCascade keeps planes, cylinders and so on exact only under a rotation with
        one scale for all axes. A part stretched along one axis needs the general
        transform, which turns its faces into B-splines (a stretched cylinder isn't a
        cylinder any more).

    Raises:
        ValueError: If OpenCascade can't transform the shape.
    """
    from OCP.BRepBuilderAPI import BRepBuilderAPI_GTransform, BRepBuilderAPI_Transform
    from OCP.gp import gp_GTrsf, gp_Mat, gp_Trsf, gp_XYZ

    linear = matrix[:3, :3]
    scale = float(np.cbrt(np.linalg.det(linear)))
    if np.allclose(linear.T @ linear, scale**2 * np.eye(3), rtol=0.0, atol=1e-9 * scale**2):
        rigid = gp_Trsf()
        rigid.SetValues(*(float(v) for v in matrix[:3].ravel()))
        moved = BRepBuilderAPI_Transform(shape, rigid, True)
        done, out = moved.IsDone(), moved.Shape()
    else:
        general = gp_GTrsf(
            gp_Mat(*(float(v) for v in linear.ravel())),
            gp_XYZ(*(float(v) for v in matrix[:3, 3])),
        )
        stretched = BRepBuilderAPI_GTransform(shape, general, True)
        done, out = stretched.IsDone(), stretched.Shape()
    if not done:
        raise ValueError("OpenCascade could not place the part")
    return out


def _source_bodies(path: Path) -> list[TopoDS_Shape]:
    """The bodies of a CAD file, in the order of the import.

    Raises:
        ValueError: If it isn't a CAD file or can't be read. The message has the file's
            name only: the folder is a temporary one and has the user's name in it.
    """
    from anticline.io.step_mesh import CAD_SUFFIXES, StepReadError, read_cad_shape, split_bodies

    if not path.is_absolute() or path.suffix.lower() not in CAD_SUFFIXES:
        raise ValueError(f"{path.name} is not a CAD file")
    try:
        return [shape for _kind, shape in split_bodies(read_cad_shape(path))]
    except StepReadError as exc:
        raise ValueError(f"{path.name} could not be read") from exc


def run(job: ExportJob, out: Path) -> None:
    """Write the parts of ``job`` to the STEP file ``out``.

    Raises:
        ValueError: If a source can't be read, has fewer bodies than expected, or the
            file can't be written.
    """
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFDoc import XCAFDoc_DocumentTool

    sources = dict.fromkeys(part.source for part in job.parts)
    bodies = {source: _source_bodies(Path(source)) for source in sources}
    document = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
    shapes = XCAFDoc_DocumentTool.ShapeTool_s(document.Main())
    for part in job.parts:
        found = bodies[part.source]
        if part.body_index >= len(found):
            raise ValueError(f"{part.name}: its CAD file no longer has this body")
        matrix = np.array(part.matrix, dtype=np.float64).reshape(4, 4)
        label = shapes.AddShape(placed_shape(found[part.body_index], matrix), False)
        TDataStd_Name.Set_s(label, TCollection_ExtendedString(part.name, True))
    writer = STEPCAFControl_Writer()
    writer.SetNameMode(True)
    if not writer.Transfer(document, STEPControl_AsIs):
        raise ValueError("OpenCascade could not turn the parts into STEP")
    if writer.Write(str(out)) != IFSelect_RetDone:
        raise ValueError("OpenCascade could not write the STEP file")


def main(argv: list[str]) -> int:
    """Entry point: ``<job.json> <out_dir>``; returns the exit code."""
    if len(argv) != 2:
        if sys.stderr is not None:  # None under pythonw-like launches
            sys.stderr.write("usage: python -m anticline.io.export_worker <job.json> <out_dir>\n")
        return 64
    job_path, out_dir = Path(argv[0]), Path(argv[1])
    try:
        with job_path.open("rb") as f:
            data = f.read(MAX_JOB_BYTES + 1)
        if len(data) > MAX_JOB_BYTES:
            raise ValueError("the export has too many parts")
        run(msgspec.json.decode(data, type=ExportJob), out_dir / STEP_NAME)
    except Exception as exc:  # process boundary: report any failure to the parent
        reason = str(exc) if isinstance(exc, ValueError) else f"{type(exc).__name__}: {exc}"
        message = reason[:2000]
        (out_dir / "error.json").write_bytes(msgspec.json.encode(ErrorReport(message)))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
