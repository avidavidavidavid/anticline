"""Qt/pytest-qt smoke test: a main window can be created and shown (offscreen)."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QMainWindow
from pytestqt.qtbot import QtBot

pytestmark = pytest.mark.gui


def test_main_window_shows(qtbot: QtBot) -> None:
    window = QMainWindow()
    qtbot.addWidget(window)
    with qtbot.waitExposed(window):
        window.show()
    assert window.isVisible()
