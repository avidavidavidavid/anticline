"""The notice bar and the "parts left out of the slice" warning in the main window."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PySide6 import QtWidgets
from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from anticline.io.step_mesh import TriMesh
from anticline.model.body import Body, body_from_mesh
from anticline.model.placement import set_position
from anticline.ui import window as window_module
from anticline.ui.notice_bar import NoticeBar
from anticline.ui.startup import load_startup
from anticline.ui.window import OFF_BED_LINE

pytestmark = pytest.mark.gui

_QUADS = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))


# ------------------------------------------------------------------ the widget


def test_notice_bar_starts_hidden(qtbot: QtBot) -> None:
    """A new bar is hidden and empty."""
    bar = NoticeBar()
    qtbot.addWidget(bar)
    assert bar.isHidden()
    assert bar.text == ""


def test_show_text_shows_plain_text(qtbot: QtBot) -> None:
    """Markup in the text stays literal."""
    bar = NoticeBar()
    qtbot.addWidget(bar)
    bar.show_text("1 part is not fully on the bed: <b>x</b>")
    assert not bar.isHidden()
    assert bar.text == "1 part is not fully on the bed: <b>x</b>"
    assert bar.label.textFormat() == Qt.TextFormat.PlainText


@pytest.mark.parametrize("how", ["clear", "close_button", "empty_text"])
def test_bar_hides(qtbot: QtBot, how: str) -> None:
    """clear(), the close button and show_text("") each hide the bar."""
    bar = NoticeBar()
    qtbot.addWidget(bar)
    bar.show_text("careful")
    if how == "clear":
        bar.clear()
    elif how == "close_button":
        bar.close_button.click()
    else:
        bar.show_text("")
    assert bar.isHidden()
    assert bar.text == ""


# ------------------------------------------------------------------ the window


class _FakeViewport:
    """A GPU-free viewport that records the info card."""

    def __init__(self, parent: QtWidgets.QWidget, *_args: Any) -> None:
        self.widget = QtWidgets.QWidget(parent)
        self.info: list[str] | None = None
        self.toolpath: Any = None

    def set_info(self, lines: Any) -> None:
        self.info = None if lines is None else list(lines)

    def set_toolpath(self, toolpath: Any, *_args: Any) -> None:
        self.toolpath = toolpath

    @property
    def toolpath_segment_count(self) -> int:
        return 0 if self.toolpath is None else int(self.toolpath.extruding.sum())

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *_a, **_k: None


def _box(body_id: str, x: float) -> Body:
    """A 10 x 10 x 10 mm box on the bed, centred at (x, 90)."""
    corners = np.array([[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], np.float64)
    tris = [t for a, b, c, d in _QUADS for t in ((a, b, c), (a, c, d))]
    mesh = TriMesh(vertices=corners * 10.0, faces=np.array(tris, dtype=np.int32))
    return set_position(body_from_mesh(body_id, f"box {body_id}", mesh), x, 90.0, 0.0)


@pytest.fixture
def popups(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Collects every dialog text (warn and inform) instead of opening it."""
    seen: list[str] = []
    monkeypatch.setattr(window_module, "warn", lambda _p, _t, text: seen.append(text))
    monkeypatch.setattr(window_module, "inform", lambda _p, _t, text: seen.append(text))
    return seen


def _window(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, xs: list[float]
) -> window_module.MainWindow:
    monkeypatch.setattr(window_module, "Viewport", _FakeViewport)
    w = window_module.MainWindow(load_startup(tmp_path, with_models=False), "test GPU")
    qtbot.addWidget(w)
    plate = w.project.plate
    for i, x in enumerate(xs):
        plate = plate.with_body(_box(f"b{i}", x))
    w.commit(w.project.with_plate(plate))
    w.select(None)
    return w


def _slice(qtbot: QtBot, w: window_module.MainWindow) -> None:
    w.slice_now()
    qtbot.waitUntil(lambda: w._slice is not None and w._job is None, timeout=60_000)


def test_slice_with_a_left_out_part_shows_the_notice_not_a_popup(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, popups: list[str]
) -> None:
    """The window's notice names the left-out part; no dialog opens."""
    w = _window(qtbot, tmp_path, monkeypatch, [60.0, 400.0])
    _slice(qtbot, w)
    assert not w.notice.isHidden()
    assert "box b1" in w.notice.text
    assert "box b0" not in w.notice.text
    assert popups == []


def test_no_notice_when_nothing_was_skipped(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, popups: list[str]
) -> None:
    """A slice with every part on the bed leaves the notice hidden."""
    w = _window(qtbot, tmp_path, monkeypatch, [60.0])
    _slice(qtbot, w)
    assert w.notice.isHidden()


def _edit_plate(w: window_module.MainWindow) -> None:
    w.commit(w.project.with_plate(w.project.plate.without("b0")))


def _change_setting(w: window_module.MainWindow) -> None:
    w.settings_view.values_changed.emit()


def _change_printer(w: window_module.MainWindow) -> None:
    w.machine_combo.setCurrentIndex(w.machine_combo.findData("p1s"))


@pytest.mark.parametrize("drop", [_edit_plate, _change_setting, _change_printer])
def test_notice_clears_when_the_slice_is_dropped(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    popups: list[str],
    drop: Any,
) -> None:
    """Editing the plate, a setting or the printer drops the slice and the notice."""
    w = _window(qtbot, tmp_path, monkeypatch, [60.0, 400.0])
    _slice(qtbot, w)
    assert not w.notice.isHidden()
    drop(w)
    assert w._slice is None
    assert w.notice.isHidden()


def test_export_message_names_the_skipped_parts(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, popups: list[str]
) -> None:
    """The "Saved" message repeats which parts aren't in the file."""
    w = _window(qtbot, tmp_path, monkeypatch, [60.0, 400.0])
    _slice(qtbot, w)
    target = tmp_path / "out.gcode"
    monkeypatch.setattr(
        QtWidgets.QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(target), "")
    )
    w.export_gcode()
    qtbot.waitUntil(lambda: any("Saved" in p for p in popups), timeout=60_000)
    saved = next(p for p in popups if "Saved" in p)
    assert "box b1" in saved
    assert target.exists()


def test_info_card_of_an_off_bed_part_warns(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, popups: list[str]
) -> None:
    """Selecting a part beside the bed shows OFF_BED_LINE; a part on the bed doesn't."""
    w = _window(qtbot, tmp_path, monkeypatch, [60.0, 400.0])
    viewport = w.viewport
    assert isinstance(viewport, _FakeViewport)
    w.select("b1")
    assert viewport.info is not None
    assert OFF_BED_LINE in viewport.info
    w.select("b0")
    assert viewport.info is not None
    assert OFF_BED_LINE not in viewport.info
