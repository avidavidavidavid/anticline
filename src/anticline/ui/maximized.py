"""The main window's size: what it opens at, and keeping it right while maximized.

Context:
    A maximized window on Windows reaches a few pixels past the screen on every side, so
    that its invisible resize border is out of sight. On 2026-12-28 the owner started
    Anticline next to a full-screen game and got a maximized window whose rectangle was the
    bare screen instead: whatever was behind it showed through the border on the left and
    right, and the bottom of the window was under the taskbar. Windows keeps such a wrong
    rectangle until the window is maximized again, which is what the guard here does.
"""

from __future__ import annotations

import logging
from typing import Final

from PySide6 import QtCore, QtGui, QtWidgets

log = logging.getLogger(__name__)

NORMAL_SIZE: Final = (1440, 900)
"""Width and height the window returns to when un-maximized, in logical pixels."""
NORMAL_SHARE: Final = 0.85
"""Largest share of the free screen that size may take, so its edges can be grabbed."""
TOLERANCE_PX: Final = 2
"""Logical pixels an edge may be off: rounding at fractional display scaling."""
CHECK_DELAY_MS: Final = 400
"""Wait after the last change before checking: maximizing arrives in several steps."""
MAX_REPAIRS: Final = 3
"""Repairs in a row that didn't help before the guard waits for the next activation."""


def normal_size(available: QtCore.QSize, minimum: QtCore.QSize) -> QtCore.QSize:
    """The window's size when it isn't maximized, fitted to the screen.

    Context:
        Display scaling makes the screen small in logical pixels: a 4K screen at 300 % is
        1280 x 720, less than ``NORMAL_SIZE``.

    Args:
        available: The screen without the taskbar, in logical pixels.
        minimum: The window's minimum size, which wins on a very small screen.

    Returns:
        ``NORMAL_SIZE``, or less where the screen has no room for it.
    """
    width = min(NORMAL_SIZE[0], int(available.width() * NORMAL_SHARE))
    height = min(NORMAL_SIZE[1], int(available.height() * NORMAL_SHARE))
    return QtCore.QSize(width, height).expandedTo(minimum)


def fills_screen(content: QtCore.QRect, available: QtCore.QRect) -> bool:
    """Whether a maximized window's content lies where it should.

    Args:
        content: The window without its frame (``QWidget.geometry``), in logical pixels.
        available: The screen without the taskbar, in logical pixels.

    Returns:
        True if the content reaches the left and right edges and doesn't go past the
        bottom. A gap at the bottom is fine: Windows leaves one for a taskbar that hides
        itself. The top isn't looked at, because the title bar's height isn't known here.
    """
    return (
        abs(content.left() - available.left()) <= TOLERANCE_PX
        and abs(content.right() - available.right()) <= TOLERANCE_PX
        and content.bottom() <= available.bottom() + TOLERANCE_PX
    )


def open_maximized(window: QtWidgets.QWidget) -> None:
    """Show the main window maximized, with a sensible size for when it no longer is.

    Args:
        window: The main window, not shown yet. On Windows it gets a ``MaximizedGuard``.
    """
    window.resize(normal_size(window.screen().availableSize(), window.minimumSize()))
    if QtGui.QGuiApplication.platformName() == "windows":
        MaximizedGuard(window)
    window.showMaximized()


class MaximizedGuard(QtCore.QObject):
    """Maximizes the window again if Windows gave it the wrong rectangle.

    Context:
        See the module's docstring. Maximizing brings a window to the front, so the guard
        only acts while Anticline is the active application: otherwise it could pull
        someone out of the full-screen game that caused this. A wrong rectangle that
        appears in the background is repaired once they come back to Anticline.

    Algorithm:
        Every change of the window's place, size or state, and every activation, starts a
        short timer over. When it runs out, the content's rectangle is compared with the
        free screen; if they don't match, the window is restored and maximized again.
        That causes new changes, and so another check.

    Invariants:
        At most ``MAX_REPAIRS`` repairs happen without success; after that the guard is
        quiet until the next activation, so it can't flicker for ever.

    Args:
        window: The main window; the guard belongs to it.
    """

    def __init__(self, window: QtWidgets.QWidget) -> None:
        super().__init__(window)
        self._window = window
        self._repairs = 0  # since it last fitted or was activated
        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(CHECK_DELAY_MS)
        self._timer.timeout.connect(self.check)
        window.installEventFilter(self)
        app = QtWidgets.QApplication.instance()
        if isinstance(app, QtWidgets.QApplication):
            # Not only the window's own activation: a click on the floating panel
            # activates the application, but not the main window.
            app.applicationStateChanged.connect(self._application_state)

    def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:  # noqa: N802
        """Start the timer over when the window changed; never swallows an event."""
        kind = event.type()
        e = QtCore.QEvent.Type
        if watched is self._window:
            if kind == e.WindowActivate:
                self._repairs = 0
            if kind in (e.Show, e.Move, e.Resize, e.WindowStateChange, e.WindowActivate):
                self._timer.start()
        return False

    @QtCore.Slot()
    def _application_state(self) -> None:
        # Asks for the state: PySide 6 can't hand the signal's argument to a slot.
        if QtGui.QGuiApplication.applicationState() == QtCore.Qt.ApplicationState.ApplicationActive:
            self._repairs = 0
            self._timer.start()

    def check(self) -> bool:
        """Repair the window if it is maximized, wrong, and may be touched now.

        Returns:
            True if the window was maximized again.
        """
        window = self._window
        if not window.isVisible() or window.isMinimized() or not window.isMaximized():
            return False
        content, available = window.geometry(), window.screen().availableGeometry()
        if fills_screen(content, available):
            self._repairs = 0
            return False
        active = QtGui.QGuiApplication.applicationState()
        if (
            active != QtCore.Qt.ApplicationState.ApplicationActive
            or QtWidgets.QApplication.activeModalWidget() is not None
            or self._repairs >= MAX_REPAIRS
        ):
            return False
        self._repairs += 1
        log.info(
            "maximized window at %s on a free screen of %s: maximizing again (%d)",
            content.getRect(),
            available.getRect(),
            self._repairs,
        )
        # Only leaving the state and entering it again makes Windows work out the
        # rectangle anew; showMaximized() on a maximized window does nothing.
        state = window.windowState()
        maximized = QtCore.Qt.WindowState.WindowMaximized
        window.setWindowState(state & ~maximized)
        window.setWindowState(state | maximized)
        return True
