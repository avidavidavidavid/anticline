"""One printer's web page inside the window, and nothing else (ADR-0029).

Context:
    The page comes from a machine on the user's network, usually unencrypted, so it is
    untrusted. It runs in the sandboxed processes of Microsoft Edge WebView2, which
    Windows keeps updated. Qt's wrapper leaves most of WebView2's switches out of reach,
    so the limits sit around it: the page can't leave the printer's address, can't read
    local files, and gets no way to call the app. The app never runs scripts in the page.

    This is the only module that may import ``QtWebView`` (``tests/test_network_imports.py``),
    and it does so when a page is first opened, not at the start of the app.
"""

from __future__ import annotations

import logging
import os
import shutil
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Final

from PySide6 import QtCore, QtWidgets

from anticline.core.paths import local_data_dir
from anticline.settings.printer_address import origin

if TYPE_CHECKING:
    from PySide6.QtWebView import QWebViewLoadingInfo

log = logging.getLogger(__name__)

LOAD_TIMEOUT_MS: Final = 15_000
"""How long a printer may take to answer. Windows itself would wait longer than a minute."""
PLUGIN_FILE: Final = "webview/qtwebview_webview2.dll"
RUNTIME_KEY: Final = (
    r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"  # Microsoft's docs
)
OVERRIDES: Final = "WEBVIEW2_"
"""Variables that start like this can choose another browser or switch its protections off."""
MAX_RETURNS: Final = 3
"""How often a page that got away is brought back before it is closed."""


def runtime_version() -> str:
    """The installed WebView2 version, or "" if there is none (some Windows 10 PCs)."""
    if sys.platform != "win32":
        return ""
    import winreg

    for root, base in (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node"),
        (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE"),
        (winreg.HKEY_CURRENT_USER, "Software"),
    ):
        try:
            with winreg.OpenKey(root, rf"{base}\{RUNTIME_KEY}") as key:
                version, _kind = winreg.QueryValueEx(key, "pv")
        except OSError:
            continue
        if isinstance(version, str) and version not in ("", "0.0.0.0"):  # noqa: S104 - a version
            return version
    return ""


def can_show_pages() -> bool:
    """Whether this PC can show a page in the window.

    Must be asked before a ``PageView`` is made: Qt ends the whole app if its plug-in is
    missing, and shows an empty page without a word if WebView2 is.
    """
    plugin = any((Path(p) / PLUGIN_FILE).is_file() for p in QtCore.QCoreApplication.libraryPaths())
    version = runtime_version()
    if not plugin or not version:
        log.info("no web pages in the window: plug-in %s, WebView2 %s", plugin, version or "none")
    return plugin and bool(version)


def _own_dir() -> Path:
    """A folder that is only ours: its content can be deleted without a second look."""
    return local_data_dir() / "printer-pages"


def web_data_dir() -> Path:
    """Where WebView2 keeps the pages' cookies, settings and cache: on this PC only."""
    return _own_dir() / "data"


def _forget_mark() -> Path:
    """While this file exists, the data folder is to be deleted before it is used again."""
    return _own_dir() / "forget"


def forget_web_data() -> None:
    """Have everything the pages stored deleted: now if possible, else before the next use.

    The folder is locked while a page is open and for a moment after, so it is marked
    first. No page may be open.
    """
    if web_data_dir().is_dir():
        _forget_mark().touch()
        clean_web_data()


def clean_web_data() -> None:
    """Delete the data folder if it was marked; do nothing while something still uses it."""
    folder, old, mark = web_data_dir(), _own_dir() / "old", _forget_mark()
    if old.is_dir():
        shutil.rmtree(old, ignore_errors=True)
    if not mark.is_file() or old.exists():
        return
    try:
        if folder.exists():
            folder.rename(old)  # all or nothing: never half a folder under a running browser
        mark.unlink()
    except OSError:
        return
    shutil.rmtree(old, ignore_errors=True)


def prepare_environment() -> None:
    """Fix which browser Qt uses and where it keeps its data. Call before a page is made.

    Variables set by someone else must not choose another browser or switch off its
    protections, so they are taken out of this process.
    """
    clean_web_data()
    for name in [name for name in os.environ if name.upper().startswith(OVERRIDES)]:
        del os.environ[name]
    os.environ["QT_WEBVIEW_PLUGIN"] = "webview2"
    os.environ["WEBVIEW2_USER_DATA_FOLDER"] = str(web_data_dir())


class PageView(QtWidgets.QWidget):
    """The page at one address. Make a new one for another address.

    Args:
        url: From ``printer_address.printer_url``.
        parent: The Printers tab.

    Raises:
        ValueError: ``url`` isn't a web address.

    Signals:
        loaded(): The page is there.
        failed(): The printer didn't answer, or not in time, or its page won't stay on it.
        left(str): The page tried to go to this address, which isn't the printer's. It
            was stopped, and the page is still the printer's.

    Invariants:
        Loads nothing before ``load``.
    """

    loaded = QtCore.Signal()
    failed = QtCore.Signal()
    left = QtCore.Signal(str)

    def __init__(self, url: str, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._url = url
        self._origin = origin(url)
        if self._origin is None:  # every address without one would count as the printer's
            raise ValueError("not a web address")
        prepare_environment()
        from PySide6 import QtWebView

        self._loaded = False
        self._returns = 0
        self._status = QtWebView.QWebViewLoadingInfo.LoadStatus
        self._view = QtWebView.QWebView()
        attribute = QtWebView.QWebViewSettings.WebAttribute
        self._view.settings().setAttribute(attribute.AllowFileAccess, False)
        self._view.settings().setAttribute(attribute.JavaScriptEnabled, True)
        self._view.urlChanged.connect(self._url_changed)
        self._view.loadingChanged.connect(self._loading_changed)
        column = QtWidgets.QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(QtWidgets.QWidget.createWindowContainer(self._view, self))
        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(LOAD_TIMEOUT_MS)
        self._timer.timeout.connect(self._gave_up)

    def load(self) -> None:
        """Load the printer's page, or load it again."""
        self._returns = 0
        self._start()

    def _start(self) -> None:
        self._loaded = False
        self._timer.start()
        self._view.setUrl(QtCore.QUrl(self._url))

    def _url_changed(self, url: QtCore.QUrl) -> None:
        """The page is about to go somewhere: stop it unless that is on the printer.

        Qt says so before anything shows, so another site never appears, though its request
        may have been sent by then. An address that Qt can't read arrives as "": the
        browser may well understand it, so it is stopped too.
        """
        address = url.toEncoded().toStdString()
        if address == "about:blank" or origin(address) == self._origin:
            return
        self._view.stop()
        self.left.emit(address)

    def _loading_changed(self, info: QWebViewLoadingInfo) -> None:
        address = info.url().toEncoded().toStdString()
        if origin(address) != self._origin:
            if info.status() == self._status.Succeeded and address != "about:blank":
                self._come_back()
            return
        if info.status() == self._status.Succeeded:
            self._timer.stop()
            self._loaded = True
            self.loaded.emit()
        elif info.status() == self._status.Failed and not self._loaded:
            # Once the page is there, a failure is a download or a link of its own.
            self._timer.stop()
            self.failed.emit()

    def _come_back(self) -> None:
        """Another site's page wasn't stopped in time: back to the printer, but not forever."""
        self._returns += 1
        if self._returns > MAX_RETURNS:
            self._timer.stop()
            self._gave_up()
        else:
            self._start()

    def _gave_up(self) -> None:
        self._view.stop()
        self.failed.emit()
