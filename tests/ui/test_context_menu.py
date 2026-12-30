"""The right-click menu: the menu itself, what the window puts in it, and the viewport's click.

The window is built with a stand-in viewport (no GPU). The viewport's pointer handling is tried
on a bare ``Viewport`` with a fake renderer, as ``test_plates_viewport`` makes one.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from PySide6 import QtCore, QtGui, QtWidgets
from pytestqt.qtbot import QtBot

from anticline.io.step_mesh import TriMesh
from anticline.model.anchors import world_unit_normals
from anticline.model.body import Body, Role, body_from_mesh
from anticline.model.placement import set_position
from anticline.model.project import History, Plate, Project
from anticline.ui import context_menu
from anticline.ui import window as window_module
from anticline.ui.context_menu import Entry, build_menu, show_menu
from anticline.ui.startup import load_startup
from anticline.ui.viewport import (
    CLICK_SLOP_PX,
    PLATE_PREFIX,
    VIEW_CUBE_BOTTOM_PX,
    VIEW_CUBE_LEFT_PX,
    VIEW_CUBE_SIZE_PX,
    Viewport,
)

pytestmark = pytest.mark.gui

_QUADS = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))
TOP = 2  # triangle of the +Z face of a box (quads: -Z, +Z, -Y, +Y, -X, +X; two each)
SIDE = 10  # a triangle of the +X face


# ================================================================== build_menu, show_menu
def _noop() -> None:
    pass


@pytest.fixture
def parent(qtbot: QtBot) -> QtWidgets.QWidget:
    widget = QtWidgets.QWidget()
    qtbot.addWidget(widget)
    return widget


def test_none_makes_a_separator(parent: QtWidgets.QWidget) -> None:
    menu = build_menu(parent, [Entry("One", _noop), None, Entry("Two", _noop)])
    actions = menu.actions()
    assert [a.isSeparator() for a in actions] == [False, True, False]
    assert actions[0].text() == "One"
    assert actions[2].text() == "Two"


def test_the_shortcut_is_only_text_after_a_tab(parent: QtWidgets.QWidget) -> None:
    menu = build_menu(parent, [Entry("Paste", _noop, "Ctrl+V"), Entry("Plain", _noop)])
    key = QtGui.QKeySequence("Ctrl+V").toString(QtGui.QKeySequence.SequenceFormat.NativeText)
    assert menu.actions()[0].text() == f"Paste\t{key}"
    assert menu.actions()[1].text() == "Plain"
    assert "\t" not in menu.actions()[1].text()


def test_no_action_has_a_real_shortcut(parent: QtWidgets.QWidget) -> None:
    """A real shortcut would make the window's own one ambiguous while the menu exists."""
    menu = build_menu(
        parent,
        [
            Entry("Paste", _noop, "Ctrl+V"),
            None,
            Entry("Delete", _noop, "Delete"),
            Entry("X", _noop),
        ],
    )
    assert all(a.shortcut().isEmpty() for a in menu.actions())
    assert all(not a.shortcuts() for a in menu.actions())


def test_disabled_entries_are_disabled(parent: QtWidgets.QWidget) -> None:
    menu = build_menu(parent, [Entry("On", _noop), Entry("Off", _noop, enabled=False)])
    assert [a.isEnabled() for a in menu.actions()] == [True, False]


def test_choosing_an_entry_calls_its_action_once_without_arguments(
    parent: QtWidgets.QWidget,
) -> None:
    calls: list[tuple[Any, ...]] = []

    def action(*args: Any) -> None:
        calls.append(args)

    other: list[int] = []
    menu = build_menu(parent, [Entry("A", action), Entry("B", lambda: other.append(1))])
    menu.actions()[0].trigger()
    assert calls == [()]
    assert other == []
    menu.actions()[1].trigger()
    assert calls == [()]
    assert other == [1]


def test_each_entry_keeps_its_own_action(parent: QtWidgets.QWidget) -> None:
    seen: list[str] = []

    def adder(name: str) -> Callable[[], None]:
        return lambda: seen.append(name)

    entries = [Entry(name, adder(name)) for name in ("a", "b", "c")]
    menu = build_menu(parent, entries)
    for action in reversed(menu.actions()):
        action.trigger()
    assert seen == ["c", "b", "a"]


def test_the_menu_deletes_itself_once_closed(parent: QtWidgets.QWidget) -> None:
    menu = build_menu(parent, [Entry("A", _noop)])
    assert menu.testAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
    assert menu.parent() is parent


def test_a_menu_without_entries_is_empty(parent: QtWidgets.QWidget) -> None:
    assert build_menu(parent, []).actions() == []


def test_show_menu_with_no_entries_opens_nothing(
    parent: QtWidgets.QWidget, monkeypatch: pytest.MonkeyPatch
) -> None:
    made: list[object] = []
    monkeypatch.setattr(context_menu, "build_menu", lambda *a: made.append(a))
    show_menu(parent, [], QtCore.QPoint(5, 5))
    assert made == []
    assert parent.findChildren(QtWidgets.QMenu) == []


def test_show_menu_pops_up_at_the_position_and_returns_at_once(
    parent: QtWidgets.QWidget, monkeypatch: pytest.MonkeyPatch
) -> None:
    popped: list[QtCore.QPoint] = []
    menu = SimpleNamespace(popup=popped.append)
    monkeypatch.setattr(context_menu, "build_menu", lambda *_a: menu)
    show_menu(parent, [Entry("A", _noop)], QtCore.QPoint(30, 40))
    assert popped == [QtCore.QPoint(30, 40)]


# ======================================================================== the window
class _FakeViewport:
    """Stands in for the GPU viewport so the window can be built offscreen."""

    def __init__(self, parent: QtWidgets.QWidget, *_args: Any) -> None:
        self.widget = QtWidgets.QWidget(parent)
        self.on_menu: Any = None
        self.info: Any = None

    def set_info(self, lines: Any) -> None:
        self.info = lines

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *_a, **_k: None


def _box(body_id: str, x: float = 50.0) -> Body:
    corners = np.array([[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], np.float64)
    tris = [t for a, b, c, d in _QUADS for t in ((a, b, c), (a, c, d))]
    mesh = TriMesh(corners * (10.0, 20.0, 30.0), np.array(tris, dtype=np.int32))
    return set_position(body_from_mesh(body_id, f"part {body_id}", mesh), x, 50.0, 0.0)


@pytest.fixture
def win(qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> window_module.MainWindow:
    monkeypatch.setattr(window_module, "Viewport", _FakeViewport)
    w = window_module.MainWindow(load_startup(tmp_path, with_models=False), "test GPU")
    qtbot.addWidget(w)
    _load(w, Plate(bodies=(_box("a", 30.0), _box("b", 70.0), _box("c", 110.0))))
    return w


def _load(w: window_module.MainWindow, *plates: Plate, active: int = 0) -> None:
    project = Project(plates=plates, active=active)
    w.history = History(project)
    w._saved_project = project
    w.selected_id = None
    w._slices.clear()
    w.refresh_project()


def _texts(entries: list[Entry | None]) -> list[str | None]:
    return [None if e is None else e.text for e in entries]


def _entry(entries: list[Entry | None], text: str) -> Entry:
    found = [e for e in entries if e is not None and e.text == text]
    assert len(found) == 1, _texts(entries)
    return found[0]


def _armed(w: window_module.MainWindow) -> tuple[bool, bool]:
    """(lay flat, anchor face) armed, read through a call so mypy sees each change."""
    return w._lay_flat_armed, w._anchor_armed


def _normal(w: window_module.MainWindow, body_id: str, triangle: int) -> Any:
    return world_unit_normals(w.project.body(body_id))[triangle]


def test_the_window_gets_the_right_click_from_the_viewport(win: window_module.MainWindow) -> None:
    assert win.viewport.on_menu == win._right_clicked


def test_the_menu_opens_at_the_click_in_screen_coordinates(
    win: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown: list[tuple[list[Entry | None], QtCore.QPoint]] = []
    monkeypatch.setattr(
        window_module, "show_menu", lambda _parent, entries, where: shown.append((entries, where))
    )
    win._right_clicked("a", TOP, 12.0, 34.0)
    ((entries, where),) = shown
    assert where == win.viewport.widget.mapToGlobal(QtCore.QPoint(12, 34))
    assert "Lay this face flat" in _texts(entries)


# -------------------------------------------------------------------------- on a part
def test_a_part_that_was_not_selected_is_selected(win: window_module.MainWindow) -> None:
    win.menu_entries("b", TOP)
    assert win.selected_ids == ["b"]


def test_another_part_replaces_a_single_selection(win: window_module.MainWindow) -> None:
    win.select("a")
    win.menu_entries("c", TOP)
    assert win.selected_ids == ["c"]


def test_a_part_in_a_multi_selection_keeps_it_and_has_no_face_entries(
    win: window_module.MainWindow,
) -> None:
    win.select_all()
    entries = win.menu_entries("b", TOP)
    assert sorted(win.selected_ids) == ["a", "b", "c"]
    texts = _texts(entries)
    assert "Lay this face flat" not in texts
    assert "Mark this face as an anchor" not in texts
    for wanted in ("Drop to plate", "Copy", "Duplicate", "Delete"):
        assert wanted in texts


def test_a_part_outside_a_multi_selection_selects_it_alone(win: window_module.MainWindow) -> None:
    win._set_selection(["a", "b"])
    win.menu_entries("c", TOP)
    assert win.selected_ids == ["c"]


def test_face_entries_are_only_there_with_a_triangle(win: window_module.MainWindow) -> None:
    with_face = _texts(win.menu_entries("a", TOP))
    without = _texts(win.menu_entries("a", None))
    assert "Lay this face flat" in with_face
    assert "Mark this face as an anchor" in with_face
    assert "Lay this face flat" not in without
    assert "Mark this face as an anchor" not in without
    assert "Copy" in without


def test_the_entries_of_a_part_come_in_order_with_a_separator(
    win: window_module.MainWindow,
) -> None:
    texts = _texts(win.menu_entries("a", TOP))
    assert texts == [
        "Lay this face flat",
        "Mark this face as an anchor",
        "Balance…",
        "Drop to plate",
        None,
        "Copy",
        "Duplicate",
        "Delete",
    ]


def test_lay_this_face_flat_puts_that_face_on_the_bed_in_one_undo_step(
    win: window_module.MainWindow,
) -> None:
    assert not win.history.can_undo
    before = win.project
    assert _normal(win, "a", SIDE)[2] == pytest.approx(0.0, abs=1e-9)
    _entry(win.menu_entries("a", SIDE), "Lay this face flat").action()
    assert _normal(win, "a", SIDE) == pytest.approx([0.0, 0.0, -1.0], abs=1e-9)
    assert win.project.body("a").world_bounds()[0][2] == pytest.approx(0.0, abs=1e-9)
    win.undo()  # one step brings it back
    assert win.project == before
    assert not win.history.can_undo


def test_marking_a_face_as_an_anchor_toggles_and_the_text_follows(
    win: window_module.MainWindow,
) -> None:
    body = win.project.body("a")
    assert not body.has_anchors
    _entry(win.menu_entries("a", TOP), "Mark this face as an anchor").action()
    assert win.project.body("a").has_anchors
    texts = _texts(win.menu_entries("a", TOP))
    assert "Unmark this anchor face" in texts
    assert "Mark this face as an anchor" not in texts
    _entry(win.menu_entries("a", TOP), "Unmark this anchor face").action()
    assert not win.project.body("a").has_anchors
    assert "Mark this face as an anchor" in _texts(win.menu_entries("a", TOP))


def test_marking_an_anchor_is_one_undo_step(win: window_module.MainWindow) -> None:
    before = win.project
    _entry(win.menu_entries("a", TOP), "Mark this face as an anchor").action()
    win.undo()
    assert win.project == before


def test_the_anchor_entry_is_about_the_face_not_the_part(win: window_module.MainWindow) -> None:
    _entry(win.menu_entries("a", TOP), "Mark this face as an anchor").action()
    assert "Mark this face as an anchor" in _texts(win.menu_entries("a", SIDE))


def test_an_anchor_surface_has_no_anchor_entry(win: window_module.MainWindow) -> None:
    sheet = dataclasses.replace(_box("s"), role=Role.ANCHOR)
    _load(win, Plate(bodies=(sheet,)))
    texts = _texts(win.menu_entries("s", TOP))
    assert "Lay this face flat" in texts
    assert "Mark this face as an anchor" not in texts
    assert "Unmark this anchor face" not in texts


def test_a_part_on_another_plate_makes_that_plate_active(win: window_module.MainWindow) -> None:
    _load(win, Plate(bodies=(_box("a"),)), Plate(bodies=(_box("b"),)))
    assert win.project.active == 0
    win.menu_entries("b", TOP)
    assert win.project.active == 1
    assert win.selected_ids == ["b"]
    assert not win.dirty


def test_the_entries_act_on_the_whole_selection(win: window_module.MainWindow) -> None:
    win.select_all()
    entries = win.menu_entries("a", None)
    _entry(entries, "Delete").action()
    assert win.project.plate.bodies == ()


def test_copy_and_duplicate_work_from_the_menu(win: window_module.MainWindow) -> None:
    _entry(win.menu_entries("a", None), "Duplicate").action()
    assert len(win.project.plate.bodies) == 4
    _entry(win.menu_entries("b", None), "Copy").action()
    assert [b.id for b in win._clipboard] == ["b"]


def test_drop_to_plate_works_from_the_menu(win: window_module.MainWindow) -> None:
    lifted = win.project.edit_body("a", lambda b: set_position(b, 30.0, 50.0, 12.0))
    win.commit(lifted)
    assert win.project.body("a").world_bounds()[0][2] == pytest.approx(12.0)
    _entry(win.menu_entries("a", TOP), "Drop to plate").action()
    assert win.project.body("a").world_bounds()[0][2] == pytest.approx(0.0, abs=1e-9)


# ----------------------------------------------------------------------- on the bed
def test_paste_is_greyed_out_until_something_is_copied(win: window_module.MainWindow) -> None:
    assert _entry(win.menu_entries(None, None), "Paste").enabled is False
    win.select("a")
    win.copy_selected()
    assert _entry(win.menu_entries(None, None), "Paste").enabled is True


def test_select_all_is_greyed_out_on_an_empty_plate(win: window_module.MainWindow) -> None:
    assert _entry(win.menu_entries(None, None), "Select all").enabled is True
    _load(win, Plate())
    assert _entry(win.menu_entries(None, None), "Select all").enabled is False


def test_remove_plate_needs_two_or_more_plates(win: window_module.MainWindow) -> None:
    assert _entry(win.menu_entries(None, None), "Remove plate").enabled is False
    win.add_plate()
    assert _entry(win.menu_entries(None, None), "Remove plate").enabled is True


def test_the_bed_menu_lists_what_it_offers(win: window_module.MainWindow) -> None:
    assert _texts(win.menu_entries(None, None)) == [
        "Paste",
        "Select all",
        "Import models…",
        None,
        "Add plate",
        "Rename plate…",
        "Remove plate",
    ]


def test_the_shortcut_labels_match_the_windows_own_keys(win: window_module.MainWindow) -> None:
    entries = win.menu_entries(None, None)
    assert _entry(entries, "Paste").shortcut == "Ctrl+V"
    assert _entry(entries, "Select all").shortcut == "Ctrl+A"
    assert _entry(entries, "Import models…").shortcut == "Ctrl+I"
    part = win.menu_entries("a", TOP)
    assert [_entry(part, t).shortcut for t in ("Copy", "Duplicate", "Delete")] == [
        "Ctrl+C",
        "Ctrl+D",
        "Delete",
    ]


def test_a_click_on_the_bed_does_not_change_the_selection(win: window_module.MainWindow) -> None:
    win.select("a")
    win.menu_entries(None, None)
    assert win.selected_ids == ["a"]


def test_select_all_from_the_bed_menu_selects_everything(win: window_module.MainWindow) -> None:
    _entry(win.menu_entries(None, None), "Select all").action()
    assert sorted(win.selected_ids) == ["a", "b", "c"]


def test_paste_from_the_bed_menu_pastes(win: window_module.MainWindow) -> None:
    win.select("a")
    win.copy_selected()
    _entry(win.menu_entries(None, None), "Paste").action()
    assert len(win.project.plate.bodies) == 4


def test_add_plate_from_the_bed_menu_adds_one(win: window_module.MainWindow) -> None:
    _entry(win.menu_entries(None, None), "Add plate").action()
    assert len(win.project.plates) == 2
    assert win.project.active == 1


def test_remove_plate_from_the_bed_menu_removes_the_active_one(
    win: window_module.MainWindow,
) -> None:
    win.add_plate()
    _entry(win.menu_entries(None, None), "Remove plate").action()
    assert len(win.project.plates) == 1


def test_rename_plate_from_the_bed_menu_asks_for_a_name(
    win: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        QtWidgets.QInputDialog, "getText", staticmethod(lambda *_a, **_k: ("Lid", True))
    )
    _entry(win.menu_entries(None, None), "Rename plate…").action()
    assert win.project.plate.name == "Lid"


def test_import_models_from_the_bed_menu_starts_the_import(
    win: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[bool] = []
    monkeypatch.setattr(win, "import_models", lambda: started.append(True))
    _entry(win.menu_entries(None, None), "Import models…").action()
    assert started == [True]


# ---------------------------------------------------------------------------- Preview
def test_in_preview_there_is_no_menu_and_nothing_changes(win: window_module.MainWindow) -> None:
    win.select("a")
    win.show_workspace("Preview")
    before = win.project
    selected = list(win.selected_ids)
    assert win.menu_entries("b", TOP) == []
    assert win.menu_entries(None, None) == []
    assert win.menu_entries("a", None) == []
    assert win.selected_ids == selected
    assert win.project is before
    assert not win.dirty


def test_the_menu_comes_back_in_prepare(win: window_module.MainWindow) -> None:
    win.show_workspace("Preview")
    win.show_workspace("Prepare")
    assert win.menu_entries(None, None) != []


# ------------------------------------------------------------------------- armed tools
def test_a_right_click_ends_lay_flat(win: window_module.MainWindow) -> None:
    win.select("a")
    win.arm_lay_flat(True)
    assert _armed(win) == (True, False)
    win.menu_entries("a", TOP)
    assert _armed(win) == (False, False)
    assert not win.toolbar.buttons["lay_flat"].isChecked()


def test_a_right_click_ends_the_anchor_face_tool(win: window_module.MainWindow) -> None:
    win.arm_anchor_face(True)
    assert _armed(win) == (False, True)
    win.menu_entries(None, None)
    assert _armed(win) == (False, False)
    assert not win.toolbar.buttons["anchor_face"].isChecked()


def test_a_right_click_with_an_armed_tool_does_not_use_the_tool(
    win: window_module.MainWindow,
) -> None:
    win.arm_anchor_face(True)
    before = win.project
    win.menu_entries("a", TOP)
    assert win.project is before  # nothing was marked by the click itself
    assert not win.project.body("a").has_anchors


# ============================================================================ the viewport
class _Rig:
    """A bare ``Viewport`` whose renderer answers picks from a table."""

    def __init__(self) -> None:
        self.menu: list[tuple[str | None, int | None, float, float]] = []
        self.order: list[str] = []
        self.picked_planes: list[int] = []
        self.hit: dict[str, Any] = {}
        vp = Viewport.__new__(Viewport)
        vp._press = None
        vp._menu_press = None
        vp._gizmo = object()
        vp._gizmo_body = None
        vp._gizmo_group = ()
        vp._handle_ids = ()
        vp._body_objects = {"a": object(), "b": object()}
        vp._canvas = SimpleNamespace(get_logical_size=lambda: (800.0, 600.0))
        vp._renderer = SimpleNamespace(get_pick_info=lambda _pos: self.hit)
        vp.on_menu = self._on_menu
        vp.on_pick_plate = self._on_plate
        vp.on_pick = None
        vp.on_hover = None
        self.vp = vp

    def _on_menu(self, body_id: str | None, triangle: int | None, x: float, y: float) -> None:
        self.order.append("menu")
        self.menu.append((body_id, triangle, x, y))

    def _on_plate(self, index: int) -> None:
        self.order.append("plate")
        self.picked_planes.append(index)

    def over(self, name: str | None, face: int | None = None) -> None:
        obj = SimpleNamespace(name=name) if name is not None else None
        self.hit = {"world_object": obj, "face_index": face}

    def right(
        self, x: float, y: float, up_x: float | None = None, up_y: float | None = None
    ) -> None:
        self.vp._pointer(SimpleNamespace(type="pointer_down", x=x, y=y, button=2, buttons=(2,)))
        self.vp._pointer(
            SimpleNamespace(
                type="pointer_up",
                x=x if up_x is None else up_x,
                y=y if up_y is None else up_y,
                button=2,
                buttons=(),
            )
        )


@pytest.fixture
def rig() -> _Rig:
    return _Rig()


def test_a_right_click_on_a_part_reports_it_once_with_the_place(rig: _Rig) -> None:
    rig.over("a", 7)
    rig.right(120.0, 80.0)
    assert rig.menu == [("a", 7, 120.0, 80.0)]


def test_a_right_click_on_nothing_reports_none(rig: _Rig) -> None:
    rig.over(None)
    rig.right(120.0, 80.0)
    assert rig.menu == [(None, None, 120.0, 80.0)]


def test_an_object_that_is_not_a_part_reports_none(rig: _Rig) -> None:
    rig.over("grid-line", 3)
    rig.right(10.0, 10.0)
    assert rig.menu == [(None, None, 10.0, 10.0)]


def test_a_small_wobble_between_press_and_release_is_still_a_click(rig: _Rig) -> None:
    rig.over("a", 1)
    rig.right(100.0, 100.0, 100.0 + CLICK_SLOP_PX * 0.5, 100.0 + CLICK_SLOP_PX * 0.5)
    assert len(rig.menu) == 1
    assert rig.menu[0][2:] == (100.0 + CLICK_SLOP_PX * 0.5, 100.0 + CLICK_SLOP_PX * 0.5)


def test_exactly_the_slop_is_still_a_click_and_more_is_a_drag(rig: _Rig) -> None:
    rig.over("a", 1)
    rig.right(100.0, 100.0, 100.0 + CLICK_SLOP_PX, 100.0)
    assert len(rig.menu) == 1
    rig.right(100.0, 100.0, 100.0 + CLICK_SLOP_PX + 0.5, 100.0)
    assert len(rig.menu) == 1  # the second one was a drag (the pan): no menu
    rig.right(100.0, 100.0, 100.0, 100.0 - 50.0)
    assert len(rig.menu) == 1


def test_a_release_without_a_press_does_nothing(rig: _Rig) -> None:
    rig.over("a", 1)
    rig.vp._pointer(SimpleNamespace(type="pointer_up", x=1.0, y=1.0, button=2, buttons=()))
    assert rig.menu == []


def test_a_click_in_the_view_cube_gives_no_menu(rig: _Rig) -> None:
    rig.over("a", 1)
    cube_y = 600.0 - VIEW_CUBE_BOTTOM_PX - VIEW_CUBE_SIZE_PX / 2
    rig.right(VIEW_CUBE_LEFT_PX + VIEW_CUBE_SIZE_PX / 2, cube_y)
    assert rig.menu == []
    rig.right(400.0, 300.0)  # and outside it there is one
    assert len(rig.menu) == 1


def test_a_left_press_is_not_a_right_press(rig: _Rig) -> None:
    rig.over("a", 1)
    rig.vp._pointer(SimpleNamespace(type="pointer_down", x=5.0, y=5.0, button=1, buttons=(1,)))
    assert rig.vp._menu_press is None
    assert rig.vp._press == (5.0, 5.0)
    assert rig.menu == []


def test_a_right_press_does_not_start_a_left_click(rig: _Rig) -> None:
    picks: list[object] = []
    rig.vp.on_pick = lambda *a: picks.append(a)
    rig.over("a", 1)
    rig.right(50.0, 50.0)
    assert picks == []
    assert rig.vp._press is None


def test_on_another_plates_bed_the_plate_comes_first_then_the_menu(rig: _Rig) -> None:
    rig.over(f"{PLATE_PREFIX}2")
    rig.right(200.0, 150.0)
    assert rig.picked_planes == [2]
    assert rig.menu == [(None, None, 200.0, 150.0)]
    assert rig.order == ["plate", "menu"]


def test_a_click_on_the_handles_reports_the_last_handle_id_without_a_triangle(rig: _Rig) -> None:
    gizmo = rig.vp._gizmo
    rig.vp._gizmo_body = "a"
    rig.vp._handle_ids = ("a", "b")
    arrow = SimpleNamespace(name="", parent=gizmo)
    rig.hit = {"world_object": arrow, "face_index": 3}
    rig.right(150.0, 90.0)
    assert rig.menu == [("b", None, 150.0, 90.0)]
    assert rig.picked_planes == []


def test_a_click_beside_the_handles_is_an_ordinary_click(rig: _Rig) -> None:
    rig.vp._gizmo_body = "a"
    rig.vp._handle_ids = ("a",)
    rig.over("b", 4)
    rig.right(150.0, 90.0)
    assert rig.menu == [("b", 4, 150.0, 90.0)]


def test_hidden_handles_are_not_looked_for(rig: _Rig) -> None:
    gizmo = rig.vp._gizmo
    rig.vp._gizmo_body = None
    rig.vp._handle_ids = ("a",)
    rig.hit = {"world_object": SimpleNamespace(name="a", parent=gizmo), "face_index": 2}
    rig.right(10.0, 10.0)
    assert rig.menu == [("a", 2, 10.0, 10.0)]


def test_without_a_listener_a_right_click_is_ignored(rig: _Rig) -> None:
    rig.vp.on_menu = None
    rig.over("a", 1)
    rig.right(10.0, 10.0)
    assert rig.menu == []
    assert rig.picked_planes == []


def test_two_right_clicks_give_two_menus(rig: _Rig) -> None:
    rig.over("a", 1)
    rig.right(10.0, 10.0)
    rig.right(30.0, 40.0)
    assert [m[2:] for m in rig.menu] == [(10.0, 10.0), (30.0, 40.0)]
