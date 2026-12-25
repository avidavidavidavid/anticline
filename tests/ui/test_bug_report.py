"""Tests for the Report bug window, the window's bug hooks and the logo click."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6 import QtCore, QtTest, QtWidgets
from pytestqt.qtbot import QtBot

from anticline.core.debuglog import REPORT_FOLDER
from anticline.core.paths import user_data_dir
from anticline.ui import window as window_module
from anticline.ui.bug_report import BugReportDialog
from anticline.ui.startup import load_startup

pytestmark = pytest.mark.gui


class _FakeViewport:
    """Stands in for the GPU viewport so the window can be built offscreen."""

    toolpath_segment_count = 0

    def __init__(self, parent: QtWidgets.QWidget, *_args: Any) -> None:
        self.widget = QtWidgets.QWidget(parent)
        self.on_pick: Any = None
        self.on_hover: Any = None
        self.on_transformed: Any = None

    def __getattr__(self, name: str) -> Any:
        if name.startswith(("set_", "show_", "warm_")):
            return lambda *_a, **_k: None
        raise AttributeError(name)


@pytest.fixture
def win(qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> window_module.MainWindow:
    monkeypatch.setenv("ANTICLINE_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(window_module, "Viewport", _FakeViewport)
    w = window_module.MainWindow(load_startup(tmp_path, with_models=False), "test GPU")
    qtbot.addWidget(w)
    return w


def _dialog(qtbot: QtBot, folder: Path) -> BugReportDialog:
    dlg = BugReportDialog(None, folder, lambda: ["log a", "log b"], {"GPU": "g"})
    qtbot.addWidget(dlg)
    return dlg


def test_save_writes_file_and_sets_path(qtbot: QtBot, tmp_path: Path) -> None:
    folder = tmp_path / "reports"
    dlg = _dialog(qtbot, folder)
    dlg.description.setPlainText("it crashed")
    dlg.save_button.click()
    assert dlg.saved_path is not None
    assert dlg.saved_path.parent == folder
    text = dlg.saved_path.read_text(encoding="utf-8")
    assert "it crashed" in text
    assert "log a" in text
    assert "GPU: g" in text
    assert dlg.result() == QtWidgets.QDialog.DialogCode.Accepted


def test_cancel_writes_nothing(qtbot: QtBot, tmp_path: Path) -> None:
    folder = tmp_path / "reports"
    dlg = _dialog(qtbot, folder)
    dlg.description.setPlainText("never mind")
    dlg.reject()
    assert dlg.saved_path is None
    assert not folder.exists() or list(folder.iterdir()) == []


def test_unwritable_folder_warns_and_stays_open(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x")
    warnings: list[str] = []
    monkeypatch.setattr(
        QtWidgets.QMessageBox, "warning", lambda *args, **_k: warnings.append(str(args[2]))
    )
    dlg = _dialog(qtbot, blocker / "reports")
    dlg.show()
    dlg.save_button.click()
    assert len(warnings) == 1
    assert dlg.saved_path is None
    assert dlg.isVisible()


def test_bug_context_keys(win: window_module.MainWindow) -> None:
    ctx = win._bug_context()
    assert {"GPU", "Machine", "Project", "Workspace", "Bodies", "Sliced"} <= set(ctx)
    assert ctx["GPU"] == "test GPU"
    assert ctx["Project"] == "untitled"
    assert ctx["Sliced"] == "no"


def test_report_bug_saves_under_user_data_dir(
    win: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_exec(self: BugReportDialog) -> int:
        self.description.setPlainText("from window")
        self.accept()
        return int(QtWidgets.QDialog.DialogCode.Accepted)

    monkeypatch.setattr(BugReportDialog, "exec", fake_exec)
    monkeypatch.setattr(window_module, "confirm", lambda *_a, **_k: False)
    win.report_bug()
    files = list((user_data_dir() / REPORT_FOLDER).glob("bug-*.txt"))
    assert len(files) == 1
    assert "from window" in files[0].read_text(encoding="utf-8")
    assert "GPU: test GPU" in files[0].read_text(encoding="utf-8")


def mark_menu_off(win: window_module.MainWindow) -> None:
    """Disconnect the window's modal logo menu so a click can't block the test."""
    win.top_bar.mark.clicked.disconnect()


def test_logo_left_click_emits(
    win: window_module.MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    mark_menu_off(win)
    mark = win.top_bar.mark
    with qtbot.waitSignal(mark.clicked, timeout=1000):
        QtTest.QTest.mouseClick(mark, QtCore.Qt.MouseButton.LeftButton)


def test_logo_right_click_does_not_emit(
    win: window_module.MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    mark_menu_off(win)
    mark = win.top_bar.mark
    with qtbot.assertNotEmitted(mark.clicked):
        QtTest.QTest.mouseClick(mark, QtCore.Qt.MouseButton.RightButton)


def test_project_name_literals_hide_the_project(
    win: window_module.MainWindow, tmp_path: Path
) -> None:
    assert win._project_name_literals() == ()
    win._project_path = tmp_path / "birthday-gift.apr"
    literals = dict(win._project_name_literals())
    assert literals == {"birthday-gift.apr": "<project>", "birthday-gift": "<project>"}
    win._project_path = tmp_path / "ab.apr"
    assert "ab" not in dict(win._project_name_literals())
