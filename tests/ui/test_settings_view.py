"""Headless tests for the generated settings panel and the window's preset flows (S4 step 4)."""

from __future__ import annotations

import concurrent.futures
import dataclasses
import threading
import types
import zipfile
from pathlib import Path
from typing import Any, ClassVar, cast

import msgspec
import numpy as np
import pytest
from PySide6 import QtCore, QtGui, QtWidgets
from pytestqt.qtbot import QtBot

from anticline.io.importer import import_file
from anticline.io.project_codec import OpenedProject
from anticline.io.project_file import ProjectDoc, SettingsDoc
from anticline.model.body import BodyKind, Role, body_from_mesh
from anticline.model.placement import set_position, set_rotation
from anticline.model.project import Plate
from anticline.settings import BUILTIN_CATALOG, Group, LayerKind, Scope
from anticline.settings.library import load_preset_library
from anticline.settings.prefs import load_prefs, pinned_keys
from anticline.settings.session import SettingsSession
from anticline.slicing.anchor_clip import anchor_spans
from anticline.slicing.planner import SliceError, SliceResult, SliceSettings, slice_plate
from anticline.toolpath.flow import flow_summary, summary_lines
from anticline.toolpath.ir import Feature, ToolpathBuilder
from anticline.toolpath.safety import SafetyReport, Violation
from anticline.ui import settings_view as sv_module
from anticline.ui import window as window_module
from anticline.ui.assets import LOADING_MARK, MARK, app_icon, tinted
from anticline.ui.presets_ui import PresetRow
from anticline.ui.settings_view import (
    SettingsView,
    TextSettingDialog,
    decimals_for,
    format_value,
    help_card_html,
    text_summary,
)
from anticline.ui.startup import load_dev_models, load_startup
from anticline.ui.theme import stylesheet
from anticline.ui.widgets import ToggleSwitch
from anticline.ui.window import fit_list_height

pytestmark = pytest.mark.gui
CAT = BUILTIN_CATALOG
MODELS_DIR = Path(__file__).resolve().parents[2] / "3d_models"


def _session(user_dir: Path | None = None) -> SettingsSession:
    return SettingsSession(CAT, load_preset_library(CAT, user_dir))


def _view(qtbot: QtBot, **kw: Any) -> SettingsView:
    view = SettingsView(_session(), (Scope.PROCESS,), **kw)
    qtbot.addWidget(view)
    return view


class TestQuickAccess:
    def test_shows_only_pins(self, qtbot: QtBot) -> None:
        view = _view(qtbot, quick_access=True, pins=CAT.default_pins())
        assert set(view.rows) == CAT.default_pins()

    def test_pin_from_advanced_and_unpin(self, qtbot: QtBot) -> None:
        view = _view(qtbot, quick_access=True, pins=frozenset({"wall_loops"}), advanced=True)
        view.toggle_group(Group.QUALITY)
        with qtbot.waitSignal(view.prefs_changed) as blocker:
            view.rows["seam_position"].pin.click()
        assert "seam_position" in blocker.args[0]
        view.advanced_box.setChecked(False)
        assert set(view.rows) == {"wall_loops", "seam_position"}
        view.rows["wall_loops"].pin.click()
        assert set(view.rows) == {"seam_position"}

    def test_empty_quick_access_explains(self, qtbot: QtBot) -> None:
        view = _view(qtbot, quick_access=True, pins=frozenset())
        assert view.rows == {}


class TestAdvancedAccordion:
    def test_groups_start_closed_and_open_one_at_a_time(self, qtbot: QtBot) -> None:
        view = _view(qtbot, quick_access=True, advanced=True)
        assert view.rows == {}
        view.toggle_group(Group.STRENGTH)
        assert {CAT[k].group for k in view.rows} == {Group.STRENGTH}
        view.toggle_group(Group.SPEED)
        assert {CAT[k].group for k in view.rows} == {Group.SPEED}
        view.toggle_group(Group.SPEED)
        assert view.rows == {}

    def test_collapsed_groups_leave_the_extra_space_at_the_bottom(self, qtbot: QtBot) -> None:
        view = _view(qtbot, quick_access=True, advanced=True)
        layout = view.body_layout
        assert layout.count() > 0
        last = layout.itemAt(layout.count() - 1)
        assert last is not None
        assert last.spacerItem() is not None

    def test_search_expands_every_match(self, qtbot: QtBot) -> None:
        view = _view(qtbot, quick_access=True, advanced=True)
        view.search.setText("speed")
        assert {CAT[k].group for k in view.rows} >= {Group.SPEED}
        assert all("speed" in CAT[k].label.lower() or "speed" in k for k in view.rows)

    def test_dialog_view_lists_everything_in_scope(self, qtbot: QtBot) -> None:
        view = SettingsView(_session(), (Scope.FILAMENT,), quick_access=False)
        qtbot.addWidget(view)
        assert set(view.rows) == {d.key for d in CAT.in_scope(Scope.FILAMENT)}
        assert not view.advanced_box.isVisibleTo(view)


class TestEditing:
    def test_edit_marks_modified_and_reset_restores(self, qtbot: QtBot) -> None:
        view = _view(qtbot, quick_access=True, pins=frozenset({"wall_loops"}))
        row = view.rows["wall_loops"]
        with qtbot.waitSignal(view.values_changed):
            row.edited.emit("wall_loops", 4)
        assert view.session.value("wall_loops") == 4
        assert view.session.is_modified("wall_loops")
        assert not row.reset_button.isHidden()
        row.reset_button.click()
        assert view.session.value("wall_loops") == 2
        assert row.reset_button.isHidden()

    def test_rejected_value_is_flagged_and_reverted(self, qtbot: QtBot) -> None:
        view = _view(qtbot, quick_access=True, pins=frozenset({"wall_loops"}))
        view.rows["wall_loops"].edited.emit("wall_loops", -5)
        assert view.session.value("wall_loops") == 2
        assert "at least" in view.rows["wall_loops"].editor.toolTip()

    def test_editors_match_value_types(self, qtbot: QtBot) -> None:
        view = _view(qtbot, quick_access=True, advanced=True)
        view.search.setText("a")  # many hits across types
        kinds = {CAT[k].value_type: type(r.editor) for k, r in view.rows.items()}
        assert issubclass(kinds[float], QtWidgets.QDoubleSpinBox)
        assert issubclass(kinds[int], QtWidgets.QSpinBox)
        assert issubclass(kinds[str], QtWidgets.QComboBox)

    def test_pattern_text_setting_gets_a_line_edit(self, qtbot: QtBot) -> None:
        view = SettingsView(_session(), (Scope.MACHINE,), quick_access=False)
        qtbot.addWidget(view)
        editor = view.rows["end_tune"].editor
        assert isinstance(editor, QtWidgets.QLineEdit)

    def test_line_edit_emits_stripped_text(self, qtbot: QtBot) -> None:
        view = SettingsView(_session(), (Scope.MACHINE,), quick_access=False)
        qtbot.addWidget(view)
        row = view.rows["end_tune"]
        editor = row.editor
        assert isinstance(editor, QtWidgets.QLineEdit)
        editor.setText("  37/7 41/7 ")
        with qtbot.waitSignal(row.edited) as blocker:
            editor.editingFinished.emit()
        assert blocker.args == ["end_tune", "37/7 41/7"]

    def test_line_edit_shows_current_value(self, qtbot: QtBot) -> None:
        view = SettingsView(_session(), (Scope.MACHINE,), quick_access=False)
        qtbot.addWidget(view)
        editor = view.rows["end_tune"].editor
        assert isinstance(editor, QtWidgets.QLineEdit)
        assert editor.text() == CAT["end_tune"].default

    def test_bad_tune_is_flagged_and_reverted(self, qtbot: QtBot) -> None:
        view = SettingsView(_session(), (Scope.MACHINE,), quick_access=False)
        qtbot.addWidget(view)
        view.rows["end_tune"].edited.emit("end_tune", "37/7" + chr(10) + "G28")
        assert view.session.value("end_tune") == CAT["end_tune"].default

    def test_choice_dropdown_shows_labels(self, qtbot: QtBot) -> None:
        view = _view(qtbot, quick_access=True, pins=frozenset({"skin_direction"}))
        combo = view.rows["skin_direction"].editor
        assert isinstance(combo, QtWidgets.QComboBox)
        assert [combo.itemText(i) for i in range(combo.count())] == [
            "Alternate",
            "Along contours",
            "Up the slope",
        ]


def test_help_card_has_title_preset_rule_and_body() -> None:
    d = CAT["layer_height_mm"]
    card = help_card_html(d, 0.2)
    assert "Layer height (max)" in card
    assert "Preset 0.2 mm" in card
    assert "<hr/>" in card
    assert 'width="300"' in card


def test_format_and_decimals() -> None:
    assert format_value(CAT["skin_direction"], "gradient") == "Up the slope"
    assert format_value(CAT["wipe"], True) == "on"
    assert decimals_for(CAT["resolution_mm"]) == 3
    assert decimals_for(CAT["layer_height_mm"]) == 2


def test_mm_settings_show_at_least_two_decimals() -> None:
    """0.25 mm must be typeable in the support interface Z distance (owner, 2026-12-12)."""
    assert decimals_for(CAT["support_z_gap_mm"]) == 2
    assert decimals_for(CAT["support_wall_offset_mm"]) == 2
    mm_floats = [CAT[k] for k in CAT if CAT[k].unit == "mm" and isinstance(CAT[k].default, float)]
    assert mm_floats
    assert all(decimals_for(d) >= 2 for d in mm_floats)


# --------------------------------------------------------------- window flows


class _FakeViewport:
    """Stands in for the GPU viewport so the window can be built offscreen."""

    def __init__(self, parent: QtWidgets.QWidget, *_args: Any) -> None:
        self.widget = QtWidgets.QWidget(parent)

        self.on_pick: Any = None
        self.on_hover: Any = None
        self.bodies: tuple[Any, ...] = ()
        self.selected: Any = None
        self.info: Any = None
        self.stop_link = False
        self.views: list[str] = []
        self.handles: Any = None
        self.on_transformed: Any = None

    def set_bodies(self, bodies: Any, selected: Any = None, *_args: Any) -> None:
        self.bodies, self.selected = tuple(bodies), selected

    def set_estimate_top(self, top_px: float) -> None:
        self.estimate_top = top_px

    def celebrate(self) -> None:
        self.celebrations = getattr(self, "celebrations", 0) + 1

    def set_info(self, lines: Any) -> None:
        self.info = lines

    def set_stop_link(self, visible: bool) -> None:
        self.stop_link = visible

    estimate: Any = None

    def set_estimate(self, lines: Any) -> None:
        self.estimate = lines

    def set_view(self, name: str) -> None:
        self.views.append(name)

    def set_handles(self, selection: Any) -> None:
        self.handles = selection

    def set_machine(self, *_args: Any) -> None:
        pass

    def set_centers(self, *_args: Any) -> None:
        pass

    def set_plates(self, *_args: Any) -> None:
        pass

    def frame_plates(self, covered_px: float = 0.0) -> None:
        pass

    # S8-lite preview: record what the window asked for.
    preview = False
    toolpath: Any = None
    shown_up_to = -1

    def set_toolpath(self, toolpath: Any, color_by: str = "feature", *_args: Any) -> None:
        self.toolpath = toolpath
        self.color_by = color_by

    @property
    def toolpath_segment_count(self) -> int:
        if self.toolpath is None:
            return 0
        return int(self.toolpath.extruding.sum())

    def show_up_to(self, segments: int) -> None:
        self.shown_up_to = segments

    def set_preview(self, on: bool) -> None:
        self.preview = on

    violations: Any = None

    def set_violations(self, points: Any, *_args: Any) -> None:
        self.violations = points

    # S6: the print-head graphic.
    toolhead: Any = None
    toolhead_on = False

    def set_toolhead(self, model: Any, cone: Any) -> None:
        self.toolhead = (model, cone)

    def set_toolhead_enabled(self, on: bool) -> None:
        self.toolhead_on = on

    warmed = 0

    def warm_up_toolhead(self, frames: int = 3) -> None:
        self.warmed += frames


@pytest.fixture
def window(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> window_module.MainWindow:
    monkeypatch.setattr(window_module, "Viewport", _FakeViewport)
    win = window_module.MainWindow(load_startup(tmp_path, with_models=False), "test GPU")
    qtbot.addWidget(win)
    return win


def test_save_preset_round_trips_and_selects_it(
    window: window_module.MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window.session.set_value("wall_loops", 5)
    monkeypatch.setattr(QtWidgets.QInputDialog, "getText", lambda *a, **k: ("Five walls", True))
    window.save_preset(LayerKind.PROCESS)
    assert (tmp_path / "presets" / "process" / "Five walls.json").exists()
    assert window.session.selected(LayerKind.PROCESS) == "Five walls"
    assert window.session.value("wall_loops") == 5
    assert not window.session.is_modified("wall_loops")
    prefs, warnings = load_prefs(tmp_path)
    assert warnings == ()
    assert prefs.presets["process"] == "Five walls"


def test_switching_with_edits_asks_and_can_cancel(
    window: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(QtWidgets.QInputDialog, "getText", lambda *a, **k: ("Mine", True))
    window.session.set_value("wall_loops", 3)
    window.save_preset(LayerKind.PROCESS)
    window.session.set_value("wall_loops", 7)
    monkeypatch.setattr(window_module, "confirm", lambda *a, **k: False)
    window.choose_preset(LayerKind.PROCESS, "0.20mm Standard")
    assert window.session.selected(LayerKind.PROCESS) == "Mine"
    assert window.session.value("wall_loops") == 7
    monkeypatch.setattr(window_module, "confirm", lambda *a, **k: True)
    window.choose_preset(LayerKind.PROCESS, "0.20mm Standard")
    assert window.session.value("wall_loops") == 2


def test_builtin_name_is_refused(
    window: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    warned: list[str] = []
    monkeypatch.setattr(
        QtWidgets.QInputDialog, "getText", lambda *a, **k: ("0.20mm Standard", True)
    )
    monkeypatch.setattr(window_module, "warn", lambda *a, **k: warned.append(str(a[2])))
    window.session.set_value("wall_loops", 4)
    window.save_preset(LayerKind.PROCESS)
    assert warned
    assert "built-in" in warned[0]


def test_pins_and_advanced_persist(window: window_module.MainWindow, tmp_path: Path) -> None:
    view = window.settings_view
    view.advanced_box.setChecked(True)
    prefs, _ = load_prefs(tmp_path)
    assert prefs.advanced
    assert pinned_keys(prefs, CAT) == CAT.default_pins()


# ------------------------------------------------- owner hands-on fixes (2026-12-05)


class _WindowSpy(QtCore.QObject):
    """Records every top-level window that gets shown (stray parentless widgets)."""

    def __init__(self, allowed: QtWidgets.QWidget) -> None:
        super().__init__()
        self.allowed = allowed
        self.shown: list[str] = []

    def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:  # noqa: N802
        if (
            event.type() == QtCore.QEvent.Type.Show
            and isinstance(watched, QtWidgets.QWidget)
            and watched.isWindow()
            and watched is not self.allowed
        ):
            self.shown.append(type(watched).__name__)
        return False


def test_no_stray_windows_flash_when_toggling(qtbot: QtBot) -> None:
    # Owner saw a brief extra window when clicking Advanced: pin buttons were shown
    # before they had a parent. Building and toggling must not show any new window.
    host = QtWidgets.QWidget()
    qtbot.addWidget(host)
    app = QtWidgets.QApplication.instance()
    assert app is not None
    spy = _WindowSpy(host)
    app.installEventFilter(spy)
    try:
        view = SettingsView(
            _session(), (Scope.PROCESS,), quick_access=True, pins=CAT.default_pins()
        )
        QtWidgets.QVBoxLayout(host).addWidget(view)
        host.show()
        view.advanced_box.setChecked(True)
        view.toggle_group(Group.STRENGTH)
        view.advanced_box.setChecked(False)
        row = PresetRow(editable=True, savable=True, what="process")
        QtWidgets.QApplication.processEvents()
    finally:
        app.removeEventFilter(spy)
    assert spy.shown == []
    assert row.parent() is None  # not shown, so it never became a window


def test_advanced_is_a_switch(qtbot: QtBot) -> None:
    view = _view(qtbot, quick_access=True)
    assert isinstance(view.advanced_box, ToggleSwitch)
    with qtbot.waitSignal(view.prefs_changed):
        view.advanced_box.click()
    assert view.advanced


def test_switch_knob_follows_state(qtbot: QtBot) -> None:
    switch = ToggleSwitch()
    qtbot.addWidget(switch)
    switch.setChecked(True)  # hidden: jumps straight to the end
    assert switch.knob_position == 1.0
    switch.show()
    qtbot.waitExposed(switch)
    switch.setChecked(False)
    qtbot.waitUntil(lambda: switch.knob_position == 0.0, timeout=2000)


def test_logo_assets_load() -> None:
    assert not app_icon().isNull()
    for name in (MARK, LOADING_MARK):
        pixmap = tinted(name, "#E6E8EB", 22)
        assert not pixmap.isNull()
        image = pixmap.toImage()
        opaque = [
            image.pixelColor(x, y)
            for x in range(image.width())
            for y in range(image.height())
            if image.pixelColor(x, y).alpha() > 200
        ]
        assert opaque
        # Premultiplied alpha rounds each channel by a step or two.
        assert all(
            abs(c.red() - 0xE6) <= 2 and abs(c.green() - 0xE8) <= 2 and abs(c.blue() - 0xEB) <= 2
            for c in opaque
        )


def test_object_list_is_at_least_three_rows(qtbot: QtBot) -> None:
    small = QtWidgets.QListWidget()
    qtbot.addWidget(small)
    small.addItems(["one"])
    fit_list_height(small)
    big = QtWidgets.QListWidget()
    qtbot.addWidget(big)
    big.addItems([str(i) for i in range(20)])
    fit_list_height(big)
    assert small.height() >= 3 * small.fontMetrics().height()
    assert big.height() < 20 * big.fontMetrics().height()


def test_number_fields_are_readable_with_the_theme(qtbot: QtBot) -> None:
    # Owner: "the text input boxes are broken". With the app stylesheet, Qt squeezed
    # the spin boxes' text field to 1 px; the theme must keep it nearly full width.
    app = QtWidgets.QApplication.instance()
    assert isinstance(app, QtWidgets.QApplication)
    previous = app.styleSheet()
    app.setStyleSheet(stylesheet())
    try:
        view = _view(qtbot, quick_access=True, pins=frozenset({"layer_height_mm", "wall_loops"}))
        view.show()
        qtbot.waitExposed(view)
        for key in ("layer_height_mm", "wall_loops"):
            field = view.rows[key].editor.findChild(QtWidgets.QLineEdit)
            assert field is not None
            assert field.width() > 50
            assert field.text() in {"0.20", "2"}
    finally:
        app.setStyleSheet(previous)


def test_pin_uses_icons_not_text(qtbot: QtBot) -> None:
    view = _view(qtbot, quick_access=True, pins=frozenset({"wall_loops"}), advanced=True)
    view.toggle_group(Group.STRENGTH)
    pinned, unpinned = view.rows["wall_loops"].pin, view.rows["top_shell_layers"].pin
    assert pinned.text() == ""
    assert not pinned.icon().isNull()
    assert not unpinned.icon().isNull()


@pytest.fixture
def window_with_models(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> window_module.MainWindow:
    monkeypatch.setattr(window_module, "Viewport", _FakeViewport)
    win = window_module.MainWindow(load_startup(tmp_path, with_models=True), "test GPU")
    qtbot.addWidget(win)
    return win


def test_picking_selects_and_shows_the_card(window_with_models: window_module.MainWindow) -> None:
    win = window_with_models
    fake = win.viewport
    assert isinstance(fake, _FakeViewport)
    cube = win.project.plate.bodies[0]
    fake.on_pick(cube.id, 0)
    assert win.selected_id == cube.id
    assert fake.selected == cube.id
    assert fake.info is not None
    assert fake.info[0] == cube.name
    assert "875.0" in fake.info[2]
    assert win.object_list.currentRow() == 0
    fake.on_pick(None, None)
    assert _selected(win) is None
    assert _info(fake) is None


def test_list_selection_and_hover(window_with_models: window_module.MainWindow) -> None:
    win = window_with_models
    fake = win.viewport
    assert isinstance(fake, _FakeViewport)
    roof = win.project.plate.bodies[1]
    fake.on_hover(roof.id)  # nothing selected: hover shows the card
    assert fake.info is not None
    assert fake.info[0] == roof.name
    win.object_list.setCurrentRow(1)
    assert win.selected_id == roof.id


def test_view_shortcuts_are_registered(window_with_models: window_module.MainWindow) -> None:
    keys = {s.key().toString() for s in window_with_models.findChildren(QtGui.QShortcut)}
    assert {"Ctrl+1", "Ctrl+5", "Ctrl+7"} <= keys


def _selected(win: window_module.MainWindow) -> str | None:
    # A call, so mypy doesn't carry a narrowed value across the pick event.
    return win.selected_id


def _info(fake: _FakeViewport) -> Any:
    return fake.info


# ------------------------------------------------------------- S5 step 4a: editing


def test_delete_undo_redo(window_with_models: window_module.MainWindow) -> None:
    win = window_with_models
    first = win.project.plate.bodies[0]
    win.select(first.id)
    win.delete_selected()
    assert [b.id for b in win.project.plate.bodies] == [win.project.plate.bodies[0].id]
    assert first.id not in {b.id for b in win.project.plate.bodies}
    win.undo()
    assert first.id in {b.id for b in win.project.plate.bodies}
    win.redo()
    assert first.id not in {b.id for b in win.project.plate.bodies}


def test_import_adds_bodies_centred_and_undoable(
    window_with_models: window_module.MainWindow,
    models_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    qtbot: QtBot,
) -> None:
    win = window_with_models
    step = str(models_dir / "10mm_Orientation_Test_Cube.STEP")
    monkeypatch.setattr(QtWidgets.QFileDialog, "getOpenFileNames", lambda *a, **k: ([step], ""))
    monkeypatch.setattr(QtWidgets.QInputDialog, "getItem", lambda *a, **k: ("Z up", True))
    before = len(win.project.plate.bodies)
    win.import_models()
    qtbot.waitUntil(lambda: len(win.project.plate.bodies) == before + 1, timeout=30_000)
    added = win.project.plate.bodies[-1]
    lo, hi = added.world_bounds()
    assert (lo[0] + hi[0]) / 2 == pytest.approx(90.0)
    assert (lo[1] + hi[1]) / 2 == pytest.approx(90.0)
    assert lo[2] == pytest.approx(0.0, abs=1e-9)
    assert win.selected_id == added.id
    win.undo()
    assert len(win.project.plate.bodies) == before


def test_import_errors_are_reported(
    window_with_models: window_module.MainWindow,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    qtbot: QtBot,
) -> None:
    win = window_with_models
    bad = tmp_path / "notes.txt"
    bad.write_text("x")
    warned: list[str] = []
    monkeypatch.setattr(QtWidgets.QFileDialog, "getOpenFileNames", lambda *a, **k: ([str(bad)], ""))
    monkeypatch.setattr(QtWidgets.QInputDialog, "getItem", lambda *a, **k: ("Z up", True))
    monkeypatch.setattr(window_module, "warn", lambda *a, **k: warned.append(str(a[2])))
    win.import_models()
    qtbot.waitUntil(lambda: bool(warned), timeout=10_000)
    assert "unsupported file type" in warned[0]


# ------------------------------------------------------------- S5 step 4b: placement


def _body_by_name(win: window_module.MainWindow, needle: str) -> Any:
    return next(b for b in win.project.plate.bodies if needle in b.name)


def test_selecting_switches_to_objects_and_back(
    window_with_models: window_module.MainWindow,
) -> None:
    win = window_with_models
    cube = win.project.plate.bodies[0]
    win.select(cube.id)
    assert win.scope_pages.currentWidget() is win.placement_view
    assert win.scope_buttons["Objects"].isChecked()
    assert win.placement_view.title.text() == cube.name
    win.select(None)
    assert win.scope_pages.currentWidget() is win.settings_view
    assert not win.scope_buttons["Objects"].isEnabled()


def test_placement_fields_move_rotate_scale_and_undo(
    window_with_models: window_module.MainWindow,
) -> None:
    win = window_with_models
    cube = win.project.plate.bodies[0]
    win.select(cube.id)
    win.placement_view.fields["x"].setValue(30.0)
    lo, hi = win.project.plate.body(cube.id).world_bounds()
    assert (lo[0] + hi[0]) / 2 == pytest.approx(30.0)
    win.placement_view.fields["rx"].setValue(90.0)
    moved = win.project.plate.body(cube.id)
    assert moved.transform.rotation_deg[0] == pytest.approx(90.0)
    assert moved.world_bounds()[0][2] == pytest.approx(0.0, abs=1e-9)  # still on the plate
    win.placement_view.fields["sx"].setValue(200.0)  # Uniform is on by default
    big = win.project.plate.body(cube.id)
    assert big.transform.scale == pytest.approx((2.0, 2.0, 2.0))
    win.undo()
    win.undo()
    win.undo()
    assert win.project.plate.body(cube.id).transform == cube.transform


def _scale_of(win: window_module.MainWindow, body_id: Any) -> tuple[float, float, float]:
    s = win.project.plate.body(body_id).transform.scale
    return (float(s[0]), float(s[1]), float(s[2]))


def _footprint_and_floor(win: window_module.MainWindow, body_id: Any) -> tuple[float, float, float]:
    lo, hi = win.project.plate.body(body_id).world_bounds()
    return (float((lo[0] + hi[0]) / 2), float((lo[1] + hi[1]) / 2), float(lo[2]))


def test_per_axis_then_uniform_scale_keeps_proportions(
    window_with_models: window_module.MainWindow,
) -> None:
    """Uniform off stretches one axis; Uniform on then scales all keeping proportions."""
    win = window_with_models
    cube = win.project.plate.bodies[0]
    win.select(cube.id)
    x0, y0, _ = _footprint_and_floor(win, cube.id)
    win.placement_view.uniform_switch.setChecked(False)
    win.placement_view.fields["sy"].setValue(150.0)
    assert _scale_of(win, cube.id) == pytest.approx((1.0, 1.5, 1.0))
    win.placement_view.uniform_switch.setChecked(True)
    win.placement_view.fields["sx"].setValue(200.0)
    assert _scale_of(win, cube.id) == pytest.approx((2.0, 3.0, 2.0))
    x1, y1, z1 = _footprint_and_floor(win, cube.id)
    assert (x1, y1) == pytest.approx((x0, y0))
    assert z1 == pytest.approx(0.0, abs=1e-9)


def test_each_scale_edit_is_one_undo_step(
    window_with_models: window_module.MainWindow,
) -> None:
    """Every scale edit undoes in a single step, back to the original transform."""
    win = window_with_models
    cube = win.project.plate.bodies[0]
    win.select(cube.id)
    win.placement_view.uniform_switch.setChecked(False)
    win.placement_view.fields["sy"].setValue(150.0)
    win.placement_view.uniform_switch.setChecked(True)
    win.placement_view.fields["sx"].setValue(200.0)
    win.undo()
    assert _scale_of(win, cube.id) == pytest.approx((1.0, 1.5, 1.0))
    win.undo()
    assert _scale_of(win, cube.id) == pytest.approx((1.0, 1.0, 1.0))
    assert win.project.plate.body(cube.id).transform == cube.transform


def test_drop_to_plate(window_with_models: window_module.MainWindow) -> None:
    win = window_with_models
    cube = win.project.plate.bodies[0]
    win.select(cube.id)
    win.placement_view.fields["z"].setValue(12.0)
    assert win.project.plate.body(cube.id).world_bounds()[0][2] == pytest.approx(12.0)
    win.placement_view.drop_button.click()
    assert win.project.plate.body(cube.id).world_bounds()[0][2] == pytest.approx(0.0, abs=1e-9)


def test_lay_flat_via_a_click(window_with_models: window_module.MainWindow) -> None:
    win = window_with_models
    roof = _body_by_name(win, "roof")
    win.select(roof.id)
    win.placement_view.fields["rx"].setValue(180.0)  # upside down: roof faces the plate
    flipped = win.project.plate.body(roof.id)
    normals = np.cross(
        flipped.mesh.vertices[flipped.mesh.faces[:, 1]]
        - flipped.mesh.vertices[flipped.mesh.faces[:, 0]],
        flipped.mesh.vertices[flipped.mesh.faces[:, 2]]
        - flipped.mesh.vertices[flipped.mesh.faces[:, 0]],
    )
    bottom = int(np.argmin(normals[:, 2] / np.linalg.norm(normals, axis=1)))  # local -Z face
    win.placement_view.lay_flat_button.click()
    fake = win.viewport
    assert isinstance(fake, _FakeViewport)
    assert fake.info is not None
    assert "Lay flat" in fake.info[0]
    fake.on_pick(roof.id, bottom)
    laid = win.project.plate.body(roof.id)
    lo, hi = laid.world_bounds()
    assert lo[2] == pytest.approx(0.0, abs=1e-6)
    assert hi[2] == pytest.approx(5.0, abs=1e-6)
    assert not win.placement_view.lay_flat_button.isChecked()


def test_lay_flat_is_cancelled_by_escape_or_a_click_elsewhere(
    window_with_models: window_module.MainWindow,
) -> None:
    win = window_with_models
    cube = win.project.plate.bodies[0]
    win.select(cube.id)
    win.arm_lay_flat(True)
    win.arm_lay_flat(False)  # what Escape does
    assert not win.placement_view.lay_flat_button.isChecked()
    win.arm_lay_flat(True)
    fake = win.viewport
    assert isinstance(fake, _FakeViewport)
    before = win.project
    fake.on_pick(None, None)  # click on empty space
    assert win.project is before
    assert not win.placement_view.lay_flat_button.isChecked()


# ------------------------------------------------------------- S5 step 4c: toolbar, handles


def test_toolbar_buttons_follow_the_selection(window_with_models: window_module.MainWindow) -> None:
    win = window_with_models
    buttons = win.toolbar.buttons
    assert set(buttons) == {
        "import",
        "handles",
        "lay_flat",
        "anchor_face",
        "add_surface",
        "plates",
        "drop",
        "delete",
    }
    assert not buttons["delete"].isEnabled()
    assert buttons["add_surface"].isEnabled()  # ADR-0021: works with or without a selection
    assert buttons["anchor_face"].isEnabled()  # S12: works on any part, no selection needed
    win.select(win.project.plate.bodies[0].id)
    assert all(buttons[k].isEnabled() for k in ("handles", "lay_flat", "drop", "delete"))


def test_handles_follow_selection_and_drags_are_undoable(
    window_with_models: window_module.MainWindow,
) -> None:
    win = window_with_models
    fake = win.viewport
    assert isinstance(fake, _FakeViewport)
    cube = win.project.plate.bodies[0]
    win.select(cube.id)
    win.toolbar.buttons["handles"].setChecked(True)
    assert fake.handles == cube.id
    moved = np.array(cube.transform.matrix)
    moved[:3, 3] += (10.0, 0.0, 0.0)
    fake.on_transformed(cube.id, moved)
    assert win.project.plate.body(cube.id).transform.translation[0] == pytest.approx(
        cube.transform.translation[0] + 10.0
    )
    win.undo()
    assert win.project.plate.body(cube.id).transform == cube.transform
    win.toolbar.buttons["handles"].setChecked(False)
    assert fake.handles is None


def test_invalid_handle_drag_is_rejected(
    window_with_models: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = window_with_models
    fake = win.viewport
    assert isinstance(fake, _FakeViewport)
    warned: list[str] = []
    monkeypatch.setattr(window_module, "warn", lambda *a, **k: warned.append(str(a[2])))
    cube = win.project.plate.bodies[0]
    mirrored = np.diag([-1.0, 1.0, 1.0, 1.0])
    fake.on_transformed(cube.id, mirrored)
    assert warned
    assert win.project.plate.body(cube.id).transform == cube.transform


def test_toolbar_and_panel_lay_flat_buttons_agree(
    window_with_models: window_module.MainWindow,
) -> None:
    win = window_with_models
    win.select(win.project.plate.bodies[0].id)
    win.toolbar.buttons["lay_flat"].setChecked(True)
    assert win.placement_view.lay_flat_button.isChecked()
    win.arm_lay_flat(False)
    assert not win.toolbar.buttons["lay_flat"].isChecked()


def test_toolbar_sits_at_the_top_centre(qtbot: QtBot) -> None:
    from anticline.ui.panel import FloatingToolbar

    host = QtWidgets.QWidget()
    qtbot.addWidget(host)
    host.resize(1000, 600)
    host.show()
    qtbot.waitExposed(host)
    toolbar = FloatingToolbar(host, host)
    for key in ("a", "b", "c"):
        toolbar.add_button(key, QtGui.QIcon(), key)
    toolbar.show()
    toolbar.refit()
    centre = toolbar.geometry().center().x()
    expected = host.mapToGlobal(QtCore.QPoint(host.width() // 2, 0)).x()
    assert abs(centre - expected) <= 2


# ------------------------------------------------------------- S5 step 5: project files


def _save_as(monkeypatch: pytest.MonkeyPatch, path: Path) -> None:
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a, **k: (str(path), ""))


def _open_from(monkeypatch: pytest.MonkeyPatch, path: Path) -> None:
    monkeypatch.setattr(QtWidgets.QFileDialog, "getOpenFileName", lambda *a, **k: (str(path), ""))


def _no_dialog(*_args: Any, **_kw: Any) -> Any:
    raise AssertionError("no file dialog expected")


def _count(win: window_module.MainWindow) -> int:
    return len(win.project.plate.bodies)


def _dirty(win: window_module.MainWindow) -> bool:
    # A call, so mypy doesn't carry a narrowed value across actions.
    return win.dirty


def _move_first(win: window_module.MainWindow) -> None:
    moved = set_position(win.project.plate.bodies[0], 30.0, 40.0)
    win.commit(win.project.with_plate(win.project.plate.with_body(moved)))


def test_save_new_and_open_round_trip(
    window_with_models: window_module.MainWindow,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    qtbot: QtBot,
) -> None:
    win = window_with_models
    _move_first(win)
    win.session.set_value("wall_loops", 4)
    assert _dirty(win)
    assert win.windowTitle().startswith("untitled*")
    _save_as(monkeypatch, tmp_path / "my plate")
    assert win.save_project()
    saved = tmp_path / "my plate.anticline"  # the suffix is added
    assert saved.is_file()
    assert not _dirty(win)
    assert win.windowTitle().startswith("my plate.anticline —")
    expected = [(b.id, b.name, b.transform) for b in win.project.plate.bodies]

    win.new_project()
    assert _count(win) == 0
    assert win.windowTitle().startswith("untitled —")
    win.session.set_value("wall_loops", 2)

    _open_from(monkeypatch, saved)
    win.open_project()
    qtbot.waitUntil(lambda: len(win.project.plate.bodies) == 2, timeout=60_000)
    assert [(b.id, b.name, b.transform) for b in win.project.plate.bodies] == expected
    assert win.session.value("wall_loops") == 4
    assert not _dirty(win)
    assert win.windowTitle().startswith("my plate.anticline —")
    assert not win.history.can_undo
    # Ctrl+S now saves to the same file without asking.
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", _no_dialog)
    _move_first(win)
    assert win.save_project()


def test_new_and_open_ask_before_discarding_changes(
    window_with_models: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = window_with_models
    _move_first(win)
    asked: list[str] = []

    def decline(*args: Any, **_kw: Any) -> bool:
        asked.append(str(args[1]))
        return False

    monkeypatch.setattr(window_module, "confirm", decline)
    monkeypatch.setattr(QtWidgets.QFileDialog, "getOpenFileName", _no_dialog)
    win.new_project()
    win.open_project()
    assert asked == ["New project", "Open project"]
    assert len(win.project.plate.bodies) == 2


def test_a_bad_project_is_reported_and_nothing_changes(
    window_with_models: window_module.MainWindow,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    qtbot: QtBot,
) -> None:
    win = window_with_models
    bad = tmp_path / "bad.anticline"
    bad.write_bytes(b"not a zip")
    warned: list[str] = []
    monkeypatch.setattr(window_module, "warn", lambda *a, **k: warned.append(str(a[2])))
    _open_from(monkeypatch, bad)
    before = win.project
    win.open_project()
    qtbot.waitUntil(lambda: bool(warned), timeout=10_000)
    assert "bad.anticline: not a zip archive" in warned[0]
    assert win.project is before
    assert win.windowTitle().startswith("untitled —")


def test_import_keeps_a_copy_of_the_source(
    window_with_models: window_module.MainWindow,
    models_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    qtbot: QtBot,
) -> None:
    win = window_with_models
    step = models_dir / "10mm_Orientation_Test_Cube.STEP"
    monkeypatch.setattr(
        QtWidgets.QFileDialog, "getOpenFileNames", lambda *a, **k: ([str(step)], "")
    )
    monkeypatch.setattr(QtWidgets.QInputDialog, "getItem", lambda *a, **k: ("Z up", True))
    before = len(win.project.plate.bodies)
    win.import_models()
    qtbot.waitUntil(lambda: len(win.project.plate.bodies) == before + 1, timeout=30_000)
    added = win.project.plate.bodies[-1]
    assert added.source is not None
    assert added.source.body_index == 0
    stored = win._sources[added.source.file]
    assert stored.name == step.name
    assert stored != step
    assert stored.read_bytes() == step.read_bytes()


def test_new_ids_skip_ones_already_taken(window: window_module.MainWindow) -> None:
    taken = {f"body-{n}" for n in range(1, 6)}
    fresh = {window._new_id("body", taken) for _ in range(3)}
    assert len(fresh) == 3
    assert not fresh & taken


def test_restoring_settings_reports_what_it_cannot_apply(
    window: window_module.MainWindow,
) -> None:
    win = window
    win.session.set_value("wall_loops", 5)
    problems = win._restore_settings(
        SettingsDoc(
            presets={"process": "Not installed", "nonsense": "x"},
            edits={
                "process": {"no_such_key": 1, "wall_loops": "lots", "sparse_infill_density_pct": 25}
            },
        )
    )
    assert len(problems) == 4
    assert "'no_such_key' is not known here" in problems[2]
    assert win.session.value("wall_loops") == 2  # the old edit is gone, the bad one refused
    assert win.session.value("sparse_infill_density_pct") == 25
    assert win._restore_machine("unknown_printer")[0].startswith("Printer 'unknown_printer'")


def test_closing_removes_the_session_folder(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(window_module, "Viewport", _FakeViewport)
    win = window_module.MainWindow(load_startup(tmp_path, with_models=False), "test GPU")
    qtbot.addWidget(win)
    folder = win._session_dir
    assert folder.is_dir()
    win.close()
    assert not folder.exists()


def _fake_session_source(win: window_module.MainWindow, source_id: str, folder: str) -> Path:
    """Register a source file that lives in a session sub-folder (like an import copy)."""
    path = win._session_dir / folder / "copy.step"
    path.parent.mkdir()
    path.write_bytes(b"x")
    win._sources[source_id] = path
    return path


def _saved_doc(path: Path) -> ProjectDoc:
    with zipfile.ZipFile(path) as archive:
        return msgspec.json.decode(archive.read("project.json"), type=ProjectDoc)


def _save_and_open(
    win: window_module.MainWindow,
    saved: Path,
    monkeypatch: pytest.MonkeyPatch,
    qtbot: QtBot,
) -> None:
    _save_as(monkeypatch, saved)
    assert win.save_project_as()
    old = win.project
    _open_from(monkeypatch, saved)
    win.open_project()
    qtbot.waitUntil(lambda: win.project is not old, timeout=60_000)


def test_body_title_is_plain_text(window_with_models: window_module.MainWindow) -> None:
    # SEC-018: a body name from a project file must never be parsed as rich text.
    win = window_with_models
    title = win.placement_view.title
    assert title.textFormat() == QtCore.Qt.TextFormat.PlainText
    body = dataclasses.replace(win.project.plate.bodies[0], name="<b>x</b>")
    win.commit(win.project.with_plate(win.project.plate.with_body(body)))
    win.select(body.id)
    assert title.text() == "<b>x</b>"


def test_open_replaces_sources_and_keeps_outside_files(
    window_with_models: window_module.MainWindow,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    qtbot: QtBot,
) -> None:
    win = window_with_models
    outside = dict(win._sources)
    assert outside
    stale = _fake_session_source(win, "stale", "src-9")
    _save_and_open(win, tmp_path / "p.anticline", monkeypatch, qtbot)
    assert not stale.parent.exists()
    assert "stale" not in win._sources
    assert all(v.is_file() for v in outside.values())  # dev model files never deleted
    assert all(win._session_folder(v) is not None for v in win._sources.values())
    assert len(win._sources) == len(outside)


def test_a_failed_open_removes_its_unpack_folder(
    window: window_module.MainWindow,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    qtbot: QtBot,
) -> None:
    win = window
    bad = tmp_path / "bad.anticline"
    bad.write_bytes(b"not a zip")
    warned: list[str] = []
    monkeypatch.setattr(window_module, "warn", lambda *a, **k: warned.append(str(a[2])))
    _open_from(monkeypatch, bad)
    win.open_project()
    qtbot.waitUntil(lambda: bool(warned), timeout=10_000)
    assert not list(win._session_dir.glob("open-*"))


def test_new_project_drops_session_copies_but_keeps_outside_files(
    window_with_models: window_module.MainWindow,
) -> None:
    win = window_with_models
    outside = dict(win._sources)
    copy = _fake_session_source(win, "imported", "src-3")
    win._source_names["imported"] = "orig.step"
    win.new_project()
    assert not copy.parent.exists()
    assert win._sources == outside
    assert win._source_names == {}
    assert _count(win) == 0
    assert all(v.is_file() for v in outside.values())


def test_new_project_does_nothing_while_a_job_runs(
    window_with_models: window_module.MainWindow,
) -> None:
    win = window_with_models
    copy = _fake_session_source(win, "imported", "src-3")
    before = win.project
    win._job = concurrent.futures.Future()
    try:
        win.new_project()
    finally:
        win._job = None
    assert win.project is before
    assert copy.is_file()
    assert "imported" in win._sources


def test_escape_cancels_the_running_job(window: window_module.MainWindow) -> None:
    win = window
    assert not win._job_cancel.is_set()
    win._escape()
    assert win._job_cancel.is_set()


def test_job_errors_are_cleaned_and_capped(
    window: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch, qtbot: QtBot
) -> None:
    win = window
    warned: list[str] = []
    monkeypatch.setattr(window_module, "warn", lambda *a, **k: warned.append(str(a[2])))

    def work() -> None:
        raise RuntimeError("bad\x00" + "x" * 1000)

    assert win._start_job(work, lambda _r: None, "working")
    qtbot.waitUntil(lambda: bool(warned), timeout=10_000)
    assert "\x00" not in warned[0]
    assert warned[0].startswith("Something went wrong: bad")
    assert len(warned[0]) <= 400
    assert win._job is None


def test_open_safely_turns_value_errors_into_messages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading

    def refuse(*_a: Any, **_k: Any) -> OpenedProject:
        raise ValueError("model refused\x00 this")

    monkeypatch.setattr(window_module, "open_project_file", refuse)
    result = window_module._open_safely(tmp_path / "p.anticline", tmp_path, threading.Event())
    assert isinstance(result, str)
    assert "p.anticline" in result
    assert "model refused" in result
    assert "\x00" not in result


def test_saving_after_open_keeps_the_original_source_names(
    window_with_models: window_module.MainWindow,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    qtbot: QtBot,
) -> None:
    win = window_with_models
    first = tmp_path / "first.anticline"
    _save_and_open(win, first, monkeypatch, qtbot)
    names = {s.name for s in _saved_doc(first).sources}
    assert names
    assert not any(n.startswith("0.") for n in names)
    second = tmp_path / "second.anticline"
    _save_as(monkeypatch, second)
    assert win.save_project_as()
    assert {s.name for s in _saved_doc(second).sources} == names


def test_closing_cancels_the_job(window: window_module.MainWindow) -> None:
    win = window
    folder = win._session_dir
    win.close()
    assert win._job_cancel.is_set()
    assert not folder.exists()


# ------------------------------------------------------------- S8-lite: slice and preview


def _fake(win: window_module.MainWindow) -> _FakeViewport:
    viewport = win.viewport
    assert isinstance(viewport, _FakeViewport)
    return viewport


def _has_slice(win: window_module.MainWindow) -> bool:
    # A call, so mypy doesn't carry a narrowed value across the job.
    return win._slice is not None


def _idle(win: window_module.MainWindow) -> bool:
    return win._job is None


def _workspace(win: window_module.MainWindow) -> str:
    return win._workspace


def _slice_and_wait(win: window_module.MainWindow, qtbot: QtBot) -> None:
    win.slice_now()
    qtbot.waitUntil(lambda: _has_slice(win), timeout=60_000)
    qtbot.waitUntil(lambda: _idle(win), timeout=10_000)


def _warnings(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    warned: list[str] = []
    monkeypatch.setattr(window_module, "warn", lambda *a, **k: warned.append(str(a[2])))
    return warned


@pytest.mark.slow
def test_slice_now_shows_the_preview(
    window_with_models: window_module.MainWindow, qtbot: QtBot
) -> None:
    win = window_with_models
    _slice_and_wait(win, qtbot)
    fake = _fake(win)
    result = win._slice
    assert result is not None
    assert _workspace(win) == "Preview"
    assert fake.preview is True
    assert fake.toolpath is result.toolpath
    count = fake.toolpath_segment_count
    assert count > 0
    assert win.preview_slider.minimum() == 0
    assert win.preview_slider.maximum() == count
    assert win.preview_slider.value() == count


@pytest.mark.slow
def test_preview_card_lists_layers_and_material(
    window_with_models: window_module.MainWindow, qtbot: QtBot
) -> None:
    win = window_with_models
    _slice_and_wait(win, qtbot)
    full = win._preview_card()
    result = win._slice
    assert result is not None
    # The slice-time line (owner wishlist, 2026-12-06), then 2 slice lines, 3 flow
    # lines (S17) and 1 safety line. Filament lives in the estimate box only.
    assert len(full) == 7
    assert full[0].startswith("Sliced in ")
    assert full[0].endswith(" s")
    card = full[1:]
    assert card[2:5] == summary_lines(flow_summary(result.toolpath))  # type: ignore[arg-type]
    assert card[5] == "Safety check: no collisions"  # S10: the dev models are safe
    assert f"{result.layer_count} layers" in card[0]
    assert "moves" in card[0]
    assert card[1].startswith("Material")
    assert "mm\u00b3" in card[1]
    assert not any("Filament about" in line for line in full)
    assert _info(_fake(win)) == full  # Preview shows it on the viewport


@pytest.mark.slow
def test_moving_the_slider_shows_up_to_that_segment(
    window_with_models: window_module.MainWindow, qtbot: QtBot
) -> None:
    win = window_with_models
    _slice_and_wait(win, qtbot)
    win.preview_slider.setValue(5)
    assert _fake(win).shown_up_to == 5
    win.preview_slider.setValue(win.preview_slider.maximum())
    assert _fake(win).shown_up_to == win.preview_slider.maximum()


@pytest.mark.slow
def test_back_to_prepare_leaves_preview_mode_and_restores_the_part_card(
    window_with_models: window_module.MainWindow, qtbot: QtBot
) -> None:
    win = window_with_models
    _slice_and_wait(win, qtbot)
    win.show_workspace("Prepare")
    fake = _fake(win)
    assert fake.preview is False
    assert _workspace(win) == "Prepare"
    assert win._slice is not None  # leaving Preview keeps the slice
    win.select(None)
    assert _info(fake) is None
    cube = win.project.plate.bodies[0]
    fake.on_pick(cube.id, 0)
    assert _info(fake) is not None
    assert _info(fake)[0] == cube.name


@pytest.mark.slow
def test_a_plate_change_drops_the_slice(
    window_with_models: window_module.MainWindow, qtbot: QtBot
) -> None:
    win = window_with_models
    _slice_and_wait(win, qtbot)
    _move_first(win)
    assert _fake(win).toolpath is None
    assert win._slice is None
    assert win.preview_slider.maximum() == 0
    assert win.preview_slider.minimum() == 0


@pytest.mark.slow
def test_a_settings_edit_drops_the_slice(
    window_with_models: window_module.MainWindow, qtbot: QtBot
) -> None:
    win = window_with_models
    _slice_and_wait(win, qtbot)
    win.settings_view.values_changed.emit()
    assert _fake(win).toolpath is None
    assert win._slice is None
    assert win.preview_slider.maximum() == 0


@pytest.mark.slow
def test_a_preset_change_drops_the_slice(
    window_with_models: window_module.MainWindow, qtbot: QtBot
) -> None:
    win = window_with_models
    others = [
        n
        for n in win.session.library.names(LayerKind.PROCESS)
        if n != win.session.selected(LayerKind.PROCESS)
    ]
    if not others:
        pytest.skip("no second process preset to switch to")
    _slice_and_wait(win, qtbot)
    win.choose_preset(LayerKind.PROCESS, others[0])
    assert win.session.selected(LayerKind.PROCESS) == others[0]
    assert _fake(win).toolpath is None
    assert win._slice is None
    assert win.preview_slider.maximum() == 0


def test_slicing_an_empty_plate_warns_and_stays_in_prepare(
    window: window_module.MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = window
    warned = _warnings(monkeypatch)
    win.slice_now()
    qtbot.waitUntil(lambda: bool(warned), timeout=10_000)
    qtbot.waitUntil(lambda: _idle(win), timeout=10_000)
    assert "nothing to print" in warned[0]
    assert _workspace(win) == "Prepare"
    assert win._slice is None
    assert _fake(win).toolpath is None
    assert _fake(win).preview is False


def test_slice_and_check_cleans_the_message_of_a_slice_error(
    window_with_models: window_module.MainWindow,
) -> None:
    win = window_with_models
    body = win.project.plate.bodies[0]
    floating = set_position(body, 90.0, 90.0, 25.0)
    plate = win.project.plate.with_body(floating)
    result = window_module._slice_and_check(plate, SliceSettings(), win._current_machine())
    assert isinstance(result, str)
    assert "floats" in result
    assert "\x00" not in result


def test_slice_and_check_strips_control_characters(monkeypatch: pytest.MonkeyPatch) -> None:
    from anticline import pipeline

    def refuse(*_a: Any, **_k: Any) -> Any:
        raise SliceError("bad\x00 part" + "x" * 1000)

    monkeypatch.setattr(pipeline, "slice_plate", refuse)
    startup = load_startup(None, with_models=False)
    result = window_module._slice_and_check(startup.project.plate, SliceSettings(), startup.machine)
    assert isinstance(result, str)
    assert "\x00" not in result
    assert result.startswith("bad")
    assert len(result) <= 500


def test_preview_card_without_a_slice_says_to_press_slice(
    window: window_module.MainWindow,
) -> None:
    card = window._preview_card()
    assert len(card) == 2
    assert "No toolpath" in card[0]
    assert "Slice" in card[1]


def test_a_second_slice_while_a_job_runs_is_ignored(
    window_with_models: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = window_with_models
    started: list[str] = []

    def fake_start(*_a: Any, **_k: Any) -> bool:
        started.append("x")
        return True

    monkeypatch.setattr(win, "_start_job", fake_start)
    running: concurrent.futures.Future[Any] = concurrent.futures.Future()
    win._job = running
    try:
        win.slice_now()
    finally:
        win._job = None
    assert started == []


@pytest.mark.slow
def test_a_result_for_an_old_plate_is_discarded(
    window_with_models: window_module.MainWindow, qtbot: QtBot
) -> None:
    win = window_with_models
    old_project = win.project
    _slice_and_wait(win, qtbot)
    result = win._slice
    assert result is not None
    win.show_workspace("Prepare")
    _move_first(win)
    assert win._slice is None
    win._sliced(old_project, result)
    assert win._slice is None
    assert _fake(win).toolpath is None
    assert _workspace(win) == "Prepare"


def test_ctrl_r_is_registered_for_slicing(window: window_module.MainWindow) -> None:
    keys = {s.key().toString() for s in window.findChildren(QtGui.QShortcut)}
    assert "Ctrl+R" in keys


@pytest.mark.slow
def test_after_preset_change_drops_the_slice(
    window_with_models: window_module.MainWindow, qtbot: QtBot
) -> None:
    win = window_with_models
    _slice_and_wait(win, qtbot)
    win._after_preset_change()
    assert _fake(win).toolpath is None
    assert win._slice is None
    assert win.preview_slider.maximum() == 0


# ------------------------------------------------------------- S9: export G-code


def _output_enabled(win: window_module.MainWindow) -> bool:
    """Whether G-code can be exported (the button also opens the menu for the models)."""
    return any(a.isEnabled() for a in win.top_bar.output_actions[:3])


def _save_to(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setattr(
        QtWidgets.QFileDialog, "getSaveFileName", lambda *_a, **_k: (name, "G-code (*.gcode)")
    )


def _informed(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    told: list[str] = []
    monkeypatch.setattr(window_module, "inform", lambda *a, **k: told.append(str(a[2])))
    return told


def test_output_button_starts_disabled(window: window_module.MainWindow) -> None:
    """Nothing can be exported before a slice exists."""
    assert not _output_enabled(window)


@pytest.mark.slow
def test_output_button_follows_the_slice(
    window_with_models: window_module.MainWindow, qtbot: QtBot
) -> None:
    """The output button enables after slicing and disables when the plate changes."""
    win = window_with_models
    assert not _output_enabled(win)
    _slice_and_wait(win, qtbot)
    assert _output_enabled(win)
    _move_first(win)
    assert not _output_enabled(win)


def test_export_without_a_slice_warns(
    window_with_models: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exporting before slicing asks the user to slice first and opens no dialog."""
    warned = _warnings(monkeypatch)
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", _no_dialog)
    window_with_models.export_gcode()
    assert len(warned) == 1
    assert "Slice the plate first" in warned[0]
    assert _idle(window_with_models)


@pytest.mark.slow
def test_export_writes_a_gcode_file_and_reports(
    window_with_models: window_module.MainWindow,
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Export adds the .gcode suffix, writes the header and reports layers and filament."""
    win = window_with_models
    _slice_and_wait(win, qtbot)
    told = _informed(monkeypatch)
    _save_to(monkeypatch, str(tmp_path / "out"))
    win.export_gcode()
    qtbot.waitUntil(lambda: bool(told), timeout=60_000)
    qtbot.waitUntil(lambda: _idle(win), timeout=10_000)
    target = tmp_path / "out.gcode"
    assert target.exists()
    assert target.read_text(encoding="utf-8").startswith("; HEADER_BLOCK_START")
    assert "layers" in told[0]
    assert "g of filament" in told[0]
    assert "out.gcode" in told[0]
    assert not (tmp_path / "out").exists()


@pytest.mark.slow
def test_export_keeps_an_existing_gcode_suffix(
    window_with_models: window_module.MainWindow,
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A name already ending in .gcode is not suffixed twice."""
    win = window_with_models
    _slice_and_wait(win, qtbot)
    told = _informed(monkeypatch)
    _save_to(monkeypatch, str(tmp_path / "part.gcode"))
    win.export_gcode()
    qtbot.waitUntil(lambda: bool(told), timeout=60_000)
    qtbot.waitUntil(lambda: _idle(win), timeout=10_000)
    assert (tmp_path / "part.gcode").exists()
    assert not (tmp_path / "part.gcode.gcode").exists()


@pytest.mark.slow
def test_cancelling_the_dialog_writes_nothing(
    window_with_models: window_module.MainWindow,
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An empty file name from the dialog starts no job and writes no file."""
    win = window_with_models
    _slice_and_wait(win, qtbot)
    told = _informed(monkeypatch)
    folder = tmp_path / "exports"
    folder.mkdir()
    monkeypatch.chdir(folder)
    _save_to(monkeypatch, "")
    win.export_gcode()
    assert _idle(win)
    assert told == []
    assert list(folder.iterdir()) == []
    assert not list(tmp_path.glob("*.gcode"))


def test_export_safely_returns_a_cleaned_message_on_post_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A PostError becomes a plain string without control characters, capped in length."""
    from anticline.machine.configfile import builtin_machine_configs
    from anticline.post.bambu import PostError, PostSettings
    from anticline.toolpath.ir import Toolpath

    def refuse(*_a: Any, **_k: Any) -> Any:
        raise PostError("unsafe\x00 move" + "x" * 5000)

    from anticline import pipeline

    monkeypatch.setattr(pipeline, "generate_gcode", refuse)
    machine = builtin_machine_configs()["bambu_a1_mini"]
    target = tmp_path / "x.gcode"
    result = window_module._export_safely(
        Toolpath.empty(), machine, PostSettings(), "textured_pei", target
    )
    assert isinstance(result, str)
    assert result.startswith("unsafe")
    assert "\x00" not in result
    assert len(result) <= 2000
    assert not target.exists()


def test_export_failure_is_shown_as_a_warning(
    window_with_models: window_module.MainWindow,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """When the background export returns a message, _exported warns with it."""
    warned = _warnings(monkeypatch)
    told = _informed(monkeypatch)
    window_with_models._exported(tmp_path / "x.gcode", "the toolpath is unsafe")
    assert warned == ["the toolpath is unsafe"]
    assert told == []


def test_ctrl_e_is_registered_for_export(window: window_module.MainWindow) -> None:
    """Ctrl+E exports."""
    keys = {s.key().toString() for s in window.findChildren(QtGui.QShortcut)}
    assert "Ctrl+E" in keys


def test_inform_uses_plain_text(
    window: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The information box never interprets the text as rich text (SEC-011)."""
    from anticline.ui.presets_ui import inform

    seen: list[QtCore.Qt.TextFormat] = []
    texts: list[str] = []

    def peek(box: QtWidgets.QMessageBox, *_a: Any) -> int:
        seen.append(box.textFormat())
        texts.append(box.text())
        return 0

    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", peek)
    inform(window, "Title", "<img src='http://example.invalid/x.png'> saved")
    assert seen == [QtCore.Qt.TextFormat.PlainText]
    assert "<img" in texts[0]


# ------------------------------------------------------------- S6: toolhead


def _viewport(win: window_module.MainWindow) -> _FakeViewport:
    vp = win.viewport
    assert isinstance(vp, _FakeViewport)
    return vp


def _toolhead_on(win: window_module.MainWindow) -> bool:
    return _viewport(win).toolhead_on


def _toolhead_state(win: window_module.MainWindow) -> Any:
    return _viewport(win).toolhead


def _job_free(win: window_module.MainWindow) -> bool:
    return win._job is None


def _count_loader(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    calls: list[int] = []

    def loader() -> list[Any]:
        calls.append(1)
        return []

    monkeypatch.setattr(window_module, "load_toolhead_model", loader)
    return calls


def test_toolhead_button_is_checkable(window: window_module.MainWindow) -> None:
    """The preview bar has a checkable, initially unchecked Toolhead button."""
    button = window.toolhead_button
    assert button.isCheckable()
    assert not button.isChecked()


def test_toolhead_first_check_loads_and_shows(
    window: window_module.MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first check loads the model in the background, then shows it with the cone."""
    calls = _count_loader(monkeypatch)
    window.toolhead_button.setChecked(True)
    qtbot.waitUntil(lambda: _toolhead_state(window) is not None, timeout=5000)
    qtbot.waitUntil(lambda: _job_free(window), timeout=5000)
    assert len(calls) == 1
    state = _toolhead_state(window)
    assert state[0] == []
    assert state[1] is not None
    assert _toolhead_on(window)


def test_toolhead_uncheck_hides_and_recheck_does_not_reload(
    window: window_module.MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unchecking hides the head; checking again shows it without reloading."""
    calls = _count_loader(monkeypatch)
    window.toolhead_button.setChecked(True)
    qtbot.waitUntil(lambda: _toolhead_state(window) is not None, timeout=5000)
    qtbot.waitUntil(lambda: _job_free(window), timeout=5000)
    window.toolhead_button.setChecked(False)
    assert not _toolhead_on(window)
    window.toolhead_button.setChecked(True)
    assert _toolhead_on(window)
    assert len(calls) == 1


def test_toolhead_check_refused_while_busy(
    window: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With another job running, the button un-checks itself and nothing loads."""
    calls = _count_loader(monkeypatch)
    window._job = concurrent.futures.Future()
    try:
        window.toolhead_button.setChecked(True)
        assert not window.toolhead_button.isChecked()
    finally:
        window._job = None
    assert calls == []
    assert _toolhead_state(window) is None


# ------------------------------------------------------- S6: toolhead preload


def _preload_window(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> window_module.MainWindow:
    monkeypatch.setattr(window_module, "Viewport", _FakeViewport)
    win = window_module.MainWindow(
        load_startup(tmp_path, with_models=False), "test GPU", preload_toolhead=True
    )
    qtbot.addWidget(win)
    return win


def _gated_loader(
    monkeypatch: pytest.MonkeyPatch, result: Any, gate: threading.Event | None = None
) -> list[int]:
    calls: list[int] = []

    def loader() -> Any:
        calls.append(1)
        if gate is not None:
            assert gate.wait(10)
        if isinstance(result, BaseException):
            raise result
        return result

    monkeypatch.setattr(window_module, "load_toolhead_model", loader)
    return calls


def _warmed(win: window_module.MainWindow) -> int:
    return _viewport(win).warmed


def _loaded(win: window_module.MainWindow) -> bool:
    return win._toolhead_loaded


def test_preload_loads_once_and_warms_up(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The preload calls the loader once, sets the head and warms up; the head shows.

    The toolhead is on by default in the app (owner wishlist, 2026-12-06).
    """
    calls = _gated_loader(monkeypatch, [])
    win = _preload_window(qtbot, tmp_path, monkeypatch)
    qtbot.waitUntil(lambda: _loaded(win), timeout=5000)
    assert len(calls) == 1
    state = _toolhead_state(win)
    assert state[0] == []
    assert state[1] is not None
    assert _warmed(win) > 0
    assert win.toolhead_button.isChecked()
    assert _toolhead_on(win)


def test_check_after_preload_shows_immediately(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Checking the button after the preload shows the head with no second load."""
    calls = _gated_loader(monkeypatch, [])
    win = _preload_window(qtbot, tmp_path, monkeypatch)
    qtbot.waitUntil(lambda: _loaded(win), timeout=5000)
    win.toolhead_button.setChecked(True)
    assert _toolhead_on(win)
    assert len(calls) == 1


def test_check_during_preload_waits_without_second_load(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Checking while the preload runs starts no second load; the head appears when it ends."""
    gate = threading.Event()
    calls = _gated_loader(monkeypatch, [], gate)
    try:
        win = _preload_window(qtbot, tmp_path, monkeypatch)
        qtbot.waitUntil(lambda: len(calls) == 1, timeout=5000)
        win.toolhead_button.setChecked(True)
        assert not _toolhead_on(win)
        assert win.toolhead_button.isChecked()
        assert _job_free(win)
        gate.set()
        qtbot.waitUntil(lambda: _toolhead_on(win), timeout=5000)
    finally:
        gate.set()
    assert len(calls) == 1
    assert _toolhead_state(win) is not None


def test_preload_does_not_hold_the_job_slot(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """While the preload runs, no job is held and another job can start."""
    gate = threading.Event()
    calls = _gated_loader(monkeypatch, [], gate)
    try:
        win = _preload_window(qtbot, tmp_path, monkeypatch)
        qtbot.waitUntil(lambda: len(calls) == 1, timeout=5000)
        assert _job_free(win)
        done: list[int] = []
        started = win._start_job(lambda: 1, lambda r: done.append(r), "test job")
        assert started
        qtbot.waitUntil(lambda: done == [1], timeout=5000)
        qtbot.waitUntil(lambda: _job_free(win), timeout=5000)
        assert not _loaded(win)
    finally:
        gate.set()
    qtbot.waitUntil(lambda: _loaded(win), timeout=5000)


def test_preload_message_result_gives_cone_only(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A loader returning a message string still sets a cone-only head."""
    _gated_loader(monkeypatch, "no CAD kernel")
    win = _preload_window(qtbot, tmp_path, monkeypatch)
    qtbot.waitUntil(lambda: _loaded(win), timeout=5000)
    state = _toolhead_state(win)
    assert state[0] == []
    assert state[1] is not None


def test_preload_failure_is_not_fatal(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A loader that raises leaves the window working with a cone-only head."""
    _gated_loader(monkeypatch, RuntimeError("boom"))
    win = _preload_window(qtbot, tmp_path, monkeypatch)
    qtbot.waitUntil(lambda: _loaded(win), timeout=5000)
    state = _toolhead_state(win)
    assert state[0] == []
    assert state[1] is not None
    assert _job_free(win)
    win.toolhead_button.setChecked(True)
    assert _toolhead_on(win)


def test_no_preload_by_default(
    window: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the keyword, construction never calls the loader."""
    calls = _count_loader(monkeypatch)
    assert calls == []
    assert not _loaded(window)
    assert window._toolhead_preload is None
    assert _toolhead_state(window) is None


def test_default_construction_does_not_call_loader(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The loader is patched before construction and stays uncalled."""
    calls = _count_loader(monkeypatch)
    monkeypatch.setattr(window_module, "Viewport", _FakeViewport)
    win = window_module.MainWindow(load_startup(tmp_path, with_models=False), "test GPU")
    qtbot.addWidget(win)
    qtbot.wait(300)
    assert calls == []
    assert not _loaded(win)


def test_preload_twice_starts_one_load(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Calling preload_toolhead again, running or finished, starts no second load."""
    gate = threading.Event()
    calls = _gated_loader(monkeypatch, [], gate)
    try:
        win = _preload_window(qtbot, tmp_path, monkeypatch)
        qtbot.waitUntil(lambda: len(calls) == 1, timeout=5000)
        win.preload_toolhead()
        gate.set()
        qtbot.waitUntil(lambda: _loaded(win), timeout=5000)
    finally:
        gate.set()
    win.preload_toolhead()
    qtbot.wait(100)
    assert len(calls) == 1


# ------------------------------------------------------------- S10: safety in Preview


@pytest.fixture(scope="module")
def cube_result() -> SliceResult:
    """The first dev model sliced with defaults (a real, safe result to show)."""
    cube = load_dev_models()[0][0]
    return slice_plate(Plate(bodies=(cube,)), SliceSettings())


def _bad_report() -> SafetyReport:
    return SafetyReport(
        (
            Violation(5, (10.0, 20.0, 1.0), "the toolhead would hit printed material"),
            Violation(9, (11.0, 21.0, 2.0), "extrusion slopes 25.0°, too steep"),
        ),
        2,
    )


def test_unsafe_slice_shows_red_marks_and_the_reason(
    window: window_module.MainWindow, cube_result: SliceResult
) -> None:
    """A report with 2 violations marks 2 points and says export is blocked."""
    win = window
    win._sliced(win.project, cube_result, _bad_report())
    viewport = _fake(win)
    points = np.asarray(viewport.violations)
    assert points.shape == (2, 3)
    assert points.tolist() == [[10.0, 20.0, 1.0], [11.0, 21.0, 2.0]]
    card = win._preview_card()
    assert "Safety check: 2 problem(s), export blocked (red marks)" in card
    assert "the toolhead would hit printed material" in card[-1]
    assert _info(viewport) == card


def test_safe_slice_says_no_collisions_and_marks_nothing(
    window: window_module.MainWindow, cube_result: SliceResult
) -> None:
    """An ok report shows 'no collisions' and no red marks."""
    win = window
    win._sliced(win.project, cube_result, SafetyReport((), 0))
    assert "Safety check: no collisions" in win._preview_card()
    assert np.asarray(_fake(win).violations).shape == (0, 3)


def test_slice_without_a_report_has_no_safety_line(
    window: window_module.MainWindow, cube_result: SliceResult
) -> None:
    """When no report was made, the card has no safety line."""
    win = window
    win._sliced(win.project, cube_result)
    assert not any(line.startswith("Safety check") for line in win._preview_card())


def test_dropping_the_slice_clears_the_red_marks(
    window: window_module.MainWindow, cube_result: SliceResult
) -> None:
    """``_drop_slice`` empties the marks and forgets the report."""
    win = window
    win._sliced(win.project, cube_result, _bad_report())
    win._drop_slice()
    marks = np.asarray(_fake(win).violations)
    assert marks.shape == (0, 3)
    assert win._slice is None
    assert not any(line.startswith("Safety check") for line in win._preview_card())


# ------------------------------------------------------------- S12: anchors


def _roof_face_triangle(roof: Any) -> int:
    return int(np.flatnonzero(roof.face_ids == 2)[0])


def _anchor_button(win: window_module.MainWindow) -> QtWidgets.QAbstractButton:
    return win.toolbar.buttons["anchor_face"]


def _roof_faces(win: window_module.MainWindow) -> frozenset[int]:
    faces: frozenset[int] = _body_by_name(win, "roof").anchor_faces
    return faces


def test_anchor_tool_marks_a_face_and_stays_armed(
    window_with_models: window_module.MainWindow,
) -> None:
    """Arm the tool, pick the roof face: it becomes an anchor, the tool stays armed, hint shows."""
    win = window_with_models
    roof = _body_by_name(win, "roof")
    _anchor_button(win).click()
    assert _anchor_button(win).isChecked()
    _fake(win).on_pick(roof.id, _roof_face_triangle(roof))
    assert _roof_faces(win) == {2}
    assert _anchor_button(win).isChecked()
    info = _info(_fake(win))
    assert info is not None
    assert "Anchor face" in info[0]


def test_anchor_tool_unmarks_on_a_second_pick(
    window_with_models: window_module.MainWindow,
) -> None:
    """Picking the same face again removes the anchor."""
    win = window_with_models
    roof = _body_by_name(win, "roof")
    _anchor_button(win).click()
    _fake(win).on_pick(roof.id, _roof_face_triangle(roof))
    _fake(win).on_pick(roof.id, _roof_face_triangle(roof))
    assert _roof_faces(win) == frozenset()
    assert _anchor_button(win).isChecked()


def test_anchor_tool_ends_on_an_empty_click(
    window_with_models: window_module.MainWindow,
) -> None:
    """A click on nothing ends the tool without editing."""
    win = window_with_models
    _anchor_button(win).click()
    before = win.project
    _fake(win).on_pick(None, None)
    assert not _anchor_button(win).isChecked()
    assert win.project is before


def test_anchor_tool_ends_on_escape(window_with_models: window_module.MainWindow) -> None:
    """Esc ends the anchor tool."""
    win = window_with_models
    _anchor_button(win).click()
    assert _anchor_button(win).isChecked()
    win._escape()
    assert not _anchor_button(win).isChecked()
    roof = _body_by_name(win, "roof")
    _fake(win).on_pick(roof.id, _roof_face_triangle(roof))  # a plain pick now just selects
    assert _roof_faces(win) == frozenset()


def test_arming_the_anchor_tool_ends_lay_flat(
    window_with_models: window_module.MainWindow,
) -> None:
    """Arming the anchor tool disarms Lay flat."""
    win = window_with_models
    win.select(win.project.plate.bodies[0].id)
    win.arm_lay_flat(True)
    assert win.placement_view.lay_flat_button.isChecked()
    win.arm_anchor_face(True)
    assert _anchor_button(win).isChecked()
    assert not win.placement_view.lay_flat_button.isChecked()


# Regression (found by the test-writer agent): arming Lay flat ends the anchor tool.
def test_arming_lay_flat_ends_the_anchor_tool(
    window_with_models: window_module.MainWindow,
) -> None:
    """Arming Lay flat disarms the anchor tool."""
    win = window_with_models
    win.select(win.project.plate.bodies[0].id)
    win.arm_anchor_face(True)
    win.arm_lay_flat(True)
    assert win.placement_view.lay_flat_button.isChecked()
    assert not _anchor_button(win).isChecked()


def test_each_anchor_toggle_is_one_undo_step(
    window_with_models: window_module.MainWindow,
) -> None:
    """Two toggles are undone one at a time."""
    win = window_with_models
    roof = _body_by_name(win, "roof")
    tri = _roof_face_triangle(roof)
    win.arm_anchor_face(True)
    _fake(win).on_pick(roof.id, tri)
    _fake(win).on_pick(roof.id, tri)
    assert _roof_faces(win) == frozenset()
    win.undo()
    assert _roof_faces(win) == {2}
    win.undo()
    assert _roof_faces(win) == frozenset()
    win.redo()
    assert _roof_faces(win) == {2}


def test_objects_list_marks_bodies_with_anchors(
    window_with_models: window_module.MainWindow,
) -> None:
    """Only the roof's list item gets the amber icon once its face is an anchor."""
    win = window_with_models
    roof = _body_by_name(win, "roof")
    rows = {b.id: i for i, b in enumerate(win.project.plate.bodies)}
    cube_row, roof_row = rows[win.project.plate.bodies[0].id], rows[roof.id]
    assert win.object_list.item(roof_row).icon().isNull()
    win.arm_anchor_face(True)
    _fake(win).on_pick(roof.id, _roof_face_triangle(roof))
    assert not win.object_list.item(roof_row).icon().isNull()
    assert win.object_list.item(roof_row).toolTip() == "Has anchor faces"
    assert win.object_list.item(cube_row).icon().isNull()


def test_card_shows_anchor_stats_for_an_anchored_roof(
    window_with_models: window_module.MainWindow,
) -> None:
    """The selected anchored roof's card shows its area, slope and the limit check."""
    win = window_with_models
    roof = _body_by_name(win, "roof")
    win.arm_anchor_face(True)
    _fake(win).on_pick(roof.id, _roof_face_triangle(roof))
    win.arm_anchor_face(False)  # back to the card
    info = _info(_fake(win))
    assert info is not None
    assert "Anchor: 100.4 mm2, steepest 5.0 deg" in info
    assert "Within the 11.5 deg slope limit" in info


def test_role_dropdown_makes_an_anchor_and_undoes(
    window_with_models: window_module.MainWindow,
) -> None:
    """Choosing Anchor for the cube sets its role; undo restores Part; show_body follows."""
    win = window_with_models
    cube = win.project.plate.bodies[0]
    win.select(cube.id)
    combo = win.placement_view.role_combo
    assert combo.currentData() == "part"
    win.placement_view.role_chosen.emit("anchor")
    assert win.project.plate.body(cube.id).role.value == "anchor"
    assert combo.currentData() == "anchor"
    assert not win.object_list.item(0).icon().isNull()
    assert win.object_list.item(0).toolTip() == "Anchor surface"
    win.undo()
    assert win.project.plate.body(cube.id).role.value == "part"
    assert combo.currentData() == "part"


def test_role_choice_without_a_selection_or_with_junk_is_ignored(
    window_with_models: window_module.MainWindow,
) -> None:
    """No selected body, or an unknown role value, changes nothing."""
    win = window_with_models
    before = win.project
    win.placement_view.role_chosen.emit("anchor")
    assert win.project is before
    win.select(win.project.plate.bodies[0].id)
    win.placement_view.role_chosen.emit("nonsense")
    assert win.project is before


def test_role_dropdown_disables_unfinished_roles(
    window_with_models: window_module.MainWindow,
) -> None:
    """Keep-out is listed but disabled; Part, Anchor and Modifier (S19) are enabled."""
    combo = window_with_models.placement_view.role_combo
    model: Any = combo.model()
    enabled = {
        str(combo.itemData(i)): bool(model.item(i).isEnabled()) for i in range(combo.count())
    }
    assert enabled == {"part": True, "anchor": True, "modifier": True, "keepout": False}


# ------------------------------------------------------------- S13: validation


def _collision_anchor(x: float, y: float, z: float) -> Any:
    """The imported 20 deg V surface as a free anchor, placed at (x, y) with its base at z."""
    imported = import_file(MODELS_DIR / "collision_surface_test.STEP").bodies[0]
    body = body_from_mesh(
        "free-anchor",
        "collision surface",
        imported.mesh,
        kind=BodyKind.SURFACE,
        role=Role.ANCHOR,
        face_ids=imported.face_ids,
    )
    return set_position(body, x, y, z)


def _card(win: window_module.MainWindow) -> list[str]:
    info = _info(_fake(win))
    assert info is not None
    return [str(line) for line in info]


def test_selecting_a_flipped_cube_shows_the_overhang_warning(
    window_with_models: window_module.MainWindow,
) -> None:
    """An upside-down cube has an overhanging notch floor; the card warns about it."""
    win = window_with_models
    cube = win.project.plate.bodies[0]
    win.select(cube.id)
    assert not any("overhang" in line for line in _card(win))
    flipped = set_rotation(cube, (180.0, 0.0, 0.0))
    win.commit(win.project.with_plate(win.project.plate.with_body(flipped)))
    win.select(cube.id)
    lines = _card(win)
    assert any(line.startswith("Warning:") and "overhangs from Z 5.0" in line for line in lines)


def test_selecting_a_steep_free_anchor_over_the_cube_shows_both_warnings(
    window_with_models: window_module.MainWindow,
) -> None:
    """A 20 deg free anchor hanging past the cube: 'Too steep', and it spans the cube."""
    win = window_with_models
    anchor = _collision_anchor(60.0, 90.0, 4.0)
    win.commit(win.project.with_plate(win.project.plate.with_body(anchor)))
    win.select(anchor.id)
    lines = _card(win)
    assert any(line.startswith("Too steep") for line in lines)
    # Surface hanging outside the part is fine (owner, 2026-12-05): it spans the cube.
    assert any(line.startswith("Spans ") for line in lines)


def test_free_anchor_away_from_parts_warns_it_is_ignored(
    window_with_models: window_module.MainWindow,
) -> None:
    """A free anchor over no part says so."""
    win = window_with_models
    anchor = _collision_anchor(200.0, 40.0, 4.0)
    win.commit(win.project.with_plate(win.project.plate.with_body(anchor)))
    win.select(anchor.id)
    assert "Warning: not inside any part; ignored when slicing" in _card(win)


def test_second_card_refresh_uses_the_coverage_cache(
    window_with_models: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refreshing the same anchor card twice runs the span check once."""
    win = window_with_models
    anchor = _collision_anchor(60.0, 90.0, 4.0)
    win.commit(win.project.with_plate(win.project.plate.with_body(anchor)))
    calls: list[int] = []
    real = anchor_spans

    def counting(body: Any, parts: Any) -> Any:
        calls.append(1)
        return real(body, parts)

    monkeypatch.setattr(window_module, "anchor_spans", counting)
    win.select(anchor.id)
    first = _card(win)
    win.select(None)
    win.select(anchor.id)
    assert _card(win) == first
    assert len(calls) == 1
    moved = set_position(anchor, 61.0, 90.0, 4.0)
    win.commit(win.project.with_plate(win.project.plate.with_body(moved)))
    win.select(anchor.id)
    assert len(calls) == 2  # a new placement is a new cache key


# ------------------------------------------------------------- S17: Preview colour mode


def _with_fake_slice(win: window_module.MainWindow) -> Any:
    """Give the window a cheap stand-in slice (a thickening line), without slicing."""
    b = ToolpathBuilder()
    b.extrude(
        [[0, 0, 0.2], [1, 0, 0.2], [2, 0, 0.2]],
        width=0.42,
        height=[0.10, 0.15, 0.20],
        feed=50.0,
        feature=Feature.OUTER_WALL,
    )
    toolpath = b.build()
    result = types.SimpleNamespace(
        toolpath=toolpath,
        layer_count=1,
        part_volume_mm3=1.0,
        support_skipped_curved=False,
        support_blocked_mm2=0.0,
        skipped_parts=(),
        lost_balance=(),
        old_balance=(),
    )
    win._slices = [window_module.PlateSlice(win.project.plate.bodies, cast(Any, result))]
    win._show_slice()
    win.preview_slider.setMaximum(2)
    win.preview_slider.setValue(1)
    return result


def test_color_combo_has_the_three_modes(window: window_module.MainWindow) -> None:
    combo = window.color_combo
    assert combo.count() == 3
    assert [combo.itemData(i) for i in range(3)] == ["feature", "height", "flow"]
    assert combo.currentIndex() == 0
    assert all(combo.itemText(i).startswith("Color") for i in range(3))


def test_set_color_mode_recolours_and_keeps_the_slider(window: window_module.MainWindow) -> None:
    win = window
    result = _with_fake_slice(win)
    win.set_color_mode("height")
    fake = _fake(win)
    assert fake.color_by == "height"
    assert fake.toolpath is result.toolpath
    assert win.preview_slider.value() == 1
    assert fake.shown_up_to == 1
    assert win.color_combo.currentData() == "height"
    win.set_color_mode("flow")
    assert _fake(win).color_by == "flow"
    assert win.preview_slider.value() == 1


def test_set_color_mode_without_a_slice_only_remembers_the_mode(
    window: window_module.MainWindow,
) -> None:
    window.set_color_mode("flow")
    assert window.color_combo.currentData() == "flow"
    assert _fake(window).toolpath is None


def test_an_unknown_color_mode_is_ignored(window: window_module.MainWindow) -> None:
    win = window
    _with_fake_slice(win)
    win.set_color_mode("height")
    win.set_color_mode("rainbow")
    assert _fake(win).color_by == "height"
    assert win.color_combo.currentData() == "height"
    assert win.preview_slider.value() == 1


def test_the_combo_drives_the_mode(window: window_module.MainWindow) -> None:
    win = window
    _with_fake_slice(win)
    win.color_combo.setCurrentIndex(2)
    win.color_combo.activated.emit(2)
    assert _fake(win).color_by == "flow"


def test_the_card_names_the_colours_for_height_and_flow(window: window_module.MainWindow) -> None:
    win = window
    result = _with_fake_slice(win)
    summary = flow_summary(result.toolpath)
    assert summary is not None
    plain = summary_lines(summary)

    assert win._preview_card()[2:] == plain  # feature mode: the plain summary

    win.set_color_mode("height")
    card = win._preview_card()
    assert card[2].startswith("Colours: bead height")
    assert "0.100" in card[2]
    assert "0.200" in card[2]
    assert card[3:6] == plain[1:]
    assert not any("Filament about" in line for line in card)

    win.set_color_mode("flow")
    card = win._preview_card()
    assert card[2].startswith("Colours: flow")
    assert "mm3/s" in card[2]
    assert card[3] == plain[0]
    assert card[4] == plain[2]
    assert not any("Filament about" in line for line in card)


def test_the_card_text_is_plain_ascii_in_every_mode(window: window_module.MainWindow) -> None:
    win = window
    _with_fake_slice(win)
    for mode in ("feature", "height", "flow"):
        win.set_color_mode(mode)
        for line in win._preview_card()[2:]:
            assert line.isascii()


def test_switching_mode_in_preview_refreshes_the_card(window: window_module.MainWindow) -> None:
    win = window
    _with_fake_slice(win)
    win.show_workspace("Preview")
    win.set_color_mode("height")
    info = _info(_fake(win))
    assert info[2].startswith("Colours: bead height")
    assert not any("Filament about" in line for line in info)


# ------------------------------------------------------------------ copy, paste, duplicate


def _width_mm(body: Any) -> float:
    lo, hi = body.world_bounds()
    return float(hi[0] - lo[0])


def test_copy_paste_shortcuts_are_bound(window_with_models: window_module.MainWindow) -> None:
    keys = {s.key().toString() for s in window_with_models.findChildren(QtGui.QShortcut)}
    assert {"Ctrl+C", "Ctrl+V", "Ctrl+D"} <= keys


def test_paste_adds_a_selected_copy_one_width_plus_gap_to_the_right(
    window_with_models: window_module.MainWindow,
) -> None:
    win = window_with_models
    roof = win.project.plate.bodies[1]
    anchored = dataclasses.replace(roof, anchor_faces=frozenset({2}))
    win.commit(win.project.with_plate(win.project.plate.with_body(anchored)))
    win.select(roof.id)
    before = len(win.project.plate.bodies)
    win.copy_selected()
    win.paste()
    bodies = win.project.plate.bodies
    assert len(bodies) == before + 1
    copy = bodies[-1]
    assert copy.id != roof.id
    assert len({b.id for b in bodies}) == len(bodies)
    assert win.selected_id == copy.id
    assert copy.mesh == anchored.mesh
    np.testing.assert_array_equal(copy.face_ids, anchored.face_ids)
    assert copy.role is anchored.role
    assert copy.anchor_faces == anchored.anchor_faces
    assert copy.anchor_mode is anchored.anchor_mode
    assert copy.source == anchored.source
    lo0, hi0 = anchored.world_bounds()
    lo1, hi1 = copy.world_bounds()
    shift = (hi0[0] - lo0[0]) + window_module.PASTE_GAP_MM
    assert lo1[0] - lo0[0] == pytest.approx(shift, abs=1e-6)
    assert lo1[1] == pytest.approx(lo0[1], abs=1e-6)
    assert lo1[2] == pytest.approx(lo0[2], abs=1e-6)
    assert hi1[0] - lo1[0] == pytest.approx(hi0[0] - lo0[0], abs=1e-6)


def test_the_paste_gap_is_five_mm() -> None:
    assert window_module.PASTE_GAP_MM == 5.0


def test_repeated_pastes_keep_stepping_right(
    window_with_models: window_module.MainWindow,
) -> None:
    win = window_with_models
    cube = win.project.plate.bodies[0]
    win.select(cube.id)
    win.copy_selected()
    starts = [float(cube.world_bounds()[0][0])]
    for _ in range(3):
        win.paste()
        starts.append(float(win.project.plate.bodies[-1].world_bounds()[0][0]))
    step = _width_mm(cube) + window_module.PASTE_GAP_MM
    assert np.diff(starts) == pytest.approx([step] * 3, abs=1e-6)
    assert len({b.id for b in win.project.plate.bodies}) == len(win.project.plate.bodies)


def test_paste_with_nothing_copied_does_nothing(
    window_with_models: window_module.MainWindow,
) -> None:
    win = window_with_models
    before = win.project
    win.paste()
    assert win.project is before
    win.select(win.project.plate.bodies[0].id)
    win.paste()  # a selection alone is not a copy
    assert win.project is before


def test_copy_without_a_selection_keeps_the_old_clipboard(
    window_with_models: window_module.MainWindow,
) -> None:
    win = window_with_models
    cube = win.project.plate.bodies[0]
    win.select(cube.id)
    win.copy_selected()
    win.select(None)
    win.copy_selected()
    win.paste()
    assert len(win.project.plate.bodies) == 3


def test_paste_is_undoable(window_with_models: window_module.MainWindow) -> None:
    win = window_with_models
    before = [b.id for b in win.project.plate.bodies]
    win.select(before[0])
    win.copy_selected()
    win.paste()
    pasted = win.project.plate.bodies[-1].id
    win.undo()
    assert [b.id for b in win.project.plate.bodies] == before
    win.redo()
    assert win.project.plate.bodies[-1].id == pasted


def test_duplicate_copies_and_pastes_the_selection(
    window_with_models: window_module.MainWindow,
) -> None:
    win = window_with_models
    cube = win.project.plate.bodies[0]
    win.select(cube.id)
    win.duplicate_selected()
    bodies = win.project.plate.bodies
    assert len(bodies) == 3
    assert bodies[-1].id != cube.id
    assert win.selected_id == bodies[-1].id
    assert bodies[-1].mesh == cube.mesh
    shift = float(bodies[-1].world_bounds()[0][0] - cube.world_bounds()[0][0])
    assert shift == pytest.approx(_width_mm(cube) + window_module.PASTE_GAP_MM, abs=1e-6)


def test_duplicate_without_a_selection_does_nothing(
    window_with_models: window_module.MainWindow,
) -> None:
    win = window_with_models
    before = win.project
    win.duplicate_selected()
    assert win.project is before


# ---------------------------------------------- S19: modifier role in the window


def test_choosing_modifier_starts_from_the_plate_infill_settings(
    window_with_models: window_module.MainWindow,
) -> None:
    win = window_with_models
    cube = win.project.plate.bodies[0]
    win.select(cube.id)
    win.placement_view.role_chosen.emit("modifier")
    body = win.project.plate.body(cube.id)
    assert body.role is Role.MODIFIER
    assert body.infill_density_pct == 15.0
    assert body.infill_pattern == "cubic"
    assert win.placement_view.pattern_combo.currentData() == "cubic"
    win.undo()
    assert win.project.plate.body(cube.id).role is Role.PART


def test_choosing_modifier_follows_edited_plate_settings(
    window_with_models: window_module.MainWindow,
) -> None:
    win = window_with_models
    win.session.set_value("sparse_infill_density_pct", 30)
    win.session.set_value("sparse_infill_pattern", "gyroid")
    cube = win.project.plate.bodies[0]
    win.select(cube.id)
    win.placement_view.role_chosen.emit("modifier")
    body = win.project.plate.body(cube.id)
    assert body.infill_density_pct == 30.0
    assert body.infill_pattern == "gyroid"


def test_modifier_overrides_survive_a_role_round_trip(
    window_with_models: window_module.MainWindow,
) -> None:
    """A modifier that already has overrides keeps them when its role is chosen again."""
    win = window_with_models
    cube = win.project.plate.bodies[0]
    win.select(cube.id)
    win.placement_view.role_chosen.emit("modifier")
    win.placement_view.modifier_infill_chosen.emit(60.0, "gyroid")
    body = win.project.plate.body(cube.id)
    assert (body.infill_density_pct, body.infill_pattern) == (60.0, "gyroid")
    win.placement_view.role_chosen.emit("modifier")
    body = win.project.plate.body(cube.id)
    assert (body.infill_density_pct, body.infill_pattern) == (60.0, "gyroid")


def test_editing_the_modifier_infill_is_undoable(
    window_with_models: window_module.MainWindow,
) -> None:
    win = window_with_models
    cube = win.project.plate.bodies[0]
    win.select(cube.id)
    win.placement_view.role_chosen.emit("modifier")
    win.placement_view.modifier_infill_chosen.emit(70.0, "rectilinear")
    body = win.project.plate.body(cube.id)
    assert (body.infill_density_pct, body.infill_pattern) == (70.0, "rectilinear")
    win.undo()
    body = win.project.plate.body(cube.id)
    assert (body.infill_density_pct, body.infill_pattern) == (15.0, "cubic")


def test_modifier_infill_without_a_selection_is_ignored(
    window_with_models: window_module.MainWindow,
) -> None:
    win = window_with_models
    before = win.project
    win.placement_view.modifier_infill_chosen.emit(70.0, "grid")
    assert win.project is before


def test_choosing_modifier_starts_walls_from_the_plate_wall_loops(
    window_with_models: window_module.MainWindow,
) -> None:
    win = window_with_models
    cube = win.project.plate.bodies[0]
    win.select(cube.id)
    assert cube.wall_loops is None
    win.placement_view.role_chosen.emit("modifier")
    body = win.project.plate.body(cube.id)
    assert body.role is Role.MODIFIER
    assert body.wall_loops == BUILTIN_CATALOG["wall_loops"].default


def test_choosing_modifier_again_keeps_an_edited_wall_count(
    window_with_models: window_module.MainWindow,
) -> None:
    win = window_with_models
    cube = win.project.plate.bodies[0]
    win.select(cube.id)
    win.placement_view.role_chosen.emit("modifier")
    win.placement_view.modifier_walls_chosen.emit(7)
    win.placement_view.role_chosen.emit("modifier")
    assert win.project.plate.body(cube.id).wall_loops == 7


def test_editing_the_modifier_walls_is_undoable(
    window_with_models: window_module.MainWindow,
) -> None:
    win = window_with_models
    cube = win.project.plate.bodies[0]
    win.select(cube.id)
    win.placement_view.role_chosen.emit("modifier")
    default = win.project.plate.body(cube.id).wall_loops
    win.placement_view.modifier_walls_chosen.emit(6)
    assert win.project.plate.body(cube.id).wall_loops == 6
    win.undo()
    assert win.project.plate.body(cube.id).wall_loops == default


def test_modifier_walls_without_a_selection_are_ignored(
    window_with_models: window_module.MainWindow,
) -> None:
    win = window_with_models
    before = win.project
    win.placement_view.modifier_walls_chosen.emit(4)
    assert win.project is before


# --- editable machine G-code (multi-line text settings) -------------------------------


class TestTextSummary:
    @pytest.mark.parametrize("blank", ["", " ", "\n\n", " \t"])
    def test_blank_is_builtin(self, blank: str) -> None:
        assert text_summary(blank) == "Built-in  \u00b7  Edit\u2026"

    def test_one_line_is_singular(self) -> None:
        assert text_summary("G28") == "Custom, 1 line  \u00b7  Edit\u2026"

    def test_several_lines_are_plural(self) -> None:
        assert text_summary("G28\nG29\r\nM84\n") == "Custom, 3 lines  \u00b7  Edit\u2026"


def _gcode_view(qtbot: QtBot, defaults: str = "BUILTIN\nG28") -> SettingsView:
    view = SettingsView(_session(), (Scope.MACHINE,), quick_access=False)
    qtbot.addWidget(view)
    view.text_defaults = lambda key: defaults
    return view


class _FakeDialog:
    """Stands in for ``TextSettingDialog``: records its arguments, returns a canned answer."""

    result = QtWidgets.QDialog.DialogCode.Accepted
    answer = ""
    seen: ClassVar[list[tuple[str, str]]] = []

    def __init__(
        self, parent: QtWidgets.QWidget, title: str, help_text: str, text: str, default: str
    ) -> None:
        type(self).seen.append((text, default))

    def exec(self) -> QtWidgets.QDialog.DialogCode:
        return type(self).result

    def text(self) -> str:
        return type(self).answer


@pytest.fixture
def fake_dialog(monkeypatch: pytest.MonkeyPatch) -> type[_FakeDialog]:
    _FakeDialog.result = QtWidgets.QDialog.DialogCode.Accepted
    _FakeDialog.answer = ""
    _FakeDialog.seen = []
    monkeypatch.setattr(sv_module, "TextSettingDialog", _FakeDialog)
    return _FakeDialog


class TestMultilineRow:
    def test_editor_is_a_button_showing_the_summary(self, qtbot: QtBot) -> None:
        view = _gcode_view(qtbot)
        editor = view.rows["machine_start_gcode"].editor
        assert isinstance(editor, QtWidgets.QPushButton)
        assert editor.text() == text_summary("")
        view.session.set_value("machine_start_gcode", "G28\nG29")
        view.rows["machine_start_gcode"].show_value("G28\nG29")
        assert editor.text() == text_summary("G28\nG29")

    def test_click_emits_text_edit_requested(
        self, qtbot: QtBot, fake_dialog: type[_FakeDialog]
    ) -> None:
        view = _gcode_view(qtbot)
        row = view.rows["machine_end_gcode"]
        assert isinstance(row.editor, QtWidgets.QPushButton)
        with qtbot.waitSignal(row.text_edit_requested) as blocker:
            row.editor.click()
        assert blocker.args == ["machine_end_gcode"]

    def test_edit_stores_custom_text(self, qtbot: QtBot, fake_dialog: type[_FakeDialog]) -> None:
        view = _gcode_view(qtbot)
        fake_dialog.answer = "; mine\nG28\n"
        with qtbot.waitSignal(view.values_changed):
            view._edit_text("machine_start_gcode")
        assert view.session.value("machine_start_gcode") == "; mine\nG28\n"
        assert view.session.is_modified("machine_start_gcode")
        # The editor opened on the built-in text, since the setting was empty.
        assert fake_dialog.seen == [("BUILTIN\nG28", "BUILTIN\nG28")]

    def test_text_equal_to_the_builtin_is_stored_empty(
        self, qtbot: QtBot, fake_dialog: type[_FakeDialog]
    ) -> None:
        view = _gcode_view(qtbot)
        view.session.set_value("machine_start_gcode", "; mine")
        fake_dialog.answer = "\nBUILTIN\nG28  \n\n"  # equal after stripping
        view._edit_text("machine_start_gcode")
        assert view.session.value("machine_start_gcode") == ""
        # Reopened from the stored custom text this time.
        assert fake_dialog.seen == [("; mine", "BUILTIN\nG28")]

    def test_cancel_changes_nothing(self, qtbot: QtBot, fake_dialog: type[_FakeDialog]) -> None:
        view = _gcode_view(qtbot)
        fake_dialog.result = QtWidgets.QDialog.DialogCode.Rejected
        fake_dialog.answer = "; should not be stored"
        changed: list[bool] = []
        view.values_changed.connect(lambda: changed.append(True))
        view._edit_text("machine_end_gcode")
        assert view.session.value("machine_end_gcode") == ""
        assert not changed

    def test_without_defaults_blank_text_stays_blank(
        self, qtbot: QtBot, fake_dialog: type[_FakeDialog]
    ) -> None:
        view = SettingsView(_session(), (Scope.MACHINE,), quick_access=False)
        qtbot.addWidget(view)
        fake_dialog.answer = "  "
        view._edit_text("machine_end_handshake_gcode")
        assert view.session.value("machine_end_handshake_gcode") == ""


def test_text_dialog_reset_restores_the_builtin(qtbot: QtBot) -> None:
    parent = QtWidgets.QWidget()
    qtbot.addWidget(parent)  # the dialog is its child and goes with it
    dialog = TextSettingDialog(parent, "Start", "help", "custom", "BUILTIN")
    assert dialog.text() == "custom"
    reset = next(b for b in dialog.findChildren(QtWidgets.QPushButton) if "Reset" in b.text())
    reset.click()
    assert dialog.text() == "BUILTIN"


def test_project_settings_never_carry_machine_gcode(window: window_module.MainWindow) -> None:
    window.session.set_value("machine_start_gcode", "; mine\nG28")
    window.session.set_value("end_tune", "37/7")
    window.session.set_value("wall_loops", 4)
    doc = window._settings_doc()
    saved = {k for edits in doc.edits.values() for k in edits}
    assert "machine_start_gcode" not in saved
    assert "wall_loops" in saved


def test_machine_kind_dropped_when_only_gcode_was_edited(
    window: window_module.MainWindow,
) -> None:
    window.session.set_value("machine_end_gcode", "M84")
    assert "machine" not in window._settings_doc().edits


def test_builtin_gcode_follows_the_printer(window: window_module.MainWindow) -> None:
    start = window._builtin_gcode("machine_start_gcode")
    assert start.strip()
    assert window._builtin_gcode("machine_end_gcode").strip()
    assert window._builtin_gcode("machine_end_handshake_gcode") == ""
