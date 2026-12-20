"""Adding, editing and exporting generated anchor surfaces from the window (ADR-0021)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PySide6 import QtWidgets
from pytestqt.qtbot import QtBot

from anticline.io.step_mesh import TriMesh
from anticline.model.body import Body, BodyKind, Role, body_from_mesh
from anticline.model.placement import set_position
from anticline.model.primitives import FIT_MARGIN_MM, SHAPE_LABELS, Shape
from anticline.ui import window as window_module
from anticline.ui.startup import load_startup

_QUADS = ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3))


class _FakeViewport:
    """A GPU-free viewport that ignores every call."""

    def __init__(self, parent: QtWidgets.QWidget, *_args: Any) -> None:
        self.widget = QtWidgets.QWidget(parent)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *_a, **_k: None


def _box(body_id: str, size: tuple[float, float, float], at: tuple[float, float]) -> Body:
    corners = np.array([[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], np.float64)
    tris = [t for a, b, c, d in _QUADS for t in ((a, b, c), (a, c, d))]
    mesh = TriMesh(vertices=corners * np.array(size), faces=np.array(tris, dtype=np.int32))
    return set_position(body_from_mesh(body_id, body_id, mesh), at[0], at[1], 0.0)


@pytest.fixture
def win(qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> window_module.MainWindow:
    monkeypatch.setattr(window_module, "Viewport", _FakeViewport)
    w = window_module.MainWindow(load_startup(tmp_path, with_models=False), "test GPU")
    qtbot.addWidget(w)
    return w


def _surfaces(win: Any) -> list[Body]:
    return [b for b in win.project.plate.bodies if b.generated is not None]


def test_the_toolbar_menu_lists_every_shape(win: Any) -> None:
    menu = win.toolbar.buttons["add_surface"].menu()
    assert [a.text() for a in menu.actions()] == list(SHAPE_LABELS.values())


def test_a_surface_is_fitted_to_the_selected_part(win: Any) -> None:
    part = _box("part", (30.0, 20.0, 16.0), (50.0, 60.0))
    win.commit(win.project.with_plate(win.project.plate.with_body(part)))
    win.select("part")
    win.add_surface(Shape.DOME)
    (surface,) = _surfaces(win)
    assert surface.generated is not None
    assert surface.generated.shape is Shape.DOME
    assert surface.generated.width_mm == pytest.approx(30.0 + 2 * FIT_MARGIN_MM)
    assert surface.generated.depth_mm == pytest.approx(20.0 + 2 * FIT_MARGIN_MM)
    # set_position centres the box on (50, 60); the surface sits over it at mid-height
    assert surface.transform.translation == pytest.approx((50.0, 60.0, 8.0))
    assert surface.kind is BodyKind.SURFACE
    assert surface.role is Role.ANCHOR
    assert win.selected_id == surface.id  # selected, so its fields show


def test_without_a_selection_the_surface_lands_mid_bed(win: Any) -> None:
    win.select(None)
    win.add_surface(Shape.WAVE)
    (surface,) = _surfaces(win)
    volume = win._current_machine().build_volume
    assert surface.transform.translation == pytest.approx(
        (volume.x_mm / 2.0, volume.y_mm / 2.0, 10.0)
    )


def test_editing_a_shape_field_rebuilds_the_surface_and_can_be_undone(win: Any) -> None:
    win.add_surface(Shape.WAVE)
    (surface,) = _surfaces(win)
    old_faces = len(surface.mesh.faces)
    win._surface_edited("width_mm", 80.0)
    (edited,) = _surfaces(win)
    assert edited.generated is not None
    assert edited.generated.width_mm == pytest.approx(80.0)
    assert len(edited.mesh.faces) > old_faces
    assert edited.transform == surface.transform
    win.undo()
    (restored,) = _surfaces(win)
    assert restored.generated == surface.generated


def test_a_value_the_shape_refuses_warns_and_changes_nothing(
    win: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    warnings: list[str] = []
    monkeypatch.setattr(window_module, "warn", lambda _p, _t, text: warnings.append(text))
    win.add_surface(Shape.BARREL)
    (surface,) = _surfaces(win)
    assert surface.generated is not None
    win._surface_edited("height_mm", surface.generated.depth_mm)  # taller than half its span
    assert warnings
    assert _surfaces(win)[0].generated == surface.generated


def test_the_card_shows_shape_fields_only_for_generated_surfaces(win: Any) -> None:
    part = _box("part", (10.0, 10.0, 10.0), (20.0, 20.0))
    win.commit(win.project.with_plate(win.project.plate.with_body(part)))
    view = win.placement_view
    view.show_body(part)
    assert view.surface_box.isHidden()
    win.add_surface(Shape.PLANE)
    (surface,) = _surfaces(win)
    view.show_body(surface, 11.5)
    assert not view.surface_box.isHidden()
    assert not view.surface_rows["slope_deg"].isHidden()
    assert view.surface_rows["amplitude_mm"].isHidden()
    assert "limit 11.5°" in view.slope_label.text()


def test_export_writes_the_selected_surface(
    win: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "roof.step"
    monkeypatch.setattr(
        QtWidgets.QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(target), "")
    )
    monkeypatch.setattr(window_module, "inform", lambda *_a, **_k: None)
    win.add_surface(Shape.SADDLE)
    win._export_surface_step()
    text = target.read_text(encoding="ascii")
    assert "B_SPLINE_SURFACE_WITH_KNOTS" in text


def test_a_generated_surface_stays_an_anchor(win: Any) -> None:
    win.add_surface(Shape.WAVE)
    (surface,) = _surfaces(win)
    win.placement_view.show_body(surface)
    assert not win.placement_view.role_combo.isEnabled()
    win._role_chosen("part")  # even if a role arrives anyway
    assert _surfaces(win)[0].role is Role.ANCHOR
