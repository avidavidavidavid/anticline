"""Project file round trip of ``anchor_before_mode`` (ADR-0013)."""

from __future__ import annotations

import dataclasses
import zipfile
from pathlib import Path

import msgspec
import pytest

from anticline.io.project_codec import open_project_file, save_project_file
from anticline.io.project_file import BodyDoc, SettingsDoc
from anticline.model.body import AnchorBeforeMode
from anticline.model.placement import set_position
from anticline.model.project import Plate, Project
from anticline.ui.startup import DEV_MODELS_DIR, load_dev_models

SETTINGS = SettingsDoc(presets={"process": "0.20mm Standard"}, edits={})


def _project(mode: AnchorBeforeMode) -> tuple[Project, dict[str, Path]]:
    bodies, problems = load_dev_models()
    assert not problems
    roof = dataclasses.replace(
        set_position(bodies[1], 120.0, 80.0),
        anchor_faces=frozenset({2}),
        anchor_before_mode=mode,
    )
    project = Project(plates=(Plate(bodies=(bodies[0], roof)),))
    sources = {
        b.source.file: DEV_MODELS_DIR / b.source.file for b in bodies if b.source is not None
    }
    return project, sources


def _out(tmp_path: Path) -> Path:
    folder = tmp_path / "out"
    folder.mkdir()
    return folder


@pytest.mark.parametrize("mode", list(AnchorBeforeMode))
def test_anchor_before_mode_round_trips(tmp_path: Path, mode: AnchorBeforeMode) -> None:
    project, sources = _project(mode)
    path = tmp_path / "plate.anticline"
    assert save_project_file(path, project, sources, SETTINGS) == []
    after = open_project_file(path, _out(tmp_path)).project.plate.bodies
    assert after[1].anchor_before_mode is mode
    assert after[0].anchor_before_mode is AnchorBeforeMode.BLEND_FROM_FLAT


def test_body_doc_without_the_field_defaults_to_blend_from_flat() -> None:
    values: dict[str, object] = {
        "id": "body-1",
        "name": "Cube",
        "kind": "solid",
        "role": "part",
        "source": "src-0",
        "body_index": 0,
        "matrix": [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1],
    }
    doc = msgspec.convert(values, BodyDoc)
    assert doc.anchor_before_mode == "blend_from_flat"


def test_older_project_without_the_key_loads_as_blend_from_flat(tmp_path: Path) -> None:
    project, sources = _project(AnchorBeforeMode.FADE_FROM_BOTTOM)
    path = tmp_path / "plate.anticline"
    save_project_file(path, project, sources, SETTINGS)
    with zipfile.ZipFile(path) as archive:
        raw = msgspec.json.decode(archive.read("project.json"))
        members = {name: archive.read(name) for name in archive.namelist()}
    assert raw["bodies"][1]["anchor_before_mode"] == "fade_from_bottom"
    for body in raw["bodies"]:
        del body["anchor_before_mode"]
    members["project.json"] = msgspec.json.encode(raw)
    older = tmp_path / "older.anticline"
    with zipfile.ZipFile(older, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    opened = open_project_file(older, _out(tmp_path))
    assert all(
        b.anchor_before_mode is AnchorBeforeMode.BLEND_FROM_FLAT
        for b in opened.project.plate.bodies
    )
