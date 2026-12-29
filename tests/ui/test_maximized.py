"""The window's normal size and the guard that maximizes it again when Windows got it wrong.

The window and the application are fakes for what an offscreen Qt can't give (a real
maximized rectangle, the screen, the active state), so each rule is tried alone.
"""

from __future__ import annotations

import logging
import types
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PySide6 import QtCore, QtGui, QtWidgets
from pytestqt.qtbot import QtBot

from anticline.ui import maximized
from anticline.ui.maximized import (
    CHECK_DELAY_MS,
    MAX_REPAIRS,
    NORMAL_SHARE,
    NORMAL_SIZE,
    TOLERANCE_PX,
    MaximizedGuard,
    fills_screen,
    normal_size,
    open_maximized,
)

pytestmark = pytest.mark.gui

MINIMUM = QtCore.QSize(1000, 600)
SCREEN = QtCore.QRect(0, 0, 1280, 672)  # 4K at 300 %, minus the taskbar
ACTIVE = QtCore.Qt.ApplicationState.ApplicationActive
INACTIVE = QtCore.Qt.ApplicationState.ApplicationInactive
MAXIMIZED = QtCore.Qt.WindowState.WindowMaximized
Event = QtCore.QEvent.Type


# ------------------------------------------------------------------ normal_size
def _size(width: int, height: int, minimum: QtCore.QSize = MINIMUM) -> tuple[int, int]:
    size = normal_size(QtCore.QSize(width, height), minimum)
    return size.width(), size.height()


def test_a_big_screen_gets_the_normal_size() -> None:
    assert _size(2560, 1400) == NORMAL_SIZE == (1440, 900)


SMALL = QtCore.QSize(100, 100)


def test_a_4k_screen_at_300_percent_gets_85_percent_in_both_directions() -> None:
    assert _size(1280, 672, SMALL) == (int(1280 * NORMAL_SHARE), int(672 * NORMAL_SHARE))
    assert _size(1280, 672, SMALL) == (1088, 571)


def test_one_direction_can_be_limited_while_the_other_is_not() -> None:
    assert _size(1800, 700, SMALL) == (1440, int(700 * NORMAL_SHARE))
    assert _size(1300, 1400, SMALL) == (int(1300 * NORMAL_SHARE), 900)


def test_the_minimum_wins_on_a_tiny_screen() -> None:
    assert _size(640, 400) == (1000, 600)
    assert _size(640, 2000) == (1000, 900)


@given(
    width=st.integers(1, 8000),
    height=st.integers(1, 8000),
    min_width=st.integers(1, 3000),
    min_height=st.integers(1, 3000),
)
def test_never_bigger_than_the_normal_size_or_the_screen_share(
    width: int, height: int, min_width: int, min_height: int
) -> None:
    got_w, got_h = _size(width, height, QtCore.QSize(min_width, min_height))
    assert got_w >= min_width
    assert got_h >= min_height
    assert got_w <= max(NORMAL_SIZE[0], min_width)
    assert got_h <= max(NORMAL_SIZE[1], min_height)
    assert got_w <= max(int(width * NORMAL_SHARE), min_width)
    assert got_h <= max(int(height * NORMAL_SHARE), min_height)


# ------------------------------------------------------------------ fills_screen
@pytest.mark.parametrize(
    ("content", "available", "fits"),
    [
        ((0, 22, 1280, 650), (0, 0, 1280, 672), True),  # measured: the right one
        ((6, 28, 1268, 686), (0, 0, 1280, 672), False),  # measured: the owner's bad one
        ((0, 0, 1280, 600), (0, 0, 1280, 672), True),  # a gap at the bottom is fine
        ((0, 0, 1280, 672 + TOLERANCE_PX), (0, 0, 1280, 672), True),
        ((0, 0, 1280, 672 + TOLERANCE_PX + 1), (0, 0, 1280, 672), False),
        ((TOLERANCE_PX, 0, 1280 - TOLERANCE_PX, 672), (0, 0, 1280, 672), True),
        ((TOLERANCE_PX + 1, 0, 1280, 672), (0, 0, 1280, 672), False),
        ((0, 0, 1280 - TOLERANCE_PX - 1, 672), (0, 0, 1280, 672), False),
        ((0, 0, 1280 + TOLERANCE_PX + 1, 672), (0, 0, 1280, 672), False),
        ((-TOLERANCE_PX - 1, 0, 1280, 672), (0, 0, 1280, 672), False),
        ((0, 500, 1280, 100), (0, 0, 1280, 672), True),  # the top isn't looked at
        ((1280, 22, 1280, 650), (1280, 0, 1280, 672), True),  # a second screen to the right
        ((0, 22, 1280, 650), (1280, 0, 1280, 672), False),  # on the wrong screen
        ((-1920, 0, 1920, 1030), (-1920, 0, 1920, 1040), True),  # a screen to the left
    ],
)
def test_fills_screen(
    content: tuple[int, int, int, int], available: tuple[int, int, int, int], fits: bool
) -> None:
    def rect(x: int, y: int, w: int, h: int) -> QtCore.QRect:
        return QtCore.QRect(x, y, w, h)

    # The measured numbers are (x, y, width, height).
    assert fills_screen(rect(*content), rect(*available)) is fits


# --------------------------------------------------------------------- the guard
class _Window(QtWidgets.QWidget):
    """A widget that reports what the test says: visible, maximized, its place and screen."""

    def __init__(self) -> None:
        super().__init__()
        self.visible, self.minimized, self.maximized = True, False, True
        self.content = QtCore.QRect(6, 28, 1268, 686)  # wrong for SCREEN
        self.available = SCREEN
        self.state = MAXIMIZED
        self.state_calls: list[Any] = []

    def isVisible(self) -> bool:  # noqa: N802
        return self.visible

    def isMinimized(self) -> bool:  # noqa: N802
        return self.minimized

    def isMaximized(self) -> bool:  # noqa: N802
        return self.maximized

    def geometry(self) -> QtCore.QRect:
        return self.content

    def screen(self) -> Any:
        return types.SimpleNamespace(availableGeometry=lambda: self.available)

    def windowState(self) -> Any:  # noqa: N802
        return self.state

    def setWindowState(self, state: Any) -> None:  # noqa: N802
        self.state_calls.append(state)
        self.state = state


class _World:
    """The application's state and modal dialog, as the guard sees them."""

    state = ACTIVE
    modal: object | None = None


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> _World:
    fake = _World()
    gui = types.SimpleNamespace(
        QGuiApplication=types.SimpleNamespace(applicationState=lambda: fake.state)
    )
    widgets = types.SimpleNamespace(
        QApplication=types.SimpleNamespace(activeModalWidget=lambda: fake.modal),
        QWidget=QtWidgets.QWidget,
    )
    monkeypatch.setattr(maximized, "QtGui", gui)  # after the guard is made: see ``guard``
    monkeypatch.setattr(maximized, "QtWidgets", widgets)
    return fake


@pytest.fixture
def window(qtbot: QtBot) -> _Window:
    win = _Window()
    qtbot.addWidget(win)
    return win


@pytest.fixture
def guard(window: _Window, qapp: QtWidgets.QApplication) -> MaximizedGuard:
    return MaximizedGuard(window)


def test_nothing_happens_when_the_window_is_not_visible_minimized_or_not_maximized(
    guard: MaximizedGuard, window: _Window, world: _World
) -> None:
    for name, value in (("visible", False), ("minimized", True), ("maximized", False)):
        setattr(window, name, value)
        assert guard.check() is False
        setattr(window, name, {"visible": True, "minimized": False, "maximized": True}[name])
    assert window.state_calls == []


def test_a_fitting_window_is_left_alone(
    guard: MaximizedGuard, window: _Window, world: _World
) -> None:
    window.content = QtCore.QRect(0, 22, 1280, 650)
    assert guard.check() is False
    assert window.state_calls == []


def test_a_wrong_window_is_maximized_again_by_leaving_and_entering_the_state(
    guard: MaximizedGuard,
    window: _Window,
    world: _World,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger="anticline.ui.maximized"):
        assert guard.check() is True
    left, entered = window.state_calls
    assert not left & MAXIMIZED
    assert entered & MAXIMIZED
    records = [r for r in caplog.records if r.name == "anticline.ui.maximized"]
    assert [r.levelno for r in records] == [logging.INFO]
    assert "maximizing again" in records[0].getMessage()


def test_it_keeps_the_other_window_states(
    guard: MaximizedGuard, window: _Window, world: _World
) -> None:
    window.state = MAXIMIZED | QtCore.Qt.WindowState.WindowActive
    guard.check()
    left, entered = window.state_calls
    assert left == QtCore.Qt.WindowState.WindowActive
    assert entered == MAXIMIZED | QtCore.Qt.WindowState.WindowActive


def test_an_inactive_application_is_not_pulled_to_the_front(
    guard: MaximizedGuard, window: _Window, world: _World
) -> None:
    world.state = INACTIVE
    assert guard.check() is False
    assert window.state_calls == []
    world.state = ACTIVE
    assert guard.check() is True  # repaired once they come back


def test_an_open_dialog_is_not_disturbed(
    guard: MaximizedGuard, window: _Window, world: _World
) -> None:
    world.modal = object()
    assert guard.check() is False
    assert window.state_calls == []
    world.modal = None
    assert guard.check() is True


def test_at_most_max_repairs_in_a_row(
    guard: MaximizedGuard, window: _Window, world: _World
) -> None:
    assert [guard.check() for _ in range(MAX_REPAIRS + 2)] == [True] * MAX_REPAIRS + [False] * 2
    assert len(window.state_calls) == 2 * MAX_REPAIRS


def test_a_window_activation_allows_new_repairs(
    guard: MaximizedGuard, window: _Window, world: _World
) -> None:
    for _ in range(MAX_REPAIRS):
        guard.check()
    assert guard.check() is False
    QtWidgets.QApplication.sendEvent(window, QtCore.QEvent(Event.WindowActivate))
    assert guard._timer.isActive()
    assert guard.check() is True


def test_the_application_becoming_active_allows_new_repairs_and_starts_the_timer(
    guard: MaximizedGuard,
    window: _Window,
    world: _World,
    qapp: QtWidgets.QApplication,
) -> None:
    for _ in range(MAX_REPAIRS):
        guard.check()
    assert guard.check() is False
    world.state = INACTIVE
    qapp.applicationStateChanged.emit(INACTIVE)
    assert not guard._timer.isActive()
    world.state = ACTIVE
    qapp.applicationStateChanged.emit(ACTIVE)
    assert guard._timer.isActive()
    assert guard.check() is True


def test_a_fitting_window_resets_the_count(
    guard: MaximizedGuard, window: _Window, world: _World
) -> None:
    for _ in range(MAX_REPAIRS):
        guard.check()
    window.content = QtCore.QRect(0, 22, 1280, 650)
    assert guard.check() is False
    window.content = QtCore.QRect(6, 28, 1268, 686)
    assert guard.check() is True


@pytest.mark.parametrize("kind", [Event.Show, Event.Move, Event.Resize, Event.WindowStateChange])
def test_changes_of_the_window_start_the_timer(
    guard: MaximizedGuard, window: _Window, kind: QtCore.QEvent.Type
) -> None:
    guard._timer.stop()
    assert guard.eventFilter(window, QtCore.QEvent(kind)) is False
    assert guard._timer.isActive()
    assert guard._timer.interval() == CHECK_DELAY_MS


@pytest.mark.parametrize("kind", [Event.Paint, Event.MouseMove, Event.Hide, Event.FocusIn])
def test_other_events_do_not_start_it_and_none_is_swallowed(
    guard: MaximizedGuard, window: _Window, kind: QtCore.QEvent.Type
) -> None:
    guard._timer.stop()
    assert guard.eventFilter(window, QtCore.QEvent(kind)) is False
    assert not guard._timer.isActive()


def test_events_of_other_objects_are_ignored(guard: MaximizedGuard) -> None:
    other = QtCore.QObject()
    guard._timer.stop()
    assert guard.eventFilter(other, QtCore.QEvent(Event.Resize)) is False
    assert not guard._timer.isActive()


def test_the_timer_runs_the_check_once(
    qtbot: QtBot, guard: MaximizedGuard, window: _Window, world: _World
) -> None:
    window.content = QtCore.QRect(0, 22, 1280, 650)
    calls: list[bool] = []
    guard._timer.timeout.disconnect()
    guard._timer.timeout.connect(lambda: calls.append(guard.check()))
    guard.eventFilter(window, QtCore.QEvent(Event.Resize))
    guard.eventFilter(window, QtCore.QEvent(Event.Move))  # starts it over, not twice
    qtbot.waitUntil(lambda: calls == [False], timeout=3000)
    qtbot.wait(CHECK_DELAY_MS + 100)
    assert calls == [False]
    assert guard._timer.isSingleShot()


def test_the_guard_belongs_to_the_window(guard: MaximizedGuard, window: _Window) -> None:
    assert guard.parent() is window


def test_the_real_screen_functions_are_used_when_nothing_is_faked(
    qapp: QtWidgets.QApplication,
) -> None:
    """With no fakes the guard still runs: an unshown widget is simply not repaired."""
    plain = QtWidgets.QWidget()
    guard = MaximizedGuard(plain)
    assert guard.check() is False
    assert QtGui.QGuiApplication.applicationState() is not None


# --------------------------------------------------------------------- opening
@pytest.mark.parametrize(("platform", "guards"), [("windows", 1), ("offscreen", 0)])
def test_the_window_opens_maximized_and_is_guarded_on_windows(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, platform: str, guards: int
) -> None:
    gui = types.SimpleNamespace(
        QGuiApplication=types.SimpleNamespace(platformName=lambda: platform)
    )
    monkeypatch.setattr(maximized, "QtGui", gui)
    window = QtWidgets.QWidget()
    qtbot.addWidget(window)
    free = window.screen().availableSize()
    open_maximized(window)
    assert window.isVisible()
    assert window.isMaximized()
    assert len(window.findChildren(MaximizedGuard)) == guards
    assert window.normalGeometry().size() == normal_size(free, window.minimumSize())
    monkeypatch.undo()  # the guard's timer and signals need the real QtGui again
    window.hide()
