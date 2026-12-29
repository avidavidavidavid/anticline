"""A slim notice between the top bar and the page: news that must not be a popup.

Context:
    Owner (2026-12-28): parts left out of a slice need a clear warning, but no popup.
    The strip is an ordinary row in the window's layout, because nothing may lie over
    the canvas (ADR-0003); the viewport gets shorter while it shows. It stays until
    the user closes it or its cause is gone, so it can't be missed the way a message
    that fades out can.
"""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from anticline.ui.theme import TOKENS, Tokens


class NoticeBar(QtWidgets.QFrame):
    """One line of text with an amber edge and a close button; hidden when empty.

    Args:
        parent: The window's central widget.
        tokens: Design tokens.
    """

    def __init__(self, parent: QtWidgets.QWidget | None = None, tokens: Tokens = TOKENS) -> None:
        super().__init__(parent)
        self.setObjectName("NoticeBar")
        self.setAccessibleName("Notice")
        self.row = row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(14, 6, 8, 6)
        row.setSpacing(10)
        self.label = QtWidgets.QLabel(self)
        # Part names come from files: always plain text, never markup (SEC-011).
        self.label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.label.setWordWrap(True)
        row.addWidget(self.label, 1)
        self.close_button = QtWidgets.QToolButton(self)
        self.close_button.setObjectName("NoticeClose")
        self.close_button.setText("\u00d7")
        self.close_button.setToolTip("Hide this message")
        self.close_button.setAccessibleName("Hide this message")
        self.close_button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.close_button.clicked.connect(self.clear)
        row.addWidget(self.close_button, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        self.hide()

    @property
    def text(self) -> str:
        """The message on show, or "" while the strip is hidden."""
        return self.label.text()

    def show_text(self, text: str) -> None:
        """Show ``text`` (one or two sentences), replacing any message already there."""
        self.label.setText(text)
        self.setVisible(bool(text))

    def clear(self) -> None:
        """Remove the message and hide the strip."""
        self.show_text("")
