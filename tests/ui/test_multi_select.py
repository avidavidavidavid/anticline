"""Tests for multi-select in the main window (Shift+click, Ctrl+A, group edit, paste)."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, cast

import numpy as np
import pytest
from PySide6 import QtCore, QtWidgets
from pytestqt.qtbot import QtBot

from anticline.io.step_mesh import TriMesh
from anticline.model.body import Body, body_from_mesh
from anticline.model.placement import set_position
from anticline.slicing.planner import SliceSettings
from anticline.ui import window as window_module
from anticline.ui.startup import load_startup

pytestmark = pytest.mark.gui

_QUADS = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))
_SIZE = (10.0, 20.0, 30.0)


class _FakeViewport:
    """Stands in for the GPU viewport so the window can be built offscreen."""

    def __init__(self, parent: QtWidgets.QWidget, *_args: Any) -> None:
        self.widget = QtWidgets.QWidget(parent)
        self.on_pick: Any = None
        self.on_hover: Any = None
        self.on_transformed: Any = None
        self.bodies: tuple[Any, ...] = ()
        self.selected: Any = None
        self.info: Any = None
        self.stop_link = False
        self.handles: Any = "unset"

    def set_bodies(self, bodies: Any, selected: Any = None, *_args: Any) -> None:
        self.bodies, self.selected = tuple(bodies), selected

    def set_estimate(self, *_args: Any) -> None:
        pass

    def set_estimate_top(self, top_px: float) -> None:
        self.estimate_top = top_px

    def celebrate(self) -> None:
        self.celebrations = getattr(self, "celebrations", 0) + 1

    def set_info(self, lines: Any) -> None:
        self.info = lines

    def set_stop_link(self, visible: bool) -> None:
        self.stop_link = visible

    def set_handles(self, selection: Any) -> None:
        self.handles = selection

    def set_view(self, *_args: Any) -> None:
        pass

    def set_machine(self, *_args: Any) -> None:
        pass

    def set_centers(self, *_args: Any) -> None:
        pass

    def set_plates(self, *_args: Any) -> None:
        pass

    def frame_plates(self, covered_px: float = 0.0) -> None:
        pass

    def set_preview(self, *_args: Any) -> None:
        pass

    def set_toolpath(self, *_args: Any, **_kw: Any) -> None:
        pass

    def set_violations(self, *_args: Any) -> None:
        pass

    def show_up_to(self, *_args: Any) -> None:
        pass

    toolpath_segment_count = 0

    def set_toolhead(self, *_args: Any) -> None:
        pass

    def set_toolhead_enabled(self, *_args: Any) -> None:
        pass

    def warm_up_toolhead(self, *_args: Any) -> None:
        pass


def _box(body_id: str, x: float) -> Body:
    corners = np.array([[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], np.float64)
    tris = [t for a, b, c, d in _QUADS for t in ((a, b, c), (a, c, d))]
    mesh = TriMesh(vertices=corners * _SIZE, faces=np.array(tris, dtype=np.int32))
    return set_position(body_from_mesh(body_id, f"box {body_id}", mesh), x, 50.0, 0.0)


@pytest.fixture
def win(qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> window_module.MainWindow:
    """A window with three boxes a, b, c (x = 10, 60, 110) and nothing selected."""
    monkeypatch.setattr(window_module, "Viewport", _FakeViewport)
    w = window_module.MainWindow(load_startup(tmp_path, with_models=False), "test GPU")
    qtbot.addWidget(w)
    plate = w.project.plate
    for body in (_box("a", 10.0), _box("b", 60.0), _box("c", 110.0)):
        plate = plate.with_body(body)
    w.commit(w.project.with_plate(plate))
    w.select(None)
    return w


def _fake(w: window_module.MainWindow) -> _FakeViewport:
    assert isinstance(w.viewport, _FakeViewport)
    return w.viewport


def _ids(w: window_module.MainWindow) -> list[str]:
    return [b.id for b in w.project.plate.bodies]


def _x(w: window_module.MainWindow, body_id: str) -> float:
    """Centre x of the body (``set_position`` places the centre)."""
    lo, hi = w.project.plate.body(body_id).world_bounds()
    return float((lo[0] + hi[0]) / 2)


class TestSelectionState:
    def test_empty(self, win: window_module.MainWindow) -> None:
        assert win.selected_id is None
        assert win.selected_ids == []
        assert _fake(win).selected is None

    def test_primary_is_last(self, win: window_module.MainWindow) -> None:
        win.select("a")
        win._picked_extend("b", 0)
        assert win.selected_id == "b"
        assert win.selected_ids == ["a", "b"]

    def test_setting_selected_id_drops_the_others(self, win: window_module.MainWindow) -> None:
        win.select_all()
        win.selected_id = "b"
        assert win.selected_ids == ["b"]
        win.selected_id = None
        assert win.selected_ids == []

    def test_viewport_gets_id_tuple_or_none(self, win: window_module.MainWindow) -> None:
        fake = _fake(win)
        win.select("a")
        assert fake.selected == "a"
        win._picked_extend("c", 0)
        assert fake.selected == ("a", "c")
        win.select(None)
        assert fake.selected is None

    def test_handles_get_the_same_selection(self, win: window_module.MainWindow) -> None:
        win.set_handles_enabled(True)
        win.select("a")
        win._picked_extend("b", 0)
        assert _fake(win).handles == ("a", "b")


class TestShiftClick:
    def test_adds_a_body(self, win: window_module.MainWindow) -> None:
        win.select("a")
        win._picked_extend("b", 3)
        assert win.selected_ids == ["a", "b"]

    def test_shift_click_with_nothing_selected_selects_it(
        self, win: window_module.MainWindow
    ) -> None:
        win._picked_extend("b", 3)
        assert win.selected_ids == ["b"]

    def test_removes_a_selected_body(self, win: window_module.MainWindow) -> None:
        win.select_all()
        win._picked_extend("a", 0)
        assert win.selected_ids == ["b", "c"]
        assert win.selected_id == "c"

    def test_removing_primary_promotes_last_remaining(self, win: window_module.MainWindow) -> None:
        win.select("a")
        win._picked_extend("b", 0)
        win._picked_extend("c", 0)
        assert win.selected_id == "c"
        win._picked_extend("c", 0)
        assert win.selected_id == "b"
        assert win.selected_ids == ["a", "b"]

    def test_removing_the_last_body_clears_selection(self, win: window_module.MainWindow) -> None:
        win.select("a")
        win._picked_extend("a", 0)
        assert win.selected_ids == []
        assert win.selected_id is None

    def test_empty_space_does_nothing(self, win: window_module.MainWindow) -> None:
        win.select("a")
        win._picked_extend("b", 0)
        win._picked_extend(None, None)
        assert win.selected_ids == ["a", "b"]

    def test_anchor_face_mode_is_a_plain_pick(self, win: window_module.MainWindow) -> None:
        win.select("a")
        win._picked_extend("b", 0)
        win.arm_anchor_face(True)
        win._picked_extend("c", 2)
        assert win.selected_ids == ["c"]

    def test_lay_flat_mode_is_a_plain_pick(self, win: window_module.MainWindow) -> None:
        win.select("a")
        win._picked_extend("b", 0)
        win.arm_lay_flat(True)
        # A plain lay-flat pick on a body other than the primary only cancels the tool;
        # Shift must not add the body to the selection.
        win._picked_extend("c", 2)
        assert win.selected_ids == ["a", "b"]


class TestSelectAll:
    def test_selects_every_body_primary_last(self, win: window_module.MainWindow) -> None:
        win.select_all()
        assert win.selected_ids == ["a", "b", "c"]
        assert win.selected_id == "c"
        assert _fake(win).selected == ("a", "b", "c")

    def test_empty_plate(self, win: window_module.MainWindow) -> None:
        for body_id in ("a", "b", "c"):
            win.commit(win.project.with_plate(win.project.plate.without(body_id)))
        win.select_all()
        assert win.selected_ids == []


class TestGroupEdits:
    def test_delete_selected_is_one_undo_step(self, win: window_module.MainWindow) -> None:
        win.select("a")
        win._picked_extend("c", 0)
        win.delete_selected()
        assert _ids(win) == ["b"]
        assert win.selected_ids == []
        win.undo()
        assert _ids(win) == ["a", "b", "c"]

    def test_delete_with_no_selection_does_nothing(self, win: window_module.MainWindow) -> None:
        before = win.project
        win.delete_selected()
        assert win.project is before

    def test_drop_selected_is_one_undo_step(self, win: window_module.MainWindow) -> None:
        for body_id in ("a", "b", "c"):
            body = win.project.plate.body(body_id)
            lifted = body.with_transform(body.transform.translated((0.0, 0.0, 15.0)))
            win.commit(win.project.with_plate(win.project.plate.with_body(lifted)))
        win.select("a")
        win._picked_extend("b", 0)
        lifted_state = win.project
        win._drop_selected()
        z = {i: float(win.project.plate.body(i).world_bounds()[0][2]) for i in _ids(win)}
        assert z["a"] == pytest.approx(0.0, abs=1e-6)
        assert z["b"] == pytest.approx(0.0, abs=1e-6)
        assert z["c"] == pytest.approx(15.0, abs=1e-6)  # not selected: untouched
        win.undo()
        assert win.project is lifted_state

    def test_copy_paste_group(self, win: window_module.MainWindow) -> None:
        win.select("a")
        win._picked_extend("b", 0)
        lows = [win.project.plate.body(i).world_bounds()[0][0] for i in ("a", "b")]
        highs = [win.project.plate.body(i).world_bounds()[1][0] for i in ("a", "b")]
        shift = float(max(highs) - min(lows)) + window_module.PASTE_GAP_MM
        old_ids = set(_ids(win))
        win.copy_selected()
        win.paste()
        new_ids = [i for i in _ids(win) if i not in old_ids]
        assert len(new_ids) == 2
        assert set(win.selected_ids) == set(new_ids)
        assert len(win.selected_ids) == 2
        # Originals untouched, copies shifted together by the group width + gap.
        assert _x(win, "a") == pytest.approx(10.0, abs=1e-6)
        copies_x = sorted(_x(win, i) for i in new_ids)
        assert copies_x == pytest.approx([10.0 + shift, 60.0 + shift], abs=1e-6)
        # The primary (last) copy corresponds to the primary original (b).
        assert _x(win, win.selected_id or "") == pytest.approx(60.0 + shift, abs=1e-6)

    def test_paste_is_one_undo_step(self, win: window_module.MainWindow) -> None:
        win.select_all()
        win.copy_selected()
        win.paste()
        assert len(_ids(win)) == 6
        win.undo()
        assert _ids(win) == ["a", "b", "c"]

    def test_repeated_paste_lines_up(self, win: window_module.MainWindow) -> None:
        win.select("a")
        win._picked_extend("b", 0)
        win.copy_selected()
        win.paste()
        first = sorted(_x(win, i) for i in win.selected_ids)
        win.paste()
        second = sorted(_x(win, i) for i in win.selected_ids)
        assert second[0] > first[1]  # no stacking
        assert len(set(_ids(win))) == 7

    def test_paste_without_copy_does_nothing(self, win: window_module.MainWindow) -> None:
        before = win.project
        win.paste()
        assert win.project is before

    def test_copy_without_selection_keeps_clipboard(self, win: window_module.MainWindow) -> None:
        win.select("a")
        win.copy_selected()
        win.select(None)
        win.copy_selected()
        win.paste()
        assert len(_ids(win)) == 4


class TestGroupMoved:
    def _moved(self, win: window_module.MainWindow, dx: float) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for body_id in ("a", "b"):
            m = np.array(win.project.plate.body(body_id).transform.matrix)
            m[0, 3] += dx
            out[body_id] = m
        return out

    def test_moves_every_body_in_one_undo_step(self, win: window_module.MainWindow) -> None:
        win._group_moved(self._moved(win, 7.0))
        assert _x(win, "a") == pytest.approx(17.0, abs=1e-6)
        assert _x(win, "b") == pytest.approx(67.0, abs=1e-6)
        assert _x(win, "c") == pytest.approx(110.0, abs=1e-6)
        win.undo()
        assert _x(win, "a") == pytest.approx(10.0, abs=1e-6)
        assert _x(win, "b") == pytest.approx(60.0, abs=1e-6)

    def test_invalid_matrix_warns_and_changes_nothing(
        self, win: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        warnings: list[tuple[Any, ...]] = []
        monkeypatch.setattr(window_module, "warn", lambda *a, **k: warnings.append(a))
        before = win.project
        bad = self._moved(win, 7.0)
        bad["b"] = np.zeros((4, 4))
        win._group_moved(bad)
        assert len(warnings) == 1
        assert win.project is before
        assert _x(win, "a") == pytest.approx(10.0, abs=1e-6)


class TestObjectList:
    def test_list_mirrors_selection(self, win: window_module.MainWindow) -> None:
        win.select("a")
        win._picked_extend("c", 0)
        rows = sorted(i.row() for i in win.object_list.selectedIndexes())
        assert rows == [0, 2]
        assert win.object_list.currentRow() == 2

    def test_select_all_selects_every_row(self, win: window_module.MainWindow) -> None:
        win.select_all()
        assert len(win.object_list.selectedIndexes()) == 3

    def test_ctrl_click_rows_select_bodies(
        self, win: window_module.MainWindow, qtbot: QtBot
    ) -> None:
        win.show()
        win.select("a")
        lst = win.object_list
        rect = lst.visualItemRect(lst.item(2))
        qtbot.mouseClick(  # type: ignore[no-untyped-call]
            lst.viewport(),
            QtCore.Qt.MouseButton.LeftButton,
            QtCore.Qt.KeyboardModifier.ControlModifier,
            rect.center(),
        )
        assert win.selected_ids == ["a", "c"]
        assert win.selected_id == "c"

    def test_selection_model_drives_selection_with_current_primary(
        self, win: window_module.MainWindow
    ) -> None:
        lst = win.object_list
        lst.setCurrentRow(1)
        lst.item(0).setSelected(True)
        lst.item(2).setSelected(True)
        assert set(win.selected_ids) == {"a", "b", "c"}
        assert win.selected_id == "b"

    def test_clearing_list_selection_clears_bodies(self, win: window_module.MainWindow) -> None:
        win.select_all()
        win.object_list.clearSelection()
        assert win.selected_ids == []


class TestGroupCard:
    def test_card_lists_count_size_and_primary(self, win: window_module.MainWindow) -> None:
        win.select("a")
        win._picked_extend("c", 0)
        lines = _fake(win).info
        assert lines is not None
        assert lines == win._group_card()
        text = "\n".join(lines)
        assert "2 parts" in text
        assert "box c" in text  # the primary's name
        # Combined size: a spans x 10..20, c spans 110..120, so 110 wide, 20 deep, 30 tall.
        assert "110.00 × 20.00 × 30.00" in text

    def test_single_selection_uses_the_normal_card(self, win: window_module.MainWindow) -> None:
        win.select("a")
        assert "parts selected" not in "\n".join(_fake(win).info)

    def test_no_selection_clears_the_card(self, win: window_module.MainWindow) -> None:
        win.select_all()
        win.select(None)
        assert _fake(win).info is None


def test_stop_link_stops_the_running_slice(win: window_module.MainWindow, qtbot: QtBot) -> None:
    """Slicing shows the stop link; clicking it sets the job's cancel event and hides it."""
    fake = cast(_FakeViewport, win.viewport)

    def link_shown() -> bool:
        return bool(fake.stop_link)

    win.slice_now()
    assert win._job is not None
    assert link_shown()
    win._stop_slicing()
    assert win._job_cancel.is_set()
    assert not link_shown()
    qtbot.waitUntil(lambda: win._job is None, timeout=10000)
    assert not link_shown()


def test_slice_and_check_returns_stopped_when_cancelled(win: window_module.MainWindow) -> None:
    """A cancel event already set gives SLICE_STOPPED, not an error message."""
    event = threading.Event()
    event.set()
    machine = win._current_machine()
    settings = SliceSettings()
    result = window_module._slice_and_check(win.project.plate, settings, machine, event)
    assert result == window_module.SLICE_STOPPED
