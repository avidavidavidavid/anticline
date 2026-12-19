"""MainWindow feedback for jobs: the busy logo, the slice time and the layer-stepping slider."""

from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PySide6 import QtCore, QtGui, QtWidgets
from pytestqt.qtbot import QtBot

from anticline.ui import window as window_module
from anticline.ui.startup import load_startup

pytestmark = pytest.mark.gui


class _FakeViewport:
    """A GPU-free viewport: records the toolpath, ignores every other call."""

    def __init__(self, parent: QtWidgets.QWidget, *_args: Any) -> None:
        self.widget = QtWidgets.QWidget(parent)
        self.toolpath: Any = None

    def set_toolpath(self, toolpath: Any, *_args: Any) -> None:
        self.toolpath = toolpath

    @property
    def toolpath_segment_count(self) -> int:
        return 0 if self.toolpath is None else int(self.toolpath.extruding.sum())

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *_a, **_k: None


def _busy(win: window_module.MainWindow) -> bool:
    return win.top_bar.mark.busy


def _window(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, models: bool
) -> window_module.MainWindow:
    monkeypatch.setattr(window_module, "Viewport", _FakeViewport)
    win = window_module.MainWindow(load_startup(tmp_path, with_models=models), "test GPU")
    qtbot.addWidget(win)
    return win


def _idle(win: window_module.MainWindow) -> bool:
    return win._job is None


def _has_slice(win: window_module.MainWindow) -> bool:
    return win._slice is not None


def test_mark_is_busy_only_while_a_job_runs(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = _window(qtbot, tmp_path, monkeypatch, models=False)
    gate = threading.Event()
    results: list[Any] = []
    assert not _busy(win)
    assert win._start_job(lambda: gate.wait(10) and 1, results.append, "Working")
    assert _busy(win)
    gate.set()
    qtbot.waitUntil(lambda: _idle(win), timeout=5000)
    assert not _busy(win)
    assert results == [True]


def test_slice_reports_time_and_enables_layer_wheel(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = _window(qtbot, tmp_path, monkeypatch, models=True)
    win.slice_now()
    assert _busy(win)
    qtbot.waitUntil(lambda: _has_slice(win), timeout=60_000)
    qtbot.waitUntil(lambda: _idle(win), timeout=10_000)
    assert not _busy(win)

    card = win._preview_card()
    assert re.fullmatch(r"Sliced in \d+\.\d s", card[0])

    slider = win.preview_slider
    assert slider.value() == slider.maximum() > 0
    last = slider.value()
    notch = QtGui.QWheelEvent(
        QtCore.QPointF(5, 5),
        QtCore.QPointF(5, 5),
        QtCore.QPoint(0, 0),
        QtCore.QPoint(0, -120),
        QtCore.Qt.MouseButton.NoButton,
        QtCore.Qt.KeyboardModifier.NoModifier,
        QtCore.Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    slider.wheelEvent(notch)
    assert slider.value() < last
    assert np.all(np.asarray(slider._stops)[1:] > np.asarray(slider._stops)[:-1])
    assert slider._stops[-1] == last
