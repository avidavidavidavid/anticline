"""Tests for saving a ``Project`` to ``.anticline`` and opening it again (S5 step 5)."""

from __future__ import annotations

import dataclasses
import shutil
import threading
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import msgspec
import numpy as np
import pytest

from anticline.io import project_codec as codec_module
from anticline.io.project_codec import open_project_file, save_project_file
from anticline.io.project_file import (
    ONE_PLATE_SCHEMA_VERSION,
    BodyDoc,
    ProjectDoc,
    ProjectFileError,
    SettingsDoc,
    source_doc,
    write_project,
)
from anticline.model.anchors import set_anchor_mode, set_modifier_infill, set_modifier_walls
from anticline.model.body import AnchorMode, Role, SourceRef
from anticline.model.placement import set_position, set_rotation
from anticline.model.project import Plate, Project
from anticline.ui.startup import DEV_MODELS_DIR, load_dev_models

CUBE = "10mm_Orientation_Test_Cube.STEP"
SETTINGS = SettingsDoc(presets={"process": "0.20mm Standard"}, edits={"process": {"wall_loops": 3}})


def _dev_project() -> tuple[Project, dict[str, Path]]:
    bodies, problems = load_dev_models()
    assert not problems
    roof = set_rotation(bodies[1], (0.0, 30.0, 45.0))
    project = Project(
        plates=(
            Plate(
                bodies=(bodies[0], set_position(roof, 120.0, 80.0)),
            ),
        )
    )
    sources = {
        b.source.file: DEV_MODELS_DIR / b.source.file for b in bodies if b.source is not None
    }
    return project, sources


def _out(tmp_path: Path) -> Path:
    folder = tmp_path / "out"
    folder.mkdir()
    return folder


def test_round_trip_restores_bodies_and_settings(tmp_path: Path) -> None:
    project, sources = _dev_project()
    path = tmp_path / "plate.anticline"
    assert save_project_file(path, project, sources, SETTINGS) == []
    opened = open_project_file(path, _out(tmp_path))
    assert opened.warnings == ()
    assert opened.settings == SETTINGS
    before, after = project.plate.bodies, opened.project.plate.bodies
    assert [b.id for b in after] == [b.id for b in before]
    for old, new in zip(before, after, strict=True):
        assert (new.name, new.kind, new.role, new.visible) == (
            old.name,
            old.kind,
            old.role,
            old.visible,
        )
        np.testing.assert_array_equal(new.transform.matrix, old.transform.matrix)
        assert new.mesh == old.mesh
        np.testing.assert_array_equal(new.face_ids, old.face_ids)
        assert new.source is not None
        assert opened.sources[new.source.file].is_file()


def test_sources_are_renumbered_and_shared(tmp_path: Path) -> None:
    project, sources = _dev_project()
    cube = project.plate.bodies[0]
    copy = dataclasses.replace(cube, id="body-9")  # a second body from the same file
    project = project.with_plate(project.plate.with_body(copy))
    path = tmp_path / "plate.anticline"
    save_project_file(path, project, sources, SettingsDoc())
    with zipfile.ZipFile(path) as archive:
        assert archive.namelist() == ["project.json", "sources/0.step", "sources/1.step"]
        doc = msgspec.json.decode(archive.read("project.json"), type=ProjectDoc)
    assert [s.id for s in doc.sources] == ["src-0", "src-1"]
    assert [s.name for s in doc.sources] == [CUBE, "Sloped_roof_test_piece.STEP"]
    assert [b.source for b in doc.bodies] == ["src-0", "src-1", "src-0"]
    opened = open_project_file(path, _out(tmp_path))
    assert len(opened.project.plate.bodies) == 3
    assert set(opened.sources) == {"src-0", "src-1"}


def test_machine_and_plate_type_are_saved(tmp_path: Path) -> None:
    project, sources = _dev_project()
    plate = Plate(bodies=project.plate.bodies, plate_type="smooth_pei")
    project = Project(plates=(plate,), machine_id="other_printer")
    path = tmp_path / "plate.anticline"
    save_project_file(path, project, sources, SettingsDoc())
    opened = open_project_file(path, _out(tmp_path)).project
    assert (opened.machine_id, opened.plate.plate_type) == ("other_printer", "smooth_pei")


def test_bodies_without_a_known_source_are_skipped_with_a_warning(tmp_path: Path) -> None:
    project, sources = _dev_project()
    roof = project.plate.bodies[1]
    orphan = dataclasses.replace(roof, source=SourceRef("elsewhere.step", 0))
    project = project.with_plate(project.plate.with_body(orphan))
    path = tmp_path / "plate.anticline"
    warnings = save_project_file(path, project, sources, SettingsDoc())
    assert len(warnings) == 1
    assert roof.name in warnings[0]
    opened = open_project_file(path, _out(tmp_path))
    assert [b.id for b in opened.project.plate.bodies] == [project.plate.bodies[0].id]


def _write_doc(tmp_path: Path, bodies: tuple[BodyDoc, ...], source: Path) -> Path:
    doc = ProjectDoc(
        schema_version=ONE_PLATE_SCHEMA_VERSION,
        machine_id="a1_mini",
        plate_type="textured_pei",
        bodies=bodies,
        sources=(source_doc("src-0", 0, source),),
    )
    path = tmp_path / "plate.anticline"
    write_project(path, doc, {"src-0": source})
    return path


IDENTITY = tuple(float(v) for v in np.eye(4).ravel())
MIRROR = tuple(float(v) for v in np.diag([-1.0, 1.0, 1.0, 1.0]).ravel())


def _body_doc(body_id: str, **kw: object) -> BodyDoc:
    values: dict[str, object] = {
        "id": body_id,
        "name": "Cube‮",  # a bidi override is dropped from the name
        "kind": "solid",
        "role": "part",
        "source": "src-0",
        "body_index": 0,
        "matrix": IDENTITY,
    }
    values.update(kw)
    return msgspec.convert(values, BodyDoc)


def test_bad_bodies_are_skipped_and_the_rest_opens(tmp_path: Path) -> None:
    path = _write_doc(
        tmp_path,
        (
            _body_doc("body-1"),
            _body_doc("body-2", body_index=4),
            _body_doc("body-3", matrix=MIRROR),
        ),
        DEV_MODELS_DIR / CUBE,
    )
    opened = open_project_file(path, _out(tmp_path))
    assert [b.id for b in opened.project.plate.bodies] == ["body-1"]
    assert opened.project.plate.bodies[0].name == "Cube"
    assert len(opened.warnings) == 2
    assert "body 5" in opened.warnings[0]
    assert "invalid placement" in opened.warnings[1]


def test_a_source_that_no_longer_imports_is_a_warning(tmp_path: Path) -> None:
    broken = tmp_path / "broken.step"
    broken.write_bytes(b"ISO-10303-21;\nnot really step\n")
    path = _write_doc(tmp_path, (_body_doc("body-1"),), broken)
    opened = open_project_file(path, _out(tmp_path), timeout_s=60)
    assert opened.project.plate.bodies == ()
    assert len(opened.warnings) == 1
    assert "broken.step: could not be re-imported" in opened.warnings[0]


def test_saving_copies_bytes_exactly(tmp_path: Path) -> None:
    src = tmp_path / "cube.step"
    shutil.copyfile(DEV_MODELS_DIR / CUBE, src)
    project, _sources = _dev_project()
    cube = project.plate.bodies[0]
    assert cube.source is not None
    only = Project(plates=(Plate(bodies=(cube,)),))
    path = tmp_path / "plate.anticline"
    save_project_file(path, only, {cube.source.file: src}, SettingsDoc())
    with zipfile.ZipFile(path) as archive:
        assert archive.read("sources/0.step") == src.read_bytes()


# ------------------------------------------------------------------ limits (SEC-019, SEC-023)


def test_cancel_stops_opening(tmp_path: Path) -> None:
    project, sources = _dev_project()
    path = tmp_path / "plate.anticline"
    save_project_file(path, project, sources, SettingsDoc())
    stop = threading.Event()
    stop.set()
    with pytest.raises(ProjectFileError, match="cancelled"):
        open_project_file(path, _out(tmp_path), cancel=stop)


def test_sources_past_the_deadline_are_reported(tmp_path: Path) -> None:
    project, sources = _dev_project()
    path = tmp_path / "plate.anticline"
    save_project_file(path, project, sources, SettingsDoc())
    opened = open_project_file(path, _out(tmp_path), deadline_s=0.0)
    assert opened.project.plate.bodies == ()
    assert opened.warnings == (
        f"{CUBE}: not opened (the project took too long)",
        "Sloped_roof_test_piece.STEP: not opened (the project took too long)",
    )


def test_triangle_budget_stops_further_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(codec_module, "MAX_PROJECT_TRIANGLES", 0)
    project, sources = _dev_project()
    path = tmp_path / "plate.anticline"
    save_project_file(path, project, sources, SettingsDoc())
    opened = open_project_file(path, _out(tmp_path))
    assert len(opened.project.plate.bodies) == 1  # the first source still opens
    assert opened.warnings == (
        "Sloped_roof_test_piece.STEP: not opened (the project is too large)",
    )


@pytest.mark.parametrize(
    ("matrix", "message"),
    [
        (np.diag([1.0, 1.0, 1.0, 1.0]) + np.eye(4, k=3) * 2e6, "out of range"),
        (np.diag([1e-4, 1.0, 1.0, 1.0]), "scale is out of range"),
        (np.diag([1e4, 1.0, 1.0, 1.0]), "scale is out of range"),
        (np.diag([1e300, 1e300, 1e300, 1.0]), "out of range"),
        (np.diag([-1.0, 1.0, 1.0, 1.0]), "mirror"),
    ],
)
def test_absurd_placements_are_refused(matrix: np.ndarray, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        codec_module._placement(tuple(float(v) for v in matrix.ravel()))


def test_source_names_survive_open_and_save(tmp_path: Path) -> None:
    project, sources = _dev_project()
    first = tmp_path / "first.anticline"
    save_project_file(first, project, sources, SettingsDoc())
    opened = open_project_file(first, _out(tmp_path))
    assert dict(opened.source_names) == {"src-0": CUBE, "src-1": "Sloped_roof_test_piece.STEP"}
    assert opened.sources["src-0"].name == "0.step"  # extracted under our own name
    second = tmp_path / "second.anticline"
    save_project_file(second, opened.project, opened.sources, SettingsDoc(), opened.source_names)
    with zipfile.ZipFile(second) as archive:
        doc = msgspec.json.decode(archive.read("project.json"), type=ProjectDoc)
    assert [s.name for s in doc.sources] == [CUBE, "Sloped_roof_test_piece.STEP"]


# ------------------------------------------------------------------ S12: anchors


def test_roof_face_anchor_round_trips(tmp_path: Path) -> None:
    """A project with the roof face anchored reopens with anchor_faces == {2}."""
    project, sources = _dev_project()
    roof = project.plate.bodies[1]
    anchored = dataclasses.replace(roof, anchor_faces=frozenset({2}))
    project = project.with_plate(project.plate.with_body(anchored))
    path = tmp_path / "plate.anticline"
    assert save_project_file(path, project, sources, SETTINGS) == []
    opened = open_project_file(path, _out(tmp_path))
    assert opened.warnings == ()
    after = opened.project.plate.bodies
    assert after[1].anchor_faces == frozenset({2})
    assert after[1].anchor_triangles == frozenset()
    assert after[0].anchor_faces == frozenset()


def test_anchor_triangles_round_trip(tmp_path: Path) -> None:
    """Picked STL-style anchor triangles are saved and restored."""
    project, sources = _dev_project()
    cube = dataclasses.replace(project.plate.bodies[0], anchor_triangles=frozenset({0, 3}))
    project = project.with_plate(project.plate.with_body(cube))
    path = tmp_path / "plate.anticline"
    save_project_file(path, project, sources, SETTINGS)
    opened = open_project_file(path, _out(tmp_path))
    assert opened.project.plate.bodies[0].anchor_triangles == frozenset({0, 3})


def test_older_project_without_anchor_fields_opens(tmp_path: Path) -> None:
    """A body entry without anchor fields opens with no anchors."""
    values = {
        "id": "body-1",
        "name": "Cube",
        "kind": "solid",
        "role": "part",
        "source": "src-0",
        "body_index": 0,
        "matrix": IDENTITY,
    }
    old = msgspec.convert(values, BodyDoc)
    path = _write_doc(tmp_path, (old,), DEV_MODELS_DIR / CUBE)
    opened = open_project_file(path, _out(tmp_path))
    body = opened.project.plate.bodies[0]
    assert not body.has_anchors


def test_stale_anchor_triangles_are_dropped_with_a_warning(tmp_path: Path) -> None:
    """Anchor triangles past the re-imported mesh are dropped and reported."""
    cube_tris = len(load_dev_models()[0][0].mesh.faces)
    path = _write_doc(
        tmp_path,
        (_body_doc("body-1", anchor_triangles=(1, cube_tris, cube_tris + 50)),),
        DEV_MODELS_DIR / CUBE,
    )
    opened = open_project_file(path, _out(tmp_path))
    assert opened.project.plate.bodies[0].anchor_triangles == frozenset({1})
    assert len(opened.warnings) == 1
    assert "no longer match" in opened.warnings[0]


@pytest.mark.parametrize("field", ["anchor_faces", "anchor_triangles"])
def test_malformed_anchors_are_refused_on_open(tmp_path: Path, field: str) -> None:
    """Negative anchor ids make the whole project unreadable."""
    path = _write_doc(tmp_path, (_body_doc("body-1", **{field: (-4,)}),), DEV_MODELS_DIR / CUBE)
    with pytest.raises(ProjectFileError, match="malformed anchors"):
        open_project_file(path, _out(tmp_path))


# ------------------------------------------------------------------ S16: per-anchor mode


@pytest.mark.parametrize("mode", list(AnchorMode))
def test_anchor_mode_round_trips(tmp_path: Path, mode: AnchorMode) -> None:
    project, sources = _dev_project()
    roof = set_anchor_mode(
        dataclasses.replace(project.plate.bodies[1], anchor_faces=frozenset({2})), mode
    )
    project = project.with_plate(project.plate.with_body(roof))
    path = tmp_path / "plate.anticline"
    assert save_project_file(path, project, sources, SETTINGS) == []
    opened = open_project_file(path, _out(tmp_path))
    after = opened.project.plate.bodies
    assert after[1].anchor_mode is mode
    assert after[0].anchor_mode is AnchorMode.BLEND_TO_FLAT


def test_older_project_without_anchor_mode_loads_as_blend_to_flat(tmp_path: Path) -> None:
    """A project.json written before S16 has no anchor_mode key."""
    path = _write_doc(tmp_path, (_body_doc("body-1"),), DEV_MODELS_DIR / CUBE)
    with zipfile.ZipFile(path) as archive:
        raw = msgspec.json.decode(archive.read("project.json"))
        members = {name: archive.read(name) for name in archive.namelist()}
    assert "anchor_mode" in raw["bodies"][0]
    del raw["bodies"][0]["anchor_mode"]
    members["project.json"] = msgspec.json.encode(raw)
    older = tmp_path / "older.anticline"
    with zipfile.ZipFile(older, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    opened = open_project_file(older, _out(tmp_path))
    assert opened.project.plate.bodies[0].anchor_mode is AnchorMode.BLEND_TO_FLAT


@pytest.mark.parametrize("bad", ["sideways", "", "BLEND_TO_FLAT", 3, None])
def test_a_bad_anchor_mode_is_refused(tmp_path: Path, bad: object) -> None:
    path = _write_doc(tmp_path, (_body_doc("body-1"),), DEV_MODELS_DIR / CUBE)
    with zipfile.ZipFile(path) as archive:
        raw = msgspec.json.decode(archive.read("project.json"))
        members = {name: archive.read(name) for name in archive.namelist()}
    raw["bodies"][0]["anchor_mode"] = bad
    members["project.json"] = msgspec.json.encode(raw)
    broken = tmp_path / "broken.anticline"
    with zipfile.ZipFile(broken, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    with pytest.raises(ProjectFileError, match="anchor_mode"):
        open_project_file(broken, _out(tmp_path))


def test_the_body_doc_rejects_an_unknown_mode() -> None:
    with pytest.raises(msgspec.ValidationError):
        _body_doc("body-1", anchor_mode="sideways")


# ------------------------------------------------------------------ S19: modifier infill


def _edit_project_json(path: Path, target: Path, edit: Callable[[dict[str, Any]], None]) -> Path:
    """Copy a project file with its ``project.json`` changed by ``edit``."""
    with zipfile.ZipFile(path) as archive:
        raw = msgspec.json.decode(archive.read("project.json"))
        members = {name: archive.read(name) for name in archive.namelist()}
    edit(raw["bodies"][0])
    members["project.json"] = msgspec.json.encode(raw)
    with zipfile.ZipFile(target, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return target


@pytest.mark.parametrize(
    ("density", "pattern"),
    [
        (60.0, "gyroid"),
        (60.0, "cubic"),
        (0.0, "grid"),
        (100.0, "rectilinear"),
        (37.5, None),
        (None, "gyroid"),
    ],
)
def test_modifier_infill_round_trips(
    tmp_path: Path, density: float | None, pattern: str | None
) -> None:
    project, sources = _dev_project()
    modifier = set_modifier_infill(
        dataclasses.replace(project.plate.bodies[1], role=Role.MODIFIER), density, pattern
    )
    project = project.with_plate(project.plate.with_body(modifier))
    path = tmp_path / "plate.anticline"
    assert save_project_file(path, project, sources, SETTINGS) == []
    after = open_project_file(path, _out(tmp_path)).project.plate.bodies
    assert after[1].role is Role.MODIFIER
    assert after[1].infill_density_pct == density
    assert after[1].infill_pattern == pattern
    assert after[0].infill_density_pct is None
    assert after[0].infill_pattern is None


def test_older_project_without_modifier_infill_loads_as_none(tmp_path: Path) -> None:
    path = _write_doc(tmp_path, (_body_doc("body-1"),), DEV_MODELS_DIR / CUBE)

    def drop(body: dict[str, Any]) -> None:
        body.pop("infill_density_pct", None)
        body.pop("infill_pattern", None)

    older = _edit_project_json(path, tmp_path / "older.anticline", drop)
    body = open_project_file(older, _out(tmp_path)).project.plate.bodies[0]
    assert body.infill_density_pct is None
    assert body.infill_pattern is None


@pytest.mark.parametrize("bad", [-0.1, 100.5, 1000.0, -50.0])
def test_a_density_outside_0_to_100_is_refused(tmp_path: Path, bad: float) -> None:
    path = _write_doc(tmp_path, (_body_doc("body-1"),), DEV_MODELS_DIR / CUBE)

    def put(body: dict[str, Any]) -> None:
        body["infill_density_pct"] = bad

    broken = _edit_project_json(path, tmp_path / "broken.anticline", put)
    with pytest.raises(ProjectFileError):
        open_project_file(broken, _out(tmp_path))


@pytest.mark.parametrize("bad", ["honeycomb", "", "GRID", 3])
def test_an_unknown_infill_pattern_is_refused(tmp_path: Path, bad: object) -> None:
    path = _write_doc(tmp_path, (_body_doc("body-1"),), DEV_MODELS_DIR / CUBE)

    def put(body: dict[str, Any]) -> None:
        body["infill_pattern"] = bad

    broken = _edit_project_json(path, tmp_path / "broken.anticline", put)
    with pytest.raises(ProjectFileError):
        open_project_file(broken, _out(tmp_path))


def test_the_body_doc_validates_modifier_infill() -> None:
    assert _body_doc("b", infill_density_pct=100.0, infill_pattern="grid").infill_pattern == "grid"
    with pytest.raises(msgspec.ValidationError):
        _body_doc("b", infill_density_pct=101.0)
    with pytest.raises(msgspec.ValidationError):
        _body_doc("b", infill_pattern="honeycomb")


@pytest.mark.parametrize("walls", [0, 1, 5, 100, None])
def test_modifier_walls_round_trip(tmp_path: Path, walls: int | None) -> None:
    project, sources = _dev_project()
    modifier = set_modifier_walls(
        dataclasses.replace(project.plate.bodies[1], role=Role.MODIFIER), walls
    )
    project = project.with_plate(project.plate.with_body(modifier))
    path = tmp_path / "plate.anticline"
    assert save_project_file(path, project, sources, SETTINGS) == []
    after = open_project_file(path, _out(tmp_path)).project.plate.bodies
    assert after[1].role is Role.MODIFIER
    assert after[1].wall_loops == walls
    assert after[0].wall_loops is None


def test_older_project_without_modifier_walls_loads_as_none(tmp_path: Path) -> None:
    path = _write_doc(tmp_path, (_body_doc("body-1"),), DEV_MODELS_DIR / CUBE)

    def drop(body: dict[str, Any]) -> None:
        body.pop("wall_loops", None)

    older = _edit_project_json(path, tmp_path / "older.anticline", drop)
    assert open_project_file(older, _out(tmp_path)).project.plate.bodies[0].wall_loops is None


@pytest.mark.parametrize("bad", [-1, 101, 1000])
def test_a_wall_count_outside_0_to_100_is_refused(tmp_path: Path, bad: int) -> None:
    path = _write_doc(tmp_path, (_body_doc("body-1"),), DEV_MODELS_DIR / CUBE)

    def put(body: dict[str, Any]) -> None:
        body["wall_loops"] = bad

    broken = _edit_project_json(path, tmp_path / "broken.anticline", put)
    with pytest.raises(ProjectFileError):
        open_project_file(broken, _out(tmp_path))


def test_the_body_doc_validates_modifier_walls() -> None:
    assert _body_doc("b", wall_loops=0).wall_loops == 0
    assert _body_doc("b", wall_loops=100).wall_loops == 100
    assert _body_doc("b").wall_loops is None
    with pytest.raises(msgspec.ValidationError):
        _body_doc("b", wall_loops=101)
    with pytest.raises(msgspec.ValidationError):
        _body_doc("b", wall_loops=-1)
