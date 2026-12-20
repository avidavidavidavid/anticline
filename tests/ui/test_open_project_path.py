"""Opening a project from a path: the start-up route for a double-clicked .anticline file."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6 import QtWidgets
from pytestqt.qtbot import QtBot

from anticline.ui import window as window_module
from anticline.ui.startup import load_startup


class _FakeViewport:
    def __init__(self, parent: QtWidgets.QWidget, *_args: Any) -> None:
        self.widget = QtWidgets.QWidget(parent)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *_a, **_k: None


@pytest.fixture
def win(qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(window_module, "Viewport", _FakeViewport)
    w = window_module.MainWindow(load_startup(tmp_path, with_models=False), "test GPU")
    qtbot.addWidget(w)
    return w


def test_a_file_that_is_not_a_project_is_refused(
    win: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    warnings: list[str] = []
    monkeypatch.setattr(window_module, "warn", lambda _p, _t, text: warnings.append(text))
    started: list[object] = []
    monkeypatch.setattr(win, "_start_job", lambda *a, **_k: started.append(a))
    text = tmp_path / "notes.txt"
    text.write_text("hello", encoding="utf-8")
    win.open_project_path(text, ask=False)
    win.open_project_path(tmp_path / "missing.anticline", ask=False)
    assert len(warnings) == 2
    assert not started


def test_a_project_file_starts_the_background_open(
    win: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[object] = []
    monkeypatch.setattr(win, "_start_job", lambda *a, **_k: started.append(a))
    project = tmp_path / "Roof.ANTICLINE"  # the suffix check ignores case
    project.write_bytes(b"PK")
    win.open_project_path(project, ask=False)
    assert len(started) == 1
