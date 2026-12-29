"""The web view's surroundings (ADR-0029): environment, data folder, the checks, and its limits.

No real view is made: ``PageView`` is tried against a fake ``PySide6.QtWebView``, and nothing
here loads a page or contacts an address.
"""

from __future__ import annotations

import ast
import os
import subprocess
import sys
import types
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from PySide6 import QtCore, QtGui, QtWidgets
from pytestqt.qtbot import QtBot

import anticline
from anticline.core.paths import local_data_dir
from anticline.ui import web_view
from anticline.ui.web_view import (
    LOAD_TIMEOUT_MS,
    MAX_RETURNS,
    PLUGIN_FILE,
    PageView,
    can_show_pages,
    clean_web_data,
    forget_web_data,
    prepare_environment,
    web_data_dir,
)

pytestmark = pytest.mark.gui

PRINTER = "http://192.0.2.5:7125/"
OVERRIDES = (
    "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS",
    "WEBVIEW2_BROWSER_EXECUTABLE_FOLDER",
    "WEBVIEW2_CHANNEL_SEARCH_KIND",
    "WEBVIEW2_RELEASE_CHANNELS",
    "WEBVIEW2_RELEASE_CHANNEL_PREFERENCE",
    "WEBVIEW2_SOMETHING_NEW",
)


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The per-user folder in ``tmp_path``, and every variable the module writes restored."""
    monkeypatch.setenv("ANTICLINE_HOME", str(tmp_path))
    for name in (*OVERRIDES, "QT_WEBVIEW_PLUGIN", "WEBVIEW2_USER_DATA_FOLDER"):
        monkeypatch.setenv(name, "set-by-someone-else")  # registers the name for restoring
    return tmp_path


def _mark() -> Path:
    """The file that says the data folder is to be deleted."""
    return web_data_dir().parent / "forget"


def _fill(folder: Path) -> None:
    (folder / "EBWebView" / "Default").mkdir(parents=True)
    (folder / "EBWebView" / "Default" / "Cookies").write_text("x", encoding="ascii")
    (folder / "settings").write_text("y", encoding="ascii")


# ----------------------------------------------------------- prepare_environment
def test_prepare_environment_removes_every_override_and_fixes_the_plugin(home: Path) -> None:
    prepare_environment()
    for name in OVERRIDES:
        assert name not in os.environ
    assert os.environ["QT_WEBVIEW_PLUGIN"] == "webview2"


def test_prepare_environment_sets_the_data_folder_inside_the_local_folder(home: Path) -> None:
    prepare_environment()
    folder = Path(os.environ["WEBVIEW2_USER_DATA_FOLDER"])
    assert folder == web_data_dir() == home / "printer-pages" / "data"
    assert folder.is_relative_to(local_data_dir())


def test_prepare_environment_works_when_nothing_was_set(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in (*OVERRIDES, "QT_WEBVIEW_PLUGIN", "WEBVIEW2_USER_DATA_FOLDER"):
        monkeypatch.delenv(name)
    prepare_environment()
    assert os.environ["QT_WEBVIEW_PLUGIN"] == "webview2"


def test_prepare_environment_finishes_a_deletion_that_was_marked(home: Path) -> None:
    _fill(web_data_dir())
    _mark().touch()
    prepare_environment()
    assert not web_data_dir().exists()


def test_prepare_environment_keeps_data_that_was_not_marked(home: Path) -> None:
    _fill(web_data_dir())
    prepare_environment()
    assert (web_data_dir() / "settings").is_file()


# ------------------------------------------------- forget_web_data / clean_web_data
def test_forget_deletes_the_folder_and_what_is_in_it(home: Path) -> None:
    _fill(web_data_dir())
    forget_web_data()
    assert not web_data_dir().exists()
    assert not (home / "printer-pages" / "old").exists()


def test_clean_does_nothing_without_the_marker(home: Path) -> None:
    _fill(web_data_dir())
    clean_web_data()
    assert (web_data_dir() / "EBWebView" / "Default" / "Cookies").is_file()
    assert not (home / "printer-pages" / "old").exists()


def test_a_missing_folder_is_fine(home: Path) -> None:
    forget_web_data()
    clean_web_data()
    assert not web_data_dir().exists()


def test_a_folder_that_cannot_be_renamed_stays_whole_and_goes_later(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fill(web_data_dir())

    def locked(self: Path, target: Any) -> Path:
        raise PermissionError("in use")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", locked)
        forget_web_data()
        clean_web_data()
    assert (web_data_dir() / "EBWebView" / "Default" / "Cookies").is_file()  # nothing half-deleted
    assert (web_data_dir() / "settings").is_file()
    assert _mark().is_file()  # still marked
    clean_web_data()
    assert not web_data_dir().exists()
    assert not (home / "printer-pages" / "old").exists()


def test_a_leftover_old_folder_does_not_stop_the_deletion(home: Path) -> None:
    _fill(web_data_dir())
    _fill(home / "printer-pages" / "old")
    _mark().touch()
    clean_web_data()
    clean_web_data()
    assert not web_data_dir().exists()
    assert not (home / "printer-pages" / "old").exists()


def test_a_mark_without_a_folder_goes_away(home: Path) -> None:
    _mark().parent.mkdir()
    _mark().touch()
    clean_web_data()
    assert not _mark().exists()
    _fill(web_data_dir())  # made by a page opened after that
    clean_web_data()
    assert (web_data_dir() / "settings").is_file()


def test_only_our_own_folder_is_touched(home: Path) -> None:
    # ANTICLINE_HOME can be any folder, also one with other things in it.
    for name in ("web", "web-old", "old", "data"):
        _fill(home / name)
        (home / name / "forget").touch()
    (home / "forget").touch()
    _fill(web_data_dir())
    forget_web_data()
    assert not web_data_dir().exists()
    for name in ("web", "web-old", "old", "data"):
        assert (home / name / "EBWebView" / "Default" / "Cookies").is_file()


# ------------------------------------------------------------------ can_show_pages
@pytest.fixture
def plugin_folder(tmp_path: Path) -> Path:
    plugin = tmp_path / "libs" / PLUGIN_FILE
    plugin.parent.mkdir(parents=True)
    plugin.write_bytes(b"")
    return tmp_path / "libs"


def _paths(monkeypatch: pytest.MonkeyPatch, folders: list[str]) -> None:
    core = types.SimpleNamespace(
        QCoreApplication=types.SimpleNamespace(libraryPaths=lambda: folders)
    )
    monkeypatch.setattr(web_view, "QtCore", core)


def test_no_pages_without_a_runtime(monkeypatch: pytest.MonkeyPatch, plugin_folder: Path) -> None:
    _paths(monkeypatch, [str(plugin_folder)])
    monkeypatch.setattr(web_view, "runtime_version", lambda: "")
    assert can_show_pages() is False


def test_no_pages_without_the_plugin_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _paths(monkeypatch, [str(tmp_path)])
    monkeypatch.setattr(web_view, "runtime_version", lambda: "120.0.1")
    assert can_show_pages() is False
    _paths(monkeypatch, [])
    assert can_show_pages() is False


def test_pages_with_both(
    monkeypatch: pytest.MonkeyPatch, plugin_folder: Path, tmp_path: Path
) -> None:
    _paths(monkeypatch, [str(tmp_path / "elsewhere"), str(plugin_folder)])
    monkeypatch.setattr(web_view, "runtime_version", lambda: "120.0.1")
    assert can_show_pages() is True


def test_the_runtime_version_is_a_text() -> None:
    assert isinstance(web_view.runtime_version(), str)


# ------------------------------------------------------------- guards on the module
UI_DIR = Path(anticline.__file__).resolve().parent / "ui"
FORBIDDEN = {"runJavaScript", "setCookie", "loadHtml"}


def test_no_script_cookie_or_html_calls_anywhere_in_the_ui() -> None:
    """The app never runs scripts in the page, sets cookies or loads markup into it."""
    found: list[str] = []
    for path in sorted(UI_DIR.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = {
                getattr(node, "attr", None),
                getattr(node, "id", None),
                getattr(node, "name", None),
                getattr(node, "arg", None),
            }
            if names & FORBIDDEN:
                found.append(f"{path.name}:{getattr(node, 'lineno', 0)}")
    assert found == []


def test_the_window_does_not_import_the_web_view_library() -> None:
    code = (
        "import sys, anticline.ui.window, anticline.ui.printer_page\n"
        "print('PySide6.QtWebView' in sys.modules)"
    )
    result = subprocess.run(  # noqa: S603 (fixed argv, our own interpreter)
        [sys.executable, "-I", "-c", code],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False"


# --------------------------------------------------- PageView, against a fake QtWebView
class _FakeSettings:
    def __init__(self) -> None:
        self.attributes: dict[Any, bool] = {}

    def setAttribute(self, attribute: Any, value: bool) -> None:  # noqa: N802
        self.attributes[attribute] = value


class _FakeView(QtGui.QWindow):
    """Stands in for ``QWebView``: a window with its signals, recording what it is told."""

    urlChanged = QtCore.Signal(QtCore.QUrl)  # noqa: N815
    loadingChanged = QtCore.Signal(object)  # noqa: N815
    last: _FakeView | None = None

    def __init__(self) -> None:
        super().__init__()
        self.web_settings = _FakeSettings()
        self.urls: list[str] = []
        self.stops = 0
        _FakeView.last = self

    def settings(self) -> _FakeSettings:
        return self.web_settings

    def setUrl(self, url: QtCore.QUrl) -> None:  # noqa: N802
        self.urls.append(url.toString())

    def stop(self) -> None:
        self.stops += 1


class _Info:
    def __init__(self, url: str, status: str) -> None:
        self._url, self._status = url, status

    def url(self) -> QtCore.QUrl:
        return QtCore.QUrl(self._url)

    def status(self) -> str:
        return self._status


def _info(url: str, status: str) -> Any:
    return _Info(url, status)


@pytest.fixture
def fake_qtwebview(monkeypatch: pytest.MonkeyPatch) -> types.ModuleType:
    import PySide6

    module = types.ModuleType("PySide6.QtWebView")
    module.QWebView = _FakeView  # type: ignore[attr-defined]
    module.QWebViewLoadingInfo = types.SimpleNamespace(  # type: ignore[attr-defined]
        LoadStatus=types.SimpleNamespace(Succeeded="ok", Failed="failed", Started="started")
    )
    module.QWebViewSettings = types.SimpleNamespace(  # type: ignore[attr-defined]
        WebAttribute=types.SimpleNamespace(AllowFileAccess="files", JavaScriptEnabled="js")
    )
    monkeypatch.setitem(sys.modules, "PySide6.QtWebView", module)
    monkeypatch.setattr(PySide6, "QtWebView", module, raising=False)
    return module


@pytest.fixture
def page(qtbot: QtBot, home: Path, fake_qtwebview: types.ModuleType) -> Iterator[PageView]:
    parent = QtWidgets.QWidget()  # kept alive for the test: it owns the view
    qtbot.addWidget(parent)
    yield PageView(PRINTER, parent)
    parent.close()


def _view() -> _FakeView:
    assert _FakeView.last is not None
    return _FakeView.last


def _record(page: PageView) -> dict[str, list[Any]]:
    seen: dict[str, list[Any]] = {"loaded": [], "failed": [], "left": []}
    page.loaded.connect(lambda: seen["loaded"].append(True))
    page.failed.connect(lambda: seen["failed"].append(True))
    page.left.connect(seen["left"].append)
    return seen


def test_nothing_is_loaded_before_load_and_the_view_is_locked_down(page: PageView) -> None:
    assert _view().urls == []
    assert _view().web_settings.attributes == {"files": False, "js": True}
    assert page._timer.interval() == LOAD_TIMEOUT_MS


def test_load_loads_exactly_the_address_and_starts_the_timer(page: PageView) -> None:
    page.load()
    assert _view().urls == [PRINTER]
    assert page._timer.isActive()


def test_the_page_arriving_stops_the_timer_and_says_loaded(page: PageView) -> None:
    seen = _record(page)
    page.load()
    page._loading_changed(_info(PRINTER + "#/x", "ok"))
    assert seen["loaded"] == [True]
    assert not page._timer.isActive()


def test_a_failure_before_the_page_is_there_says_failed(page: PageView) -> None:
    seen = _record(page)
    page.load()
    page._loading_changed(_info(PRINTER, "failed"))
    assert seen["failed"] == [True]
    assert not page._timer.isActive()


def test_a_failure_after_the_page_is_there_is_not_a_failure_of_the_printer(page: PageView) -> None:
    seen = _record(page)
    page.load()
    page._loading_changed(_info(PRINTER, "ok"))
    page._loading_changed(_info(PRINTER + "download", "failed"))
    assert seen["failed"] == []
    page.load()  # loading again starts over
    page._loading_changed(_info(PRINTER, "failed"))
    assert seen["failed"] == [True]


def test_giving_up_stops_the_view_and_says_failed(page: PageView) -> None:
    seen = _record(page)
    page.load()
    page._gave_up()
    assert _view().stops == 1
    assert seen["failed"] == [True]


def test_the_timer_gives_up_when_nothing_arrives(
    qtbot: QtBot, page: PageView, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = _record(page)
    page._timer.setInterval(50)
    page.load()
    qtbot.waitUntil(lambda: seen["failed"] == [True], timeout=3000)


@pytest.mark.parametrize(
    "address",
    [
        PRINTER,
        PRINTER + "fluidd/#/x",
        "http://192.0.2.5:7125",
        "http://192.0.2.5:7125/?a=b",
        "about:blank",
    ],
)
def test_pages_on_the_printer_are_left_alone(page: PageView, address: str) -> None:
    seen = _record(page)
    page._url_changed(QtCore.QUrl(address))
    assert seen["left"] == []
    assert _view().stops == 0


@pytest.mark.parametrize(
    "address",
    [
        "http://192.0.2.50:7125/",  # a look-alike
        "http://192.0.2.5:7126/",
        "https://192.0.2.5:7125/",
        "http://192.0.2.5.evil.example:7125/",
        "http://198.51.100.9/",
        "https://example.org/login",
        "mailto:someone@example.org",
        "file:///C:/secret",
        "javascript:alert(1)",
    ],
)
def test_anything_else_is_stopped_and_reported(page: PageView, address: str) -> None:
    seen = _record(page)
    page._url_changed(QtCore.QUrl(address))
    assert _view().stops == 1
    assert len(seen["left"]) == 1
    assert seen["left"][0].startswith(address.split(":")[0])


@pytest.mark.parametrize("address", ["http://-a.example/", "http://a!b.example/", "http://x*/"])
def test_an_address_qt_cannot_read_is_stopped_too(page: PageView, address: str) -> None:
    # The browser accepts such names, while Qt reports them as an empty address.
    url = QtCore.QUrl(address)
    assert not url.isValid()
    seen = _record(page)
    page.load()
    page._url_changed(url)
    assert _view().stops == 1
    assert seen["left"] == [""]
    page._loading_changed(_info("", "ok"))
    assert _view().urls == [PRINTER, PRINTER]


def test_a_page_that_got_away_is_brought_back_to_the_printer(page: PageView) -> None:
    page.load()
    page._loading_changed(_info("https://example.org/", "ok"))
    assert _view().urls == [PRINTER, PRINTER]


def test_a_page_that_gets_away_again_and_again_is_closed(page: PageView) -> None:
    seen = _record(page)
    page.load()
    for _ in range(MAX_RETURNS):
        page._loading_changed(_info("https://example.org/", "ok"))
    assert seen["failed"] == []
    page._loading_changed(_info("https://example.org/", "ok"))
    assert seen["failed"] == [True]
    assert len(_view().urls) == 1 + MAX_RETURNS
    page.load()  # the user tries again: counted from the start
    page._loading_changed(_info("https://example.org/", "ok"))
    assert seen["failed"] == [True]


@pytest.mark.parametrize("url", ["", "mailto:a@example.org", "about:blank"])
def test_a_page_needs_a_web_address(home: Path, fake_qtwebview: types.ModuleType, url: str) -> None:
    with pytest.raises(ValueError, match="web address"):
        PageView(url)


def test_a_blank_page_or_a_failed_other_site_is_not_answered_by_loading_again(
    page: PageView,
) -> None:
    page.load()
    page._loading_changed(_info("about:blank", "ok"))
    page._loading_changed(_info("https://example.org/", "failed"))
    assert _view().urls == [PRINTER]


def test_other_sites_loading_never_says_loaded(page: PageView) -> None:
    seen = _record(page)
    page.load()
    page._loading_changed(_info("https://example.org/", "ok"))
    assert seen["loaded"] == []
