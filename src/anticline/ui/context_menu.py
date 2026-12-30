"""The right-click menu of the viewport: what can be done with what is under the pointer.

Context:
    Owner (2026-12-30): a right-click menu on parts, first of all as the way into
    balancing (ADR-0030), and useful for the everyday actions too. The window decides
    what is in it (``MainWindow.menu_entries``); this module only shows it, so the
    contents can be tested without opening a menu.

    A menu is a window of its own, not a child widget over the canvas (ADR-0003).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from PySide6 import QtCore, QtGui, QtWidgets


@dataclass(frozen=True, slots=True)
class Entry:
    """One line of the menu.

    Attributes:
        text: What it says. Fixed words only: "&" would underline the next letter.
        action: Called when it is chosen.
        shortcut: The key that does the same, shown beside it. Only a label: the window
            owns the shortcut itself.
        enabled: Greyed out if False.
    """

    text: str
    action: Callable[[], object]
    shortcut: str = ""
    enabled: bool = True


def build_menu(parent: QtWidgets.QWidget, entries: Sequence[Entry | None]) -> QtWidgets.QMenu:
    """A menu with ``entries``; None is a separating line. It deletes itself once closed."""
    menu = QtWidgets.QMenu(parent)
    menu.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
    for entry in entries:
        if entry is None:
            menu.addSeparator()
            continue
        # The key goes in as text after a tab. A real shortcut on the action would make
        # the window's own one ambiguous while the menu exists, and neither would work.
        key = QtGui.QKeySequence(entry.shortcut).toString(
            QtGui.QKeySequence.SequenceFormat.NativeText
        )
        item = menu.addAction(f"{entry.text}\t{key}" if key else entry.text)
        item.setEnabled(entry.enabled)
        item.triggered.connect(lambda _checked=False, act=entry.action: act())
    return menu


def show_menu(
    parent: QtWidgets.QWidget, entries: Sequence[Entry | None], position: QtCore.QPoint
) -> None:
    """Open the menu at ``position`` (screen coordinates) and return at once.

    It doesn't wait for a choice, because the caller is the canvas's own event handler:
    waiting there would stop the drawing.
    """
    if entries:
        build_menu(parent, entries).popup(position)
