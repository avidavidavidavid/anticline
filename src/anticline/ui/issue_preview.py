"""The preview window for "Save and open GitHub issue" (ADR-0022).

Context:
    Shows exactly what will go into the new GitHub issue (redacted and sanitized by
    ``anticline.issue_report``) and lets the user edit the title and description or
    leave the log out. Nothing is sent from here: "Open in browser" hands a
    pre-filled github.com page to the user's browser, and the user presses Submit
    there. The program holds no GitHub token and makes no network request.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6 import QtCore, QtGui, QtWidgets

from anticline.issue_report import (
    BugReport,
    IssueDraft,
    IssueTarget,
    RedactionRules,
    build_draft,
    issue_url,
    open_issue,
)

# Where issues go. A constant, never user input, so the browser can only be sent here.
ISSUE_TARGET = IssueTarget("avidavidavidavid", "anticline")

NOTE = "Opens github.com in your browser. Nothing is sent until you press Submit there."
# Redaction costs a little on a long text, so the preview waits for a pause in typing.
REFRESH_DELAY_MS = 250
_LONG_URL_NOTE = (
    "The address is too long for GitHub, so the oldest log lines (or the end of the "
    "text) are left out of the page that opens."
)


def qt_open_url(url: str) -> bool:
    """Open ``url`` in the user's default browser through Qt; False if that failed."""
    return QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))


class IssuePreviewDialog(QtWidgets.QDialog):
    """Edit the title and description, see the issue as it will be filed, open GitHub.

    Attributes:
        title_edit: The issue title (prefilled from the first line of the description).
        description: The editable description.
        include_log: "Include the recent log (redacted)", on by default.
        preview: Read-only pane with ``IssueDraft.preview()``.
        open_button: "Open in browser".
        opened: True once the browser was opened.
    """

    def __init__(
        self,
        parent: QtWidgets.QWidget | None,
        report: BugReport,
        rules: RedactionRules,
        *,
        target: IssueTarget = ISSUE_TARGET,
        opener: Callable[[str], bool] = qt_open_url,
    ) -> None:
        """Build the window.

        Args:
            parent: Parent widget.
            report: The raw report (description, app details and log, before redaction).
            rules: What to redact (``machine_rules`` plus the project name).
            target: Repository and issue form.
            opener: Opens a URL; tests pass a fake so no real browser starts.
        """
        super().__init__(parent)
        self.setWindowTitle("Open a GitHub issue")
        self.setMinimumSize(640, 560)
        self._report = report
        self._rules = rules
        self._target = target
        self._opener = opener
        self.opened = False
        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(REFRESH_DELAY_MS)
        self._timer.timeout.connect(self.refresh_now)

        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(self._caption("Title"))
        self.title_edit = QtWidgets.QLineEdit(self)
        self.title_edit.setAccessibleName("Issue title")
        self.title_edit.setText(report.title or _first_line(report.description))
        layout.addWidget(self.title_edit)
        layout.addWidget(self._caption("Description"))
        self.description = QtWidgets.QPlainTextEdit(self)
        self.description.setAccessibleName("Issue description")
        self.description.setPlainText(report.description)
        self.description.setMaximumHeight(140)
        layout.addWidget(self.description)
        self.include_log = QtWidgets.QCheckBox("Include the recent log (redacted)", self)
        self.include_log.setChecked(True)
        layout.addWidget(self.include_log)
        layout.addWidget(self._caption("This is what will be put into the issue"))
        self.preview = QtWidgets.QPlainTextEdit(self)  # plain text, never rich
        self.preview.setReadOnly(True)
        self.preview.setAccessibleName("Issue preview")
        layout.addWidget(self.preview, 1)
        self.warning = self._caption("")
        self.warning.setWordWrap(True)
        layout.addWidget(self.warning)
        layout.addWidget(self._caption(NOTE))
        buttons = QtWidgets.QDialogButtonBox(self)
        self.open_button = buttons.addButton(
            "Open in browser", QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole
        )
        buttons.addButton(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.title_edit.textChanged.connect(self._schedule_refresh)
        self.description.textChanged.connect(self._schedule_refresh)
        self.include_log.toggled.connect(self._schedule_refresh)
        self.refresh_now()

    def _caption(self, text: str) -> QtWidgets.QLabel:
        """A plain-text, wrapped caption label."""
        label = QtWidgets.QLabel(text, self)
        label.setWordWrap(True)
        label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        label.setObjectName("Caption")
        return label

    def draft(self) -> IssueDraft:
        """The issue as it currently stands in the window (redacted and sanitized)."""
        report = BugReport(
            title=self.title_edit.text(),
            description=self.description.toPlainText(),
            environment=self._report.environment,
            log_lines=self._report.log_lines,
        )
        return build_draft(report, self._rules, include_log=self.include_log.isChecked())

    def url(self) -> str:
        """The github.com address that "Open in browser" opens."""
        return issue_url(self._target, self.draft())

    def _schedule_refresh(self) -> None:
        """Redraw the preview after a short pause (each edit restarts the wait)."""
        self._timer.start()

    def refresh_now(self) -> None:
        """Redraw the preview and the "too long" note immediately."""
        self._timer.stop()
        draft = self.draft()
        self.preview.setPlainText(draft.preview())
        full = issue_url(self._target, draft, max_chars=1_000_000)
        self.warning.setText(_LONG_URL_NOTE if full != issue_url(self._target, draft) else "")

    def accept(self) -> None:
        """Open the browser; on failure say so and stay open."""
        try:
            ok = open_issue(self.url(), opener=self._opener)
        except ValueError as exc:  # can't happen with ISSUE_TARGET; never open anyway
            QtWidgets.QMessageBox.warning(self, "Open a GitHub issue", str(exc))
            return
        if not ok:
            QtWidgets.QMessageBox.warning(
                self,
                "Open a GitHub issue",
                "Your browser couldn't be opened. The report is still saved on this computer.",
            )
            return
        self.opened = True
        super().accept()


def _first_line(text: str) -> str:
    """The first non-blank line of ``text``, trimmed (the default issue title)."""
    for line in text.splitlines():
        if line.strip():
            return line.strip()[:100]
    return ""
