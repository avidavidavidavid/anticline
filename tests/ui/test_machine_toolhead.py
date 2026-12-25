"""``MainWindow._machine_changed`` hands the right head graphic to the viewport."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6 import QtWidgets
from pytestqt.qtbot import QtBot

from anticline.machine.configfile import builtin_machine_configs
from anticline.ui import window as window_module
from anticline.ui.startup import load_startup

pytestmark = pytest.mark.gui


class _RecordingViewport:
    """Stands in for the GPU viewport; records ``set_toolhead`` calls, ignores the rest."""

    def __init__(self, parent: QtWidgets.QWidget, *_args: Any) -> None:
        self.widget = QtWidgets.QWidget(parent)
        self.toolhead_calls: list[tuple[Any, ...]] = []
        self.toolpath_segment_count = 0

    def __getattr__(self, name: str) -> Any:
        """Any other viewport method (or callback slot) is a no-op."""
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *_a, **_k: None

    def set_toolhead(self, *args: Any) -> None:
        self.toolhead_calls.append(args)


@pytest.fixture
def win(qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> window_module.MainWindow:
    monkeypatch.setattr(window_module, "Viewport", _RecordingViewport)
    w = window_module.MainWindow(load_startup(tmp_path, with_models=False), "test GPU")
    qtbot.addWidget(w)
    return w


def _calls(w: window_module.MainWindow) -> list[tuple[Any, ...]]:
    assert isinstance(w.viewport, _RecordingViewport)
    return w.viewport.toolhead_calls


def test_p1s_gets_its_head_parts_once_the_toolhead_is_loaded(
    win: window_module.MainWindow,
) -> None:
    win._toolhead_loaded = True
    win._toolhead_model = []  # no CAD meshes (as in an installation without the model)
    win.machine_combo.setCurrentIndex(win.machine_combo.findData("p1s"))
    calls = _calls(win)
    assert calls, "set_toolhead was not called"
    meshes, cone = calls[-1][0], calls[-1][1]
    # Its nozzle and its measured parts (ADR-0023), not CAD meshes.
    assert len(meshes) == 1 + len(builtin_machine_configs()["bambu_p1s"].toolheads[0].shape)
    assert cone is not None


def test_nothing_is_sent_before_the_toolhead_is_loaded(win: window_module.MainWindow) -> None:
    win._toolhead_loaded = False
    win.machine_combo.setCurrentIndex(win.machine_combo.findData("p1s"))
    assert _calls(win) == []
