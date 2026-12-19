"""Project file round trip of the continue modes (ADR-0013)."""

from __future__ import annotations

import dataclasses
from pathlib import Path

from anticline.io.project_codec import open_project_file, save_project_file
from anticline.io.project_file import SettingsDoc
from anticline.model.body import AnchorBeforeMode, AnchorMode
from anticline.model.placement import set_position
from anticline.model.project import Plate, Project
from anticline.ui.startup import DEV_MODELS_DIR, load_dev_models

SETTINGS = SettingsDoc(presets={"process": "0.20mm Standard"}, edits={})


def test_continue_modes_round_trip(tmp_path: Path) -> None:
    bodies, problems = load_dev_models()
    assert not problems
    roof = dataclasses.replace(
        set_position(bodies[1], 120.0, 80.0),
        anchor_faces=frozenset({2}),
        anchor_mode=AnchorMode.CONTINUE_TO_TOP,
        anchor_before_mode=AnchorBeforeMode.CONTINUE_FROM_BOTTOM,
    )
    project = Project(plates=(Plate(bodies=(bodies[0], roof)),))
    sources = {
        b.source.file: DEV_MODELS_DIR / b.source.file for b in bodies if b.source is not None
    }
    path = tmp_path / "plate.anticline"
    assert save_project_file(path, project, sources, SETTINGS) == []
    out = tmp_path / "out"
    out.mkdir()
    after = open_project_file(path, out).project.plate.bodies
    assert after[1].anchor_mode is AnchorMode.CONTINUE_TO_TOP
    assert after[1].anchor_before_mode is AnchorBeforeMode.CONTINUE_FROM_BOTTOM
    assert after[0].anchor_mode is AnchorMode.BLEND_TO_FLAT
    assert after[0].anchor_before_mode is AnchorBeforeMode.BLEND_FROM_FLAT
