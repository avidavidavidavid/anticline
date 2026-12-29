"""Generated anchor surfaces in project files (ADR-0021, schema 2): save, open, hostile input."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any

import msgspec
import numpy as np
import pytest

from anticline.io.project_codec import open_project_file, save_project_file
from anticline.io.project_file import (
    ONE_PLATE_SCHEMA_VERSION,
    BodyDoc,
    ProjectDoc,
    ProjectFileError,
    SettingsDoc,
    write_project,
)
from anticline.model.anchors import set_anchor_before_mode, set_anchor_mode
from anticline.model.body import AnchorBeforeMode, AnchorMode, BodyKind, Role
from anticline.model.placement import set_position
from anticline.model.primitives import MAX_CELLS, Shape, SurfaceSpec, surface_body
from anticline.model.project import Plate, Project

IDENTITY = tuple(float(v) for v in np.eye(4).ravel())


def _out(tmp_path: Path) -> Path:
    folder = tmp_path / "out"
    folder.mkdir()
    return folder


def _generated_project() -> Project:
    wave = surface_body(
        SurfaceSpec(
            Shape.WAVE, 40.0, 30.0, amplitude_mm=0.6, wavelength_mm=22.0, direction_deg=30.0
        ),
        "surface-1",
        "My wave",
    )
    wave = set_anchor_before_mode(
        set_anchor_mode(wave, AnchorMode.FADE_TO_TOP), AnchorBeforeMode.FADE_FROM_BOTTOM
    )
    dome = surface_body(SurfaceSpec(Shape.DOME, 25.0, 25.0, height_mm=-1.5), "surface-2")
    return Project(plates=(Plate(bodies=(set_position(wave, 80.0, 70.0, 12.0), dome)),))


def test_generated_surfaces_round_trip_without_sources(tmp_path: Path) -> None:
    project = _generated_project()
    path = tmp_path / "surfaces.anticline"
    assert save_project_file(path, project, {}, SettingsDoc()) == []
    opened = open_project_file(path, _out(tmp_path))
    assert opened.warnings == ()
    before, after = project.plate.bodies, opened.project.plate.bodies
    assert [b.id for b in after] == [b.id for b in before]
    for old, new in zip(before, after, strict=True):
        assert new.generated == old.generated
        assert new.name == old.name
        assert new.kind is BodyKind.SURFACE
        assert new.role is Role.ANCHOR
        assert new.anchor_mode == old.anchor_mode
        assert new.anchor_before_mode == old.anchor_before_mode
        np.testing.assert_allclose(new.transform.matrix, old.transform.matrix)
        np.testing.assert_allclose(new.mesh.vertices, old.mesh.vertices)
        assert new.source is None


def test_saved_file_is_schema_2_with_shape_parameters(tmp_path: Path) -> None:
    path = tmp_path / "surfaces.anticline"
    save_project_file(path, _generated_project(), {}, SettingsDoc())
    with zipfile.ZipFile(path) as archive:
        doc = json.loads(archive.read("project.json"))
    assert doc["schema_version"] == ONE_PLATE_SCHEMA_VERSION == 2
    first = doc["bodies"][0]
    assert first["generated"]["shape"] == "wave"
    assert first["generated"]["wavelength_mm"] == pytest.approx(22.0)
    assert first.get("source") is None
    assert doc["sources"] == []


def _write(tmp_path: Path, bodies: tuple[BodyDoc, ...]) -> Path:
    doc = ProjectDoc(
        schema_version=ONE_PLATE_SCHEMA_VERSION,
        machine_id="a1_mini",
        plate_type="textured_pei",
        bodies=bodies,
        sources=(),
    )
    path = tmp_path / "hand.anticline"
    write_project(path, doc, {})
    return path


def _generated_entry(body_id: str, **generated: Any) -> dict[str, Any]:
    values: dict[str, Any] = {"shape": "plane", "width_mm": 20.0, "depth_mm": 20.0}
    values.update(generated)
    return {
        "id": body_id,
        "name": "plane",
        "kind": "surface",
        "role": "anchor",
        "matrix": IDENTITY,
        "generated": values,
    }


@pytest.mark.parametrize(
    "generated",
    [
        {"width_mm": 0.5},  # too small
        {"width_mm": 5000.0},  # too large: would be a huge mesh
        {"slope_deg": 89.0},
        {"amplitude_mm": 1e9},
        {"wavelength_mm": 0.0},
        {"shape": "teapot"},
    ],
)
def test_out_of_range_shape_values_are_refused(generated: dict[str, Any]) -> None:
    with pytest.raises(msgspec.ValidationError):
        msgspec.convert(_generated_entry("b", **generated), BodyDoc)


def test_a_barrel_too_tall_for_its_span_is_skipped_with_a_warning(tmp_path: Path) -> None:
    good = msgspec.convert(_generated_entry("ok"), BodyDoc)
    tall = msgspec.convert(
        _generated_entry("tall", shape="barrel", depth_mm=10.0, height_mm=9.0), BodyDoc
    )
    opened = open_project_file(_write(tmp_path, (good, tall)), _out(tmp_path))
    assert [b.id for b in opened.project.plate.bodies] == ["ok"]
    assert len(opened.warnings) == 1
    assert "barrel" in opened.warnings[0]


def test_a_body_with_both_a_source_and_a_shape_is_refused(tmp_path: Path) -> None:
    entry = _generated_entry("both")
    entry["source"] = "src-0"
    path = _write(tmp_path, (msgspec.convert(entry, BodyDoc),))
    with pytest.raises(ProjectFileError, match="generated surface"):
        open_project_file(path, _out(tmp_path))


def test_a_generated_solid_is_refused(tmp_path: Path) -> None:
    entry = _generated_entry("solid")
    entry["kind"] = "solid"
    path = _write(tmp_path, (msgspec.convert(entry, BodyDoc),))
    with pytest.raises(ProjectFileError, match="generated surface"):
        open_project_file(path, _out(tmp_path))


def test_the_largest_allowed_surface_stays_within_the_mesh_cap(tmp_path: Path) -> None:
    big = msgspec.convert(
        _generated_entry("big", shape="ripple", width_mm=1000.0, depth_mm=1000.0, amplitude_mm=1.0),
        BodyDoc,
    )
    opened = open_project_file(_write(tmp_path, (big,)), _out(tmp_path))
    (body,) = opened.project.plate.bodies
    assert len(body.mesh.faces) <= 2 * MAX_CELLS * MAX_CELLS


# ---------------------------------------------------- security review (SEC-049)


def test_generated_surfaces_stop_at_the_triangle_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every max-size surface costs 320,000 triangles; the budget is checked before building."""
    from anticline.io import project_codec

    monkeypatch.setattr(project_codec, "MAX_PROJECT_TRIANGLES", 1_000_000)
    entries = tuple(
        msgspec.convert(
            _generated_entry(f"big-{i}", width_mm=1000.0, depth_mm=1000.0, slope_deg=1.0),
            BodyDoc,
        )
        for i in range(10)
    )
    opened = open_project_file(_write(tmp_path, entries), _out(tmp_path))
    assert len(opened.project.plate.bodies) == 3  # 3 x 320,000 fits, a 4th would not
    assert len(opened.warnings) == 7
    assert all("too large" in w for w in opened.warnings)


def test_generated_surfaces_stop_at_the_body_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from anticline.io import project_codec

    monkeypatch.setattr(project_codec, "MAX_GENERATED_BODIES", 2)
    entries = tuple(msgspec.convert(_generated_entry(f"s-{i}"), BodyDoc) for i in range(5))
    opened = open_project_file(_write(tmp_path, entries), _out(tmp_path))
    assert [b.id for b in opened.project.plate.bodies] == ["s-0", "s-1"]
    assert len(opened.warnings) == 3


def test_cancel_stops_before_generated_surfaces_are_built(tmp_path: Path) -> None:
    import threading

    cancel = threading.Event()
    cancel.set()
    path = _write(tmp_path, (msgspec.convert(_generated_entry("s"), BodyDoc),))
    with pytest.raises(ProjectFileError, match="cancelled"):
        open_project_file(path, _out(tmp_path), cancel=cancel)


def test_a_schema_1_file_cannot_carry_generated_surfaces(tmp_path: Path) -> None:
    doc = ProjectDoc(
        schema_version=1,
        machine_id="a1_mini",
        plate_type="textured_pei",
        bodies=(msgspec.convert(_generated_entry("old"), BodyDoc),),
        sources=(),
    )
    path = tmp_path / "old.anticline"
    write_project(path, doc, {})
    with pytest.raises(ProjectFileError, match="schema 2"):
        open_project_file(path, _out(tmp_path))


def test_a_generated_surface_must_be_an_anchor(tmp_path: Path) -> None:
    entry = _generated_entry("part")
    entry["role"] = "part"
    path = _write(tmp_path, (msgspec.convert(entry, BodyDoc),))
    with pytest.raises(ProjectFileError, match="anchor surface"):
        open_project_file(path, _out(tmp_path))
