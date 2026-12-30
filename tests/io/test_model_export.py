"""Tests for ``anticline.io.model_export``: STL and STEP files of a plate's parts.

STL is checked in-process. STEP is checked two ways: the export worker's ``run`` is called in
this process for the fast tests, and the slow tests go through the real contained worker and
read the file back with the real importer.
"""

from __future__ import annotations

import io
import os
import struct
import threading
import warnings
from pathlib import Path
from typing import Any

import msgspec
import numpy as np
import pytest
import trimesh
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.core.jsonfile import JsonFileError
from anticline.io import model_export
from anticline.io.export_worker import STEP_NAME, ExportJob, PartJob, run
from anticline.io.import_worker import ErrorReport
from anticline.io.importer import checked_worker_file, import_file, worker_error
from anticline.io.model_export import (
    ModelExport,
    ModelExportError,
    cad_source,
    export_models,
    stl_bytes,
)
from anticline.io.step_mesh import TriMesh, read_cad_shape, split_bodies
from anticline.io.worker_process import (
    WorkerCancelledError,
    WorkerOutputError,
    WorkerTimeoutError,
)
from anticline.model.body import Body, SourceRef, body_from_mesh
from anticline.model.transform import Transform

F64 = NDArray[np.float64]
CUBE = "10mm_Orientation_Test_Cube.STEP"
_QUADS = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))


# ------------------------------------------------------------------ builders
def box_mesh(sx: float = 10.0, sy: float = 20.0, sz: float = 30.0) -> TriMesh:
    """A closed box centred on the origin, outward counter-clockwise triangles."""
    corners = (
        np.array([[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], dtype=np.float64) - 0.5
    ) * (sx, sy, sz)
    tris = [t for a, b, c, d in _QUADS for t in ((a, b, c), (a, c, d))]
    return TriMesh(corners, np.array(tris, dtype=np.int32))


def part(
    name: str = "box",
    transform: Transform | None = None,
    *,
    mesh: TriMesh | None = None,
    source: SourceRef | None = None,
) -> Body:
    body = body_from_mesh(name, name, mesh or box_mesh(), source=source)
    return body if transform is None else body.with_transform(transform)


def cad_part(
    name: str = "Cube",
    transform: Transform | None = None,
    *,
    index: int = 0,
    up_axis: str = "Z",
    mesh: TriMesh | None = None,
) -> Body:
    ref = SourceRef("cube.step", index, "Y" if up_axis == "Y" else "Z")
    return part(name, transform, mesh=mesh, source=ref)


def _triangles(data: bytes) -> NDArray[Any]:
    count = struct.unpack("<I", data[80:84])[0]
    dtype = np.dtype([("normal", "<f4", (3,)), ("corners", "<f4", (3, 3)), ("attribute", "<u2")])
    return np.frombuffer(data, dtype=dtype, count=count, offset=84)


def _mesh_of(data: bytes) -> trimesh.Trimesh:
    loaded = trimesh.load(io.BytesIO(data), file_type="stl")
    assert isinstance(loaded, trimesh.Trimesh)
    return loaded


# ============================================================================= STL
def test_stl_has_the_binary_layout() -> None:
    data = stl_bytes([part()])
    n = len(box_mesh().faces)
    assert len(data) == 84 + 50 * n == 684
    assert struct.unpack("<I", data[80:84])[0] == n
    assert not data.startswith(b"solid")  # a reader would take it for a text STL
    assert b"Anticline" in data[:80]
    assert set(_triangles(data)["attribute"].tolist()) == {0}


def test_stl_header_is_80_bytes_of_ascii() -> None:
    header = stl_bytes([part()])[:80]
    assert len(header) == 80
    assert header.rstrip(b"\0").isascii()


def test_stl_normals_are_unit_and_point_outwards() -> None:
    body = part(transform=Transform.from_parts((5.0, -3.0, 20.0), (10.0, 20.0, 30.0)))
    records = _triangles(stl_bytes([body]))
    normals = records["normal"].astype(np.float64)
    assert np.linalg.norm(normals, axis=1) == pytest.approx(1.0, abs=1e-6)
    centre = body.world_vertices().mean(axis=0)
    centroids = records["corners"].astype(np.float64).mean(axis=1)
    assert (np.einsum("ij,ij->i", normals, centroids - centre) > 0.0).all()


def test_stl_normals_of_a_stretched_part_are_unit_and_axis_aligned() -> None:
    body = part(transform=Transform.from_parts((0.0, 0.0, 0.0), (0.0, 0.0, 0.0), (3.0, 1.0, 0.5)))
    normals = _triangles(stl_bytes([body]))["normal"].astype(np.float64)
    assert np.linalg.norm(normals, axis=1) == pytest.approx(1.0, abs=1e-6)
    assert {tuple(np.abs(n).round(6)) for n in normals} == {
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
    }


def test_a_degenerate_triangle_has_a_zero_normal_and_no_warning() -> None:
    mesh = TriMesh(
        np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0], [0, 1, 0]], dtype=np.float64),
        np.array([[0, 1, 2], [0, 1, 3]], dtype=np.int32),  # the first one is a line
    )
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        records = _triangles(stl_bytes([part(mesh=mesh)]))
    assert records["normal"][0].tolist() == [0.0, 0.0, 0.0]
    assert records["normal"][1].tolist() == [0.0, 0.0, 1.0]


def test_stl_corners_are_the_placed_coordinates() -> None:
    body = part(transform=Transform.from_parts((100.0, 50.0, 7.0), (0.0, 0.0, 90.0)))
    corners = _triangles(stl_bytes([body]))["corners"].astype(np.float64)
    expected = body.world_vertices()[body.mesh.faces]
    assert corners == pytest.approx(expected, abs=1e-4)
    assert corners.reshape(-1, 3).min(axis=0) == pytest.approx(body.world_bounds()[0], abs=1e-4)


def test_several_bodies_come_out_in_order() -> None:
    a = part("a", Transform.from_parts((0.0, 0.0, 0.0)), mesh=box_mesh(10, 10, 10))
    b = part("b", Transform.from_parts((100.0, 0.0, 0.0)), mesh=box_mesh(4, 4, 4))
    records = _triangles(stl_bytes([a, b]))
    assert len(records) == 24
    first, second = records["corners"][:12], records["corners"][12:]
    assert first[..., 0].max() == pytest.approx(5.0, abs=1e-5)
    assert second[..., 0].min() == pytest.approx(98.0, abs=1e-5)
    reverse = _triangles(stl_bytes([b, a]))
    assert reverse["corners"][:12][..., 0].min() == pytest.approx(98.0, abs=1e-5)


def test_a_closed_part_stays_closed_and_keeps_its_volume() -> None:
    body = part(
        transform=Transform.from_parts((12.3, -4.5, 6.7), (17.0, 33.0, 71.0), (1.3, 0.7, 2.1))
    )
    mesh = _mesh_of(stl_bytes([body]))
    assert mesh.is_watertight
    assert mesh.volume == pytest.approx(body.volume_mm3(), rel=1e-5)


def test_two_bodies_keep_their_volumes_together() -> None:
    a = part("a", Transform.from_parts((0.0, 0.0, 0.0), (11.0, 22.0, 33.0)))
    b = part("b", Transform.from_parts((80.0, 0.0, 0.0), (0.0, 0.0, 45.0)))
    mesh = _mesh_of(stl_bytes([a, b]))
    assert mesh.volume == pytest.approx(a.volume_mm3() + b.volume_mm3(), rel=1e-5)
    assert len(mesh.split(only_watertight=True)) == 2


@settings(deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    rotation=st.tuples(*[st.floats(-180.0, 180.0)] * 3),
    scale=st.tuples(*[st.floats(0.2, 5.0)] * 3),
    shift=st.tuples(*[st.floats(-200.0, 200.0)] * 3),
)
def test_any_placement_stays_closed_with_its_volume_and_bounds(
    rotation: tuple[float, float, float],
    scale: tuple[float, float, float],
    shift: tuple[float, float, float],
) -> None:
    body = part(transform=Transform.from_parts(shift, rotation, scale))
    mesh = _mesh_of(stl_bytes([body]))
    assert mesh.is_watertight
    assert mesh.volume == pytest.approx(body.volume_mm3(), rel=1e-4)
    lo, hi = body.world_bounds()
    tolerance = 1e-4 * (1.0 + float(np.abs(np.concatenate([lo, hi])).max()))
    assert mesh.bounds[0] == pytest.approx(lo, abs=tolerance)
    assert mesh.bounds[1] == pytest.approx(hi, abs=tolerance)


# ============================================================ export_models: files
def test_stl_is_written_and_counted(tmp_path: Path) -> None:
    target = tmp_path / "out.stl"
    result = export_models([part("a"), part("b")], {}, target)
    assert result == ModelExport(parts=2, left_out=())
    assert target.read_bytes() == stl_bytes([part("a"), part("b")])


@pytest.mark.parametrize("name", ["OUT.STL", "out.Stl", "out.stl"])
def test_stl_suffix_in_any_case_is_accepted(tmp_path: Path, name: str) -> None:
    export_models([part()], {}, tmp_path / name)
    assert (tmp_path / name).is_file()


def test_an_existing_file_is_replaced_and_only_the_target_is_left(tmp_path: Path) -> None:
    target = tmp_path / "out.stl"
    target.write_bytes(b"old")
    export_models([part()], {}, target)
    assert target.read_bytes() != b"old"
    assert list(tmp_path.iterdir()) == [target]


def test_no_parts_is_refused_with_a_message(tmp_path: Path) -> None:
    target = tmp_path / "out.stl"
    target.write_bytes(b"keep")
    with pytest.raises(ModelExportError, match="no parts"):
        export_models([], {}, target)
    assert target.read_bytes() == b"keep"


@pytest.mark.parametrize("name", ["out.obj", "out", "out.gcode", "out.3mf", "out.stl.txt"])
def test_an_unknown_suffix_is_refused_and_nothing_is_written(tmp_path: Path, name: str) -> None:
    with pytest.raises(ModelExportError, match="Unsupported"):
        export_models([part()], {}, tmp_path / name)
    assert list(tmp_path.iterdir()) == []


def test_only_mesh_parts_cannot_be_written_as_step(tmp_path: Path) -> None:
    target = tmp_path / "out.step"
    target.write_bytes(b"keep")
    mesh_part = part("mesh", source=SourceRef("mesh.stl", 0))
    with pytest.raises(ModelExportError, match="CAD"):
        export_models([mesh_part, part("none")], {"mesh.stl": tmp_path / "mesh.stl"}, target)
    assert target.read_bytes() == b"keep"
    assert list(tmp_path.iterdir()) == [target]


def test_a_part_whose_source_is_not_known_counts_as_a_mesh_part(tmp_path: Path) -> None:
    with pytest.raises(ModelExportError, match="CAD"):
        export_models([cad_part()], {}, tmp_path / "out.step")


def test_an_unwritable_target_is_a_readable_error(tmp_path: Path) -> None:
    with pytest.raises(ModelExportError, match="could not be written"):
        export_models([part()], {}, tmp_path / "missing_folder" / "out.stl")


# ------------------------------------------------------------------------ cad_source
def test_cad_source_finds_cad_files_only(tmp_path: Path) -> None:
    step, mesh = tmp_path / "a.STEP", tmp_path / "a.stl"
    sources = {"a.step": step, "a.stl": mesh}
    assert cad_source(part(source=SourceRef("a.step")), sources) == step
    assert cad_source(part(source=SourceRef("a.stl")), sources) is None
    assert cad_source(part(source=SourceRef("other.step")), sources) is None
    assert cad_source(part(), sources) is None
    for suffix in (".stp", ".IGES", ".igs", ".brep"):
        sources = {"x": tmp_path / f"x{suffix}"}
        assert cad_source(part(source=SourceRef("x")), sources) == sources["x"]


# ---------------------------------------------------------------- the job for the worker
def test_part_names_are_cleaned_for_the_file(tmp_path: Path) -> None:
    body = cad_part("Cu\x00be\u202e\x1b[31m\n")
    job = model_export._part_job(body, tmp_path / "cube.step")
    assert job.name == "Cube[31m"
    assert model_export._part_job(cad_part("\x00\u202e"), tmp_path / "c.step").name == "part"


def test_a_y_up_part_gets_the_axis_change_in_its_matrix(tmp_path: Path) -> None:
    body = cad_part(up_axis="Y", transform=Transform.from_parts((1.0, 2.0, 3.0)))
    job = model_export._part_job(body, tmp_path / "c.step")
    matrix = np.array(job.matrix).reshape(4, 4)
    # (x, y, z) in the file becomes (x, -z, y) before the part's own placement.
    assert (matrix @ [1.0, 2.0, 3.0, 1.0])[:3] == pytest.approx([1.0 + 1.0, 2.0 - 3.0, 3.0 + 2.0])
    z_up = model_export._part_job(cad_part(transform=body.transform), tmp_path / "c.step")
    assert np.array(z_up.matrix).reshape(4, 4) == pytest.approx(body.transform.matrix)


def test_the_job_names_the_source_and_body_index(tmp_path: Path) -> None:
    job = model_export._part_job(cad_part(index=3), tmp_path / "c.step")
    assert job.body_index == 3
    assert Path(job.source).is_absolute()
    assert Path(job.source).name == "c.step"


# ========================================================================= STEP in-process
@pytest.fixture
def cube(models_dir: Path) -> Path:
    return models_dir / CUBE


def _measure(path: Path) -> tuple[float, F64, F64, F64]:
    """Volume, bounds and centre of mass of everything in a STEP file."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    shape = read_cad_shape(path)
    props, box = GProp_GProps(), Bnd_Box()
    BRepGProp.VolumeProperties_s(shape, props)
    BRepBndLib.AddOptimal_s(shape, box, False, False)
    lo, hi = np.array(box.CornerMin().Coord()), np.array(box.CornerMax().Coord())
    c = props.CentreOfMass()
    return float(props.Mass()), lo, hi, np.array([c.X(), c.Y(), c.Z()])


def _vertices(path: Path) -> F64:
    """The corners of a shape made of straight edges (the chamfer cuts one corner off)."""
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_VERTEX
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    explorer = TopExp_Explorer(read_cad_shape(path), TopAbs_VERTEX)
    points = []
    while explorer.More():
        p = BRep_Tool.Pnt_s(TopoDS.Vertex(explorer.Current()))
        points.append([p.X(), p.Y(), p.Z()])
        explorer.Next()
    return np.array(points)


def _step(tmp_path: Path, source: Path, *parts: tuple[str, Transform | None, int]) -> Path:
    """Write a STEP file with ``run``; each part is (name, placement, body index)."""
    jobs = tuple(
        PartJob(
            name=name,
            source=str(source),
            body_index=index,
            matrix=tuple(float(v) for v in (placement or Transform.identity()).matrix.ravel()),
        )
        for name, placement, index in parts
    )
    out = tmp_path / STEP_NAME
    run(ExportJob(1, jobs), out)
    return out


def test_the_unplaced_cube_round_trips(tmp_path: Path, cube: Path) -> None:
    """The file's own cube has a chamfer on one corner, so its volume is not 1000."""
    volume, lo, hi, centre = _measure(_step(tmp_path, cube, ("Cube", None, 0)))
    original = _measure(cube)
    assert volume == pytest.approx(original[0], rel=1e-9)
    assert 800.0 < volume < 1000.0
    assert lo == pytest.approx([-5.0, -5.0, 0.0], abs=1e-5)
    assert hi == pytest.approx([5.0, 5.0, 10.0], abs=1e-5)
    assert centre == pytest.approx(original[3], abs=1e-6)


@pytest.mark.parametrize(
    ("placement", "volume_factor"),
    [
        (Transform.from_parts((30.0, 40.0, 2.0)), 1.0),
        (Transform.from_parts((0.0, 0.0, 0.0), (20.0, 35.0, 50.0)), 1.0),
        (Transform.from_parts((10.0, 0.0, 5.0), (0.0, 0.0, 90.0), (2.0, 2.0, 2.0)), 8.0),
        (Transform.from_parts((0.0, 0.0, 0.0), (0.0, 0.0, 0.0), (1.0, 3.0, 1.0)), 3.0),
        (Transform.from_parts((5.0, 6.0, 7.0), (30.0, 0.0, 15.0), (2.0, 1.0, 0.5)), 1.0),
    ],
    ids=["moved", "rotated", "uniform", "stretched", "rotated-stretched"],
)
def test_a_placed_cube_has_the_expected_volume_bounds_and_centre(
    tmp_path: Path, cube: Path, placement: Transform, volume_factor: float
) -> None:
    base_volume, _lo, _hi, base_centre = _measure(cube)
    measured, lo, hi, centre = _measure(_step(tmp_path, cube, ("Cube", placement, 0)))
    corners = placement.apply(_vertices(cube))
    assert measured == pytest.approx(base_volume * volume_factor, rel=1e-6)
    assert lo == pytest.approx(corners.min(axis=0), abs=1e-4)
    assert hi == pytest.approx(corners.max(axis=0), abs=1e-4)
    assert centre == pytest.approx(placement.apply(base_centre[None])[0], abs=1e-4)


def test_two_placed_copies_of_one_body_are_two_solids(tmp_path: Path, cube: Path) -> None:
    out = _step(
        tmp_path,
        cube,
        ("Cube A", Transform.from_parts((0.0, 0.0, 0.0)), 0),
        ("Cube B", Transform.from_parts((50.0, 0.0, 0.0), (0.0, 0.0, 45.0)), 0),
    )
    assert [kind for kind, _shape in split_bodies(read_cad_shape(out))] == ["solid", "solid"]
    volume, lo, hi, _c = _measure(out)
    assert volume == pytest.approx(2 * _measure(cube)[0], rel=1e-6)
    assert lo[0] == pytest.approx(-5.0, abs=1e-4)
    assert hi[0] > 50.0
    text = out.read_text(encoding="ascii")
    assert "Cube A" in text
    assert "Cube B" in text


def test_a_file_with_several_bodies_gives_the_one_asked_for(tmp_path: Path, cube: Path) -> None:
    two = _step(
        tmp_path,
        cube,
        ("first", Transform.from_parts((0.0, 0.0, 0.0)), 0),
        ("second", Transform.from_parts((100.0, 0.0, 0.0)), 0),
    )
    out = tmp_path / "again" / STEP_NAME
    out.parent.mkdir()
    run(ExportJob(1, (PartJob("second again", str(two), 1, tuple(np.eye(4).ravel())),)), out)
    _volume, lo, hi, _c = _measure(out)
    assert lo[0] == pytest.approx(95.0, abs=1e-4)
    assert hi[0] == pytest.approx(105.0, abs=1e-4)


def test_part_names_with_non_ascii_letters_survive_in_the_file(tmp_path: Path, cube: Path) -> None:
    """OpenCascade 8 writes them as UTF-8 (not as the ``\\X2\\`` escapes of ISO 10303-21)."""
    name = "W\u00fcrfel \u65e5\u672c"
    out = _step(tmp_path, cube, (name, None, 0))
    assert f"'{name}'" in out.read_bytes().decode("utf-8")


def test_a_body_index_that_is_gone_is_an_error(tmp_path: Path, cube: Path) -> None:
    with pytest.raises(ValueError, match="no longer has this body"):
        _step(tmp_path, cube, ("Cube", None, 4))


# ===================================================================== STEP through the worker
def _body_from_file(
    path: Path, placement: Transform, *, up_axis: str = "Z", index: int = 0, name: str = "Cube"
) -> Body:
    imported = import_file(path, up_axis="Y" if up_axis == "Y" else "Z").bodies[index]
    return cad_part(name, placement, index=index, up_axis=up_axis, mesh=imported.mesh)


def _exported_mesh(path: Path) -> trimesh.Trimesh:
    bodies = import_file(path).bodies
    meshes = [trimesh.Trimesh(b.mesh.vertices, b.mesh.faces, process=False) for b in bodies]
    joined = trimesh.util.concatenate(meshes)
    assert isinstance(joined, trimesh.Trimesh)
    return joined


@pytest.mark.slow
@pytest.mark.parametrize(
    "placement",
    [
        Transform.from_parts((30.0, 40.0, 2.0)),
        Transform.from_parts((0.0, 0.0, 0.0), (20.0, 35.0, 50.0)),
        Transform.from_parts((10.0, 0.0, 5.0), (0.0, 0.0, 90.0), (2.0, 2.0, 2.0)),
        Transform.from_parts((0.0, 0.0, 0.0), (0.0, 0.0, 0.0), (1.0, 3.0, 1.0)),
    ],
    ids=["moved", "rotated", "uniform", "stretched"],
)
def test_step_through_the_worker_matches_the_placed_body(
    tmp_path: Path, cube: Path, placement: Transform
) -> None:
    body = _body_from_file(cube, placement)
    target = tmp_path / "out.step"
    result = export_models([body], {"cube.step": cube}, target)
    assert result == ModelExport(1, ())
    mesh = _exported_mesh(target)
    lo, hi = body.world_bounds()
    assert mesh.bounds[0] == pytest.approx(lo, abs=1e-3)
    assert mesh.bounds[1] == pytest.approx(hi, abs=1e-3)
    assert mesh.volume == pytest.approx(body.volume_mm3(), rel=1e-4)
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.slow
def test_a_y_up_source_comes_out_as_placed(tmp_path: Path, cube: Path) -> None:
    placement = Transform.from_parts((20.0, 10.0, 0.0), (0.0, 0.0, 30.0))
    body = _body_from_file(cube, placement, up_axis="Y")
    target = tmp_path / "out.stp"
    export_models([body], {"cube.step": cube}, target)
    mesh = _exported_mesh(target)
    lo, hi = body.world_bounds()
    assert mesh.bounds[0] == pytest.approx(lo, abs=1e-3)
    assert mesh.bounds[1] == pytest.approx(hi, abs=1e-3)
    assert mesh.volume == pytest.approx(body.volume_mm3(), rel=1e-4)


@pytest.mark.slow
def test_a_second_body_of_a_file_and_two_copies_of_one(tmp_path: Path, cube: Path) -> None:
    two = _step(tmp_path, cube, ("a", None, 0), ("b", Transform.from_parts((100.0, 0.0, 0.0)), 0))
    source = tmp_path / "two.step"
    two.replace(source)
    second = _body_from_file(source, Transform.from_parts((0.0, 30.0, 0.0)), index=1)
    first = _body_from_file(source, Transform.from_parts((0.0, -30.0, 0.0)), index=0)
    copy = _body_from_file(source, Transform.from_parts((0.0, 60.0, 0.0)), index=1, name="Copy")
    target = tmp_path / "out" / "parts.STEP"
    target.parent.mkdir()
    result = export_models([second, first, copy], {"cube.step": source}, target)
    assert result.parts == 3
    mesh = _exported_mesh(target)
    assert mesh.volume == pytest.approx(
        second.volume_mm3() + first.volume_mm3() + copy.volume_mm3(), rel=1e-4
    )
    assert mesh.bounds[1][0] == pytest.approx(105.0, abs=1e-3)  # the second body sits at x 100


@pytest.mark.slow
def test_left_out_names_the_mesh_parts(tmp_path: Path, cube: Path, models_dir: Path) -> None:
    cad = _body_from_file(cube, Transform.from_parts((0.0, 0.0, 0.0)))
    stl = models_dir / "10mm_Orientation_Test_Cube.STL"
    mesh_body = part("Mesh part", source=SourceRef("cube.stl", 0))
    target = tmp_path / "out.step"
    result = export_models(
        [cad, mesh_body, part("loose")], {"cube.step": cube, "cube.stl": stl}, target
    )
    assert result == ModelExport(1, ("Mesh part", "loose"))
    assert _exported_mesh(target).volume == pytest.approx(cad.volume_mm3(), rel=1e-4)


@pytest.mark.slow
def test_the_file_holds_clean_part_names(tmp_path: Path, cube: Path) -> None:
    body = _body_from_file(cube, Transform.identity(), name="Cu\x00be\u202e\x1b\n")
    target = tmp_path / "out.step"
    export_models([body], {"cube.step": cube}, target)
    data = target.read_bytes()
    assert b"\x00" not in data
    assert b"\x1b" not in data
    assert b"'Cube'" in data


@pytest.mark.slow
def test_a_missing_source_file_is_a_readable_error_and_the_target_is_untouched(
    tmp_path: Path,
) -> None:
    target = tmp_path / "out.step"
    target.write_bytes(b"keep")
    with pytest.raises(ModelExportError, match="STEP file could not be made"):
        export_models([cad_part()], {"cube.step": tmp_path / "gone.step"}, target)
    assert target.read_bytes() == b"keep"
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.slow
def test_a_body_index_out_of_range_is_a_readable_error(tmp_path: Path, cube: Path) -> None:
    target = tmp_path / "out.step"
    target.write_bytes(b"keep")
    with pytest.raises(ModelExportError, match="no longer has this body"):
        export_models([cad_part(index=7)], {"cube.step": cube}, target)
    assert target.read_bytes() == b"keep"


@pytest.mark.slow
def test_a_corrupt_source_is_a_readable_error_and_the_target_is_untouched(tmp_path: Path) -> None:
    bad = tmp_path / "broken.step"
    bad.write_text("ISO-10303-21;\nthis is not a step file\n")
    target = tmp_path / "out.step"
    target.write_bytes(b"keep")
    with pytest.raises(ModelExportError) as info:
        export_models([cad_part()], {"cube.step": bad}, target)
    assert "STEP file could not be made" in str(info.value)
    assert "Traceback" not in str(info.value)
    assert target.read_bytes() == b"keep"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["broken.step", "out.step"]


@pytest.mark.slow
def test_a_timeout_stops_the_worker_with_a_message(tmp_path: Path, cube: Path) -> None:
    with pytest.raises(ModelExportError, match="longer than"):
        export_models([cad_part()], {"cube.step": cube}, tmp_path / "out.step", timeout_s=0.001)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.slow
def test_cancel_stops_the_worker_with_a_message(tmp_path: Path, cube: Path) -> None:
    stop = threading.Event()
    stop.set()
    with pytest.raises(ModelExportError, match="stopped"):
        export_models([cad_part()], {"cube.step": cube}, tmp_path / "out.step", cancel=stop)
    assert list(tmp_path.iterdir()) == []


def test_a_step_that_cannot_be_started_is_a_readable_error(
    tmp_path: Path, cube: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_a: Any, **_k: Any) -> Any:
        raise OSError("no process for you")

    monkeypatch.setattr(model_export, "run_contained", refuse)
    with pytest.raises(ModelExportError, match="could not be started"):
        export_models([cad_part()], {"cube.step": cube}, tmp_path / "out.step")
    assert list(tmp_path.iterdir()) == []


def test_a_worker_that_wrote_nothing_is_a_readable_error(
    tmp_path: Path, cube: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Done:
        returncode = 0

    monkeypatch.setattr(model_export, "run_contained", lambda *_a, **_k: Done())
    with pytest.raises(ModelExportError, match="read back"):
        export_models([cad_part()], {"cube.step": cube}, tmp_path / "out.step")


def test_a_worker_that_failed_without_a_report_names_its_exit_code(
    tmp_path: Path, cube: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Failed:
        returncode = 3

    monkeypatch.setattr(model_export, "run_contained", lambda *_a, **_k: Failed())
    with pytest.raises(ModelExportError, match="code 3"):
        export_models([cad_part()], {"cube.step": cube}, tmp_path / "out.step")


def test_the_job_file_is_json_the_worker_can_read(
    tmp_path: Path, cube: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[ExportJob] = []

    def spy(command: list[str], *, cwd: Path, **_k: Any) -> Any:
        seen.append(msgspec.json.decode((cwd / "job.json").read_bytes(), type=ExportJob))
        raise OSError("stop here")

    monkeypatch.setattr(model_export, "run_contained", spy)
    with pytest.raises(ModelExportError):
        export_models(
            [cad_part("A"), cad_part("B", Transform.from_parts((1.0, 2.0, 3.0)))],
            {"cube.step": cube},
            tmp_path / "out.step",
        )
    (job,) = seen
    assert [p.name for p in job.parts] == ["A", "B"]
    assert job.parts[1].matrix[3] == 1.0


# ===================================================== work folder, size cap, STL chunks
def test_stl_in_small_chunks_is_the_same_file(monkeypatch: pytest.MonkeyPatch) -> None:
    bodies = [
        part("a", Transform.from_parts((1.0, 2.0, 3.0), (10.0, 20.0, 30.0))),
        part("b", Transform.from_parts((50.0, 0.0, 0.0)), mesh=box_mesh(4, 5, 6)),
    ]
    whole = stl_bytes(bodies)
    for chunk in (1, 5, 11, 12, 13):
        monkeypatch.setattr(model_export, "STL_CHUNK", chunk)
        assert stl_bytes(bodies) == whole


def test_a_backslash_in_a_part_name_becomes_a_slash(tmp_path: Path, cube: Path) -> None:
    job = model_export._part_job(cad_part("a\\b\\"), cube)
    assert job.name == "a/b/"
    assert "\\" not in model_export._part_job(cad_part("\\"), cube).name


def test_a_name_with_a_backslash_is_written_to_the_step_file_with_a_slash(
    tmp_path: Path, cube: Path
) -> None:
    job = model_export._part_job(cad_part("part\\x\\N"), cube)
    out = tmp_path / STEP_NAME
    run(ExportJob(1, (job,)), out)
    text = out.read_bytes().decode("utf-8")
    assert "'part/x/N'" in text
    assert "\\N" not in text


def _spy_run(monkeypatch: pytest.MonkeyPatch, **result: Any) -> list[dict[str, Any]]:
    """Replace ``run_contained``: record its arguments, leave a STEP file when asked."""
    calls: list[dict[str, Any]] = []

    class Result:
        returncode = int(result.get("returncode", 0))

    def fake(command: list[str], **kwargs: Any) -> Any:
        calls.append(kwargs)
        if "file" in result:
            (kwargs["cwd"] / STEP_NAME).write_bytes(result["file"])
        if "raises" in result:
            raise result["raises"]
        return Result()

    monkeypatch.setattr(model_export, "run_contained", fake)
    return calls


def test_the_worker_folder_is_made_in_work_dir_and_nothing_is_left(
    tmp_path: Path, cube: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    calls = _spy_run(monkeypatch, file=b"STEP DATA")
    target = tmp_path / "out.step"
    export_models([cad_part()], {"cube.step": cube}, target, work_dir=work)
    assert calls[0]["cwd"].parent == work
    assert calls[0]["cwd"].name.startswith("anticline-export-")
    assert target.read_bytes() == b"STEP DATA"
    assert list(work.iterdir()) == []


@pytest.mark.parametrize(
    ("result", "message"),
    [
        ({"returncode": 2}, "STEP file could not be made"),
        ({"returncode": 0}, "read back"),
        ({"raises": OSError("no")}, "could not be started"),
        ({"raises": WorkerCancelledError("x")}, "stopped"),
        ({"raises": WorkerTimeoutError("x")}, "longer than"),
        ({"raises": WorkerOutputError("x")}, "would be larger than"),
    ],
)
def test_nothing_is_left_in_work_dir_after_a_failure_or_a_stop(
    tmp_path: Path,
    cube: Path,
    monkeypatch: pytest.MonkeyPatch,
    result: dict[str, Any],
    message: str,
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    _spy_run(monkeypatch, **result)
    with pytest.raises(ModelExportError, match=message):
        export_models([cad_part()], {"cube.step": cube}, tmp_path / "out.step", work_dir=work)
    assert list(work.iterdir()) == []
    assert not (tmp_path / "out.step").exists()


def test_the_worker_may_not_write_more_than_max_step_bytes(
    tmp_path: Path, cube: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(model_export, "MAX_STEP_BYTES", 12345)
    calls = _spy_run(monkeypatch, file=b"x")
    export_models([cad_part()], {"cube.step": cube}, tmp_path / "out.step")
    assert calls[0]["max_folder_bytes"] == 12345


def test_the_real_cap_is_256_mib() -> None:
    assert model_export.MAX_STEP_BYTES == 256 << 20


def test_a_file_over_the_cap_that_the_worker_finished_is_refused_too(
    tmp_path: Path, cube: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(model_export, "MAX_STEP_BYTES", 100)
    _spy_run(monkeypatch, file=b"x" * 500)
    target = tmp_path / "out.step"
    with pytest.raises(ModelExportError, match="would be larger than"):
        export_models([cad_part()], {"cube.step": cube}, target)
    assert not target.exists()


@pytest.mark.slow
def test_the_cap_stops_the_real_worker_and_leaves_nothing(tmp_path: Path, cube: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    target = tmp_path / "out.step"
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(model_export, "MAX_STEP_BYTES", 2000)
        with pytest.raises(ModelExportError, match="would be larger than"):
            export_models([cad_part()], {"cube.step": cube}, target, work_dir=work)
    assert not target.exists()
    assert list(work.iterdir()) == []


@pytest.mark.slow
def test_a_real_export_leaves_nothing_in_work_dir(tmp_path: Path, cube: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    export_models([cad_part()], {"cube.step": cube}, tmp_path / "out.step", work_dir=work)
    assert list(work.iterdir()) == []
    stop = threading.Event()
    stop.set()
    with pytest.raises(ModelExportError, match="stopped"):
        export_models(
            [cad_part()], {"cube.step": cube}, tmp_path / "x.step", work_dir=work, cancel=stop
        )
    assert list(work.iterdir()) == []


# =========================================================== the importer's public helpers
def test_checked_worker_file_accepts_a_plain_file(tmp_path: Path) -> None:
    (tmp_path / "manifest.json").write_text("{}")
    assert checked_worker_file(tmp_path, "manifest.json") == tmp_path / "manifest.json"


def test_checked_worker_file_refuses_a_missing_file_and_a_folder(tmp_path: Path) -> None:
    with pytest.raises(JsonFileError):
        checked_worker_file(tmp_path, "missing.json")
    (tmp_path / "folder.json").mkdir()
    with pytest.raises(JsonFileError):
        checked_worker_file(tmp_path, "folder.json")


def test_checked_worker_file_refuses_a_link(tmp_path: Path) -> None:
    target = tmp_path / "real.json"
    target.write_text("{}")
    link = tmp_path / "link.json"
    try:
        os.symlink(target, link)
    except OSError:
        pytest.skip("symbolic links are not available here")
    with pytest.raises(JsonFileError):
        checked_worker_file(tmp_path, "link.json")


def test_worker_error_reads_the_report_and_is_none_without_one(tmp_path: Path) -> None:
    assert worker_error(tmp_path) is None
    (tmp_path / "error.json").write_bytes(msgspec.json.encode(ErrorReport("ValueError: no good")))
    assert worker_error(tmp_path) == "ValueError: no good"
    (tmp_path / "error.json").write_bytes(b"not json")
    assert worker_error(tmp_path) is None
