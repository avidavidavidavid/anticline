"""Tests for the contained worker-process importer (S5 step 2; SEC-013..016)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import msgspec
import numpy as np
import pytest

from anticline.io import importer as importer_module
from anticline.io.import_worker import BodyRecord, Manifest, y_up_to_z_up
from anticline.io.importer import ModelImportError, clean_text, import_file, read_worker_output
from anticline.io.worker_process import WorkerTimeoutError, run_contained

# ------------------------------------------------------------------ real imports


def test_step_cube_imports_as_one_solid_with_cad_faces(models_dir: Path) -> None:
    result = import_file(models_dir / "10mm_Orientation_Test_Cube.STEP")
    assert len(result.bodies) == 1
    body = result.bodies[0]
    assert body.kind == "solid"
    assert int(body.face_ids.max()) + 1 == 9  # the cube's 9 B-rep faces
    lo, hi = body.mesh.bounds()
    assert lo.tolist() == pytest.approx([-5, -5, 0], abs=1e-6)
    assert hi.tolist() == pytest.approx([5, 5, 10], abs=1e-6)


def test_stl_imports_without_cad_faces(models_dir: Path) -> None:
    body = import_file(models_dir / "10mm_Orientation_Test_Cube.STL").bodies[0]
    assert body.kind == "solid"
    assert set(body.face_ids.tolist()) == {-1}


@pytest.mark.slow
def test_y_up_option_stands_the_part_up(models_dir: Path) -> None:
    z_up = import_file(models_dir / "10mm_Orientation_Test_Cube.STEP").bodies[0]
    y_up = import_file(models_dir / "10mm_Orientation_Test_Cube.STEP", up_axis="Y").bodies[0]
    assert y_up.mesh.vertices == pytest.approx(y_up_to_z_up(z_up.mesh.vertices))


@pytest.mark.slow
def test_open_surface_is_a_surface_body(models_dir: Path) -> None:
    body = import_file(models_dir / "wave_surface.STEP").bodies[0]
    assert body.kind == "surface"


@pytest.mark.slow
def test_corrupt_step_reports_the_worker_error(tmp_path: Path) -> None:
    bad = tmp_path / "broken.step"
    bad.write_text("ISO-10303-21;\nthis is not a step file\n")
    with pytest.raises(ModelImportError, match=r"broken\.step"):
        import_file(bad)


@pytest.mark.slow
def test_obj_references_are_never_opened(tmp_path: Path) -> None:
    # SEC-015: a UNC mtllib must not be resolved (it would contact the host).
    obj = tmp_path / "tri.obj"
    unc = "\\\\127.0.0.1\\share\\a.mtl"
    obj.write_text(f"mtllib {unc}\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
    body = import_file(obj).bodies[0]
    assert len(body.mesh.faces) == 1


# ------------------------------------------------------------------ refusals


def test_unsupported_type(tmp_path: Path) -> None:
    f = tmp_path / "notes.txt"
    f.write_text("x")
    with pytest.raises(ModelImportError, match="unsupported file type"):
        import_file(f)


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ModelImportError, match="cannot read"):
        import_file(tmp_path / "missing.step")


def test_directory_named_like_a_model(tmp_path: Path) -> None:
    folder = tmp_path / "folder.step"
    folder.mkdir()
    with pytest.raises(ModelImportError, match="not a regular file"):
        import_file(folder)


def test_timeout_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    f = tmp_path / "slow.stl"
    f.write_text("solid x\nendsolid x\n")

    def hang(*args: Any, **kwargs: Any) -> None:
        raise WorkerTimeoutError("stopped after 1 s")

    monkeypatch.setattr(importer_module, "run_contained", hang)
    with pytest.raises(ModelImportError, match="longer than"):
        import_file(f, timeout_s=1.0)


# ------------------------------------------------------------------ contained worker


def _base_python(code: str) -> list[str]:
    base = getattr(sys, "_base_executable", None) or sys.executable
    return [base, "-I", "-S", "-c", code]


@pytest.mark.slow
def test_contained_worker_is_killed_on_timeout(tmp_path: Path) -> None:
    with pytest.raises(WorkerTimeoutError):
        run_contained(_base_python("import time; time.sleep(30)"), cwd=tmp_path, timeout_s=1.0)


@pytest.mark.slow
def test_contained_worker_memory_is_capped(tmp_path: Path) -> None:
    result = run_contained(
        _base_python("x = bytearray(800_000_000); print(len(x))"),
        cwd=tmp_path,
        timeout_s=30.0,
        memory_limit=200 << 20,
    )
    assert result.returncode != 0


def test_worker_output_is_bounded_to_a_tail(tmp_path: Path) -> None:
    code = "import sys; sys.stderr.write('x' * 100000 + 'END')"
    result = run_contained(_base_python(code), cwd=tmp_path, timeout_s=30.0)
    assert result.returncode == 0
    assert len(result.stderr_tail) <= 4096
    assert result.stderr_tail.endswith("END")


# ------------------------------------------------------------------ worker output validation


def _write_output(folder: Path, arrays: dict[str, Any], record: BodyRecord | None = None) -> None:
    for name, array in arrays.items():
        np.save(folder / name, array, allow_pickle=True)
    rec = record or BodyRecord(
        name="b",
        kind="solid",
        vertices="body_0_vertices.npy",
        faces="body_0_faces.npy",
        face_ids="body_0_face_ids.npy",
    )
    manifest = Manifest(schema_version=1, source="x.step", up_axis="Z", bodies=(rec,))
    (folder / "manifest.json").write_bytes(msgspec.json.encode(manifest))


def _good_arrays() -> dict[str, Any]:
    return {
        "body_0_vertices.npy": np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype=np.float64),
        "body_0_faces.npy": np.array([[0, 1, 2]], dtype=np.int32),
        "body_0_face_ids.npy": np.array([0], dtype=np.int32),
    }


def test_valid_output_loads(tmp_path: Path) -> None:
    _write_output(tmp_path, _good_arrays())
    result = read_worker_output(tmp_path, Path("x.step"))
    assert len(result.bodies) == 1
    assert result.bodies[0].mesh.faces.tolist() == [[0, 1, 2]]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"body_0_faces.npy": np.array([[0, 1, 3]], dtype=np.int32)}, "out-of-range"),
        ({"body_0_faces.npy": np.array([[0, 1, 2]], dtype=np.int64)}, "data type"),
        ({"body_0_vertices.npy": np.array([[0, 0, 0], [1, 0, 0], [0, np.nan, 0]])}, "non-finite"),
        ({"body_0_vertices.npy": np.zeros((3, 2))}, "shape"),
        ({"body_0_face_ids.npy": np.array([0, 1], dtype=np.int32)}, "mismatched"),
        ({"body_0_face_ids.npy": np.array([-2], dtype=np.int32)}, "out-of-range"),
        ({"body_0_vertices.npy": np.array([object()], dtype=object)}, "data type"),
    ],
)
def test_bad_output_is_refused(tmp_path: Path, change: dict[str, Any], message: str) -> None:
    arrays = _good_arrays()
    arrays.update(change)
    _write_output(tmp_path, arrays)
    with pytest.raises(ModelImportError, match=message):
        read_worker_output(tmp_path, Path("x.step"))


@pytest.mark.parametrize(
    "name", ["../escape.npy", "C:/x.npy", "body_0_vertices.npy.exe", "other.npy"]
)
def test_unexpected_file_names_are_refused(tmp_path: Path, name: str) -> None:
    record = BodyRecord(
        name="b",
        kind="solid",
        vertices=name,
        faces="body_0_faces.npy",
        face_ids="body_0_face_ids.npy",
    )
    _write_output(tmp_path, _good_arrays(), record)
    with pytest.raises(ModelImportError, match="unexpected file name"):
        read_worker_output(tmp_path, Path("x.step"))


def test_missing_manifest(tmp_path: Path) -> None:
    with pytest.raises(ModelImportError, match="no usable result"):
        read_worker_output(tmp_path, Path("x.step"))


def test_lying_npy_header_is_refused(tmp_path: Path) -> None:
    _write_output(tmp_path, _good_arrays())
    path = tmp_path / "body_0_vertices.npy"
    # The header claims more rows than the file holds.
    path.write_bytes(path.read_bytes().replace(b"(3, 3)", b"(9, 3)"))
    with pytest.raises(ModelImportError, match="wrong size"):
        read_worker_output(tmp_path, Path("x.step"))


def test_zip_posing_as_npy_is_refused(tmp_path: Path) -> None:
    _write_output(tmp_path, _good_arrays())
    np.savez(tmp_path / "fake.npz", a=np.zeros(3))
    (tmp_path / "body_0_vertices.npy").write_bytes((tmp_path / "fake.npz").read_bytes())
    with pytest.raises(ModelImportError, match=r"unreadable|unsupported"):
        read_worker_output(tmp_path, Path("x.step"))


def test_planted_link_is_refused(tmp_path: Path) -> None:
    _write_output(tmp_path, _good_arrays())
    real = tmp_path / "elsewhere.npy"
    (tmp_path / "body_0_vertices.npy").rename(real)
    try:
        (tmp_path / "body_0_vertices.npy").symlink_to(real)
    except OSError:
        pytest.skip("creating symlinks needs developer mode or admin rights here")
    with pytest.raises(ModelImportError, match="not a plain file"):
        read_worker_output(tmp_path, Path("x.step"))


def test_manifest_version_is_checked(tmp_path: Path) -> None:
    _write_output(tmp_path, _good_arrays())
    manifest = msgspec.json.decode((tmp_path / "manifest.json").read_bytes())
    manifest["schema_version"] = 99
    (tmp_path / "manifest.json").write_bytes(msgspec.json.encode(manifest))
    with pytest.raises(ModelImportError, match="version"):
        read_worker_output(tmp_path, Path("x.step"))


def test_body_count_is_capped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(importer_module, "MAX_BODIES", 0)
    _write_output(tmp_path, _good_arrays())
    with pytest.raises(ModelImportError, match="bodies"):
        read_worker_output(tmp_path, Path("x.step"))


def test_requested_up_axis_is_reported_not_the_manifests(tmp_path: Path) -> None:
    _write_output(tmp_path, _good_arrays())  # the manifest says "Z"
    assert read_worker_output(tmp_path, Path("x.step"), up_axis="Y").up_axis == "Y"


def test_names_are_cleaned() -> None:
    assert clean_text("evil\u202ename\x00\n") == "evilname"
    assert len(clean_text("x" * 1000)) == 200


def test_y_up_rotation() -> None:
    up = np.array([[0.0, 1.0, 0.0], [0.0, 0.0, 1.0]])
    assert y_up_to_z_up(up).tolist() == [[0.0, 0.0, 1.0], [0.0, -1.0, 0.0]]
