"""The update check in the window (ADR-0028): when it asks, the strip, and what is remembered.

The real network client is never reached: ``find`` is replaced by a fake, and a spy stands in
for ``http.client.HTTPSConnection`` so that any request that would have gone out is counted.
"""

from __future__ import annotations

import datetime
import http.client
import threading
import types
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any, ClassVar

import pytest
from PySide6 import QtCore, QtGui, QtWidgets
from pytestqt.qtbot import QtBot

from anticline import updates
from anticline.settings.prefs import UpdatePrefs, UserPrefs, anchor_selection_prefs, update_prefs
from anticline.ui import app as app_module
from anticline.ui import update_ui
from anticline.ui import window as window_module
from anticline.ui.preferences_ui import PreferencesDialog
from anticline.ui.startup import load_startup
from anticline.ui.update_ui import UpdateNotice
from anticline.updates import UpdateCheckError, Version

pytestmark = pytest.mark.gui

RUNNING = "0.1.0b5"
TODAY = datetime.date(2026, 12, 28)
NEWER = Version.parse("0.1.0b6")
EVEN_NEWER = Version.parse("0.1.0b9")
PAGE = "https://github.com/avidavidavidavid/anticline/releases/tag/v0.1.0b6"


class _FakeViewport:
    """A GPU-free viewport: records nothing, answers every call with nothing."""

    def __init__(self, parent: QtWidgets.QWidget, *_args: Any) -> None:
        self.widget = QtWidgets.QWidget(parent)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *_a, **_k: None


class _Network:
    """Stands in for ``http.client.HTTPSConnection``: counts requests and refuses them."""

    def __init__(self) -> None:
        self.attempts: list[tuple[Any, ...]] = []

    def __call__(self, *args: Any, **_kwargs: Any) -> Any:
        self.attempts.append(args)
        raise OSError("no network in tests")


class _Finder:
    """Stands in for ``newest_release``: records its calls, answers as told."""

    def __init__(self) -> None:
        self.calls: list[Version] = []
        self.result: Version | None = NEWER
        self.error: BaseException | None = None
        self.gate: threading.Event | None = None

    def __call__(self, current: Version) -> Version | None:
        self.calls.append(current)
        if self.gate is not None:
            self.gate.wait(10)
        if self.error is not None:
            raise self.error
        return self.result


class _Told:
    """What the window said in message boxes, and what the browser was asked to open."""

    def __init__(self) -> None:
        self.messages: list[tuple[str, str]] = []
        self.pages: list[str] = []
        self.browser_works = True

    def open_page(self, url: str) -> bool:
        self.pages.append(url)
        return self.browser_works


@pytest.fixture
def network(monkeypatch: pytest.MonkeyPatch) -> _Network:
    spy = _Network()
    monkeypatch.setattr(http.client, "HTTPSConnection", spy)
    return spy


@pytest.fixture
def finder() -> Iterator[_Finder]:
    fake = _Finder()
    yield fake
    if fake.gate is not None:
        fake.gate.set()


@pytest.fixture
def told() -> _Told:
    return _Told()


@pytest.fixture
def day() -> list[datetime.date]:
    return [TODAY]


@pytest.fixture
def win(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    network: _Network,
    finder: _Finder,
    told: _Told,
    day: list[datetime.date],
) -> window_module.MainWindow:
    monkeypatch.setattr(window_module, "Viewport", _FakeViewport)
    monkeypatch.setattr(updates, "__version__", RUNNING)
    monkeypatch.setattr(update_ui, "__version__", RUNNING)
    w = window_module.MainWindow(load_startup(tmp_path, with_models=False), "test GPU")
    qtbot.addWidget(w)
    checker = w.updates
    monkeypatch.setattr(checker, "_find", finder)
    monkeypatch.setattr(checker, "_today", lambda: day[0])
    monkeypatch.setattr(checker, "_open_page", told.open_page)
    monkeypatch.setattr(checker, "_tell", lambda title, text: told.messages.append((title, text)))
    return w


def _remembered(w: window_module.MainWindow) -> UpdatePrefs:
    return update_prefs(w._prefs)


def _set(w: window_module.MainWindow, **values: object) -> None:
    w._save_updates(UpdatePrefs(**values))  # type: ignore[arg-type]


def _settle(qtbot: QtBot, w: window_module.MainWindow) -> None:
    """Wait until the question to GitHub (if one was asked) has been answered."""
    qtbot.waitUntil(lambda: w.updates._answer is None, timeout=5000)


def _shown(w: window_module.MainWindow) -> str:
    return w.update_notice.text


def _start(qtbot: QtBot, w: window_module.MainWindow) -> None:
    w.updates.at_startup()
    _settle(qtbot, w)


def _later(w: window_module.MainWindow, finder: _Finder) -> None:
    """A fresh start of the app later the same day: the strip is built from what is stored."""
    w.update_notice.clear()
    w.updates.at_startup()
    assert finder is not None


# ------------------------------------------------------------ when it asks
def test_making_a_window_asks_nobody(
    qtbot: QtBot, win: window_module.MainWindow, network: _Network, finder: _Finder
) -> None:
    qtbot.wait(450)  # longer than the poll interval
    assert network.attempts == []
    assert finder.calls == []
    assert _shown(win) == ""
    assert _remembered(win) == UpdatePrefs()


def test_the_first_start_asks_and_shows_the_strip(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder
) -> None:
    _start(qtbot, win)
    assert len(finder.calls) == 1
    assert finder.calls[0] == Version.parse(RUNNING)
    assert _shown(win) == f"Anticline {NEWER} is available. You have {RUNNING}."
    assert win.update_notice.isVisibleTo(win)
    assert _remembered(win) == UpdatePrefs(checked_on=TODAY.isoformat(), found=str(NEWER))


def test_switched_off_means_no_request_and_no_strip(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder, network: _Network
) -> None:
    _set(win, at_startup=False, found="0.1.0b6", checked_on="2026-12-01")
    _start(qtbot, win)
    qtbot.wait(300)
    assert finder.calls == []
    assert network.attempts == []
    assert _shown(win) == ""


def test_already_checked_today_means_no_request_but_the_strip_shows_again(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder
) -> None:
    _set(win, checked_on=TODAY.isoformat(), found=str(NEWER))
    _start(qtbot, win)
    assert finder.calls == []
    assert "0.1.0b6" in _shown(win)


def test_a_check_from_an_earlier_day_asks_again(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder
) -> None:
    _set(win, checked_on="2026-12-27", found="0.1.0b6")
    finder.result = EVEN_NEWER
    _start(qtbot, win)
    assert len(finder.calls) == 1
    assert "0.1.0b9" in _shown(win)
    assert _remembered(win).found == "0.1.0b9"
    assert _remembered(win).checked_on == TODAY.isoformat()


def test_one_request_at_a_time(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder
) -> None:
    finder.gate = threading.Event()
    win.updates.at_startup()
    win.updates.now()
    win.updates.at_startup()
    win.updates.now()
    qtbot.waitUntil(lambda: len(finder.calls) >= 1, timeout=5000)
    qtbot.wait(100)
    assert len(finder.calls) == 1
    finder.gate.set()
    _settle(qtbot, win)
    assert len(finder.calls) == 1


def test_a_second_question_can_be_asked_after_the_first_is_answered(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder
) -> None:
    _start(qtbot, win)
    win.updates.now()
    _settle(qtbot, win)
    assert len(finder.calls) == 2


def test_a_check_in_a_build_without_a_release_number_asks_nothing(
    qtbot: QtBot,
    win: window_module.MainWindow,
    finder: _Finder,
    told: _Told,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(updates, "__version__", "0.0.0+dev")
    _start(qtbot, win)
    assert finder.calls == []
    assert told.messages == []  # at startup it is silent
    win.updates.now()
    assert finder.calls == []
    assert len(told.messages) == 1
    assert "not a released version" in told.messages[0][1]


# ------------------------------------------------------------ the strip
def test_the_strip_has_the_four_choices(win: window_module.MainWindow) -> None:
    notice = win.update_notice
    assert isinstance(notice, UpdateNotice)
    assert notice.download_button.text() == "Download"
    assert notice.later_button.text() == "Not today"
    assert notice.ignore_button.text() == "Ignore this update"
    assert notice.close_button.isEnabled()
    assert not notice.isVisibleTo(win)  # hidden until there is something to say


def test_the_strip_text_is_plain_text(win: window_module.MainWindow) -> None:
    assert win.update_notice.label.textFormat() == QtCore.Qt.TextFormat.PlainText


def test_the_strip_says_nothing_but_the_version_and_ours(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder
) -> None:
    """Whatever an answer might say, the text is built from two version numbers only."""
    finder.result = Version(9, 9, 9)
    _start(qtbot, win)
    assert _shown(win) == f"Anticline 9.9.9 is available. You have {RUNNING}."


def test_the_strip_is_below_the_notice_bar_and_above_the_pages(
    win: window_module.MainWindow,
) -> None:
    central = win.centralWidget()
    assert central is not None
    layout = central.layout()
    assert layout is not None
    items = [layout.itemAt(i) for i in range(layout.count())]
    order = [item.widget() for item in items if item is not None]
    assert order.index(win.notice) < order.index(win.update_notice) < order.index(win.pages)
    assert win.update_notice is not win.notice


def test_download_opens_exactly_the_release_page_and_hides_the_strip(
    qtbot: QtBot, win: window_module.MainWindow, told: _Told
) -> None:
    _start(qtbot, win)
    win.update_notice.download_button.click()
    assert told.pages == [PAGE]
    assert _shown(win) == ""
    assert not win.update_notice.isVisibleTo(win)
    assert told.messages == []


def test_download_nothing_remembered_so_the_strip_comes_back_next_start(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder, told: _Told
) -> None:
    _start(qtbot, win)
    before = _remembered(win)
    win.update_notice.download_button.click()
    assert _remembered(win) == before
    _later(win, finder)
    assert _shown(win) != ""


def test_if_the_browser_does_not_open_the_address_is_shown_and_the_strip_stays(
    qtbot: QtBot, win: window_module.MainWindow, told: _Told
) -> None:
    told.browser_works = False
    _start(qtbot, win)
    win.update_notice.download_button.click()
    assert told.pages == [PAGE]
    assert len(told.messages) == 1
    assert PAGE in told.messages[0][1]
    assert _shown(win) != ""


def test_download_without_anything_offered_does_nothing(
    win: window_module.MainWindow, told: _Told
) -> None:
    win.updates._download()
    assert told.pages == []
    assert told.messages == []


def test_not_today_hides_and_remembers_the_day_only(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder
) -> None:
    _start(qtbot, win)
    win.update_notice.later_button.click()
    assert _shown(win) == ""
    known = _remembered(win)
    assert known.quiet_on == TODAY.isoformat()
    assert known.ignored == ""
    assert known.found == str(NEWER)
    _later(win, finder)  # the same day
    assert _shown(win) == ""
    assert len(finder.calls) == 1


def test_not_today_is_over_the_next_day(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder, day: list[datetime.date]
) -> None:
    _start(qtbot, win)
    win.update_notice.later_button.click()
    day[0] = TODAY + datetime.timedelta(days=1)
    _start(qtbot, win)
    assert _shown(win) != ""
    assert len(finder.calls) == 2  # a new day asks again


def test_ignore_hides_and_remembers_the_version(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder
) -> None:
    _start(qtbot, win)
    win.update_notice.ignore_button.click()
    assert _shown(win) == ""
    known = _remembered(win)
    assert known.ignored == str(NEWER)
    assert known.quiet_on == ""
    _later(win, finder)
    assert _shown(win) == ""


def test_an_ignored_version_stays_quiet_on_later_days_but_a_newer_one_is_announced(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder, day: list[datetime.date]
) -> None:
    _start(qtbot, win)
    win.update_notice.ignore_button.click()
    day[0] = TODAY + datetime.timedelta(days=3)
    _start(qtbot, win)  # asks again, finds the same version
    assert _shown(win) == ""
    day[0] = TODAY + datetime.timedelta(days=4)
    finder.result = EVEN_NEWER
    _start(qtbot, win)
    assert "0.1.0b9" in _shown(win)
    assert _remembered(win).ignored == str(NEWER)


def test_the_close_button_hides_the_strip_and_remembers_nothing(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder
) -> None:
    _start(qtbot, win)
    before = _remembered(win)
    win.update_notice.close_button.click()
    assert _shown(win) == ""
    assert _remembered(win) == before
    _later(win, finder)  # nothing was said to "stop", so the same day's next start repeats it
    assert _shown(win) != ""
    assert len(finder.calls) == 1


def test_not_today_with_nothing_offered_still_hides_the_strip(
    win: window_module.MainWindow,
) -> None:
    win.update_notice.show_text("something")
    win.update_notice.later_button.click()
    assert _shown(win) == ""


def test_ignoring_with_nothing_offered_remembers_nothing(win: window_module.MainWindow) -> None:
    win.update_notice.show_text("something")
    win.update_notice.ignore_button.click()
    assert _remembered(win).ignored == ""


def test_up_to_date_shows_no_strip_and_remembers_the_day(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder, told: _Told
) -> None:
    finder.result = None
    _start(qtbot, win)
    assert _shown(win) == ""
    assert told.messages == []  # at startup nobody is told that all is well
    assert _remembered(win) == UpdatePrefs(checked_on=TODAY.isoformat(), found="")


def test_a_version_installed_since_the_last_check_is_not_offered_again(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder
) -> None:
    _set(win, checked_on=TODAY.isoformat(), found="0.1.0b5")  # what is running now
    _start(qtbot, win)
    assert _shown(win) == ""
    assert finder.calls == []


# ------------------------------------------------------------ failures at startup
def test_a_failure_at_startup_shows_nothing_keeps_found_and_does_not_count_as_checked(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder, told: _Told
) -> None:
    _set(win, found="0.1.0b6", checked_on="2026-12-20")
    finder.error = UpdateCheckError("GitHub can't be reached (OSError)", answered=False)
    _start(qtbot, win)
    assert _shown(win) == ""
    assert told.messages == []
    known = _remembered(win)
    assert known.found == "0.1.0b6"
    assert known.checked_on == "2026-12-20"


def test_a_useless_answer_counts_as_the_days_check_and_keeps_found(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder, told: _Told
) -> None:
    _set(win, found="0.1.0b6", checked_on="2026-12-20")
    finder.error = UpdateCheckError("GitHub's answer can't be read", answered=True)
    _start(qtbot, win)
    assert told.messages == []
    known = _remembered(win)
    assert known.found == "0.1.0b6"
    assert known.checked_on == TODAY.isoformat()


def test_an_unexpected_error_at_startup_is_silent_and_changes_nothing(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder, told: _Told
) -> None:
    _set(win, found="0.1.0b6")
    finder.error = RuntimeError("bug")
    _start(qtbot, win)
    assert told.messages == []
    assert _shown(win) == ""
    assert _remembered(win) == UpdatePrefs(found="0.1.0b6")
    assert win.updates._answer is None
    finder.error = None  # and the checker still works afterwards
    _start(qtbot, win)
    assert _shown(win) != ""


# ------------------------------------------------------------ asked for
def test_an_asked_for_check_shows_the_newest_version(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder, told: _Told
) -> None:
    win.updates.now()
    _settle(qtbot, win)
    assert "0.1.0b6" in _shown(win)
    assert told.messages == []


def test_an_asked_for_check_asks_even_if_checked_today(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder
) -> None:
    _set(win, checked_on=TODAY.isoformat(), found="0.1.0b6")
    win.updates.now()
    _settle(qtbot, win)
    assert len(finder.calls) == 1


def test_an_asked_for_check_overrides_not_today_and_ignore_and_the_switch(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder
) -> None:
    _set(
        win,
        at_startup=False,
        quiet_on=TODAY.isoformat(),
        ignored="0.1.0b6",
        found="0.1.0b6",
        checked_on="2026-12-01",
    )
    win.updates.now()
    _settle(qtbot, win)
    assert "0.1.0b6" in _shown(win)


def test_an_asked_for_check_that_finds_nothing_says_so(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder, told: _Told
) -> None:
    finder.result = None
    win.updates.now()
    _settle(qtbot, win)
    assert _shown(win) == ""
    assert len(told.messages) == 1
    assert "newest version" in told.messages[0][1]
    assert RUNNING in told.messages[0][1]


def test_an_asked_for_check_that_fails_says_so_with_our_own_text(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder, told: _Told
) -> None:
    finder.error = UpdateCheckError("GitHub can't be reached (TimeoutError)", answered=False)
    win.updates.now()
    _settle(qtbot, win)
    assert len(told.messages) == 1
    assert "didn't work" in told.messages[0][1]
    assert "can't be reached" in told.messages[0][1]
    assert _shown(win) == ""


def test_an_asked_for_check_with_an_unexpected_error_gives_a_plain_message(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder, told: _Told
) -> None:
    finder.error = RuntimeError("secret internals /home/user")
    win.updates.now()
    _settle(qtbot, win)
    (message,) = told.messages
    assert "something went wrong" in message[1]
    assert "secret internals" not in message[1]


def test_the_asked_for_flag_does_not_stick_to_the_next_check(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder, told: _Told
) -> None:
    finder.error = UpdateCheckError("offline", answered=False)
    win.updates.now()
    _settle(qtbot, win)
    assert len(told.messages) == 1
    _start(qtbot, win)  # the next check is a startup one again
    assert len(told.messages) == 1


# ------------------------------------------------------------ the menu
def test_the_logo_menu_has_check_for_updates_and_it_asks(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown: list[list[QtGui.QAction]] = []

    class _Menu(QtWidgets.QMenu):
        def exec(self, *_args: Any) -> None:  # type: ignore[override]
            shown.append(list(self.actions()))

    monkeypatch.setattr(QtWidgets, "QMenu", _Menu)
    win._show_app_menu()
    (actions,) = shown
    texts = [a.text() for a in actions]
    assert "Check for updates" in texts
    assert texts.index("Report a bug…") < texts.index("Check for updates")
    next(a for a in actions if a.text() == "Check for updates").trigger()
    _settle(qtbot, win)
    assert len(finder.calls) == 1


# ------------------------------------------------------------ preferences
def _prefs_dialog(check_updates: bool = True) -> PreferencesDialog:
    return PreferencesDialog(None, anchor_selection_prefs(UserPrefs()), None, check_updates)


def test_the_dialog_has_the_switch_on_by_default(qtbot: QtBot) -> None:
    dialog = PreferencesDialog(None, anchor_selection_prefs(UserPrefs()), None)
    qtbot.addWidget(dialog)
    assert dialog.updates_check.isChecked()
    assert dialog.check_updates() is True
    assert "update" in dialog.updates_check.text().lower()


def test_the_dialog_shows_and_returns_the_switch(qtbot: QtBot) -> None:
    dialog = _prefs_dialog(False)
    qtbot.addWidget(dialog)
    assert not dialog.updates_check.isChecked()
    assert dialog.check_updates() is False
    dialog.updates_check.setChecked(True)
    assert dialog.check_updates() is True


def test_the_dialog_says_what_is_sent(qtbot: QtBot) -> None:
    dialog = _prefs_dialog()
    qtbot.addWidget(dialog)
    text = " ".join(label.text() for label in dialog.findChildren(QtWidgets.QLabel))
    assert "IP address" in text
    assert "Nothing is downloaded" in text


def _answer_dialog(
    monkeypatch: pytest.MonkeyPatch,
    during: Callable[[PreferencesDialog], None],
    result: QtWidgets.QDialog.DialogCode,
) -> None:
    def fake_exec(self: PreferencesDialog) -> QtWidgets.QDialog.DialogCode:
        during(self)
        return result

    monkeypatch.setattr(PreferencesDialog, "exec", fake_exec)


def test_switching_it_off_in_preferences_is_saved_and_stops_the_startup_check(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder, monkeypatch: pytest.MonkeyPatch
) -> None:
    _answer_dialog(
        monkeypatch,
        lambda d: d.updates_check.setChecked(False),
        QtWidgets.QDialog.DialogCode.Accepted,
    )
    win.open_preferences()
    assert _remembered(win).at_startup is False
    _start(qtbot, win)
    assert finder.calls == []


def test_the_dialog_starts_from_what_is_stored(
    win: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set(win, at_startup=False)
    seen: list[bool] = []
    _answer_dialog(
        monkeypatch,
        lambda d: seen.append(d.updates_check.isChecked()),
        QtWidgets.QDialog.DialogCode.Rejected,
    )
    win.open_preferences()
    assert seen == [False]


def test_cancelling_preferences_changes_nothing(
    win: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    _answer_dialog(
        monkeypatch,
        lambda d: d.updates_check.setChecked(False),
        QtWidgets.QDialog.DialogCode.Rejected,
    )
    win.open_preferences()
    assert _remembered(win).at_startup is True


def test_switching_it_on_again_asks_at_the_next_start(
    qtbot: QtBot, win: window_module.MainWindow, finder: _Finder, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set(win, at_startup=False)
    _answer_dialog(
        monkeypatch,
        lambda d: d.updates_check.setChecked(True),
        QtWidgets.QDialog.DialogCode.Accepted,
    )
    win.open_preferences()
    _start(qtbot, win)
    assert len(finder.calls) == 1


def test_an_answer_that_comes_in_while_preferences_are_open_is_not_lost(
    qtbot: QtBot, win: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    def meanwhile(dialog: PreferencesDialog) -> None:
        win.updates._remember(checked_on=TODAY.isoformat(), found="0.1.0b9")
        dialog.updates_check.setChecked(False)

    _answer_dialog(monkeypatch, meanwhile, QtWidgets.QDialog.DialogCode.Accepted)
    win.open_preferences()
    known = _remembered(win)
    assert known.found == "0.1.0b9"
    assert known.checked_on == TODAY.isoformat()
    assert known.at_startup is False


def test_the_other_preferences_survive_a_change_of_the_switch(
    win: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set(win, found="0.1.0b6", ignored="0.1.0b5", quiet_on="2026-12-28")
    _answer_dialog(
        monkeypatch,
        lambda d: d.updates_check.setChecked(False),
        QtWidgets.QDialog.DialogCode.Accepted,
    )
    win.open_preferences()
    assert _remembered(win) == UpdatePrefs(
        at_startup=False, found="0.1.0b6", ignored="0.1.0b5", quiet_on="2026-12-28"
    )


def test_what_is_remembered_is_written_to_the_preferences_file(
    qtbot: QtBot, win: window_module.MainWindow, tmp_path: Path
) -> None:
    from anticline.settings.prefs import load_prefs

    _start(qtbot, win)
    loaded, warnings = load_prefs(win._startup.user_dir)
    assert warnings == ()
    assert update_prefs(loaded) == UpdatePrefs(checked_on=TODAY.isoformat(), found=str(NEWER))


# ------------------------------------------------------------ ui.app.main
class _FakeUpdates:
    def __init__(self) -> None:
        self.started = 0

    def at_startup(self) -> None:
        self.started += 1


class _FakeWindow:
    last: _FakeWindow | None = None

    def __init__(self, *_args: Any, **_kwargs: Any) -> None:
        self.updates = _FakeUpdates()
        _FakeWindow.last = self

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *_a, **_k: None


class _Timers:
    """Stands in for ``QTimer``: remembers what was scheduled and never runs it."""

    scheduled: ClassVar[list[tuple[int, Callable[[], object]]]] = []

    @staticmethod
    def singleShot(delay_ms: int, callback: Callable[[], object]) -> None:  # noqa: N802
        _Timers.scheduled.append((delay_ms, callback))


@pytest.fixture
def run_main(
    qapp: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Callable[[Sequence[str]], list[tuple[int, Callable[[], object]]]]:
    """``ui.app.main`` with everything heavy replaced; returns what it scheduled."""
    _Timers.scheduled = []
    _FakeWindow.last = None
    monkeypatch.setattr(app_module, "setup_logging", lambda _folder: None)
    monkeypatch.setattr(app_module, "local_data_dir", lambda: tmp_path)
    monkeypatch.setattr(app_module, "user_data_dir", lambda: tmp_path)
    monkeypatch.setattr(app_module, "apply_theme", lambda _app: None)
    monkeypatch.setattr(app_module, "select_gpu", lambda: "test GPU")
    monkeypatch.setattr(app_module, "sweep_stale_sessions", lambda: [])
    monkeypatch.setattr(
        app_module, "load_startup", lambda *_a, **_k: types.SimpleNamespace(warnings=())
    )
    monkeypatch.setattr(app_module, "MainWindow", _FakeWindow)
    monkeypatch.setattr(app_module, "open_maximized", lambda _window: None)
    monkeypatch.setattr(app_module, "loop", types.SimpleNamespace(run=lambda: None))
    monkeypatch.setattr(
        app_module, "QtCore", types.SimpleNamespace(QTimer=_Timers, QObject=QtCore.QObject)
    )

    def run(argv: Sequence[str]) -> list[tuple[int, Callable[[], object]]]:
        assert app_module.main(argv) == 0
        return _Timers.scheduled

    return run


def test_a_smoke_run_never_starts_a_check(
    run_main: Callable[[Sequence[str]], list[tuple[int, Callable[[], object]]]],
) -> None:
    scheduled = run_main(["--no-models", "--smoke", "1"])
    window = _FakeWindow.last
    assert window is not None
    for _delay, callback in scheduled:
        callback()
    assert window.updates.started == 0


def test_a_normal_start_schedules_the_check_after_the_window_is_up(
    run_main: Callable[[Sequence[str]], list[tuple[int, Callable[[], object]]]],
) -> None:
    scheduled = run_main(["--no-models"])
    window = _FakeWindow.last
    assert window is not None
    checks = [(d, cb) for d, cb in scheduled if cb == window.updates.at_startup]
    assert len(checks) == 1
    assert checks[0][0] >= 1000  # waits, so the start isn't slowed
    assert checks[0][0] == app_module.UPDATE_CHECK_DELAY_MS
    assert window.updates.started == 0  # scheduled, not run straight away
    checks[0][1]()
    assert window.updates.started == 1


def test_a_start_that_opens_a_project_still_schedules_the_check(
    run_main: Callable[[Sequence[str]], list[tuple[int, Callable[[], object]]]],
) -> None:
    scheduled = run_main(["--no-models", "--", "some.anticline"])
    window = _FakeWindow.last
    assert window is not None
    assert any(cb == window.updates.at_startup for _d, cb in scheduled)
