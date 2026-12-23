"""The Report bug window (owner request, 2026-12-06).

Context:
    Asks for a description of the bug, then saves it with the most recent debug
    log lines and some context (GPU, machine, project) as a dated text file in the
    per-user ``bug reporting`` folder (``anticline.core.debuglog``). Save report
    sends nothing anywhere. "Save and open GitHub issue" also saves, then shows a
    preview (``ui.issue_preview``) of a redacted GitHub issue that the user can open
    in their browser (ADR-0022).
"""

from __future__ import annotations

import platform
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

from anticline import __version__
from anticline.core.debuglog import write_bug_report
from anticline.issue_report import BugReport, RedactionRules, machine_rules
from anticline.ui.issue_preview import ISSUE_TARGET, IssuePreviewDialog, qt_open_url

__all__ = ["ISSUE_TARGET", "PROMPT", "BugReportDialog", "open_folder"]

PROMPT = (
    "Describe the bug: what you were doing, what you expected, and what happened "
    "instead. Steps to make it happen again help most."
)


class BugReportDialog(QtWidgets.QDialog):
    """A description box and Save report / Save and open GitHub issue / Cancel.

    Attributes:
        saved_path: The report written by Save report, or None (cancelled or failed).
        issue_button: "Save and open GitHub issue…": saves, then opens the preview.
        issue_opened: True once the user opened the GitHub page from the preview.
    """

    def __init__(
        self,
        parent: QtWidgets.QWidget | None,
        folder: Path,
        log_lines: Callable[[], Sequence[str]],
        context: Mapping[str, str],
        *,
        rules: RedactionRules | None = None,
        opener: Callable[[str], bool] = qt_open_url,
    ) -> None:
        """Build the window.

        Args:
            parent: Parent widget.
            folder: Where Save report writes.
            log_lines: Returns the recent log lines, oldest first.
            context: App details (GPU, machine, project...).
            rules: What to redact from a GitHub issue; defaults to this computer's
                home folder, user and host name (``machine_rules``). The window adds
                the open project's file name.
            opener: Opens a URL in the browser; tests pass a fake.
        """
        super().__init__(parent)
        self.setWindowTitle("Report a bug")
        self.setMinimumSize(520, 360)
        self._folder = folder
        self._log_lines = log_lines
        self._context = dict(context)
        self._rules = rules
        self._opener = opener
        self.saved_path: Path | None = None
        self.issue_opened = False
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
            f"in:\n{folder}\nNothing is sent anywhere unless you choose to open a GitHub issue.",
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
        self.issue_button = buttons.addButton(
            "Save and open GitHub issue…", QtWidgets.QDialogButtonBox.ButtonRole.ActionRole
        )
        self.issue_button.clicked.connect(self.save_and_open_issue)
        buttons.addButton(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.description.setFocus()

    def accept(self) -> None:
        """Write the report; on failure say why and stay open."""
        if self._save():
            super().accept()

    def _save(self) -> bool:
        """Write the report file; on failure warn and return False."""
        try:
            self.saved_path = write_bug_report(
                self._folder, self.description.toPlainText(), self._log_lines(), self._context
            )
        except OSError as exc:
            QtWidgets.QMessageBox.warning(
                self, "Report a bug", f"The report couldn't be saved: {exc}"
            )
            return False
        return True

    def save_and_open_issue(self) -> None:
        """Save the report exactly as Save report does, then preview a GitHub issue.

        Context:
            ADR-0022. The preview window shows the redacted issue and opens the
            user's browser only when they press its "Open in browser". Whatever they
            choose there, the local report stays saved and this window closes.
        """
        if not self._save():
            return  # the save failed: stay open
        preview = IssuePreviewDialog(
            self,
            self._issue_report(),
            self._rules if self._rules is not None else machine_rules(),
            opener=self._opener,
        )
        preview.exec()
        self.issue_opened = preview.opened
        super().accept()

    def _issue_report(self) -> BugReport:
        """The raw (not yet redacted) report: description, app details and recent log."""
        facts = {
            "Anticline": __version__,
            "System": platform.platform(),
            "Python": sys.version.split()[0],
            **self._context,
        }
        return BugReport(
            title="",
            description=self.description.toPlainText().strip(),
            environment=tuple(facts.items()),
            log_lines=tuple(self._log_lines()),
        )


def open_folder(folder: Path) -> bool:
    """Show ``folder`` in the system file browser; False if that failed."""
    return QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(folder)))
