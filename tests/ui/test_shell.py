"""Headless tests for the S4 step 3 shell (offscreen Qt; no GPU window is opened)."""

from __future__ import annotations

import contextlib
import math
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest
from PySide6 import QtCore, QtGui, QtWidgets
from pytestqt.qtbot import QtBot

from anticline.io.step_mesh import TriMesh
from anticline.machine.configfile import builtin_machine_configs
from anticline.ui.icons import ICONS, svg_markup
from anticline.ui.panel import (
    CORNER_INSET,
    SHADOW_MARGIN,
    VIEWPORT_INSET,
    FloatingPanel,
    FloatingToolbar,
    PanelSection,
    PanelTracker,
)
from anticline.ui.placement_view import PlacementView
from anticline.ui.startup import DEV_MODELS, load_dev_models, load_startup
from anticline.ui.theme import TOKENS, stylesheet
from anticline.ui.topbar import (
    COLLAPSED_PX,
    FILE_ACTIONS,
    LABEL_ANIM_MS,
    OUTPUTS,
    SLICE_ALL_TOOLTIP,
    WORKSPACES,
    HoverLabelButton,
    TopBar,
)
from anticline.ui.viewport import (
    CAMERA_DISTANCE_MM,
    CAMERA_ELEVATION_DEG,
    default_camera_eye,
    flat_shaded,
)
from anticline.ui.widgets import NoWheelComboBox, NoWheelDoubleSpinBox, NoWheelSpinBox
from anticline.ui.window import MIN_WINDOW_W, plate_label

pytestmark = pytest.mark.gui


def _enter(widget: QtWidgets.QWidget) -> None:
    pos = QtCore.QPointF(2, 2)
    QtWidgets.QApplication.sendEvent(widget, QtGui.QEnterEvent(pos, pos, pos))


def _leave(widget: QtWidgets.QWidget) -> None:
    QtWidgets.QApplication.sendEvent(widget, QtCore.QEvent(QtCore.QEvent.Type.Leave))


def _is_open(button: HoverLabelButton) -> bool:
    # A call, not an attribute, so mypy doesn't carry a narrowed value across events.
    return button.label_visible


def _top_bar(qtbot: QtBot) -> tuple[TopBar, QtWidgets.QWidget]:
    # pytest-qt holds widgets weakly: callers keep the parent so the bar stays alive.
    parent = QtWidgets.QWidget()
    qtbot.addWidget(parent)
    return TopBar(parent), parent


class TestTopBar:
    def test_tabs_stay_centred_when_a_label_expands(self, qtbot: QtBot) -> None:
        bar, parent = _top_bar(qtbot)
        parent.resize(1440, TOKENS.top_bar_height)
        bar.resize(1440, TOKENS.top_bar_height)
        parent.show()  # Qt delivers the resize (and so the centring) once visible
        qtbot.waitExposed(parent)
        centre_before = bar.tabs.geometry().center().x()
        button = bar.file_buttons["import_model"]
        _enter(button)
        layout = bar.layout()
        assert layout is not None
        layout.activate()
        assert button.label_visible
        assert bar.tabs.geometry().center().x() == centre_before
        assert abs(centre_before - bar.width() // 2) <= 1

    def test_workspace_tabs_and_signal(self, qtbot: QtBot) -> None:
        bar, _parent = _top_bar(qtbot)
        assert tuple(bar.tab_buttons) == WORKSPACES
        assert bar.tab_buttons["Prepare"].isChecked()
        with qtbot.waitSignal(bar.workspace_changed) as blocker:
            bar.tab_buttons["Preview"].click()
        assert blocker.args == ["Preview"]

    def test_unbuilt_actions_say_which_stage(self, qtbot: QtBot) -> None:
        bar, _parent = _top_bar(qtbot)
        assert bar.slice_button.isEnabled()  # live since S7
        assert "Ctrl+R" in bar.slice_button.toolTip()
        ready = {icon for icon, _label, _tip, is_ready in FILE_ACTIONS if is_ready}
        # S5 step 5; the gear opens Preferences since 2026-12-20 (anchor selection)
        assert ready == {"new", "open", "save", "import_model", "settings", "undo", "redo"}
        for icon, button in bar.file_buttons.items():
            assert ("Arrives" in button.toolTip()) is (icon not in ready)
        # Export is live since S9; sending to a printer comes later.
        assert [a.isEnabled() for a in bar.output_button.menu().actions()] == [
            True,  # export G-code
            True,  # export all plates (ADR-0027)
            True,  # air-print test (S11)
            True,  # export models (STEP or STL)
            False,  # send to printer (phase 5)
        ]

    def test_slice_button_has_a_menu_with_slice_plate_and_slice_all(self, qtbot: QtBot) -> None:
        bar, _parent = _top_bar(qtbot)
        menu = bar.slice_button.menu()
        assert menu is not None
        assert [a.text() for a in menu.actions()] == ["Slice plate", "Slice all"]
        assert menu.actions() == [bar.slice_plate_action, bar.slice_all_action]
        assert all(a.isEnabled() for a in menu.actions())
        assert bar.slice_all_action.toolTip() == SLICE_ALL_TOOLTIP
        assert "already sliced" in SLICE_ALL_TOOLTIP

    def test_slice_button_still_slices_the_plate_when_clicked(self, qtbot: QtBot) -> None:
        bar, _parent = _top_bar(qtbot)
        assert bar.slice_button.text() == "Slice plate"
        assert (
            bar.slice_button.popupMode()
            == QtWidgets.QToolButton.ToolButtonPopupMode.MenuButtonPopup
        )
        with qtbot.waitSignal(bar.slice_button.clicked):
            bar.slice_button.click()

    def test_slice_menu_entries_trigger_their_own_actions(self, qtbot: QtBot) -> None:
        bar, _parent = _top_bar(qtbot)
        with qtbot.waitSignal(bar.slice_all_action.triggered):
            bar.slice_all_action.trigger()
        with qtbot.waitSignal(bar.slice_plate_action.triggered):
            bar.slice_plate_action.trigger()

    def test_export_all_plates_is_second_in_the_output_menu(self, qtbot: QtBot) -> None:
        bar, _parent = _top_bar(qtbot)
        assert OUTPUTS[1][0] == "Export all plates"
        assert [a.text() for a in bar.output_button.menu().actions()][:3] == [
            OUTPUTS[0][0],
            "Export all plates",
            OUTPUTS[2][0],
        ]
        assert len(bar.output_actions) == len(OUTPUTS)
        assert bar.output_actions[1].text() == "Export all plates"
        assert bar.output_actions[1].isEnabled()
        assert "Slice all" in OUTPUTS[1][2]

    def test_choosing_export_all_plates_does_not_change_the_buttons_main_action(
        self, qtbot: QtBot
    ) -> None:
        bar, _parent = _top_bar(qtbot)
        bar.output_actions[1].trigger()
        assert bar.output_button.text() == OUTPUTS[0][0]


class TestNarrowTopBar:
    def _shown_bar(self, qtbot: QtBot, width: int) -> tuple[TopBar, QtWidgets.QWidget]:
        bar, parent = _top_bar(qtbot)
        parent.resize(width, TOKENS.top_bar_height)
        bar.resize(width, TOKENS.top_bar_height)
        parent.show()
        qtbot.waitExposed(parent)
        bar.relayout()
        return bar, parent

    @pytest.mark.parametrize("width", [MIN_WINDOW_W, 768, 900, 1100, 1440])
    def test_nothing_overlaps_down_to_the_minimum_width(self, qtbot: QtBot, width: int) -> None:
        bar, _parent = self._shown_bar(qtbot, width)
        tabs = bar.compact_tabs if bar.level >= 1 else bar.tabs
        assert bar._left_edge() < tabs.geometry().left()
        assert tabs.geometry().right() < bar._right_edge()

    def test_wide_bar_uses_full_tabs(self, qtbot: QtBot) -> None:
        bar, _parent = self._shown_bar(qtbot, 1440)
        assert bar.level == 0
        assert bar.tabs.isVisible()
        assert not bar.compact_tabs.isVisible()

    def test_narrow_bar_collapses_tabs_and_refuses_labels(self, qtbot: QtBot) -> None:
        bar, _parent = self._shown_bar(qtbot, MIN_WINDOW_W)
        assert bar.level >= 1
        assert bar.compact_tabs.isVisible()
        assert not bar.tabs.isVisible()
        assert not bar.can_expand(400)

    def test_short_output_text_only_at_the_last_step(self, qtbot: QtBot) -> None:
        bar, _parent = self._shown_bar(qtbot, 1440)
        assert bar.output_button.text() == OUTPUTS[0][0]

    def test_slice_button_shortens_at_the_last_step_only(self, qtbot: QtBot) -> None:
        bar, _parent = _top_bar(qtbot)
        for level in (0, 1, 2):
            bar._apply_level(level)
            assert bar.slice_button.text() == "Slice plate"
        bar._apply_level(3)
        assert bar.slice_button.text() == "Slice"
        bar._apply_level(0)
        assert bar.slice_button.text() == "Slice plate"

    def test_compact_menu_switches_workspace(self, qtbot: QtBot) -> None:
        bar, _parent = self._shown_bar(qtbot, MIN_WINDOW_W)
        menu = bar.compact_tabs.menu()
        assert menu is not None
        with qtbot.waitSignal(bar.workspace_changed) as blocker:
            menu.actions()[2].trigger()
        assert blocker.args == ["Printers"]
        assert bar.compact_tabs.text() == "Printers"
        assert bar.tab_buttons["Printers"].isChecked()


class TestHoverLabelButton:
    def _button(
        self, qtbot: QtBot, room: bool = True
    ) -> tuple[HoverLabelButton, QtWidgets.QWidget]:
        parent = QtWidgets.QWidget()
        qtbot.addWidget(parent)
        button = HoverLabelButton(
            QtGui.QIcon(), QtGui.QIcon(), "Import", "tip", parent, can_expand=lambda _x: room
        )
        return button, parent

    def test_label_slides_open_on_hover_and_closes_on_leave(self, qtbot: QtBot) -> None:
        button, _parent = self._button(qtbot)
        assert button.width() == COLLAPSED_PX
        _enter(button)
        assert _is_open(button)
        qtbot.waitUntil(lambda: button.width() == button.expanded_width(), timeout=2000)
        _leave(button)
        assert not _is_open(button)
        qtbot.waitUntil(lambda: button.width() == COLLAPSED_PX, timeout=2000)

    def test_no_room_keeps_it_closed(self, qtbot: QtBot) -> None:
        button, _parent = self._button(qtbot, room=False)
        _enter(button)
        assert not button.label_visible
        assert button.width() == COLLAPSED_PX

    def test_animation_is_a_little_slower_than_the_mockup(self) -> None:
        assert LABEL_ANIM_MS > 150


class TestFloatingPanel:
    def _panel(
        self, qtbot: QtBot, anchor_height: int
    ) -> tuple[FloatingPanel, QtWidgets.QWidget, QtWidgets.QWidget]:
        # pytest-qt holds widgets weakly: callers keep the window alive.
        window = QtWidgets.QWidget()
        qtbot.addWidget(window)
        anchor = QtWidgets.QWidget(window)
        anchor.resize(800, anchor_height)
        panel = FloatingPanel(window, anchor)
        return panel, anchor, window

    def test_height_is_capped_by_the_viewport(self, qtbot: QtBot) -> None:
        panel, anchor, _window = self._panel(qtbot, anchor_height=300)
        for i in range(12):
            body = QtWidgets.QLabel("x\n" * 6)
            panel.add_section(PanelSection(f"S{i}", body))
        cap = anchor.height() - 2 * VIEWPORT_INSET + 2 * (SHADOW_MARGIN + CORNER_INSET)
        assert panel.wanted_height() == cap
        assert panel.width() == TOKENS.panel_width + 2 * SHADOW_MARGIN

    def test_short_content_is_not_padded(self, qtbot: QtBot) -> None:
        panel, _anchor, _window = self._panel(qtbot, anchor_height=2000)
        panel.add_section(PanelSection("Only", QtWidgets.QLabel("one line")))
        assert panel.wanted_height() < 300

    def test_section_collapses_to_its_header(self, qtbot: QtBot) -> None:
        body = QtWidgets.QLabel("body")
        section = PanelSection("Printer", body)
        qtbot.addWidget(section)
        section.show()
        with qtbot.waitSignal(section.toggled):
            section.header.click()
        assert not section.is_open
        assert not body.isVisible()
        assert section.header.text().startswith("▸")
        section.set_summary("A1 mini")
        assert section.header.text().endswith("A1 mini")


class TestStartup:
    def test_builtins_and_models(self) -> None:
        startup = load_startup(None)
        assert startup.machine.id == "bambu_a1_mini"
        assert startup.warnings == ()
        bodies = startup.project.plate.bodies
        assert [b.name for b in bodies] == [m[0] for m in DEV_MODELS]
        for body, (_name, _file, (x, y)) in zip(bodies, DEV_MODELS, strict=True):
            lo, hi = body.world_bounds()
            assert lo[2] == pytest.approx(0.0, abs=1e-9)
            assert (lo[0] + hi[0]) / 2 == pytest.approx(x)
            assert (lo[1] + hi[1]) / 2 == pytest.approx(y)
            assert int(body.face_ids.max()) >= 0  # CAD face ids kept for lay flat
        assert bodies[0].volume_mm3() == pytest.approx(875.0, rel=1e-6)  # the notched cube

    def test_without_models(self) -> None:
        assert load_startup(None, with_models=False).project.plate.bodies == ()

    def test_missing_model_folder_is_silent(self, tmp_path: Path) -> None:
        assert load_dev_models(tmp_path / "none") == ((), ())

    def test_broken_model_is_a_warning(self, tmp_path: Path) -> None:
        (tmp_path / DEV_MODELS[0][1]).write_text("not a step file")
        objects, warnings = load_dev_models(tmp_path)  # the second file is missing
        assert objects == ()
        assert len(warnings) == len(DEV_MODELS)
        assert DEV_MODELS[0][1] in warnings[0]

    def test_bad_user_system_config_falls_back(self, tmp_path: Path) -> None:
        (tmp_path / "anticline_config.json").write_text("{nope")
        startup = load_startup(tmp_path, with_models=False)
        assert startup.machine.id == "bambu_a1_mini"
        assert any("built-in printer list" in w for w in startup.warnings)


def test_plate_label() -> None:
    machine = builtin_machine_configs()["bambu_a1_mini"]
    assert plate_label(machine) == "Bambu Lab A1 mini · Textured PEI plate · 180 × 180 mm"
    assert "Smooth PEI" in plate_label(machine, "smooth_pei")


def test_default_camera_is_front_left_at_33_degrees() -> None:
    target = (90.0, 90.0, 4.0)
    eye = np.asarray(default_camera_eye(target))
    offset = eye - np.asarray(target)
    assert np.linalg.norm(offset) == pytest.approx(CAMERA_DISTANCE_MM)
    assert math.degrees(math.asin(offset[2] / CAMERA_DISTANCE_MM)) == pytest.approx(
        CAMERA_ELEVATION_DEG
    )
    assert offset[0] < 0  # from the left
    assert offset[1] < 0  # from the front


def test_flat_shaded_normals_point_outward() -> None:
    # One CCW triangle in the xy plane seen from +z: normal +z.
    mesh = TriMesh(np.array([[0.0, 0, 0], [1, 0, 0], [0, 1, 0]]), np.array([[0, 1, 2]], np.int32))
    positions, normals = flat_shaded(mesh)
    assert positions.dtype == np.float32
    assert positions.shape == normals.shape == (3, 3)
    assert normals.tolist() == [[0.0, 0.0, 1.0]] * 3


def test_stylesheet_uses_the_tokens() -> None:
    qss = stylesheet()
    assert TOKENS.accent in qss
    assert TOKENS.bg in qss


@pytest.mark.parametrize("name", sorted(ICONS))
def test_icons_render_as_svg(name: str) -> None:
    data = svg_markup(name, "#123456")
    assert data.startswith(b"<svg")
    assert b"#123456" in data
    assert b"currentColor" not in data


def test_content_stays_inside_the_rounded_corners(qtbot: QtBot) -> None:
    # Owner review: a child poked out over the rounded corner. The scroll area must be
    # inset from the painted edge by at least r·(1 - 1/√2).
    window = QtWidgets.QWidget()
    qtbot.addWidget(window)
    anchor = QtWidgets.QWidget(window)
    anchor.resize(800, 600)
    panel = FloatingPanel(window, anchor)
    panel.add_section(PanelSection("S", QtWidgets.QLabel("x")))
    panel.show()
    qtbot.waitExposed(panel)
    painted = panel.rect().adjusted(SHADOW_MARGIN, SHADOW_MARGIN, -SHADOW_MARGIN, -SHADOW_MARGIN)
    scroll = panel.scroll_area.geometry()
    needed = TOKENS.panel_radius * (1 - 1 / math.sqrt(2))
    assert scroll.left() - painted.left() >= needed
    assert scroll.top() - painted.top() >= needed
    assert painted.right() - scroll.right() >= needed
    assert painted.bottom() - scroll.bottom() >= needed


def test_panel_inside_is_one_flat_colour(qtbot: QtBot) -> None:
    # Owner review: the scroll area's own background showed as a rectangle inside the
    # rounded outline. Near a corner and in the middle must be the same colour.
    app = QtWidgets.QApplication.instance()
    assert isinstance(app, QtWidgets.QApplication)
    previous = app.styleSheet()
    app.setStyleSheet(stylesheet())
    try:
        window = QtWidgets.QWidget()
        qtbot.addWidget(window)
        anchor = QtWidgets.QWidget(window)
        anchor.resize(800, 600)
        panel = FloatingPanel(window, anchor)
        panel.add_section(PanelSection("S", QtWidgets.QLabel("")))
        panel.show()
        qtbot.waitExposed(panel)
        image = panel.grab().toImage()
        edge = SHADOW_MARGIN + 2
        corner = image.pixelColor(edge + 6, edge + 6)  # inside the curve, outside the content
        middle = image.pixelColor(image.width() // 2, image.height() - edge - 3)
        assert corner.name() == middle.name()
    finally:
        app.setStyleSheet(previous)


def test_dropdown_corners_stay_round(qtbot: QtBot) -> None:
    # Owner review: the dropdown's arrow area poked out past its rounded corner.
    app = QtWidgets.QApplication.instance()
    assert isinstance(app, QtWidgets.QApplication)
    previous = app.styleSheet()
    app.setStyleSheet(stylesheet())
    try:
        host = QtWidgets.QWidget()
        qtbot.addWidget(host)
        host.setStyleSheet("background: #102030")
        host.resize(260, 50)
        combo = QtWidgets.QComboBox(host)
        combo.addItems(["Bambu Lab A1 mini"])
        combo.setGeometry(10, 10, 240, 28)
        host.show()
        qtbot.waitExposed(host)
        image = host.grab().toImage()
        for x, y in ((10, 10), (249, 10), (10, 37), (249, 37)):  # the four corner pixels
            assert image.pixelColor(x, y).name() == "#102030"
    finally:
        app.setStyleSheet(previous)


def test_window_activation_does_not_light_up_new(qtbot: QtBot) -> None:
    # Owner review: when the window gained focus, "New" got focus and stayed highlighted.
    bar, parent = _top_bar(qtbot)
    parent.resize(1440, TOKENS.top_bar_height)
    bar.resize(1440, TOKENS.top_bar_height)
    parent.show()
    qtbot.waitExposed(parent)
    bar.relayout()
    button = bar.file_buttons["new"]
    focus_in = QtCore.QEvent.Type.FocusIn
    activation = QtGui.QFocusEvent(focus_in, QtCore.Qt.FocusReason.ActiveWindowFocusReason)
    QtWidgets.QApplication.sendEvent(button, activation)
    assert not _is_open(button)
    tab = QtGui.QFocusEvent(focus_in, QtCore.Qt.FocusReason.TabFocusReason)
    QtWidgets.QApplication.sendEvent(button, tab)
    assert _is_open(button)


def test_mouse_mapping_is_valid_for_pygfx() -> None:
    # The app crashed at start-up when a binding used an action the orbit controller
    # doesn't have; the controller can be built without a GPU, so check it here.
    import pygfx as gfx

    from anticline.ui.viewport import SOLIDWORKS_CONTROLS

    controller = gfx.OrbitController(gfx.PerspectiveCamera())
    controller.controls.clear()
    controller.controls.update(SOLIDWORKS_CONTROLS)
    assert controller.controls["mouse3"][0] == "rotate"
    assert controller.controls["control+mouse3"][0] == "pan"


def test_view_cube_faces_point_outward_with_upright_letters() -> None:
    from anticline.ui.viewport import _CUBE_FACES, STANDARD_VIEWS, VIEW_PREFIX, build_view_cube

    scene, _camera = build_view_cube()
    face_names = {getattr(child, "name", "") for child in scene.children}
    assert {VIEW_PREFIX + v for v in STANDARD_VIEWS} <= face_names
    for view, _letter, normal, columns, _colour in _CUBE_FACES:
        rotation = np.asarray(columns, dtype=float).T
        assert np.linalg.det(rotation) == pytest.approx(1.0)
        assert rotation @ np.array([0.0, 0.0, 1.0]) == pytest.approx(np.asarray(normal))
        if view not in ("top", "bottom"):
            assert rotation @ np.array([0.0, 1.0, 0.0]) == pytest.approx([0.0, 0.0, 1.0])


def test_wheel_zoom_keeps_the_point_and_scales_the_orbit() -> None:
    # The owner wants the wheel to zoom, about the point under the cursor.
    from anticline.ui.viewport import orbit_centre, zoom_about

    state = {"position": (0.0, -100.0, 0.0), "width": 80.0, "height": 60.0, "fov": 40.0}
    point = np.array([10.0, 0.0, 0.0])
    zoomed = zoom_about(state, point, 0.5)
    assert zoomed["position"] == pytest.approx((5.0, -50.0, 0.0))  # halfway to the point
    assert zoomed["width"] == pytest.approx(40.0)
    forward = (0.0, 1.0, 0.0)
    before = orbit_centre(state, forward)
    after = orbit_centre({**state, **zoomed}, forward)
    assert after == pytest.approx(point + (before - point) * 0.5)  # the orbit centre follows


# ------------------------------------------------------------- S8-lite: panel workspaces


def _tracker(
    qtbot: QtBot,
) -> tuple[PanelTracker, FloatingPanel, FloatingToolbar, FloatingToolbar, QtWidgets.QWidget]:
    host = QtWidgets.QWidget()
    qtbot.addWidget(host)
    host.resize(1000, 600)
    panel = FloatingPanel(host, host)
    panel.add_section(PanelSection("S", QtWidgets.QLabel("x")))
    tracker = PanelTracker(panel, host)
    prepare_bar = FloatingToolbar(host, host)
    prepare_bar.add_button("a", QtGui.QIcon(), "a")
    preview_bar = FloatingToolbar(host, host)
    preview_bar.add_button("b", QtGui.QIcon(), "b")
    tracker.add_follower(prepare_bar, ("Prepare",))
    tracker.add_follower(preview_bar, ("Preview",))
    return tracker, panel, prepare_bar, preview_bar, host


def test_set_workspace_shows_only_that_workspaces_followers(qtbot: QtBot) -> None:
    tracker, panel, prepare_bar, preview_bar, host = _tracker(qtbot)
    host.show()
    qtbot.waitExposed(host)
    tracker.set_workspace("Preview")
    assert tracker.workspace == "Preview"
    assert preview_bar.isVisible()
    assert not prepare_bar.isVisible()
    assert not panel.isVisible()
    tracker.set_workspace("Prepare")
    assert panel.isVisible()
    assert prepare_bar.isVisible()
    assert not preview_bar.isVisible()


def test_followers_stay_hidden_while_the_host_is_hidden(qtbot: QtBot) -> None:
    tracker, panel, prepare_bar, preview_bar, _host = _tracker(qtbot)
    tracker.set_workspace("Preview")
    assert not panel.isVisible()
    assert not prepare_bar.isVisible()
    assert not preview_bar.isVisible()


def test_enabled_means_something_belongs_to_the_workspace(qtbot: QtBot) -> None:
    tracker, _panel, _prepare_bar, _preview_bar, _host = _tracker(qtbot)
    assert tracker.enabled  # Prepare: the panel and a toolbar
    tracker.set_workspace("Preview")
    assert tracker.enabled
    tracker.set_workspace("Printers")
    assert not tracker.enabled


# ------------------------------------------------------------- wheel-safe widgets


def _wheel_event(widget: QtWidgets.QWidget) -> QtGui.QWheelEvent:
    centre = QtCore.QPointF(widget.width() / 2, widget.height() / 2)
    return QtGui.QWheelEvent(
        centre,
        widget.mapToGlobal(centre),
        QtCore.QPoint(0, 0),
        QtCore.QPoint(0, 120),
        QtCore.Qt.MouseButton.NoButton,
        QtCore.Qt.KeyboardModifier.NoModifier,
        QtCore.Qt.ScrollPhase.NoScrollPhase,
        False,
    )


def _combo() -> NoWheelComboBox:
    combo = NoWheelComboBox()
    combo.addItems(["a", "b", "c"])
    combo.setCurrentIndex(1)
    return combo


def _double() -> NoWheelDoubleSpinBox:
    box = NoWheelDoubleSpinBox()
    box.setRange(0, 100)
    box.setValue(50.0)
    return box


def _spin() -> NoWheelSpinBox:
    box = NoWheelSpinBox()
    box.setRange(0, 100)
    box.setValue(50)
    return box


def _value(widget: QtWidgets.QWidget) -> float:
    if isinstance(widget, QtWidgets.QComboBox):
        return float(widget.currentIndex())
    assert isinstance(widget, (QtWidgets.QSpinBox, QtWidgets.QDoubleSpinBox))
    return float(widget.value())


_NO_WHEEL = [_combo, _double, _spin]


@pytest.mark.parametrize("make", _NO_WHEEL)
def test_no_wheel_widgets_take_focus_by_click_or_tab_only(
    qtbot: QtBot, make: Callable[[], QtWidgets.QWidget]
) -> None:
    """The wheel never gives focus: the policy is StrongFocus."""
    widget = make()
    qtbot.addWidget(widget)
    assert widget.focusPolicy() == QtCore.Qt.FocusPolicy.StrongFocus


@pytest.mark.parametrize("make", _NO_WHEEL)
def test_wheel_on_an_unfocused_widget_is_ignored(
    qtbot: QtBot, make: Callable[[], QtWidgets.QWidget]
) -> None:
    """An unfocused widget keeps its value and ignores the event so the panel can scroll."""
    widget = make()
    qtbot.addWidget(widget)
    widget.show()
    qtbot.waitExposed(widget)
    assert not widget.hasFocus()
    before = _value(widget)
    event = _wheel_event(widget)
    event.setAccepted(True)
    QtWidgets.QApplication.sendEvent(widget, event)
    assert not event.isAccepted()
    assert _value(widget) == before


@pytest.mark.parametrize("make", _NO_WHEEL)
def test_wheel_on_a_focused_widget_changes_it(
    qtbot: QtBot, make: Callable[[], QtWidgets.QWidget]
) -> None:
    """After focus, a wheel step changes the value (skipped if offscreen gives no focus)."""
    widget = make()
    qtbot.addWidget(widget)
    widget.show()
    qtbot.waitExposed(widget)
    widget.activateWindow()
    widget.setFocus()
    with contextlib.suppress(qtbot.TimeoutError):
        qtbot.waitUntil(widget.hasFocus, timeout=1000)
    if not widget.hasFocus():
        pytest.skip("offscreen Qt could not give the widget focus")
    before = _value(widget)
    QtWidgets.QApplication.sendEvent(widget, _wheel_event(widget))
    assert _value(widget) != before


def test_the_role_combo_is_wheel_safe() -> None:
    """The Role dropdown in the placement view is a NoWheelComboBox."""
    assert isinstance(PlacementView().role_combo, NoWheelComboBox)
