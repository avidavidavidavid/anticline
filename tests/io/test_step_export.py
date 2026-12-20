"""STEP export of generated surfaces (ADR-0021): file structure, placement and a round trip."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

from anticline.io.importer import import_file
from anticline.io.step_export import (
    MAX_CONTROL,
    StepExportError,
    export_surface_step,
    surface_step_text,
)
from anticline.model.primitives import Shape, SurfaceSpec, default_spec
from anticline.model.transform import Transform

PLACED = Transform.identity().with_translation((90.0, 80.0, 12.0))


def test_the_file_is_one_b_spline_face_in_millimetres() -> None:
    text = surface_step_text(default_spec(Shape.WAVE, 40.0, 30.0), PLACED, "wave")
    assert text.startswith("ISO-10303-21;")
    assert text.rstrip().endswith("END-ISO-10303-21;")
    assert text.count("B_SPLINE_SURFACE_WITH_KNOTS") == 1
    assert text.count("ADVANCED_FACE") == 1
    assert text.count("EDGE_CURVE") == 4
    assert "SI_UNIT(.MILLI.,.METRE.)" in text
    assert "SHELL_BASED_SURFACE_MODEL" in text


def test_names_are_cleaned_to_plain_ascii() -> None:
    text = surface_step_text(default_spec(Shape.DOME, 20.0, 20.0), PLACED, "dôme ' \\ ‮x")
    assert "PRODUCT('dme   x'" in text


def test_a_large_surface_caps_the_control_net() -> None:
    text = surface_step_text(SurfaceSpec(Shape.PLANE, 1000.0, 1000.0, slope_deg=5.0), PLACED)
    assert text.count("CARTESIAN_POINT") <= MAX_CONTROL * MAX_CONTROL + 1


def test_a_degenerate_placement_is_refused() -> None:
    flat = Transform(np.diag([1e-5, 1e-5, 1e-5, 1.0]))  # valid, but almost nothing left
    with pytest.raises(StepExportError, match="degenerate"):
        surface_step_text(default_spec(Shape.PLANE, 20.0, 20.0), flat)


@pytest.mark.slow
@pytest.mark.parametrize("shape", list(Shape))
def test_the_exported_surface_imports_back_where_it_was(shape: Shape, tmp_path: Path) -> None:
    spec = default_spec(shape, 40.0, 30.0, 11.5)
    path = tmp_path / f"{shape.value}.step"
    export_surface_step(spec, PLACED, path, shape.value)
    (body,) = import_file(path).bodies
    v = body.mesh.vertices
    local = v - np.array([90.0, 80.0, 12.0])
    assert local[:, 0].min() == pytest.approx(-20.0, abs=1e-3)
    assert local[:, 0].max() == pytest.approx(20.0, abs=1e-3)
    assert local[:, 1].min() == pytest.approx(-15.0, abs=1e-3)
    assert local[:, 1].max() == pytest.approx(15.0, abs=1e-3)
    np.testing.assert_allclose(spec.height_at(local[:, :2]), local[:, 2], atol=0.005)


@pytest.mark.slow
def test_a_rotated_placement_is_exported_rotated(tmp_path: Path) -> None:
    spec = SurfaceSpec(Shape.PLANE, 30.0, 20.0, slope_deg=8.0)
    turn = math.radians(30.0)
    matrix = np.eye(4)
    matrix[:2, :2] = [[math.cos(turn), -math.sin(turn)], [math.sin(turn), math.cos(turn)]]
    matrix[:3, 3] = (60.0, 60.0, 5.0)
    path = tmp_path / "turned.step"
    export_surface_step(spec, Transform(matrix), path)
    (body,) = import_file(path).bodies
    world = body.mesh.vertices
    back = (world - matrix[:3, 3]) @ matrix[:3, :3]  # into the surface's own frame
    np.testing.assert_allclose(spec.height_at(back[:, :2]), back[:, 2], atol=0.005)


def test_waves_too_fine_for_the_control_net_are_refused() -> None:
    fine = SurfaceSpec(Shape.WAVE, 1000.0, 1000.0, amplitude_mm=0.1, wavelength_mm=5.0)
    with pytest.raises(StepExportError, match="too fine"):
        surface_step_text(fine, PLACED)


def test_export_leaves_no_temporary_file(tmp_path: Path) -> None:
    export_surface_step(default_spec(Shape.DOME, 20.0, 20.0), PLACED, tmp_path / "dome.step")
    assert [p.name for p in tmp_path.iterdir()] == ["dome.step"]


def test_a_failed_write_keeps_the_old_file_and_no_temporary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    target = tmp_path / "keep.step"
    target.write_text("old", encoding="ascii")

    def broken(_src: str, _dst: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", broken)
    with pytest.raises(OSError, match="disk full"):
        export_surface_step(default_spec(Shape.DOME, 20.0, 20.0), PLACED, target)
    assert target.read_text(encoding="ascii") == "old"
    assert [p.name for p in tmp_path.iterdir()] == ["keep.step"]
