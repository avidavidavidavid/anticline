"""The Printers tab (ADR-0029): cards, address entry, and the life of the page's view.

The page's view is a fake widget that only has the signals and a ``load``; no web page is
ever made or loaded, and the browser is a recorder.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any, cast

import pytest
from PySide6 import QtCore, QtWidgets
from pytestqt.qtbot import QtBot

from anticline.ui import printer_page as page_module
from anticline.ui.printer_page import (
    ASK_TITLE,
    BAMBU_TITLE,
    CHANGE_TITLE,
    CONNECTING_TITLE,
    FAILED_TITLE,
    MAX_LINK_CHARS,
    MISSING_TITLE,
    UNUSED_AFTER_MS,
    WEBVIEW2_PAGE,
    AddressEdit,
    PagePrinter,
    PrinterPage,
    site_name,
)
from anticline.ui.web_view import PageView, web_data_dir

pytestmark = pytest.mark.gui

ADDRESS = "http://192.0.2.5:7125/"
OTHER = "http://198.51.100.7/"


class _FakeView(QtWidgets.QWidget):
    """Stands in for ``PageView``: its signals, and a ``load`` that only counts."""

    loaded = QtCore.Signal()
    failed = QtCore.Signal()
    left = QtCore.Signal(str)

    def __init__(self, url: str, parent: QtWidgets.QWidget) -> None:
        super().__init__(parent)
        self.url = url
        self.loads = 0
        self.seen_at_load: list[bool] = []

    def load(self) -> None:
        self.loads += 1
        self.seen_at_load.append(self.isVisible())


class _Rig:
    """The page with a fake view maker, a recorder for the browser, and a switch for WebView2."""

    def __init__(self, qtbot: QtBot) -> None:
        self.views: list[_FakeView] = []
        self.opened: list[str] = []
        self.ready = True
        self.browser_works = True
        self.addresses: list[tuple[str, str]] = []
        self.page = PrinterPage(self._open_page, make_view=self._make, ready=lambda: self.ready)
        qtbot.addWidget(self.page)
        self.page.address_changed.connect(lambda i, a: self.addresses.append((i, a)))

    def _open_page(self, url: str) -> bool:
        self.opened.append(url)
        return self.browser_works

    def _make(self, url: str, parent: QtWidgets.QWidget) -> PageView:
        view = _FakeView(url, parent)
        self.views.append(view)
        return cast(PageView, view)

    def follow_typing(self) -> None:
        """Act like the window: an address that was typed becomes the printer's."""

        def changed(machine_id: str, url: str) -> None:
            self.page.set_printer(dataclasses.replace(self.page._printer, address=url))

        self.page.address_changed.connect(changed)

    @property
    def view(self) -> _FakeView:
        assert self.page.view is not None
        return cast(_FakeView, self.page.view)


def _printer(
    address: str = ADDRESS, has_page: bool = True, machine_id: str = "qidi_plus4"
) -> PagePrinter:
    return PagePrinter(machine_id, f"Printer {machine_id}", has_page, address)


@pytest.fixture
def rig(qtbot: QtBot) -> _Rig:
    return _Rig(qtbot)


def _same(a: object, b: object) -> bool:
    return a is b


def _shown(widget: QtWidgets.QWidget) -> bool:
    return not widget.isHidden()


# -------------------------------------------------------------- what the card says
def test_nothing_is_made_or_loaded_before_the_tab_is_opened(rig: _Rig) -> None:
    rig.page.set_printer(_printer())
    assert rig.views == []
    assert rig.page.view is None
    assert rig.page.card_title.text() == ASK_TITLE  # the card it starts with


def test_a_klipper_printer_without_an_address_asks_for_one(rig: _Rig) -> None:
    rig.page.set_printer(_printer(address=""))
    rig.page.open()
    assert rig.page.card_title.text() == ASK_TITLE
    assert _shown(rig.page.address_edit)
    assert _shown(rig.page.show_button)
    assert rig.views == []


def test_a_printer_without_a_page_of_its_own_gets_the_bambu_card(rig: _Rig) -> None:
    rig.page.set_printer(_printer(address="", has_page=False, machine_id="a1_mini"))
    rig.page.open()
    assert rig.page.card_title.text() == BAMBU_TITLE
    assert "Bambu" in rig.page.card_text.text()
    assert _shown(rig.page.address_edit)  # an address can still be given
    assert rig.views == []


def test_with_an_address_one_view_is_made_for_exactly_it_and_loaded(rig: _Rig) -> None:
    rig.page.set_printer(_printer())
    rig.page.open()
    assert [v.url for v in rig.views] == [ADDRESS]
    assert rig.view.loads == 1
    assert rig.page.card_title.text() == CONNECTING_TITLE
    assert rig.page.card_text.text() == ADDRESS
    assert not _shown(rig.page.show_button)
    assert not _shown(rig.page.address_edit)


def test_the_card_stays_until_the_page_is_loaded_then_the_view_shows(rig: _Rig) -> None:
    rig.page.set_printer(_printer())
    rig.page.open()
    assert rig.page.stack.currentIndex() == 0
    rig.view.loaded.emit()
    assert rig.page.stack.currentWidget() is rig.view


def test_the_view_is_on_show_while_it_loads(rig: _Rig) -> None:
    """A page that starts hidden stays "hidden" for good, and Fluidd's camera stays off."""
    rig.page.show()
    rig.page.set_printer(_printer())
    rig.page.open()
    assert rig.view.seen_at_load == [True]
    assert rig.view.width() == rig.view.height() == 1  # the card is what people see
    assert rig.page.stack.currentIndex() == 0
    rig.view.loaded.emit()
    assert rig.view.isVisible()
    assert rig.view.size() == rig.page.stack.size()


def test_a_view_closed_while_it_loads_is_gone_at_once(rig: _Rig) -> None:
    rig.page.show()
    rig.page.set_printer(_printer())
    rig.page.open()
    view = rig.view
    rig.page.ask_for_address()
    assert not view.isVisible()
    assert rig.page.stack.currentIndex() == 0


def test_opening_the_tab_again_does_not_make_a_second_view(rig: _Rig) -> None:
    rig.page.set_printer(_printer())
    rig.page.open()
    rig.page.open()
    assert len(rig.views) == 1
    assert rig.view.loads == 1


def test_the_strip_names_the_printer_and_the_address_and_warns_about_http(rig: _Rig) -> None:
    rig.page.set_printer(_printer())
    rig.page.open()
    assert rig.page.name_label.text() == "Printer qidi_plus4"
    assert rig.page.address_label.text() == ADDRESS
    assert _shown(rig.page.open_label)
    assert all(
        _shown(b) for b in (rig.page.reload_button, rig.page.browser_button, rig.page.change_button)
    )


def test_not_encrypted_shows_for_http_only(rig: _Rig) -> None:
    rig.page.set_printer(_printer("https://printer.example/"))
    rig.page.open()
    assert not _shown(rig.page.open_label)


def test_the_strip_has_no_buttons_without_an_address(rig: _Rig) -> None:
    rig.page.set_printer(_printer(address=""))
    rig.page.open()
    assert not any(
        _shown(b) for b in (rig.page.reload_button, rig.page.browser_button, rig.page.change_button)
    )
    assert not _shown(rig.page.open_label)


# ------------------------------------------------------------------------- typing
def test_invalid_text_shows_the_reason_saves_nothing_and_makes_no_view(rig: _Rig) -> None:
    rig.page.set_printer(_printer(address=""))
    rig.page.open()
    rig.page.address_edit.field.setText("ftp://192.0.2.5")
    rig.page.show_button.click()
    assert _shown(rig.page.address_edit.problem)
    assert rig.page.address_edit.problem.text() != ""
    assert rig.addresses == []
    assert rig.views == []


def test_an_empty_field_is_a_mistake_on_the_card(rig: _Rig) -> None:
    rig.page.set_printer(_printer(address=""))
    rig.page.open()
    rig.page.show_button.click()
    assert _shown(rig.page.address_edit.problem)
    assert rig.addresses == []


def test_valid_text_emits_the_address_once_and_shows_the_page(rig: _Rig) -> None:
    rig.follow_typing()
    rig.page.set_printer(_printer(address=""))
    rig.page.open()
    rig.page.address_edit.field.setText(" 192.0.2.9:7125 ")
    rig.page.show_button.click()
    assert rig.addresses == [("qidi_plus4", "http://192.0.2.9:7125/")]
    assert [v.url for v in rig.views] == ["http://192.0.2.9:7125/"]
    assert not _shown(rig.page.address_edit.problem)


def test_enter_works_like_the_button(rig: _Rig) -> None:
    rig.follow_typing()
    rig.page.set_printer(_printer(address=""))
    rig.page.open()
    rig.page.address_edit.field.setText("192.0.2.9")
    rig.page.address_edit.field.returnPressed.emit()
    assert rig.addresses == [("qidi_plus4", "http://192.0.2.9/")]
    assert len(rig.views) == 1


def test_the_unchanged_address_is_tried_again(rig: _Rig) -> None:
    rig.page.set_printer(_printer())
    rig.page.open()
    rig.view.failed.emit()
    assert rig.page.card_title.text() == FAILED_TITLE
    rig.page.show_button.click()
    assert rig.addresses == []  # nothing new to remember
    assert len(rig.views) == 2
    assert rig.views[1].url == ADDRESS


def test_the_address_is_normalised_in_the_field(rig: _Rig) -> None:
    rig.follow_typing()
    rig.page.set_printer(_printer(address=""))
    rig.page.open()
    rig.page.address_edit.field.setText("HTTP://Printer.Local/#/x")
    rig.page.show_button.click()
    assert rig.page.address_edit.field.text() == "http://printer.local/"


# ----------------------------------------------------------------------- failures
def test_a_failed_page_is_closed_and_the_card_says_so_and_tries_again(rig: _Rig) -> None:
    rig.page.set_printer(_printer())
    rig.page.open()
    first = rig.view
    first.failed.emit()
    assert rig.page.view is None
    assert rig.page.card_title.text() == FAILED_TITLE
    assert rig.page.show_button.text() == "Try again"
    assert rig.page.stack.currentIndex() == 0
    rig.page.show_button.click()
    assert rig.view is not first
    assert rig.view.loads == 1


def test_reload_loads_the_same_view_again_and_after_a_failure_makes_a_new_one(rig: _Rig) -> None:
    rig.page.set_printer(_printer())
    rig.page.open()
    rig.view.loaded.emit()
    rig.page.reload_button.click()
    assert len(rig.views) == 1
    assert rig.view.loads == 2
    rig.view.failed.emit()
    rig.page.reload()
    assert len(rig.views) == 2


def test_without_webview2_the_card_names_it_and_no_view_is_made(rig: _Rig) -> None:
    rig.ready = False
    rig.page.set_printer(_printer())
    rig.page.open()
    assert rig.page.card_title.text() == MISSING_TITLE
    assert "WebView2" in rig.page.card_text.text()
    assert rig.views == []
    assert _shown(rig.page.get_button)
    assert not _shown(rig.page.show_button)


def test_the_webview2_button_opens_microsofts_page_and_nothing_else(rig: _Rig) -> None:
    rig.ready = False
    rig.page.set_printer(_printer())
    rig.page.open()
    rig.page.get_button.click()
    assert rig.opened == [WEBVIEW2_PAGE]
    assert WEBVIEW2_PAGE.startswith("https://developer.microsoft.com/")


def test_the_missing_runtime_does_not_hide_the_open_in_browser_button(rig: _Rig) -> None:
    rig.ready = False
    rig.page.set_printer(_printer())
    rig.page.open()
    rig.page.browser_button.click()
    assert rig.opened == [ADDRESS]


# ------------------------------------------------------------------------ left
def test_a_page_that_left_is_named_by_its_site_only_and_the_browser_gets_the_address(
    rig: _Rig,
) -> None:
    rig.page.set_printer(_printer())
    rig.page.open()
    where = "https://example.org/some/path?token=abc123#frag"
    rig.view.left.emit(where)
    text = rig.page.notice.text
    assert "example.org" in text
    for secret in ("token", "abc123", "some/path", "frag"):
        assert secret not in text
    assert _shown(rig.page.elsewhere_button)
    rig.page.elsewhere_button.click()
    assert rig.opened == [where]


def test_the_page_that_left_stays_the_printers(rig: _Rig) -> None:
    rig.page.set_printer(_printer())
    rig.page.open()
    rig.view.left.emit("https://example.org/")
    assert _same(rig.page.view, rig.view)
    assert rig.opened == []  # nothing opens by itself


@pytest.mark.parametrize("target", ["mailto:a@example.org", "steam://run/1", "tel:123"])
def test_another_program_has_no_button_and_nothing_is_opened(rig: _Rig, target: str) -> None:
    rig.page.set_printer(_printer())
    rig.page.open()
    rig.view.left.emit("https://example.org/")  # a button from before
    rig.view.left.emit(target)
    assert "isn't this printer" in rig.page.notice.text
    assert not _shown(rig.page.elsewhere_button)
    assert target not in rig.page.notice.text
    assert rig.opened == []


def test_a_very_long_site_name_is_cut(rig: _Rig) -> None:
    rig.page.set_printer(_printer())
    rig.page.open()
    rig.view.left.emit("https://" + "a" * 500 + ".example/")
    assert len(rig.page.notice.text) < 250


# --------------------------------------------------------------- set_printer, close
def test_another_printer_closes_the_view(rig: _Rig) -> None:
    rig.page.set_printer(_printer())
    rig.page.open()
    rig.page.set_printer(_printer(OTHER, machine_id="voron"))
    assert rig.page.view is not None  # the tab is open, so the new page is made
    assert len(rig.views) == 2
    assert rig.views[1].url == OTHER


def test_another_address_closes_the_view_and_loads_the_new_one(rig: _Rig) -> None:
    rig.page.set_printer(_printer())
    rig.page.open()
    old = rig.view
    rig.page.set_printer(_printer(OTHER))
    assert rig.view is not old
    assert rig.view.url == OTHER


def test_the_same_printer_again_does_not_close_the_view(rig: _Rig) -> None:
    rig.page.set_printer(_printer())
    rig.page.open()
    old = rig.view
    rig.page.set_printer(_printer())
    assert _same(rig.page.view, old)
    assert len(rig.views) == 1


def test_while_the_tab_is_not_open_nothing_is_loaded(rig: _Rig) -> None:
    rig.page.set_printer(_printer())
    rig.page.open()
    rig.page.leave()
    rig.page.set_printer(_printer(OTHER))
    assert rig.page.view is None
    assert len(rig.views) == 1
    rig.page.open()
    assert len(rig.views) == 2
    assert rig.view.url == OTHER


def test_a_closed_views_late_signals_change_nothing(rig: _Rig) -> None:
    rig.page.set_printer(_printer())
    rig.page.open()
    old = rig.view
    rig.page.set_printer(_printer(OTHER))
    title, current = rig.page.card_title.text(), rig.page.stack.currentIndex()
    old.failed.emit()
    old.loaded.emit()
    old.left.emit("https://example.org/")
    assert rig.page.card_title.text() == title
    assert rig.page.stack.currentIndex() == current
    assert rig.page.notice.text == ""
    assert rig.page.view is not None


def test_changing_the_printer_clears_the_notice(rig: _Rig) -> None:
    rig.page.set_printer(_printer())
    rig.page.open()
    rig.view.left.emit("https://example.org/")
    rig.page.set_printer(_printer(OTHER))
    assert rig.page.notice.text == ""


def test_closing_the_page_removes_the_view_from_the_tab(rig: _Rig) -> None:
    rig.page.set_printer(_printer())
    rig.page.open()
    rig.view.loaded.emit()
    rig.page.close_page()
    assert rig.page.view is None
    assert rig.page.stack.count() == 1
    assert rig.page.stack.currentIndex() == 0
    rig.page.close_page()  # twice is fine


# ----------------------------------------------------------------------- leave
def test_leaving_keeps_the_view_and_starts_the_timer(rig: _Rig) -> None:
    rig.page.set_printer(_printer())
    rig.page.open()
    view = rig.view
    rig.page.leave()
    assert _same(rig.page.view, view)
    assert rig.page._unused.isActive()
    assert rig.page._unused.interval() == UNUSED_AFTER_MS


def test_opening_again_stops_the_timer_and_makes_no_new_view(rig: _Rig) -> None:
    rig.page.set_printer(_printer())
    rig.page.open()
    view = rig.view
    rig.page.leave()
    rig.page.open()
    assert not rig.page._unused.isActive()
    assert _same(rig.page.view, view)
    assert len(rig.views) == 1


def test_when_the_timer_fires_the_view_is_closed(rig: _Rig) -> None:
    rig.page.set_printer(_printer())
    rig.page.open()
    rig.page.leave()
    rig.page._unused.timeout.emit()
    assert rig.page.view is None
    rig.page.open()
    assert len(rig.views) == 2  # the next visit loads again


def test_leaving_without_a_view_starts_no_timer(rig: _Rig) -> None:
    rig.page.set_printer(_printer(address=""))
    rig.page.open()
    rig.page.leave()
    assert not rig.page._unused.isActive()


def test_leaving_twice_does_not_restart_the_timer(rig: _Rig, qtbot: QtBot) -> None:
    rig.page.set_printer(_printer())
    rig.page.open()
    rig.page.leave()
    remaining = rig.page._unused.remainingTime()
    qtbot.wait(30)
    rig.page.leave()
    assert rig.page._unused.remainingTime() <= remaining


# ----------------------------------------------------------------- change address
def test_change_address_closes_the_page_and_shows_the_card(rig: _Rig) -> None:
    rig.page.set_printer(_printer())
    rig.page.open()
    rig.page.change_button.click()
    assert rig.page.view is None
    assert rig.page.card_title.text() == CHANGE_TITLE
    assert rig.page.address_edit.field.text() == ADDRESS
    assert _shown(rig.page.forget_button)


# ----------------------------------------------------- clear what the pages saved
def test_clearing_closes_the_page_and_marks_the_folder(
    rig: _Rig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTICLINE_HOME", str(tmp_path))
    web_data_dir().mkdir(parents=True)
    (web_data_dir() / "Cookies").write_text("x", encoding="ascii")

    def locked(self: Path, target: Any) -> Path:
        raise PermissionError("in use")

    monkeypatch.setattr(Path, "rename", locked)
    rig.page.set_printer(_printer())
    rig.page.open()
    rig.page.forget_button.click()
    assert rig.page.view is None
    assert (web_data_dir().parent / "forget").is_file()
    assert "deleted" in rig.page.notice.text
    assert not _shown(rig.page.elsewhere_button)


def test_clearing_with_nothing_saved_is_fine(
    rig: _Rig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTICLINE_HOME", str(tmp_path))
    rig.page._forget()
    assert not web_data_dir().exists()
    assert page_module.CLEAN_DELAY_MS > 0


# ------------------------------------------------------------------- AddressEdit
@pytest.fixture
def edit(qtbot: QtBot) -> tuple[AddressEdit, list[str]]:
    widget = AddressEdit(ADDRESS)
    qtbot.addWidget(widget)
    saved: list[str] = []
    widget.saved.connect(saved.append)
    return widget, saved


def test_commit_of_an_unchanged_address_is_true_and_silent(
    edit: tuple[AddressEdit, list[str]],
) -> None:
    widget, saved = edit
    assert widget.commit() is True
    assert widget.commit(required=True) is True
    assert saved == []


def test_commit_of_a_new_valid_address_emits_it_once(edit: tuple[AddressEdit, list[str]]) -> None:
    widget, saved = edit
    widget.field.setText("192.0.2.40")
    assert widget.commit() is True
    assert widget.commit() is True
    assert saved == ["http://192.0.2.40/"]
    assert widget.field.text() == "http://192.0.2.40/"


def test_commit_of_an_invalid_address_is_false_with_a_reason_and_no_signal(
    edit: tuple[AddressEdit, list[str]],
) -> None:
    widget, saved = edit
    widget.field.setText("http://192.0.2.5@evil.example/")
    assert widget.commit() is False
    assert widget.commit(required=True) is False
    assert saved == []
    assert widget.problem.text() != ""
    assert _shown(widget.problem)
    assert widget.field.text() == "http://192.0.2.5@evil.example/"  # left for the user to fix


def test_an_empty_field_without_required_removes_the_address(
    edit: tuple[AddressEdit, list[str]],
) -> None:
    widget, saved = edit
    widget.field.setText("   ")
    assert widget.commit() is True
    assert saved == [""]


def test_an_empty_field_that_was_empty_is_silent(qtbot: QtBot) -> None:
    widget = AddressEdit("")
    qtbot.addWidget(widget)
    saved: list[str] = []
    widget.saved.connect(saved.append)
    assert widget.commit() is True
    assert saved == []


def test_an_empty_field_with_required_is_refused_with_a_reason(
    edit: tuple[AddressEdit, list[str]],
) -> None:
    widget, saved = edit
    widget.field.setText("")
    assert widget.commit(required=True) is False
    assert saved == []
    assert widget.problem.text() != ""


def test_typing_clears_the_reason_and_set_address_drops_what_was_typed(
    edit: tuple[AddressEdit, list[str]],
) -> None:
    widget, _saved = edit
    widget.field.setText("ftp://x")
    widget.commit()
    assert _shown(widget.problem)
    widget.field.textEdited.emit("ftp://xy")
    assert not _shown(widget.problem)
    widget.field.setText("bad bad")
    widget.commit()
    widget.set_address(OTHER)
    assert widget.field.text() == OTHER
    assert not _shown(widget.problem)


def test_the_reason_is_plain_text(edit: tuple[AddressEdit, list[str]]) -> None:
    assert edit[0].problem.textFormat() == QtCore.Qt.TextFormat.PlainText


def test_after_set_address_the_new_one_counts_as_saved(
    edit: tuple[AddressEdit, list[str]],
) -> None:
    widget, saved = edit
    widget.set_address(OTHER)
    widget.commit()
    assert saved == []
    widget.field.setText(ADDRESS)
    widget.commit()
    assert saved == [ADDRESS]


# ----------------------------------------------------------------------- site_name
@pytest.mark.parametrize(
    ("site", "text"),
    [
        (("http", "printer.local", 80), "http://printer.local"),
        (("https", "printer.local", 443), "https://printer.local"),
        (("https", "printer.local", 80), "https://printer.local:80"),
        (("http", "192.0.2.5", 8080), "http://192.0.2.5:8080"),
        (("http", "2001:db8::5", 80), "http://[2001:db8::5]"),
    ],
)
def test_a_site_is_named_with_what_tells_it_apart(site: tuple[str, str, int], text: str) -> None:
    assert site_name(*site) == text


def test_a_long_name_keeps_the_end_that_says_whose_it_is(rig: _Rig) -> None:
    rig.page.set_printer(_printer())
    rig.page.open()
    rig.view.left.emit(f"https://printer.local.{'a' * 60}.{'b' * 60}.evil.example/x")
    text = rig.page.notice.text
    assert ".evil.example," in text
    assert "printer.local" not in text


def test_an_endless_address_is_not_offered_to_the_browser(rig: _Rig) -> None:
    rig.page.set_printer(_printer())
    rig.page.open()
    rig.view.left.emit("https://example.org/" + "a" * MAX_LINK_CHARS)
    assert not _shown(rig.page.elsewhere_button)
    assert rig.page.notice.text
