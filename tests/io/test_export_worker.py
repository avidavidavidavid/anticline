"""Tests for ``anticline.io.export_worker``: the job format, ``placed_shape`` and ``main``.

Everything runs in this process: OpenCascade is called directly and ``main`` is given a job
file, so no worker process is started.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import msgspec
import numpy as np
import pytest
from numpy.typing import NDArray
from OCP.TopoDS import TopoDS_Shape

from anticline.io import export_worker
from anticline.io.export_worker import (
    EXPORT_SCHEMA_VERSION,
    STEP_NAME,
    ExportJob,
    PartJob,
    main,
    placed_shape,
    run,
)
from anticline.io.import_worker import ErrorReport
from anticline.io.step_mesh import read_cad_shape, split_bodies
from anticline.model.transform import Transform

F64 = NDArray[np.float64]
CUBE = "10mm_Orientation_Test_Cube.STEP"
IDENTITY = tuple(float(v) for v in np.eye(4).ravel())


@pytest.fixture
def cube(models_dir: Path) -> Path:
    return (models_dir / CUBE).resolve()


@pytest.fixture
def shape(cube: Path) -> TopoDS_Shape:
    return split_bodies(read_cad_shape(cube))[0][1]


def _volume_and_centre(shape: TopoDS_Shape) -> tuple[float, F64]:
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    c = props.CentreOfMass()
    return float(props.Mass()), np.array([c.X(), c.Y(), c.Z()])


def _surface_types(shape: TopoDS_Shape) -> list[str]:
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    types: list[str] = []
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        types.append(str(BRepAdaptor_Surface(TopoDS.Face(explorer.Current())).GetType().name))
        explorer.Next()
    return types


def _matrix(placement: Transform) -> F64:
    return np.array(placement.matrix)


# --------------------------------------------------------------------- placed_shape
def test_a_rigid_matrix_moves_and_turns_without_changing_the_volume(shape: TopoDS_Shape) -> None:
    volume, centre = _volume_and_centre(shape)
    placement = Transform.from_parts((10.0, -20.0, 5.0), (30.0, 40.0, 50.0))
    moved_volume, moved_centre = _volume_and_centre(placed_shape(shape, _matrix(placement)))
    assert moved_volume == pytest.approx(volume, rel=1e-9)
    assert moved_centre == pytest.approx(placement.apply(centre[None])[0], abs=1e-6)


def test_identity_leaves_the_shape_as_it_is(shape: TopoDS_Shape) -> None:
    volume, centre = _volume_and_centre(shape)
    same_volume, same_centre = _volume_and_centre(placed_shape(shape, np.eye(4)))
    assert same_volume == pytest.approx(volume, rel=1e-12)
    assert same_centre == pytest.approx(centre, abs=1e-9)


@pytest.mark.parametrize("factor", [0.5, 2.0, 3.7])
def test_a_uniform_scale_changes_the_volume_by_its_cube_and_moves_the_centre(
    shape: TopoDS_Shape, factor: float
) -> None:
    volume, centre = _volume_and_centre(shape)
    placement = Transform.from_parts((1.0, 2.0, 3.0), (0.0, 0.0, 25.0), (factor,) * 3)
    out_volume, out_centre = _volume_and_centre(placed_shape(shape, _matrix(placement)))
    assert out_volume == pytest.approx(volume * factor**3, rel=1e-9)
    assert out_centre == pytest.approx(placement.apply(centre[None])[0], abs=1e-6)


@pytest.mark.parametrize("scale", [(2.0, 1.0, 1.0), (1.0, 0.5, 3.0), (1.5, 2.5, 0.8)])
def test_a_stretch_changes_the_volume_by_the_product_of_the_scales(
    shape: TopoDS_Shape, scale: tuple[float, float, float]
) -> None:
    volume, centre = _volume_and_centre(shape)
    placement = Transform.from_parts((4.0, 5.0, 6.0), (10.0, 20.0, 30.0), scale)
    out_volume, out_centre = _volume_and_centre(placed_shape(shape, _matrix(placement)))
    assert out_volume == pytest.approx(volume * math.prod(scale), rel=1e-6)
    assert out_centre == pytest.approx(placement.apply(centre[None])[0], abs=1e-4)


def test_planes_stay_planes_under_a_rotation_and_one_scale_for_all_axes(
    shape: TopoDS_Shape,
) -> None:
    before = _surface_types(shape)
    assert set(before) == {"GeomAbs_Plane"}
    placement = Transform.from_parts((1.0, 2.0, 3.0), (33.0, 44.0, 55.0), (2.5, 2.5, 2.5))
    assert _surface_types(placed_shape(shape, _matrix(placement))) == before


def test_a_stretch_gives_up_the_exact_planes(shape: TopoDS_Shape) -> None:
    """The general transform turns the faces into B-splines (the docstring says so)."""
    stretched = Transform.from_parts((0.0, 0.0, 0.0), (0.0, 0.0, 0.0), (2.0, 1.0, 1.0))
    types = _surface_types(placed_shape(shape, _matrix(stretched)))
    assert "GeomAbs_Plane" not in types


def test_a_nearly_uniform_scale_still_counts_as_uniform(shape: TopoDS_Shape) -> None:
    placement = Transform.from_parts((0.0, 0.0, 0.0), (0.0, 0.0, 10.0), (2.0, 2.0 + 1e-13, 2.0))
    assert set(_surface_types(placed_shape(shape, _matrix(placement)))) == {"GeomAbs_Plane"}


# ------------------------------------------------------------------------------ job format
def _job(**changes: Any) -> dict[str, Any]:
    job: dict[str, Any] = {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "parts": [
            {"name": "Cube", "source": "C:/x/cube.step", "body_index": 0, "matrix": IDENTITY}
        ],
    }
    job.update(changes)
    return job


def test_a_good_job_decodes() -> None:
    job = msgspec.json.decode(json.dumps(_job()).encode(), type=ExportJob)
    assert job.parts[0] == PartJob("Cube", "C:/x/cube.step", 0, IDENTITY)


@pytest.mark.parametrize(
    "bad",
    [
        _job(schema_version=2),
        _job(schema_version=0),
        _job(parts=[]),
        _job(extra=1),
        {"parts": _job()["parts"]},
        _job(parts=[{"name": "A", "source": "s", "body_index": -1, "matrix": IDENTITY}]),
        _job(parts=[{"name": "A", "source": "s", "body_index": 0, "matrix": IDENTITY[:15]}]),
        _job(parts=[{"name": "A", "source": "s", "body_index": 0, "matrix": (*IDENTITY, 1.0)}]),
        _job(parts=[{"name": "A", "source": "s", "body_index": 0, "matrix": IDENTITY, "x": 1}]),
        _job(parts=[{"name": "A", "source": "s", "matrix": IDENTITY}]),
        _job(parts=[{"name": 5, "source": "s", "body_index": 0, "matrix": IDENTITY}]),
        _job(parts="no"),
    ],
)
def test_a_bad_job_is_refused_by_the_schema(bad: dict[str, Any]) -> None:
    with pytest.raises(msgspec.ValidationError):
        msgspec.json.decode(json.dumps(bad).encode(), type=ExportJob)


# ------------------------------------------------------------------------------------ run
def _run_job(tmp_path: Path, source: Path, **part: Any) -> Path:
    values: dict[str, Any] = {"name": "Cube", "source": str(source), "body_index": 0}
    values["matrix"] = IDENTITY
    values.update(part)
    out = tmp_path / STEP_NAME
    run(ExportJob(1, (PartJob(**values),)), out)
    return out


def test_run_writes_a_step_file(tmp_path: Path, cube: Path) -> None:
    out = _run_job(tmp_path, cube)
    assert out.read_bytes().startswith(b"ISO-10303-21;")
    assert len(split_bodies(read_cad_shape(out))) == 1


def test_a_relative_source_is_refused_by_name_only(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=r"not a CAD file|could not be read") as info:
        _run_job(tmp_path, Path("some-folder") / CUBE)
    assert str(info.value) == f"{CUBE} is not a CAD file"
    assert "some-folder" not in str(info.value)


@pytest.mark.parametrize("name", ["part.stl", "part.obj", "part.txt", "part"])
def test_a_source_that_is_not_a_cad_file_is_refused_by_name_only(tmp_path: Path, name: str) -> None:
    source = tmp_path / "secret-folder" / name
    with pytest.raises(ValueError, match=r"not a CAD file|could not be read") as info:
        _run_job(tmp_path, source)
    assert str(info.value) == f"{name} is not a CAD file"
    assert "secret-folder" not in str(info.value)


def test_an_unreadable_source_names_the_file_only(tmp_path: Path) -> None:
    bad = tmp_path / "private-folder" / "broken.step"
    bad.parent.mkdir()
    bad.write_text("ISO-10303-21;\nnot a step file\n")
    with pytest.raises(ValueError, match=r"not a CAD file|could not be read") as info:
        _run_job(tmp_path, bad)
    assert "broken.step" in str(info.value)
    assert "private-folder" not in str(info.value)


def test_a_missing_source_names_the_file_only(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=r"not a CAD file|could not be read") as info:
        _run_job(tmp_path, tmp_path / "private-folder" / "gone.step")
    assert "gone.step" in str(info.value)
    assert "private-folder" not in str(info.value)
    assert str(tmp_path) not in str(info.value)


def test_a_source_is_read_once_for_all_its_parts(
    tmp_path: Path, cube: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reads: list[Path] = []
    real = export_worker._source_bodies

    def counting(path: Path) -> Any:
        reads.append(path)
        return real(path)

    monkeypatch.setattr(export_worker, "_source_bodies", counting)
    parts = tuple(PartJob(f"P{i}", str(cube), 0, IDENTITY) for i in range(3))
    run(ExportJob(1, parts), tmp_path / STEP_NAME)
    assert reads == [cube]


def test_a_body_index_that_is_gone_names_the_part(tmp_path: Path, cube: Path) -> None:
    with pytest.raises(ValueError, match="Cube: its CAD file no longer has this body"):
        _run_job(tmp_path, cube, body_index=5)


# ------------------------------------------------------------------------------------ main
def _write_job(folder: Path, content: bytes) -> Path:
    path = folder / "job.json"
    path.write_bytes(content)
    return path


def _error(folder: Path) -> str:
    report = msgspec.json.decode((folder / "error.json").read_bytes(), type=ErrorReport)
    return str(report.message)


@pytest.mark.parametrize("argv", [[], ["only-one"], ["a", "b", "c"]])
def test_wrong_arguments_are_a_usage_error(
    argv: list[str], capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    assert main(argv) == 64
    assert "usage" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_usage_error_without_a_stderr_is_still_64(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.stderr", None)
    assert main([]) == 64


def test_bad_json_is_exit_2_with_an_error_report(tmp_path: Path) -> None:
    job = _write_job(tmp_path, b"{not json")
    assert main([str(job), str(tmp_path)]) == 2
    assert _error(tmp_path)
    assert not (tmp_path / STEP_NAME).exists()


@pytest.mark.parametrize(
    "bad", [_job(schema_version=2), _job(parts=[]), {"unexpected": 1}, ["not", "a", "job"]]
)
def test_a_wrong_schema_is_exit_2_with_an_error_report(tmp_path: Path, bad: Any) -> None:
    job = _write_job(tmp_path, json.dumps(bad).encode())
    assert main([str(job), str(tmp_path)]) == 2
    assert _error(tmp_path)
    assert "Error" not in _error(tmp_path)
    assert not (tmp_path / STEP_NAME).exists()


def test_a_missing_job_file_is_exit_2_with_an_error_report(tmp_path: Path) -> None:
    assert main([str(tmp_path / "nope.json"), str(tmp_path)]) == 2
    assert (tmp_path / "error.json").is_file()


def test_a_job_that_is_too_big_is_exit_2(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(export_worker, "MAX_JOB_BYTES", 50)
    job = _write_job(tmp_path, json.dumps(_job()).encode())
    assert main([str(job), str(tmp_path)]) == 2
    assert _error(tmp_path) == "the export has too many parts"


def test_an_error_report_is_cut_to_a_sensible_length(tmp_path: Path) -> None:
    bad = _job(
        parts=[{"name": "x" * 5000, "source": "rel.step", "body_index": 0, "matrix": IDENTITY}]
    )
    job = _write_job(tmp_path, json.dumps(bad).encode())
    assert main([str(job), str(tmp_path)]) == 2
    assert len(_error(tmp_path)) <= 2000


def test_a_value_error_is_reported_without_its_type_and_with_the_file_name_only(
    tmp_path: Path,
) -> None:
    bad = _job(
        parts=[
            {
                "name": "A",
                "source": "some-folder/relative.step",
                "body_index": 0,
                "matrix": IDENTITY,
            }
        ]
    )
    job = _write_job(tmp_path, json.dumps(bad).encode())
    assert main([str(job), str(tmp_path)]) == 2
    assert _error(tmp_path) == "relative.step is not a CAD file"


def test_a_source_that_cannot_be_read_is_reported_by_its_name_only(tmp_path: Path) -> None:
    broken = tmp_path / "private" / "broken.step"
    broken.parent.mkdir()
    broken.write_text("not a step file")
    bad = _job(parts=[{"name": "A", "source": str(broken), "body_index": 0, "matrix": IDENTITY}])
    job = _write_job(tmp_path, json.dumps(bad).encode())
    assert main([str(job), str(tmp_path)]) == 2
    assert "broken.step" in _error(tmp_path)
    assert "private" not in _error(tmp_path)
    assert "ValueError" not in _error(tmp_path)


def test_a_good_job_is_exit_0_and_writes_the_step_file(tmp_path: Path, cube: Path) -> None:
    good = _job(parts=[{"name": "Cube", "source": str(cube), "body_index": 0, "matrix": IDENTITY}])
    job = _write_job(tmp_path, json.dumps(good).encode())
    assert main([str(job), str(tmp_path)]) == 0
    assert (tmp_path / STEP_NAME).read_bytes().startswith(b"ISO-10303-21;")
    assert not (tmp_path / "error.json").exists()
