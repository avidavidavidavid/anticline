"""The Printers tab in the main window (ADR-0029): which printer, where the address goes.

The page's view is a fake, the browser a recorder, and the viewport has no GPU; nothing loads a
web page or contacts an address. Only documentation addresses (192.0.2.x and the like) are used.
"""

from __future__ import annotations

import logging
import zipfile
from pathlib import Path
from typing import Any, cast

import pytest
from PySide6 import QtCore, QtGui, QtWidgets
from pytestqt.qtbot import QtBot

from anticline.settings.prefs import load_prefs
from anticline.settings.presets import LayerKind
from anticline.settings.printer_address import PRINTER_ADDRESSES_KEY, printer_address
from anticline.ui import window as window_module
from anticline.ui.presets_ui import SettingsDialog
from anticline.ui.printer_page import ASK_TITLE, BAMBU_TITLE, AddressEdit
from anticline.ui.startup import load_startup
from anticline.ui.web_view import PageView

pytestmark = pytest.mark.gui

ADDRESS = "http://192.0.2.5:7125/"
OTHER = "http://198.51.100.7/"


class _FakeViewport:
    """A GPU-free viewport: every call is accepted and ignored."""

    def __init__(self, parent: QtWidgets.QWidget, *_args: Any) -> None:
        self.widget = QtWidgets.QWidget(parent)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *_a, **_k: None


class _FakeView(QtWidgets.QWidget):
    loaded = QtCore.Signal()
    failed = QtCore.Signal()
    left = QtCore.Signal(str)

    def __init__(self, url: str, parent: QtWidgets.QWidget) -> None:
        super().__init__(parent)
        self.url = url

    def load(self) -> None:
        pass


class _Pages:
    def __init__(self) -> None:
        self.views: list[_FakeView] = []
        self.opened: list[str] = []

    def open_page(self, url: str) -> bool:
        self.opened.append(url)
        return True

    def make(self, url: str, parent: QtWidgets.QWidget) -> PageView:
        view = _FakeView(url, parent)
        self.views.append(view)
        return cast(PageView, view)


@pytest.fixture
def pages() -> _Pages:
    return _Pages()


@pytest.fixture
def win(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pages: _Pages
) -> window_module.MainWindow:
    monkeypatch.setenv("ANTICLINE_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(window_module, "Viewport", _FakeViewport)
    w = window_module.MainWindow(load_startup(tmp_path, with_models=False), "test GPU")
    qtbot.addWidget(w)
    page = w.printer_page
    monkeypatch.setattr(page, "_make_view", pages.make)
    monkeypatch.setattr(page, "_ready", lambda: True)
    monkeypatch.setattr(page, "_open_page", pages.open_page)
    return w


def _use(win: window_module.MainWindow, machine_id: str) -> None:
    win.machine_combo.setCurrentIndex(win.machine_combo.findData(machine_id))


def _stored(win: window_module.MainWindow, machine_id: str) -> str:
    prefs, warnings = load_prefs(win._startup.user_dir)
    assert warnings == ()
    return printer_address(prefs, machine_id)


# ------------------------------------------------------------- the tab and the printer
def test_the_start_up_printer_is_the_a1_mini_and_has_no_page_of_its_own(
    win: window_module.MainWindow,
) -> None:
    assert win._machine_id == "a1_mini"
    printer = win._page_printer()
    assert (printer.id, printer.has_page, printer.address) == ("a1_mini", False, "")


def test_the_klipper_printer_has_a_page(win: window_module.MainWindow) -> None:
    _use(win, "qidi_plus4")
    printer = win._page_printer()
    assert (printer.id, printer.has_page) == ("qidi_plus4", True)


def test_choosing_the_printers_tab_opens_the_page_for_the_current_printer(
    win: window_module.MainWindow, pages: _Pages
) -> None:
    assert win.printer_page.view is None
    win.show_workspace("Printers")
    assert win.pages.currentWidget() is win.printer_page
    assert win.printer_page.card_title.text() == BAMBU_TITLE
    assert pages.views == []


def test_nothing_is_made_before_the_tab_is_opened_even_with_an_address(
    win: window_module.MainWindow, pages: _Pages
) -> None:
    _use(win, "qidi_plus4")
    win._save_printer_address("qidi_plus4", ADDRESS)
    assert pages.views == []
    win.show_workspace("Printers")
    assert [v.url for v in pages.views] == [ADDRESS]


def test_changing_the_printer_changes_the_page(
    win: window_module.MainWindow, pages: _Pages
) -> None:
    _use(win, "qidi_plus4")
    win._save_printer_address("qidi_plus4", ADDRESS)
    win.show_workspace("Printers")
    assert [v.url for v in pages.views] == [ADDRESS]
    _use(win, "a1_mini")
    assert win.printer_page.view is None
    assert win.printer_page.card_title.text() == BAMBU_TITLE
    _use(win, "qidi_plus4")
    assert [v.url for v in pages.views] == [ADDRESS, ADDRESS]  # the tab is open: loaded again


def test_each_printer_has_its_own_address(win: window_module.MainWindow, pages: _Pages) -> None:
    win._save_printer_address("qidi_plus4", ADDRESS)
    win._save_printer_address("a1_mini", OTHER)
    assert _stored(win, "qidi_plus4") == ADDRESS
    assert _stored(win, "a1_mini") == OTHER
    win.show_workspace("Printers")
    assert [v.url for v in pages.views] == [OTHER]  # the a1 mini is current


def test_leaving_the_tab_keeps_the_page_for_a_while(
    win: window_module.MainWindow, pages: _Pages
) -> None:
    _use(win, "qidi_plus4")
    win._save_printer_address("qidi_plus4", ADDRESS)
    win.show_workspace("Printers")
    win.show_workspace("Prepare")
    assert win.printer_page.view is not None
    assert win.printer_page._unused.isActive()
    win.show_workspace("Printers")
    assert len(pages.views) == 1


def test_saving_an_address_while_the_tab_is_open_shows_that_page(
    win: window_module.MainWindow, pages: _Pages
) -> None:
    _use(win, "qidi_plus4")
    win.show_workspace("Printers")
    assert win.printer_page.card_title.text() == ASK_TITLE
    win._save_printer_address("qidi_plus4", ADDRESS)
    assert [v.url for v in pages.views] == [ADDRESS]


def test_typing_in_the_tab_is_saved(win: window_module.MainWindow, pages: _Pages) -> None:
    _use(win, "qidi_plus4")
    win.show_workspace("Printers")
    win.printer_page.address_edit.field.setText("192.0.2.9:7125")
    win.printer_page.show_button.click()
    assert _stored(win, "qidi_plus4") == "http://192.0.2.9:7125/"
    assert [v.url for v in pages.views] == ["http://192.0.2.9:7125/"]


def test_an_empty_address_takes_it_out(win: window_module.MainWindow) -> None:
    win._save_printer_address("qidi_plus4", ADDRESS)
    win._save_printer_address("qidi_plus4", "")
    assert _stored(win, "qidi_plus4") == ""


# ----------------------------------------------- the address goes to prefs.json only
def _files_containing(folder: Path, text: str) -> list[str]:
    hits = []
    for path in folder.rglob("*"):
        if path.is_file():
            try:
                data = path.read_bytes()
            except OSError:
                continue
            if text.encode() in data:
                hits.append(path.name)
    return hits


def test_the_address_is_in_prefs_json_and_in_no_other_file(
    win: window_module.MainWindow, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    marker = "192.0.2.77"
    with caplog.at_level(logging.DEBUG):
        _use(win, "qidi_plus4")
        win._save_printer_address("qidi_plus4", f"{marker}:7125")
        win.show_workspace("Printers")
        win.show_workspace("Prepare")
        project = tmp_path / "job.anticline"
        assert win._write_project(project)
    assert _files_containing(tmp_path, marker) == ["prefs.json"]
    with zipfile.ZipFile(project) as archive:
        assert all(marker.encode() not in archive.read(name) for name in archive.namelist())
    assert marker not in caplog.text
    assert all(marker not in record.getMessage() for record in caplog.records)
    assert PRINTER_ADDRESSES_KEY in (tmp_path / "prefs.json").read_text(encoding="utf-8")


def test_the_address_is_not_in_the_projects_settings_or_the_bug_report_context(
    win: window_module.MainWindow,
) -> None:
    win._save_printer_address("a1_mini", ADDRESS)
    assert "192.0.2.5" not in str(win._settings_doc())
    assert "192.0.2.5" not in repr(win._bug_context())
    assert "192.0.2.5" not in repr(win._project_to_save())


def test_a_saved_printer_preset_does_not_hold_the_address(
    win: window_module.MainWindow, tmp_path: Path
) -> None:
    win._save_printer_address("a1_mini", ADDRESS)
    for folder in ("presets", "printers"):
        assert (
            not (tmp_path / folder).exists()
            or _files_containing(tmp_path / folder, "192.0.2.5") == []
        )
    assert _files_containing(tmp_path, "192.0.2.5") == ["prefs.json"]


# --------------------------------------------------------- the settings dialogs
def _run_dialog(monkeypatch: pytest.MonkeyPatch, check: Any) -> None:
    def fake_exec(self: SettingsDialog) -> int:
        check(self)
        return 0

    monkeypatch.setattr(SettingsDialog, "exec", fake_exec)


def test_the_printer_dialog_has_the_address_field(
    win: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use(win, "qidi_plus4")
    win._save_printer_address("qidi_plus4", ADDRESS)
    seen: list[str] = []

    def check(dialog: SettingsDialog) -> None:
        (edit,) = dialog.findChildren(AddressEdit)
        seen.append(edit.field.text())

    _run_dialog(monkeypatch, check)
    win.edit_presets(LayerKind.MACHINE)
    assert seen == [ADDRESS]


def test_the_filament_dialog_has_no_address_field(
    win: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    counts: list[int] = []
    _run_dialog(monkeypatch, lambda d: counts.append(len(d.findChildren(AddressEdit))))
    win.edit_presets(LayerKind.FILAMENT)
    assert counts == [0]


def test_the_printer_dialog_refuses_to_close_on_an_invalid_address_and_escape_closes(
    win: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use(win, "qidi_plus4")
    outcome: dict[str, Any] = {}

    def check(dialog: SettingsDialog) -> None:
        (edit,) = dialog.findChildren(AddressEdit)
        edit.field.setText("ftp://192.0.2.5")
        dialog.accept()  # the Close button
        outcome["after_close"] = dialog.result()
        outcome["problem"] = edit.problem.text()
        outcome["shown"] = not edit.problem.isHidden()
        dialog.reject()  # Esc
        outcome["after_escape"] = dialog.result()

    _run_dialog(monkeypatch, check)
    win.edit_presets(LayerKind.MACHINE)
    assert outcome["after_close"] == QtWidgets.QDialog.DialogCode.Rejected
    assert outcome["problem"] != ""
    assert outcome["shown"]
    assert outcome["after_escape"] == QtWidgets.QDialog.DialogCode.Rejected
    assert _stored(win, "qidi_plus4") == ""  # nothing was saved


def test_escape_key_closes_the_dialog_even_with_a_bad_address(
    win: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch, qtbot: QtBot
) -> None:
    _use(win, "qidi_plus4")
    results: list[int] = []

    def check(dialog: SettingsDialog) -> None:
        (edit,) = dialog.findChildren(AddressEdit)
        edit.field.setText("not an address")
        event = QtGui.QKeyEvent(
            QtCore.QEvent.Type.KeyPress,
            QtCore.Qt.Key.Key_Escape,
            QtCore.Qt.KeyboardModifier.NoModifier,
        )
        QtWidgets.QApplication.sendEvent(dialog, event)
        results.append(dialog.result())

    _run_dialog(monkeypatch, check)
    win.edit_presets(LayerKind.MACHINE)
    assert results == [QtWidgets.QDialog.DialogCode.Rejected.value]


def test_the_printer_dialog_closes_on_a_valid_address_and_saves_it(
    win: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch, pages: _Pages
) -> None:
    _use(win, "qidi_plus4")
    results: list[Any] = []

    def check(dialog: SettingsDialog) -> None:
        (edit,) = dialog.findChildren(AddressEdit)
        edit.field.setText("192.0.2.31")
        dialog.accept()
        results.append(dialog.result())

    _run_dialog(monkeypatch, check)
    win.edit_presets(LayerKind.MACHINE)
    assert results == [QtWidgets.QDialog.DialogCode.Accepted]
    assert _stored(win, "qidi_plus4") == "http://192.0.2.31/"
    assert win.printer_page._printer.address == "http://192.0.2.31/"


def test_an_empty_field_in_the_dialog_closes_it_and_removes_the_address(
    win: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use(win, "qidi_plus4")
    win._save_printer_address("qidi_plus4", ADDRESS)
    results: list[Any] = []

    def check(dialog: SettingsDialog) -> None:
        (edit,) = dialog.findChildren(AddressEdit)
        edit.field.setText("")
        dialog.accept()
        results.append(dialog.result())

    _run_dialog(monkeypatch, check)
    win.edit_presets(LayerKind.MACHINE)
    assert results == [QtWidgets.QDialog.DialogCode.Accepted]
    assert _stored(win, "qidi_plus4") == ""


def test_the_bambu_dialog_says_the_page_is_optional(
    win: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    texts: list[str] = []

    def check(dialog: SettingsDialog) -> None:
        texts.extend(label.text() for label in dialog.findChildren(QtWidgets.QLabel))

    _run_dialog(monkeypatch, check)
    win.edit_presets(LayerKind.MACHINE)
    assert any("Bambu" in text for text in texts)


# ------------------------------------------------------------------------- closing
def test_closing_the_window_closes_the_page(win: window_module.MainWindow, pages: _Pages) -> None:
    _use(win, "qidi_plus4")
    win._save_printer_address("qidi_plus4", ADDRESS)
    win.show_workspace("Printers")
    assert win.printer_page.view is not None
    win.close()
    assert win.printer_page.view is None
