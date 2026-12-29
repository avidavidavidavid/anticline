"""Several build plates in project files: save, open, hostile input (ADR-0027, schema 3)."""

from __future__ import annotations

import json
import struct
import zipfile
from pathlib import Path
from typing import Any

import msgspec
import numpy as np
import pytest

from anticline.io.importer import MAX_NAME_CHARS
from anticline.io.project_codec import open_project_file, save_project_file
from anticline.io.project_file import (
    ONE_PLATE_SCHEMA_VERSION,
    PROJECT_SCHEMA_VERSION,
    ProjectFileError,
    SettingsDoc,
)
from anticline.model.body import Body, BodyKind, Role, SourceRef
from anticline.model.placement import set_position
from anticline.model.primitives import Shape, SurfaceSpec, surface_body
from anticline.model.project import MAX_PLATES, Plate, Project
from anticline.model.transform import Transform

NEW_KEYS = ("plates", "active_plate")


def _out(tmp_path: Path) -> Path:
    folder = tmp_path / "out"
    folder.mkdir()
    return folder


def _surface(body_id: str, x: float = 0.0, shape: Shape = Shape.PLANE) -> Body:
    spec = SurfaceSpec(shape, 30.0, 20.0, height_mm=1.0 if shape is Shape.DOME else 0.0)
    return set_position(surface_body(spec, body_id, f"name {body_id}"), x, 10.0, 0.0)


def _saved_json(path: Path) -> dict[str, Any]:
    with zipfile.ZipFile(path) as archive:
        doc: dict[str, Any] = json.loads(archive.read("project.json"))
    return doc


def _roundtrip(tmp_path: Path, project: Project) -> Any:
    path = tmp_path / "p.anticline"
    assert save_project_file(path, project, {}, SettingsDoc()) == []
    return open_project_file(path, _out(tmp_path))


def _several() -> Project:
    return Project(
        plates=(
            Plate(bodies=(_surface("a", 5.0), _surface("b", 6.0, Shape.DOME)), name="Base"),
            Plate(plate_type="smooth_pei"),  # empty plate in the middle
            Plate(bodies=(_surface("c", 7.0),), plate_type="cool_plate", name=""),
        ),
        active=2,
    )


# ---------------------------------------------------------- what is written
def test_one_unnamed_plate_is_written_as_schema_2_without_the_new_keys(tmp_path: Path) -> None:
    project = Project(plates=(Plate(bodies=(_surface("a"),), plate_type="smooth_pei"),))
    path = tmp_path / "p.anticline"
    save_project_file(path, project, {}, SettingsDoc())
    raw = _saved_json(path)
    assert raw["schema_version"] == ONE_PLATE_SCHEMA_VERSION == 2
    assert raw["plate_type"] == "smooth_pei"
    assert not any(key in raw for key in NEW_KEYS)
    assert all("plate" not in body for body in raw["bodies"])


def test_an_empty_default_project_is_still_schema_2(tmp_path: Path) -> None:
    path = tmp_path / "p.anticline"
    save_project_file(path, Project(), {}, SettingsDoc())
    raw = _saved_json(path)
    assert raw["schema_version"] == 2
    assert not any(key in raw for key in NEW_KEYS)


def test_several_plates_are_written_as_schema_3(tmp_path: Path) -> None:
    path = tmp_path / "p.anticline"
    save_project_file(path, _several(), {}, SettingsDoc())
    raw = _saved_json(path)
    assert raw["schema_version"] == PROJECT_SCHEMA_VERSION == 3
    assert "plate_type" not in raw
    assert raw["active_plate"] == 2
    assert [p["plate_type"] for p in raw["plates"]] == [
        "textured_pei",
        "smooth_pei",
        "cool_plate",
    ]
    assert raw["plates"][0]["name"] == "Base"
    assert [(b["id"], b["plate"]) for b in raw["bodies"]] == [("a", 0), ("b", 0), ("c", 2)]


def test_one_named_plate_is_written_as_schema_3(tmp_path: Path) -> None:
    project = Project(plates=(Plate(bodies=(_surface("a"),), name="Only"),))
    path = tmp_path / "p.anticline"
    save_project_file(path, project, {}, SettingsDoc())
    raw = _saved_json(path)
    assert raw["schema_version"] == 3
    assert "plate_type" not in raw
    assert raw["active_plate"] == 0
    assert raw["plates"] == [{"plate_type": "textured_pei", "name": "Only"}]
    assert raw["bodies"][0]["plate"] == 0
    opened = open_project_file(path, _out(tmp_path))
    assert opened.project.plates[0].name == "Only"


# ----------------------------------------------------------------- round trip
def test_several_plates_round_trip_with_generated_surfaces(tmp_path: Path) -> None:
    project = _several()
    opened = _roundtrip(tmp_path, project)
    assert opened.warnings == ()
    got = opened.project
    assert got.active == 2
    assert got.machine_id == project.machine_id
    assert [(p.name, p.plate_type) for p in got.plates] == [
        ("Base", "textured_pei"),
        ("", "smooth_pei"),
        ("", "cool_plate"),
    ]
    assert [[b.id for b in p.bodies] for p in got.plates] == [["a", "b"], [], ["c"]]
    for old, new in zip(project.bodies, got.bodies, strict=True):
        assert new.generated == old.generated
        np.testing.assert_allclose(new.transform.matrix, old.transform.matrix, atol=1e-9)


@pytest.mark.parametrize("active", [0, 1, 2])
def test_the_active_plate_is_kept(tmp_path: Path, active: int) -> None:
    opened = _roundtrip(tmp_path, _several().with_active(active))
    assert opened.project.active == active


def test_a_second_save_of_an_opened_project_is_the_same(tmp_path: Path) -> None:
    first = _roundtrip(tmp_path, _several())
    again = tmp_path / "again"
    again.mkdir()
    reopened = _roundtrip(again, first.project)
    assert reopened.project == first.project
    assert reopened.project.active == first.project.active


def test_all_plates_empty_round_trips(tmp_path: Path) -> None:
    project = Project(plates=(Plate(), Plate(name="x"), Plate()), active=1)
    got = _roundtrip(tmp_path, project).project
    assert [p.bodies for p in got.plates] == [(), (), ()]
    assert got.active == 1
    assert got.plates[1].name == "x"


def test_body_order_within_a_plate_follows_the_saved_order(tmp_path: Path) -> None:
    project = Project(
        plates=(Plate(bodies=(_surface("z"), _surface("a"))), Plate(bodies=(_surface("m"),)))
    )
    got = _roundtrip(tmp_path, project).project
    assert [b.id for b in got.plates[0].bodies] == ["z", "a"]


def test_max_plates_round_trip(tmp_path: Path) -> None:
    project = Project(plates=(Plate(),) * MAX_PLATES, active=MAX_PLATES - 1)
    got = _roundtrip(tmp_path, project).project
    assert len(got.plates) == MAX_PLATES
    assert got.active == MAX_PLATES - 1


def _write_stl(path: Path, offset: float) -> Path:
    """A one-triangle binary STL (enough for the importer)."""
    data = bytearray(b"plate test".ljust(80, b"\0") + struct.pack("<I", 4))
    tetra = np.array([[0, 0, 0], [10, 0, 0], [0, 10, 0], [0, 0, 10]], dtype=np.float32) + offset
    for a, b, c in ((0, 2, 1), (0, 1, 3), (1, 2, 3), (0, 3, 2)):
        data += struct.pack("<3f", 0.0, 0.0, 0.0)
        for i in (a, b, c):
            data += struct.pack("<3f", *tetra[i])
        data += b"\0\0"
    path.write_bytes(bytes(data))
    return path


@pytest.mark.slow
def test_one_source_used_by_bodies_on_two_plates(tmp_path: Path) -> None:
    from anticline.io.importer import import_file

    stl = _write_stl(tmp_path / "tet.stl", 0.0)
    imported = import_file(stl).bodies[0]

    def body(body_id: str, x: float) -> Body:
        return Body(
            id=body_id,
            name=body_id,
            kind=BodyKind.SOLID,
            role=Role.PART,
            mesh=imported.mesh,
            face_ids=imported.face_ids,
            transform=Transform.from_parts((x, 0.0, 0.0)),
            source=SourceRef("tet.stl", 0, "Z"),
        )

    project = Project(
        plates=(
            Plate(bodies=(body("p1", 10.0),)),
            Plate(bodies=(body("p2", 20.0), body("p3", 30.0)), name="Second"),
        ),
        active=1,
    )
    path = tmp_path / "p.anticline"
    assert save_project_file(path, project, {"tet.stl": stl}, SettingsDoc()) == []
    with zipfile.ZipFile(path) as archive:
        assert [n for n in archive.namelist() if n.startswith("sources/")] == ["sources/0.stl"]
    opened = open_project_file(path, _out(tmp_path))
    assert opened.warnings == ()
    got = opened.project
    assert [[b.id for b in p.bodies] for p in got.plates] == [["p1"], ["p2", "p3"]]
    assert got.active == 1
    assert got.plates[1].name == "Second"
    for old, new in zip(project.bodies, got.bodies, strict=True):
        np.testing.assert_allclose(new.transform.matrix, old.transform.matrix, atol=1e-9)
        assert len(new.mesh.faces) == 4
        assert new.source is not None
        assert new.source.file == "src-0"


# --------------------------------------------------------- hostile plate names
def _tampered(tmp_path: Path, edit: Any) -> Path:
    """Save ``_several()``, then rewrite its project.json with ``edit(raw)``."""
    path = tmp_path / "good.anticline"
    save_project_file(path, _several(), {}, SettingsDoc())
    raw = _saved_json(path)
    edit(raw)
    bad = tmp_path / "bad.anticline"
    with zipfile.ZipFile(bad, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("project.json", msgspec.json.encode(raw))
    return bad


def test_control_characters_and_bidi_overrides_are_cleaned_from_plate_names(
    tmp_path: Path,
) -> None:
    def edit(raw: dict[str, Any]) -> None:
        raw["plates"][0]["name"] = "Ba\x00s\x1be\u202e\n\u2066"

    opened = open_project_file(_tampered(tmp_path, edit), _out(tmp_path))
    assert opened.project.plates[0].name == "Base"


def test_a_very_long_plate_name_is_cut(tmp_path: Path) -> None:
    def edit(raw: dict[str, Any]) -> None:
        raw["plates"][0]["name"] = "n" * 100_000

    opened = open_project_file(_tampered(tmp_path, edit), _out(tmp_path))
    assert opened.project.plates[0].name == "n" * MAX_NAME_CHARS


def test_a_plate_name_of_only_control_characters_becomes_unnamed(tmp_path: Path) -> None:
    def edit(raw: dict[str, Any]) -> None:
        raw["plates"][1]["name"] = "\u202e\x00"

    opened = open_project_file(_tampered(tmp_path, edit), _out(tmp_path))
    assert opened.project.plates[1].name == ""
    assert opened.project.plate_label(1) == "Plate 2"


# ------------------------------------------------------------ hostile structure
@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda raw: raw.__setitem__("schema_version", 2), "no plate type"),
        (lambda raw: raw.__setitem__("schema_version", 4), "newer Anticline"),
        (lambda raw: raw.__setitem__("plate_type", "textured_pei"), "both"),
        (lambda raw: raw.pop("plates"), "plates"),
        (lambda raw: raw.pop("active_plate"), "plates"),
        (lambda raw: raw.__setitem__("plates", []), "plates"),
        (
            lambda raw: raw.__setitem__(
                "plates", [{"plate_type": "textured_pei"}] * (MAX_PLATES + 1)
            ),
            "plates",
        ),
        (lambda raw: raw.__setitem__("active_plate", -1), "active plate"),
        (lambda raw: raw.__setitem__("active_plate", 3), "active plate"),
        (lambda raw: raw["bodies"][0].__setitem__("plate", -1), "doesn't exist"),
        (lambda raw: raw["bodies"][0].__setitem__("plate", 3), "doesn't exist"),
        (lambda raw: raw["bodies"][0].pop("plate"), "doesn't exist"),
        (lambda raw: raw["plates"][0].__setitem__("plate_type", "../x"), "plate type"),
        (lambda raw: raw["plates"][0].__setitem__("plate_type", "textured_pei\n"), "plate type"),
        (lambda raw: raw.__setitem__("machine_id", "a1_mini\n"), "machine id"),
        # The version is judged before the fields, which a newer file may have more of.
        (lambda raw: raw.update(schema_version=4, beds=[]), "newer Anticline"),
        (lambda raw: raw["plates"][0].__setitem__("extra", 1), "extra"),
    ],
)
def test_malformed_plate_data_is_refused_on_open(tmp_path: Path, edit: Any, message: str) -> None:
    with pytest.raises(ProjectFileError, match=message):
        open_project_file(_tampered(tmp_path, edit), _out(tmp_path))


def test_a_version_2_file_with_the_new_keys_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "one.anticline"
    save_project_file(path, Project(plates=(Plate(bodies=(_surface("a"),)),)), {}, SettingsDoc())
    for key, value in (("plates", [{"plate_type": "textured_pei"}]), ("active_plate", 0)):
        raw = _saved_json(path)
        raw[key] = value
        bad = tmp_path / f"bad-{key}.anticline"
        with zipfile.ZipFile(bad, "w") as archive:
            archive.writestr("project.json", msgspec.json.encode(raw))
        with pytest.raises(ProjectFileError, match="schema 3"):
            open_project_file(bad, _fresh(tmp_path, key))


def _fresh(tmp_path: Path, name: str) -> Path:
    folder = tmp_path / f"out-{name}"
    folder.mkdir()
    return folder


# ----------------------------------------------------------------- body limit
def test_the_body_limit_counts_over_all_plates_on_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from anticline.io import project_file

    monkeypatch.setattr(project_file, "MAX_BODIES", 3)
    path = tmp_path / "p.anticline"
    save_project_file(path, _several(), {}, SettingsDoc())  # three bodies: allowed
    assert len(open_project_file(path, _out(tmp_path)).project.bodies) == 3
    four = Project(
        plates=(
            Plate(bodies=(_surface("a"), _surface("b"))),
            Plate(bodies=(_surface("c"), _surface("d"))),
        )
    )
    save_project_file(path, four, {}, SettingsDoc())
    with pytest.raises(ProjectFileError, match="too many"):
        open_project_file(path, _fresh(tmp_path, "four"))
