"""Tests for "Save and open GitHub issue" and its preview window (ADR-0022)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6 import QtWidgets
from pytestqt.qtbot import QtBot

from anticline.issue_report import BugReport, RedactionRules, is_issue_url
from anticline.ui import bug_report
from anticline.ui.bug_report import BugReportDialog
from anticline.ui.issue_preview import ISSUE_TARGET, IssuePreviewDialog

pytestmark = pytest.mark.gui

RULES = RedactionRules(literals=(("gift.apr", "<project>"),))
LOG = ("12:00 start", "12:01 printer at 169.254.144.12", "12:02 error")


def _report(description: str = "It broke\nsecond line") -> BugReport:
    return BugReport("", description, (("GPU", "g"), ("Project", "gift.apr")), LOG)


class _Opener:
    """Records the URLs it was asked to open; never starts a browser."""

    def __init__(self, result: bool = True) -> None:
        self.urls: list[str] = []
        self.result = result

    def __call__(self, url: str) -> bool:
        self.urls.append(url)
        return self.result


def _preview(qtbot: QtBot, opener: _Opener, report: BugReport | None = None) -> IssuePreviewDialog:
    dlg = IssuePreviewDialog(None, report or _report(), RULES, opener=opener)
    qtbot.addWidget(dlg)
    return dlg


def test_target_is_the_project_repository() -> None:
    assert (ISSUE_TARGET.owner, ISSUE_TARGET.repo) == ("avidavidavidavid", "anticline")


def test_title_prefilled_from_first_line(qtbot: QtBot) -> None:
    dlg = _preview(qtbot, _Opener())
    assert dlg.title_edit.text() == "It broke"
    assert dlg.description.toPlainText() == "It broke\nsecond line"
    assert dlg.include_log.isChecked()


def test_preview_is_redacted_and_shows_the_log(qtbot: QtBot) -> None:
    dlg = _preview(qtbot, _Opener())
    text = dlg.preview.toPlainText()
    assert dlg.preview.isReadOnly()
    assert "<project>" in text
    assert "gift.apr" not in text
    assert "169.254.144.12" not in text
    assert "<ip>" in text
    assert "12:02 error" in text


def test_preview_updates_on_edit_and_log_toggle(qtbot: QtBot) -> None:
    dlg = _preview(qtbot, _Opener())
    dlg.description.setPlainText("password=hunter2")
    qtbot.waitUntil(lambda: "<redacted>" in dlg.preview.toPlainText(), timeout=2000)
    assert "hunter2" not in dlg.preview.toPlainText()
    dlg.include_log.setChecked(False)
    qtbot.waitUntil(lambda: "12:02 error" not in dlg.preview.toPlainText(), timeout=2000)
    dlg.title_edit.setText("My title")
    qtbot.waitUntil(lambda: "My title" in dlg.preview.toPlainText(), timeout=2000)


def test_preview_waits_for_a_pause_in_typing(qtbot: QtBot) -> None:
    dlg = _preview(qtbot, _Opener())
    before = dlg.preview.toPlainText()
    dlg.title_edit.setText("typed quickly")
    assert dlg.preview.toPlainText() == before  # not redrawn per keystroke
    dlg.refresh_now()
    assert "typed quickly" in dlg.preview.toPlainText()


def test_open_uses_the_current_text_even_before_the_redraw(qtbot: QtBot) -> None:
    opener = _Opener()
    dlg = _preview(qtbot, opener)
    dlg.title_edit.setText("fresh title")
    dlg.open_button.click()
    assert "fresh%20title" in opener.urls[0]


def test_open_in_browser_uses_the_opener(qtbot: QtBot) -> None:
    opener = _Opener()
    dlg = _preview(qtbot, opener)
    dlg.open_button.click()
    assert len(opener.urls) == 1
    assert is_issue_url(opener.urls[0])
    assert dlg.opened
    assert dlg.result() == QtWidgets.QDialog.DialogCode.Accepted


def test_cancel_opens_nothing(qtbot: QtBot) -> None:
    opener = _Opener()
    dlg = _preview(qtbot, opener)
    dlg.reject()
    assert opener.urls == []
    assert not dlg.opened


def test_failed_open_warns_and_stays_open(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    warnings: list[str] = []
    monkeypatch.setattr(
        QtWidgets.QMessageBox, "warning", lambda *args, **_k: warnings.append(str(args[2]))
    )
    dlg = _preview(qtbot, _Opener(result=False))
    dlg.show()
    dlg.open_button.click()
    assert len(warnings) == 1
    assert "browser" in warnings[0]
    assert not dlg.opened
    assert dlg.isVisible()


def test_long_log_shows_the_too_long_note(qtbot: QtBot) -> None:
    long_log = tuple(f"line {i} " + "x" * 300 for i in range(40))
    report = BugReport("", "d", (), long_log)
    dlg = _preview(qtbot, _Opener(), report)
    assert dlg.warning.text() != ""
    dlg.include_log.setChecked(False)
    dlg.refresh_now()
    assert dlg.warning.text() == ""


def _bug_dialog(qtbot: QtBot, folder: Path, opener: _Opener) -> BugReportDialog:
    dlg = BugReportDialog(
        None, folder, lambda: ["log a", "log b"], {"GPU": "g"}, rules=RULES, opener=opener
    )
    qtbot.addWidget(dlg)
    return dlg


def test_issue_button_saves_then_opens_the_preview(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown: list[IssuePreviewDialog] = []

    def fake_exec(self: IssuePreviewDialog) -> int:
        shown.append(self)
        return 0

    monkeypatch.setattr(IssuePreviewDialog, "exec", fake_exec)
    dlg = _bug_dialog(qtbot, tmp_path / "reports", _Opener())
    assert dlg.issue_button.text() == "Save and open GitHub issue…"
    dlg.description.setPlainText("it crashed")
    dlg.issue_button.click()
    assert dlg.saved_path is not None
    assert "it crashed" in dlg.saved_path.read_text(encoding="utf-8")
    assert len(shown) == 1
    assert "it crashed" in shown[0].description.toPlainText()
    assert "log b" in shown[0].preview.toPlainText()
    assert dlg.result() == QtWidgets.QDialog.DialogCode.Accepted


def test_issue_button_opens_browser_through_the_injected_opener(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opener = _Opener()

    def fake_exec(self: IssuePreviewDialog) -> int:
        self.open_button.click()
        return 1

    monkeypatch.setattr(IssuePreviewDialog, "exec", fake_exec)
    dlg = _bug_dialog(qtbot, tmp_path / "reports", opener)
    dlg.description.setPlainText("it crashed")
    dlg.issue_button.click()
    assert dlg.issue_opened
    assert len(opener.urls) == 1
    assert opener.urls[0].startswith("https://github.com/avidavidavidavid/anticline/issues/new?")


def test_issue_button_with_unwritable_folder_warns_and_opens_nothing(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x")
    warnings: list[str] = []
    monkeypatch.setattr(
        QtWidgets.QMessageBox, "warning", lambda *args, **_k: warnings.append(str(args[2]))
    )
    monkeypatch.setattr(
        IssuePreviewDialog, "exec", lambda self: pytest.fail("preview must not open")
    )
    dlg = _bug_dialog(qtbot, blocker / "reports", _Opener())
    dlg.show()
    dlg.issue_button.click()
    assert len(warnings) == 1
    assert dlg.saved_path is None
    assert dlg.isVisible()


def test_save_report_button_still_sends_nothing(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opener = _Opener()
    monkeypatch.setattr(
        IssuePreviewDialog, "exec", lambda self: pytest.fail("preview must not open")
    )
    dlg = _bug_dialog(qtbot, tmp_path / "reports", opener)
    dlg.description.setPlainText("plain save")
    dlg.save_button.click()
    assert dlg.saved_path is not None
    assert opener.urls == []


def test_bug_report_module_exposes_the_target() -> None:
    assert bug_report.ISSUE_TARGET is ISSUE_TARGET
