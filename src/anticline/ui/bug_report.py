"""The Report bug window (owner request, 2026-12-06).

Context:
    Asks for a description of the bug, then saves it with the most recent debug
    log lines and some context (GPU, machine, project) as a dated text file in the
    per-user ``bug reporting`` folder (``anticline.core.debuglog``). Nothing is
    sent anywhere.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

from anticline.core.debuglog import write_bug_report

PROMPT = (
    "Describe the bug: what you were doing, what you expected, and what happened "
    "instead. Steps to make it happen again help most."
)


class BugReportDialog(QtWidgets.QDialog):
    """A description box and Save report / Cancel.

    Attributes:
        saved_path: The report written by Save report, or None (cancelled or failed).
    """

    def __init__(
        self,
        parent: QtWidgets.QWidget | None,
        folder: Path,
        log_lines: Callable[[], Sequence[str]],
        context: Mapping[str, str],
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Report a bug")
        self.setMinimumSize(520, 360)
        self._folder = folder
        self._log_lines = log_lines
        self._context = dict(context)
        self.saved_path: Path | None = None
        layout = QtWidgets.QVBoxLayout(self)
        prompt = QtWidgets.QLabel(PROMPT, self)
        prompt.setWordWrap(True)
        prompt.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        layout.addWidget(prompt)
        self.description = QtWidgets.QPlainTextEdit(self)
        self.description.setPlaceholderText("What went wrong?")
        self.description.setAccessibleName("Bug description")
        layout.addWidget(self.description, 1)
        note = QtWidgets.QLabel(
            f"Saved with the recent debug log ({len(log_lines())} lines) and app details "
            f"in:\n{folder}\nNothing is sent anywhere.",
            self,
        )
        note.setWordWrap(True)
        note.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        note.setObjectName("Caption")
        layout.addWidget(note)
        buttons = QtWidgets.QDialogButtonBox(self)
        self.save_button = buttons.addButton(
            "Save report", QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole
        )
        buttons.addButton(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.description.setFocus()

    def accept(self) -> None:
        """Write the report; on failure say why and stay open."""
        try:
            self.saved_path = write_bug_report(
                self._folder, self.description.toPlainText(), self._log_lines(), self._context
            )
        except OSError as exc:
            QtWidgets.QMessageBox.warning(
                self, "Report a bug", f"The report couldn't be saved: {exc}"
            )
            return
        super().accept()


def open_folder(folder: Path) -> bool:
    """Show ``folder`` in the system file browser; False if that failed."""
    return QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(folder)))
