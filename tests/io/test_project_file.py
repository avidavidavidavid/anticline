"""Tests for the ``.anticline`` archive: writing, and reading untrusted files safely (S5 step 5)."""

from __future__ import annotations

import contextlib
import hashlib
import tempfile
import warnings
import zipfile
from pathlib import Path
from typing import Any

import msgspec
import pytest
from hypothesis import HealthCheck, given
from hypothesis import settings as hyp_settings
from hypothesis import strategies as st

from anticline.io import project_file as project_file_module
from anticline.io.project_file import (
    MAX_DIRECTORY_BYTES,
    MAX_ENTRIES,
    ONE_PLATE_SCHEMA_VERSION,
    PROJECT_SCHEMA_VERSION,
    BodyDoc,
    PlateDoc,
    ProjectDoc,
    ProjectFileError,
    SettingsDoc,
    SourceDoc,
    plates_of,
    read_project,
    source_doc,
    write_project,
)
from anticline.model.project import MAX_PLATES

IDENTITY = (1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0)
STEP_BYTES = b"ISO-10303-21;\nHEADER;\nENDSEC;\nDATA;\nENDSEC;\nEND-ISO-10303-21;\n"


def _body(**kw: Any) -> BodyDoc:
    values: dict[str, Any] = {
        "id": "body-1",
        "name": "Cube",
        "kind": "solid",
        "role": "part",
        "source": "src-0",
        "body_index": 0,
        "matrix": IDENTITY,
    }
    values.update(kw)
    return BodyDoc(**values)


def _source(data: bytes = STEP_BYTES, **kw: Any) -> SourceDoc:
    values: dict[str, Any] = {
        "id": "src-0",
        "name": "cube.step",
        "member": "sources/0.step",
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    values.update(kw)
    return SourceDoc(**values)


def _doc(**kw: Any) -> ProjectDoc:
    values: dict[str, Any] = {
        "schema_version": ONE_PLATE_SCHEMA_VERSION,
        "machine_id": "a1_mini",
        "plate_type": "textured_pei",
        "bodies": (_body(),),
        "sources": (_source(),),
    }
    values.update(kw)
    return ProjectDoc(**values)


def _zip(path: Path, entries: dict[str, bytes], method: int = zipfile.ZIP_DEFLATED) -> Path:
    """Write an archive by hand (to build files our writer never would)."""
    with zipfile.ZipFile(path, "w", compression=method) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return path


def _project_bytes(doc: ProjectDoc) -> bytes:
    return msgspec.json.encode(doc)


def _read(path: Path, tmp_path: Path) -> Any:
    folder = tmp_path / "out"
    folder.mkdir(exist_ok=True)
    return read_project(path, folder)


# ------------------------------------------------------------------ round trip


def test_write_then_read_round_trips(tmp_path: Path) -> None:
    src = tmp_path / "cube.step"
    src.write_bytes(STEP_BYTES)
    doc = _doc(
        sources=(source_doc("src-0", 0, src),),
        settings=SettingsDoc(presets={"process": "0.20mm Standard"}, edits={"process": {"a": 1}}),
    )
    path = tmp_path / "p.anticline"
    write_project(path, doc, {"src-0": src})
    loaded = _read(path, tmp_path)
    assert loaded.doc == doc
    extracted = loaded.sources["src-0"]
    assert extracted.read_bytes() == STEP_BYTES
    assert extracted.name == "0.step"  # our name, never one from the file
    assert extracted.parent == tmp_path / "out"
    with zipfile.ZipFile(path) as archive:
        assert archive.namelist() == ["project.json", "sources/0.step"]


def test_source_doc_describes_the_file(tmp_path: Path) -> None:
    src = tmp_path / "Part.STEP"
    src.write_bytes(STEP_BYTES)
    doc = source_doc("src-3", 2, src)
    assert doc.member == "sources/2.step"
    assert doc.name == "Part.STEP"
    assert doc.size == len(STEP_BYTES)
    assert doc.sha256 == hashlib.sha256(STEP_BYTES).hexdigest()


def test_failed_write_keeps_the_old_file_and_leaves_no_temp(tmp_path: Path) -> None:
    path = tmp_path / "p.anticline"
    path.write_bytes(b"previous")
    with pytest.raises(ProjectFileError, match="missing"):
        write_project(path, _doc(), {"src-0": tmp_path / "gone.step"})
    assert path.read_bytes() == b"previous"
    assert [p.name for p in tmp_path.iterdir()] == ["p.anticline"]


def test_writer_refuses_a_bad_member_name(tmp_path: Path) -> None:
    src = tmp_path / "a.step"
    src.write_bytes(STEP_BYTES)
    doc = _doc(sources=(_source(member="../a.step"),))
    with pytest.raises(ProjectFileError, match="member"):
        write_project(tmp_path / "p.anticline", doc, {"src-0": src})


def test_unwritable_destination_is_a_project_error(tmp_path: Path) -> None:
    src = tmp_path / "a.step"
    src.write_bytes(STEP_BYTES)
    with pytest.raises(ProjectFileError, match="cannot write"):
        write_project(tmp_path / "missing" / "p.anticline", _doc(), {"src-0": src})


# ------------------------------------------------------------------ rejected files


def _valid_entries(doc: ProjectDoc | None = None) -> dict[str, bytes]:
    return {"project.json": _project_bytes(doc or _doc()), "sources/0.step": STEP_BYTES}


def test_valid_hand_built_archive_opens(tmp_path: Path) -> None:
    path = _zip(tmp_path / "p.anticline", _valid_entries())
    assert _read(path, tmp_path).doc == _doc()


@pytest.mark.parametrize(
    ("entries", "message"),
    [
        ({"other.json": b"{}"}, "project.json is missing"),
        ({"project.json": b"{not json"}, "project.json"),
        ({"project.json": _project_bytes(_doc()), "x": b""}, "missing from the project"),
        (_valid_entries(_doc(schema_version=PROJECT_SCHEMA_VERSION + 1)), "newer Anticline"),
        (_valid_entries(_doc(schema_version=0)), "schema_version"),
        (_valid_entries(_doc(bodies=(_body(source="src-9"),))), "unknown source"),
        (_valid_entries(_doc(bodies=(_body(matrix=(1.0,) * 15),))), "malformed placement"),
        (_valid_entries(_doc(bodies=(_body(body_index=-1),))), "malformed placement"),
        (_valid_entries(_doc(bodies=(_body(id="../../x"),))), "malformed body id"),
        (_valid_entries(_doc(bodies=(_body(id="b" * 65),))), "malformed body id"),
        (_valid_entries(_doc(bodies=(_body(), _body()))), "duplicate body ids"),
        (_valid_entries(_doc(machine_id="a1 mini; rm")), "machine id"),
        (_valid_entries(_doc(sources=(_source(member="sources/../0.step"),))), "bad source"),
        (_valid_entries(_doc(sources=(_source(member="sources/0.exe"),))), "bad source"),
        (_valid_entries(_doc(sources=(_source(id="a/b"),))), "bad source"),
        (_valid_entries(_doc(sources=(_source(sha256="00"),))), "bad source"),
        (_valid_entries(_doc(sources=(_source(), _source()))), "duplicate sources"),
        (_valid_entries(_doc(sources=(_source(sha256="0" * 64),))), "checksum mismatch"),
        (_valid_entries(_doc(sources=(_source(size=3),))), "size mismatch"),
    ],
)
def test_bad_contents_are_refused(tmp_path: Path, entries: dict[str, bytes], message: str) -> None:
    path = _zip(tmp_path / "p.anticline", entries)
    with pytest.raises(ProjectFileError, match=message):
        _read(path, tmp_path)


def test_unknown_fields_are_refused(tmp_path: Path) -> None:
    raw = msgspec.json.decode(_project_bytes(_doc()))
    raw["bodies"][0]["command"] = "calc.exe"
    path = _zip(tmp_path / "p.anticline", {"project.json": msgspec.json.encode(raw)})
    with pytest.raises(ProjectFileError, match="command"):
        _read(path, tmp_path)


def test_not_a_zip(tmp_path: Path) -> None:
    path = tmp_path / "p.anticline"
    path.write_bytes(b"PK\x03\x04 this is not really a zip")
    with pytest.raises(ProjectFileError, match="not a zip archive"):
        _read(path, tmp_path)


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ProjectFileError, match=r"nothing\.anticline: not a readable project"):
        _read(tmp_path / "nothing.anticline", tmp_path)


def test_failed_read_leaves_no_extracted_files(tmp_path: Path) -> None:
    second = _source(member="sources/1.step", id="src-1", sha256="0" * 64)
    doc = _doc(sources=(_source(), second))
    entries = {**_valid_entries(doc), "sources/1.step": STEP_BYTES}
    path = _zip(tmp_path / "p.anticline", entries)
    with pytest.raises(ProjectFileError, match="checksum mismatch"):
        _read(path, tmp_path)
    assert list((tmp_path / "out").iterdir()) == []


def test_archive_comment_is_fine(tmp_path: Path) -> None:
    path = tmp_path / "p.anticline"
    with zipfile.ZipFile(path, "w") as archive:
        archive.comment = b"made by hand"
        for name, data in _valid_entries().items():
            archive.writestr(name, data)
    assert _read(path, tmp_path).doc == _doc()


def _eocd_offset(data: bytes) -> int:
    return data.rindex(b"PK")


def test_zip64_is_refused_before_parsing(tmp_path: Path) -> None:
    # SEC-017: a ZIP64 directory could hold millions of records; refuse it unread.
    path = _zip(tmp_path / "p.anticline", _valid_entries())
    data = bytearray(path.read_bytes())
    eocd = _eocd_offset(bytes(data))
    data[eocd - 20 : eocd - 16] = b"PK"  # a ZIP64 locator in front of the record
    path.write_bytes(bytes(data))
    with pytest.raises(ProjectFileError, match="ZIP64"):
        _read(path, tmp_path)


@pytest.mark.parametrize(
    ("offset", "value", "message"),
    [
        (10, (MAX_ENTRIES + 1).to_bytes(2, "little"), "too many entries"),
        (12, (MAX_DIRECTORY_BYTES + 1).to_bytes(4, "little"), "directory is larger"),
    ],
)
def test_directory_size_is_checked_before_parsing(
    tmp_path: Path, offset: int, value: bytes, message: str
) -> None:
    path = _zip(tmp_path / "p.anticline", _valid_entries())
    data = bytearray(path.read_bytes())
    eocd = _eocd_offset(bytes(data))
    data[eocd + offset : eocd + offset + len(value)] = value
    path.write_bytes(bytes(data))
    with pytest.raises(ProjectFileError, match=message):
        _read(path, tmp_path)


def test_zip_bomb_ratio_is_refused(tmp_path: Path) -> None:
    zeros = bytes(4 << 20)
    doc = _doc(sources=(_source(zeros),))
    path = _zip(
        tmp_path / "p.anticline", {"project.json": _project_bytes(doc), "sources/0.step": zeros}
    )
    with pytest.raises(ProjectFileError, match="zip bomb"):
        _read(path, tmp_path)
    assert not (tmp_path / "out" / "0.step").exists()


def test_too_many_entries(tmp_path: Path) -> None:
    entries = _valid_entries()
    entries.update({f"pad/{i}": b"" for i in range(MAX_ENTRIES)})
    path = _zip(tmp_path / "p.anticline", entries, zipfile.ZIP_STORED)
    with pytest.raises(ProjectFileError, match="too many entries"):
        _read(path, tmp_path)


def test_duplicate_entry_names(tmp_path: Path) -> None:
    path = tmp_path / "p.anticline"
    with (
        warnings.catch_warnings(),
        zipfile.ZipFile(path, "w") as archive,
    ):
        warnings.simplefilter("ignore", UserWarning)  # zipfile warns about duplicates
        for name, data in _valid_entries().items():
            archive.writestr(name, data)
        archive.writestr("sources/0.step", b"swapped")
    with pytest.raises(ProjectFileError, match="duplicate entries"):
        _read(path, tmp_path)


def test_encrypted_entries_are_refused(tmp_path: Path) -> None:
    path = _zip(tmp_path / "p.anticline", _valid_entries())
    # zipfile won't write the "encrypted" flag, so set it in the central directory.
    data = bytearray(path.read_bytes())
    central = data.index(b"PK")
    data[central + 8] |= 0x1
    path.write_bytes(bytes(data))
    with pytest.raises(ProjectFileError, match="encrypted"):
        _read(path, tmp_path)


def test_other_compression_methods_are_refused(tmp_path: Path) -> None:
    path = _zip(tmp_path / "p.anticline", _valid_entries(), zipfile.ZIP_BZIP2)
    with pytest.raises(ProjectFileError, match="compression method"):
        _read(path, tmp_path)


# ------------------------------------------------------------------ robustness


def _valid_archive_bytes() -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        return _zip(Path(tmp) / "p.anticline", _valid_entries()).read_bytes()


VALID = _valid_archive_bytes()


def _open_bytes(data: bytes) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "p.anticline"
        path.write_bytes(data)
        folder = Path(tmp) / "out"
        folder.mkdir()
        with contextlib.suppress(ProjectFileError):
            read_project(path, folder)


@given(st.binary(max_size=2048))
# File I/O per example: timing varies with machine load, so no per-example deadline.
@hyp_settings(suppress_health_check=[HealthCheck.too_slow], deadline=None)
def test_random_bytes_only_raise_project_errors(data: bytes) -> None:
    _open_bytes(data)


@given(st.lists(st.tuples(st.integers(0, len(VALID) - 1), st.integers(0, 255)), max_size=8))
# File I/O per example: timing varies with machine load, so no per-example deadline.
@hyp_settings(suppress_health_check=[HealthCheck.too_slow], deadline=None)
def test_corrupted_projects_only_raise_project_errors(edits: list[tuple[int, int]]) -> None:
    data = bytearray(VALID)
    for position, value in edits:
        data[position] = value
    _open_bytes(bytes(data))


# ------------------------------------------------------------------ S12: anchors


def test_body_without_anchor_fields_still_decodes(tmp_path: Path) -> None:
    """An older project.json with no anchor fields opens, with empty anchors."""
    raw = msgspec.json.decode(_project_bytes(_doc()))
    del raw["bodies"][0]["anchor_faces"]
    del raw["bodies"][0]["anchor_triangles"]
    path = _zip(
        tmp_path / "p.anticline",
        {"project.json": msgspec.json.encode(raw), "sources/0.step": STEP_BYTES},
    )
    body = _read(path, tmp_path).doc.bodies[0]
    assert body.anchor_faces == ()
    assert body.anchor_triangles == ()


def test_anchors_round_trip_through_the_archive(tmp_path: Path) -> None:
    """Anchor ids written to the archive are read back unchanged."""
    src = tmp_path / "cube.step"
    src.write_bytes(STEP_BYTES)
    doc = _doc(
        bodies=(_body(anchor_faces=(2, 5), anchor_triangles=(0, 7)),),
        sources=(source_doc("src-0", 0, src),),
    )
    path = tmp_path / "p.anticline"
    write_project(path, doc, {"src-0": src})
    body = _read(path, tmp_path).doc.bodies[0]
    assert (body.anchor_faces, body.anchor_triangles) == ((2, 5), (0, 7))


@pytest.mark.parametrize("field", ["anchor_faces", "anchor_triangles"])
def test_negative_anchor_ids_are_refused(tmp_path: Path, field: str) -> None:
    """A negative anchor id is a malformed project."""
    entries = _valid_entries(_doc(bodies=(_body(**{field: (3, -1)}),)))
    path = _zip(tmp_path / "p.anticline", entries)
    with pytest.raises(ProjectFileError, match="malformed anchors"):
        _read(path, tmp_path)


@pytest.mark.parametrize("field", ["anchor_faces", "anchor_triangles"])
def test_too_many_anchor_ids_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    """More than MAX_ANCHOR_IDS ids on one body is refused; exactly the cap is fine."""
    monkeypatch.setattr(project_file_module, "MAX_ANCHOR_IDS", 3)
    ok = _zip(
        tmp_path / "ok.anticline", _valid_entries(_doc(bodies=(_body(**{field: (0, 1, 2)}),)))
    )
    assert _read(ok, tmp_path).doc.bodies[0] is not None
    entries = _valid_entries(_doc(bodies=(_body(**{field: (0, 1, 2, 3)}),)))
    path = _zip(tmp_path / "p.anticline", entries)
    with pytest.raises(ProjectFileError, match="malformed anchors"):
        _read(path, tmp_path)


# ------------------------------------------------------------ several plates (ADR-0027)


def _doc3(**kw: Any) -> ProjectDoc:
    """A valid schema 3 document: two plates, one body on the second."""
    values: dict[str, Any] = {
        "schema_version": 3,
        "plate_type": msgspec.UNSET,
        "plates": (PlateDoc(plate_type="textured_pei"), PlateDoc(plate_type="cool", name="Lid")),
        "active_plate": 1,
        "bodies": (_body(plate=1),),
    }
    values.update(kw)
    return _doc(**values)


def _raw(doc: ProjectDoc) -> dict[str, Any]:
    raw: dict[str, Any] = msgspec.json.decode(_project_bytes(doc))
    return raw


def _open_raw(tmp_path: Path, raw: dict[str, Any]) -> Any:
    path = _zip(
        tmp_path / "p.anticline",
        {"project.json": msgspec.json.encode(raw), "sources/0.step": STEP_BYTES},
    )
    return _read(path, tmp_path)


def test_schema_3_round_trips_through_the_archive(tmp_path: Path) -> None:
    src = tmp_path / "cube.step"
    src.write_bytes(STEP_BYTES)
    doc = _doc3(sources=(source_doc("src-0", 0, src),))
    path = tmp_path / "p.anticline"
    write_project(path, doc, {"src-0": src})
    loaded = _read(path, tmp_path)
    assert loaded.doc == doc
    assert plates_of(loaded.doc) == doc.plates


def test_plates_of_gives_the_one_plate_of_an_older_file() -> None:
    assert plates_of(_doc(plate_type="smooth")) == (PlateDoc(plate_type="smooth"),)


def test_unset_fields_are_left_out_of_the_json() -> None:
    raw = _raw(_doc())
    assert "plates" not in raw
    assert "active_plate" not in raw
    assert "plate" not in raw["bodies"][0]
    assert raw["plate_type"] == "textured_pei"


@pytest.mark.parametrize(
    "change",
    [
        {"plates": (PlateDoc(plate_type="textured_pei"),)},
        {"active_plate": 0},
        {"bodies": (_body(plate=0),)},
    ],
    ids=["plates", "active_plate", "body plate"],
)
@pytest.mark.parametrize("version", [1, 2])
def test_old_versions_may_not_use_the_plate_keys(
    tmp_path: Path, change: dict[str, Any], version: int
) -> None:
    path = _zip(tmp_path / "p.anticline", _valid_entries(_doc(schema_version=version, **change)))
    with pytest.raises(ProjectFileError, match="schema 3"):
        _read(path, tmp_path)


@pytest.mark.parametrize("version", [1, 2])
def test_old_versions_need_a_plate_type(tmp_path: Path, version: int) -> None:
    path = _zip(
        tmp_path / "p.anticline",
        _valid_entries(_doc(schema_version=version, plate_type=msgspec.UNSET)),
    )
    with pytest.raises(ProjectFileError, match="plate type"):
        _read(path, tmp_path)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"plate_type": "textured_pei"}, "both"),
        ({"plates": msgspec.UNSET}, "plates"),
        ({"active_plate": msgspec.UNSET}, "plates"),
        ({"plates": ()}, "plates"),
        ({"plates": (PlateDoc(plate_type="textured_pei"),) * (MAX_PLATES + 1)}, "plates"),
        ({"active_plate": -1}, "active plate"),
        ({"active_plate": 2}, "active plate"),
        ({"active_plate": 99}, "active plate"),
        ({"bodies": (_body(plate=-1),)}, "doesn't exist"),
        ({"bodies": (_body(plate=2),)}, "doesn't exist"),
        ({"bodies": (_body(),)}, "doesn't exist"),
        ({"plates": (PlateDoc(plate_type="a/b"), PlateDoc(plate_type="ok"))}, "plate type"),
        ({"plates": (PlateDoc(plate_type="ok"), PlateDoc(plate_type=""))}, "plate type"),
        ({"plates": (PlateDoc(plate_type="x" * 65), PlateDoc(plate_type="ok"))}, "plate type"),
    ],
)
def test_malformed_schema_3_files_are_refused(
    tmp_path: Path, change: dict[str, Any], message: str
) -> None:
    path = _zip(tmp_path / "p.anticline", _valid_entries(_doc3(**change)))
    with pytest.raises(ProjectFileError, match=message):
        _read(path, tmp_path)


def test_one_old_plate_type_is_checked_too(tmp_path: Path) -> None:
    path = _zip(tmp_path / "p.anticline", _valid_entries(_doc(plate_type="a b;")))
    with pytest.raises(ProjectFileError, match="plate type"):
        _read(path, tmp_path)


def test_the_newest_known_version_is_3_and_4_is_refused(tmp_path: Path) -> None:
    assert PROJECT_SCHEMA_VERSION == 3
    path = _zip(tmp_path / "p.anticline", _valid_entries(_doc3(schema_version=4)))
    with pytest.raises(ProjectFileError, match="newer Anticline"):
        _read(path, tmp_path)


def test_exactly_max_plates_is_accepted(tmp_path: Path) -> None:
    plates = (PlateDoc(plate_type="textured_pei"),) * MAX_PLATES
    path = _zip(
        tmp_path / "p.anticline",
        _valid_entries(_doc3(plates=plates, active_plate=MAX_PLATES - 1, bodies=(_body(plate=0),))),
    )
    assert len(_read(path, tmp_path).doc.plates) == MAX_PLATES


def test_unknown_keys_in_a_plate_entry_are_refused(tmp_path: Path) -> None:
    raw = _raw(_doc3())
    raw["plates"][0]["command"] = "calc.exe"
    with pytest.raises(ProjectFileError, match="command"):
        _open_raw(tmp_path, raw)


@pytest.mark.parametrize("value", ["1", 1.5, None, True])
def test_plate_numbers_must_be_integers(tmp_path: Path, value: Any) -> None:
    raw = _raw(_doc3())
    raw["bodies"][0]["plate"] = value
    with pytest.raises(ProjectFileError):
        _open_raw(tmp_path, raw)
    raw = _raw(_doc3())
    raw["active_plate"] = value
    with pytest.raises(ProjectFileError):
        _open_raw(tmp_path, raw)


def test_the_body_limit_counts_for_the_whole_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(project_file_module, "MAX_BODIES", 3)
    three = tuple(_body(id=f"b{i}", plate=i % 2) for i in range(3))
    ok = _zip(tmp_path / "ok.anticline", _valid_entries(_doc3(bodies=three)))
    assert len(_read(ok, tmp_path).doc.bodies) == 3
    four = tuple(_body(id=f"b{i}", plate=i % 2) for i in range(4))
    path = _zip(tmp_path / "p.anticline", _valid_entries(_doc3(bodies=four)))
    with pytest.raises(ProjectFileError, match="too many"):
        _read(path, tmp_path)
