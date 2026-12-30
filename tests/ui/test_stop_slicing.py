"""Stopping a slice frees the window at once (issue #3).

The slicing work is replaced by a function that blocks on a ``threading.Event``, so
"the slicing thread is still stuck in a long step" is exact and nothing here waits for
real geometry except the tests that need a real result.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PySide6 import QtWidgets
from pytestqt.qtbot import QtBot

from anticline.io.step_mesh import TriMesh
from anticline.model.body import Body, body_from_mesh
from anticline.model.placement import set_position
from anticline.slicing.planner import SliceSettings
from anticline.ui import window as window_module
from anticline.ui.startup import load_startup

pytestmark = pytest.mark.gui

SLICE_STOPPED = "Slicing stopped."
REAL_SLICE = window_module._slice_and_check  # the real work, for tests that need a result

_QUADS = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))


class _FakeViewport:
    """A GPU-free viewport that records what the window tells it."""

    def __init__(self, parent: QtWidgets.QWidget, *_args: Any) -> None:
        self.widget = QtWidgets.QWidget(parent)
        self.toolpath: Any = None
        self.info: list[str] | None = None
        self.info_calls: list[list[str] | None] = []
        self.stop_link = False
        self.bodies: tuple[Any, ...] = ()
        self.slope_limits: list[float | None] = []

    def set_info(self, lines: Any) -> None:
        self.info = None if lines is None else list(lines)
        self.info_calls.append(self.info)

    def set_stop_link(self, visible: bool) -> None:
        self.stop_link = visible

    def set_bodies(
        self,
        bodies: Any,
        selected: Any = None,
        slope_limit_deg: float | None = None,
        others: Any = None,
    ) -> None:
        self.bodies = tuple(bodies)
        self.slope_limits.append(slope_limit_deg)

    def set_toolpath(self, toolpath: Any, *_args: Any) -> None:
        self.toolpath = toolpath

    @property
    def toolpath_segment_count(self) -> int:
        return 0 if self.toolpath is None else int(self.toolpath.extruding.sum())

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *_a, **_k: None


class _Slicer:
    """Stands in for ``_slice_and_check``: the first call blocks until ``release``.

    ``mode`` is what the stuck first call does when it is let go: ``"stopped"`` and
    ``"refusal"`` return a message, ``"error"`` raises, ``"result"`` returns a real
    outcome. Later calls (and every call if ``block_first`` is False) do the real work.
    """

    def __init__(self) -> None:
        self.release = threading.Event()
        self.entered = threading.Event()
        self.log: list[str] = []
        self.mode = "stopped"
        self.block_first = True
        self.real_outcome: Any = None
        self._calls = 0

    def __call__(self, plate: Any, settings: Any, machine: Any, cancel: Any = None) -> Any:
        self._calls += 1
        number = self._calls
        if number == 1 and self.block_first:
            self.log.append("start1")
            self.entered.set()
            self.release.wait(60)
            self.log.append("end1")
            if self.mode == "error":
                raise RuntimeError("boom from the abandoned slice")
            if self.mode == "refusal":
                return "The abandoned slice was refused."
            if self.mode == "result":
                return self.real_outcome
            return SLICE_STOPPED
        self.log.append(f"start{number}")
        outcome = REAL_SLICE(plate, settings, machine, cancel)
        self.log.append(f"end{number}")
        return outcome


def _box(body_id: str, x: float) -> Body:
    corners = np.array([[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], np.float64)
    tris = [t for a, b, c, d in _QUADS for t in ((a, b, c), (a, c, d))]
    mesh = TriMesh(vertices=corners * (10.0, 20.0, 30.0), faces=np.array(tris, dtype=np.int32))
    return set_position(body_from_mesh(body_id, f"box {body_id}", mesh), x, 50.0, 0.0)


@pytest.fixture
def warnings_seen(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []
    monkeypatch.setattr(window_module, "warn", lambda _p, _t, text: seen.append(text))
    return seen


@pytest.fixture
def slicer(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Slicer]:
    fake = _Slicer()
    monkeypatch.setattr(window_module, "_slice_and_check", fake)
    yield fake
    fake.release.set()  # never leave a thread hanging


@pytest.fixture
def win(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    slicer: _Slicer,
    warnings_seen: list[str],
) -> window_module.MainWindow:
    """A window with three boxes on the plate and nothing selected."""
    monkeypatch.setattr(window_module, "Viewport", _FakeViewport)
    w = window_module.MainWindow(load_startup(tmp_path, with_models=False), "test GPU")
    qtbot.addWidget(w)
    plate = w.project.plate
    for body in (_box("a", 10.0), _box("b", 60.0), _box("c", 110.0)):
        plate = plate.with_body(body)
    w.commit(w.project.with_plate(plate))
    w.select(None)
    return w


def _gcode_exportable(win: window_module.MainWindow) -> bool:
    """Whether any G-code entry of the Export menu is enabled (the button itself also opens
    the menu for the models, which need no slice)."""
    return any(a.isEnabled() for a in win.top_bar.output_actions[:3])


def _vp(w: window_module.MainWindow) -> _FakeViewport:
    assert isinstance(w.viewport, _FakeViewport)
    return w.viewport


def _link_shown(w: window_module.MainWindow) -> bool:
    return _vp(w).stop_link


def _busy(w: window_module.MainWindow) -> bool:
    return w.top_bar.mark.busy


def _real_outcome(w: window_module.MainWindow) -> Any:
    settings = SliceSettings.from_values(w.session.resolved().values)
    return REAL_SLICE(w.project.plate, settings, w._current_machine())


def _start_stuck_slice(qtbot: QtBot, w: window_module.MainWindow, slicer: _Slicer) -> None:
    """Start a slice and wait until its thread is inside the (blocked) work."""
    w.slice_now()
    assert w._job is not None
    qtbot.waitUntil(slicer.entered.is_set, timeout=5000)
    assert w.top_bar.mark.busy
    assert _vp(w).stop_link


def _assert_freed(
    w: window_module.MainWindow, slicer: _Slicer, cursor_before: object, info: str
) -> None:
    """The window is free although the slicing thread is still stuck."""
    assert not slicer.release.is_set()
    assert "end1" not in slicer.log  # the thread really is still inside its step
    assert w._job is None
    assert not w.top_bar.mark.busy
    assert QtWidgets.QApplication.overrideCursor() is cursor_before
    assert _vp(w).stop_link is False
    assert _vp(w).info == [info]
    assert w._slice is None
    assert _vp(w).toolpath is None


def _new_plate(w: window_module.MainWindow) -> None:
    w.commit(w.project.with_plate(w.project.plate.without("c")))


# trigger name -> (what to do, the info card afterwards)
_TRIGGERS: dict[str, tuple[Callable[[window_module.MainWindow], None], str]] = {
    "stop_link": (lambda w: w._stop_slicing(), SLICE_STOPPED),
    "escape": (lambda w: w._escape(), SLICE_STOPPED),
    "printer": (
        lambda w: w.machine_combo.setCurrentIndex(w.machine_combo.findData("p1s")),
        f"{SLICE_STOPPED} The printer changed.",
    ),
    "setting": (
        lambda w: w.settings_view.values_changed.emit(),
        f"{SLICE_STOPPED} The settings changed.",
    ),
    "preset": (lambda w: w._after_preset_change(), f"{SLICE_STOPPED} The settings changed."),
    "commit": (_new_plate, f"{SLICE_STOPPED} The plate changed."),
    "undo": (lambda w: w.undo(), f"{SLICE_STOPPED} The plate changed."),
}


# ------------------------------------------------------------ 1. freed at once


@pytest.mark.parametrize("trigger", sorted(_TRIGGERS))
def test_window_is_free_at_once(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer, trigger: str
) -> None:
    cursor_before = QtWidgets.QApplication.overrideCursor()
    _start_stuck_slice(qtbot, win, slicer)
    action, info = _TRIGGERS[trigger]
    action(win)
    _assert_freed(win, slicer, cursor_before, info)


def test_stop_link_hides_without_waiting_and_says_so(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    _start_stuck_slice(qtbot, win, slicer)
    win._stop_slicing()
    assert _vp(win).stop_link is False
    assert not any(c == ["Stopping\u2026"] for c in _vp(win).info_calls)


def test_stopping_with_no_slice_does_nothing(win: window_module.MainWindow) -> None:
    before = list(_vp(win).info_calls)
    win._stop_slicing()
    win._escape()
    assert win._job is None
    assert SLICE_STOPPED not in [
        line for c in _vp(win).info_calls[len(before) :] for line in c or []
    ]


# ------------------------------------------- 2. the abandoned result never appears


@pytest.mark.parametrize("mode", ["stopped", "refusal", "error", "result"])
def test_abandoned_result_never_appears(
    qtbot: QtBot,
    win: window_module.MainWindow,
    slicer: _Slicer,
    warnings_seen: list[str],
    mode: str,
) -> None:
    slicer.mode = mode
    if mode == "result":
        slicer.real_outcome = _real_outcome(win)
    _start_stuck_slice(qtbot, win, slicer)
    win._stop_slicing()
    slicer.release.set()
    qtbot.waitUntil(lambda: "end1" in slicer.log, timeout=5000)
    qtbot.wait(400)  # more than the job timer's interval: any late result would show by now
    assert win._slice is None
    assert _vp(win).toolpath is None
    assert warnings_seen == []
    assert win._job is None
    assert not win.top_bar.mark.busy
    assert _vp(win).info == [SLICE_STOPPED]
    assert not _gcode_exportable(win)


def test_abandoned_result_after_a_printer_change_never_appears(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer, warnings_seen: list[str]
) -> None:
    slicer.mode = "result"
    slicer.real_outcome = _real_outcome(win)
    _start_stuck_slice(qtbot, win, slicer)
    win.machine_combo.setCurrentIndex(win.machine_combo.findData("p1s"))
    slicer.release.set()
    qtbot.waitUntil(lambda: "end1" in slicer.log, timeout=5000)
    qtbot.wait(400)
    assert win._slice is None
    assert _vp(win).toolpath is None
    assert warnings_seen == []


# ------------------------------------------------------- 3. a new slice can start


@pytest.mark.slow
def test_new_slice_starts_at_once_but_works_after_the_abandoned_one(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer, warnings_seen: list[str]
) -> None:
    _start_stuck_slice(qtbot, win, slicer)
    win._stop_slicing()
    win.slice_now()  # right away, while the first thread is still stuck
    assert win._job is not None
    assert win.top_bar.mark.busy
    assert _vp(win).stop_link
    qtbot.wait(400)
    assert slicer.log == ["start1"]  # the new slice's work has not begun: never two at a time
    assert win._slice is None

    slicer.release.set()
    qtbot.waitUntil(lambda: win._slice is not None, timeout=60_000)
    qtbot.waitUntil(lambda: win._job is None, timeout=10_000)
    assert slicer.log == ["start1", "end1", "start2", "end2"]
    assert _vp(win).toolpath is not None
    assert _gcode_exportable(win)
    assert warnings_seen == []
    assert not _busy(win)
    assert not _link_shown(win)


@pytest.mark.slow
def test_new_slice_after_the_abandoned_one_ended_runs_normally(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    _start_stuck_slice(qtbot, win, slicer)
    win._stop_slicing()
    slicer.release.set()
    qtbot.waitUntil(lambda: "end1" in slicer.log, timeout=5000)
    win.slice_now()
    qtbot.waitUntil(lambda: win._slice is not None, timeout=60_000)
    assert slicer.log[:3] == ["start1", "end1", "start2"]


@pytest.mark.slow
def test_stopping_twice_in_a_row_still_runs_one_at_a_time(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    _start_stuck_slice(qtbot, win, slicer)
    win._stop_slicing()
    win.slice_now()  # waits for the first
    win._stop_slicing()
    assert win._job is None
    slicer.release.set()
    qtbot.wait(400)
    assert win._slice is None
    win.slice_now()  # a third one still ends up with a normal result
    qtbot.waitUntil(lambda: win._slice is not None, timeout=60_000)


# ------------------------------------------ 4. another printer drops a finished slice


@pytest.mark.slow
def test_choosing_another_printer_drops_a_finished_slice(
    qtbot: QtBot,
    win: window_module.MainWindow,
    slicer: _Slicer,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    warnings_seen: list[str],
) -> None:
    slicer.block_first = False
    win.slice_now()
    qtbot.waitUntil(lambda: win._slice is not None, timeout=60_000)
    qtbot.waitUntil(lambda: win._job is None, timeout=10_000)
    assert _gcode_exportable(win)
    old_limit = win._slope_limit_deg()

    win.machine_combo.setCurrentIndex(win.machine_combo.findData("p1s"))

    assert win._slice is None
    assert _vp(win).toolpath is None
    assert not _gcode_exportable(win)
    new_limit = win._slope_limit_deg()
    assert new_limit != old_limit
    assert _vp(win).slope_limits[-1] == new_limit  # the plate was redrawn for the new printer

    # Export must never use a toolpath made for another printer.
    exported: list[Any] = []
    monkeypatch.setattr(window_module, "_export_safely", lambda *a, **k: exported.append(a))
    monkeypatch.setattr(
        QtWidgets.QFileDialog,
        "getSaveFileName",
        staticmethod(lambda *a, **k: (str(tmp_path / "x.gcode"), "")),
    )
    win.export_gcode()
    qtbot.wait(300)
    assert exported == []
    assert win._job is None


def test_choosing_the_same_printer_again_keeps_nothing_running(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    """Re-selecting the current entry emits no change: the slice isn't touched."""
    _start_stuck_slice(qtbot, win, slicer)
    win.machine_combo.setCurrentIndex(win.machine_combo.currentIndex())
    assert win._job is not None
    assert _vp(win).stop_link


# ---------------------------- 5. an unchanged plate does not stop the slice


def test_selecting_a_body_does_not_stop_the_slice(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    _start_stuck_slice(qtbot, win, slicer)
    win.select("a")
    win.select("b")
    win.select(None)
    assert win._job is not None
    assert win.top_bar.mark.busy
    assert _vp(win).stop_link
    assert not win._job_cancel.is_set()
    assert not any(SLICE_STOPPED in line for c in _vp(win).info_calls for line in c or [])


def test_refresh_with_an_unchanged_plate_does_not_stop_the_slice(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    _start_stuck_slice(qtbot, win, slicer)
    win.refresh_project()
    win.refresh_project()
    assert win._job is not None
    assert _vp(win).stop_link
    assert not win._job_cancel.is_set()


@pytest.mark.slow
def test_slice_still_finishes_after_harmless_refreshes(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    _start_stuck_slice(qtbot, win, slicer)
    win.select("a")
    win.refresh_project()
    slicer.mode = "result"
    slicer.real_outcome = _real_outcome(win)
    slicer.release.set()
    qtbot.waitUntil(lambda: win._slice is not None, timeout=60_000)


# --------------------------------------------------- 6. other jobs are not affected


def _start_other_job(win: window_module.MainWindow, gate: threading.Event) -> None:
    assert win._start_job(lambda: gate.wait(30), lambda _r: None, "Writing file.gcode…")


@pytest.fixture
def gate() -> Iterator[threading.Event]:
    event = threading.Event()
    yield event
    event.set()


def test_stop_slicing_does_nothing_during_another_job(
    win: window_module.MainWindow, gate: threading.Event
) -> None:
    _start_other_job(win, gate)
    job = win._job
    win._stop_slicing()
    assert win._job is job
    assert win.top_bar.mark.busy
    assert not win._job_cancel.is_set()
    assert not any(SLICE_STOPPED in line for c in _vp(win).info_calls for line in c or [])


def test_changing_a_setting_does_not_stop_another_job(
    win: window_module.MainWindow, gate: threading.Event
) -> None:
    _start_other_job(win, gate)
    job = win._job
    win.settings_view.values_changed.emit()
    win._after_preset_change()
    assert win._job is job
    assert win.top_bar.mark.busy
    assert not win._job_cancel.is_set()


def test_changing_the_plate_does_not_stop_another_job(
    win: window_module.MainWindow, gate: threading.Event
) -> None:
    _start_other_job(win, gate)
    job = win._job
    _new_plate(win)
    assert win._job is job
    assert not win._job_cancel.is_set()


def test_escape_still_cancels_another_job(
    win: window_module.MainWindow, gate: threading.Event
) -> None:
    """Esc asks an opening project to stop (its worker watches ``_job_cancel``)."""
    _start_other_job(win, gate)
    win._escape()
    assert win._job_cancel.is_set()


def test_other_job_finishes_normally(
    qtbot: QtBot, win: window_module.MainWindow, gate: threading.Event
) -> None:
    results: list[Any] = []
    assert win._start_job(lambda: gate.wait(30) and 7, results.append, "Working")
    gate.set()
    qtbot.waitUntil(lambda: win._job is None, timeout=5000)
    assert results == [7]
    assert not win.top_bar.mark.busy
