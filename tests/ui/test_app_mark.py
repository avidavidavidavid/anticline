"""Tests for the top bar's animated logo (``AppMark``)."""

from __future__ import annotations

import pytest
from PySide6 import QtWidgets
from pytestqt.qtbot import QtBot

from anticline.ui.topbar import AppMark, TopBar

pytestmark = pytest.mark.gui


def _key(mark: AppMark) -> int:
    return mark.pixmap().cacheKey()


def _busy(mark: AppMark) -> bool:
    return mark.busy


def _mark(qtbot: QtBot) -> AppMark:
    parent = QtWidgets.QWidget()
    qtbot.addWidget(parent)
    mark = AppMark("#dddddd", parent)
    mark._keepalive = parent  # type: ignore[attr-defined]  # Python must keep the parent alive
    return mark


def test_starts_idle(qtbot: QtBot) -> None:
    assert not _busy(_mark(qtbot))


def test_busy_animates_and_idle_restores_the_logo(qtbot: QtBot) -> None:
    mark = _mark(qtbot)
    idle = _key(mark)
    mark.set_busy(True)
    assert _busy(mark)
    first = _key(mark)
    assert first != idle
    qtbot.waitUntil(lambda: _key(mark) != first, timeout=AppMark.FRAME_MS * 8)
    mark.set_busy(False)
    assert not _busy(mark)
    assert _key(mark) == idle
    stopped = _key(mark)
    qtbot.wait(AppMark.FRAME_MS * 2)
    assert _key(mark) == stopped


def test_repeated_calls_are_harmless(qtbot: QtBot) -> None:
    mark = _mark(qtbot)
    idle = _key(mark)
    mark.set_busy(False)
    assert _key(mark) == idle
    mark.set_busy(True)
    first = _key(mark)
    mark.set_busy(True)
    assert _busy(mark)
    assert _key(mark) == first
    mark.set_busy(False)
    mark.set_busy(False)
    assert not _busy(mark)
    assert _key(mark) == idle


def test_top_bar_has_a_mark(qtbot: QtBot) -> None:
    parent = QtWidgets.QWidget()
    qtbot.addWidget(parent)
    bar = TopBar(parent)
    assert isinstance(bar.mark, AppMark)
