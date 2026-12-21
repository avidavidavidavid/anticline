"""The anchor-face tool on meshes: grown picks, the hover preview and its preferences."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest
from numpy.typing import NDArray
from PySide6 import QtWidgets
from pytestqt.qtbot import QtBot

from anticline.io.step_mesh import TriMesh
from anticline.model.anchors import grow_region, selection_spread_deg
from anticline.model.body import Body, body_from_mesh
from anticline.model.placement import face_region
from anticline.settings.prefs import AnchorSelectionPrefs, anchor_selection_prefs, load_prefs
from anticline.ui import preferences_ui
from anticline.ui import window as window_module
from anticline.ui.preferences_ui import PreferencesDialog
from anticline.ui.startup import load_startup

_N = 30


class _FakeViewport:
    """A GPU-free viewport that records the anchor preview and ignores the rest."""

    def __init__(self, parent: QtWidgets.QWidget, *_args: Any) -> None:
        self.widget = QtWidgets.QWidget(parent)
        self.previews: list[tuple[str | None, NDArray[np.bool_] | None]] = []

    def set_anchor_preview(self, body_id: str | None, region: NDArray[np.bool_] | None) -> None:
        self.previews.append((body_id, None if region is None else region.copy()))

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *_a, **_k: None


def _dome() -> Body:
    """A shallow spherical cap: its facets aren't coplanar, so the flat pick is small."""
    xs = np.linspace(-20.0, 20.0, _N + 1)
    gx, gy = np.meshgrid(xs, xs, indexing="ij")
    z = np.sqrt(60.0**2 - gx**2 - gy**2) - 50.0
    vertices = np.column_stack([gx.ravel() + 90.0, gy.ravel() + 90.0, z.ravel()])
    i, j = np.meshgrid(np.arange(_N), np.arange(_N), indexing="ij")
    a = (i * (_N + 1) + j).ravel()
    b, c, d = a + (_N + 1), a + (_N + 2), a + 1
    faces = np.concatenate([np.column_stack([a, b, c]), np.column_stack([a, c, d])])
    return body_from_mesh("dome", "dome", TriMesh(vertices, faces.astype(np.int32)))


def _centre(body: Body) -> int:
    centroids = body.mesh.vertices[body.mesh.faces].mean(axis=1)
    mid = centroids[:, :2].mean(axis=0)
    return int(np.argmin(np.linalg.norm(centroids[:, :2] - mid, axis=1)))


@pytest.fixture
def win(qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(window_module, "Viewport", _FakeViewport)
    w = window_module.MainWindow(load_startup(tmp_path, with_models=False), "test GPU")
    qtbot.addWidget(w)
    w.commit(w.project.with_plate(w.project.plate.with_body(_dome())))
    return w


def _grown(win: Any) -> frozenset[int]:
    body = win.project.plate.body("dome")
    spread = selection_spread_deg(True, None, win._slope_limit_deg())
    assert spread is not None
    return frozenset(
        int(i) for i in np.flatnonzero(grow_region(body, _centre(body), spread_deg=spread))
    )


def test_a_click_toggles_the_grown_region(win: Any) -> None:
    body = win.project.plate.body("dome")
    flat = int(face_region(body, _centre(body)).sum())
    win.arm_anchor_face(True)
    win._picked("dome", _centre(body))
    marked = win.project.plate.body("dome").anchor_triangles
    assert marked == _grown(win)
    assert len(marked) > flat  # the growth actually picked more than the exact plane
    win._picked("dome", _centre(body))
    assert win.project.plate.body("dome").anchor_triangles == frozenset()


def test_expansion_off_picks_the_flat_region(win: Any) -> None:
    win.set_anchor_selection(AnchorSelectionPrefs(expand=False))
    body = win.project.plate.body("dome")
    win.arm_anchor_face(True)
    win._picked("dome", _centre(body))
    expected = frozenset(int(i) for i in np.flatnonzero(face_region(body, _centre(body))))
    assert win.project.plate.body("dome").anchor_triangles == expected


def test_a_lower_user_limit_picks_less(win: Any) -> None:
    body = win.project.plate.body("dome")
    win.set_anchor_selection(AnchorSelectionPrefs(spread_limit_deg=2.0))
    win.arm_anchor_face(True)
    win._picked("dome", _centre(body))
    picked = win.project.plate.body("dome").anchor_triangles
    assert 0 < len(picked) < len(_grown(win))


def test_the_viewport_reports_hovered_faces_to_the_window(win: Any) -> None:
    assert win.viewport.on_hover_face == win._hovered_face


def test_hover_previews_the_pick_while_armed_and_clears_on_disarm(win: Any) -> None:
    fake = win.viewport
    body = win.project.plate.body("dome")
    win._hovered_face("dome", _centre(body))
    assert fake.previews == []  # the tool isn't armed
    win.arm_anchor_face(True)
    win._hovered_face("dome", _centre(body))
    (body_id, region), *_ = fake.previews
    assert body_id == "dome"
    assert region is not None
    assert frozenset(int(i) for i in np.flatnonzero(region)) == _grown(win)
    win._hovered_face("dome", _centre(body))
    assert len(fake.previews) == 1  # same triangle: not recomputed
    win.arm_anchor_face(False)
    assert fake.previews[-1] == (None, None)


def test_hover_off_the_body_clears_the_preview(win: Any) -> None:
    fake = win.viewport
    win.arm_anchor_face(True)
    win._hovered_face("dome", 0)
    win._hovered_face(None, None)
    assert fake.previews[-1] == (None, None)
    count = len(fake.previews)
    win._hovered_face(None, None)
    assert len(fake.previews) == count  # nothing shown: nothing to clear


def test_hover_on_an_unknown_body_or_triangle_shows_nothing(win: Any) -> None:
    win.arm_anchor_face(True)
    win._hovered_face("missing", 0)
    win._hovered_face("dome", 10**6)
    assert win.viewport.previews == []


def test_the_preview_follows_the_expansion_setting(win: Any) -> None:
    fake = win.viewport
    body = win.project.plate.body("dome")
    win.arm_anchor_face(True)
    win._hovered_face("dome", _centre(body))
    win.set_anchor_selection(AnchorSelectionPrefs(expand=False))
    assert fake.previews[-1] == (None, None)  # cleared; the next hover recomputes
    win._hovered_face("dome", _centre(body))
    region = fake.previews[-1][1]
    assert region is not None
    assert np.array_equal(region, face_region(body, _centre(body)))


def test_the_anchor_selection_is_saved_and_read_back(win: Any) -> None:
    win.set_anchor_selection(AnchorSelectionPrefs(expand=False, spread_limit_deg=6.0))
    loaded, warnings = load_prefs(win._startup.user_dir)
    assert warnings == ()
    assert anchor_selection_prefs(loaded) == AnchorSelectionPrefs(
        expand=False, spread_limit_deg=6.0
    )


def test_the_gear_opens_the_preferences_and_applies_them(
    win: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def accept(dialog: PreferencesDialog) -> int:
        dialog.expand_check.setChecked(False)
        return int(QtWidgets.QDialog.DialogCode.Accepted.value)

    monkeypatch.setattr(preferences_ui.PreferencesDialog, "exec", accept)
    win.top_bar.file_buttons["settings"].click()
    assert anchor_selection_prefs(win._prefs).expand is False


def test_cancelling_the_preferences_changes_nothing(
    win: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def cancel(dialog: PreferencesDialog) -> int:
        dialog.expand_check.setChecked(False)
        return int(QtWidgets.QDialog.DialogCode.Rejected.value)

    monkeypatch.setattr(preferences_ui.PreferencesDialog, "exec", cancel)
    win.open_preferences()
    assert anchor_selection_prefs(win._prefs).expand is True


# ------------------------------------------------------------------ the dialog
def test_the_dialog_shows_the_printer_limit_as_the_default(qtbot: QtBot) -> None:
    dialog = PreferencesDialog(None, AnchorSelectionPrefs(), 11.5)
    qtbot.addWidget(dialog)
    assert dialog.expand_check.isChecked()
    assert dialog.spread_spin.value() == 0.0
    assert "11.5" in dialog.spread_spin.specialValueText()
    assert dialog.selection() == AnchorSelectionPrefs(expand=True, spread_limit_deg=None)


def test_the_dialog_returns_a_lower_limit_and_disables_it_with_the_toggle(qtbot: QtBot) -> None:
    dialog = PreferencesDialog(None, AnchorSelectionPrefs(spread_limit_deg=8.0), None)
    qtbot.addWidget(dialog)
    assert "not measured" in dialog.spread_spin.specialValueText()
    assert dialog.selection().spread_limit_deg == 8.0
    dialog.spread_spin.setValue(4.0)
    dialog.expand_check.setChecked(False)
    assert not dialog.spread_spin.isEnabled()
    assert dialog.selection() == AnchorSelectionPrefs(expand=False, spread_limit_deg=4.0)
