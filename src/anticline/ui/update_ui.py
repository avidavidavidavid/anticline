"""The update check in the window: when to ask, and the strip that tells (ADR-0028).

Context:
    ``anticline.updates`` asks GitHub; this module decides when, on a thread of its own,
    and shows the news in a strip under the top bar. The answer is remembered in the
    user's preferences, so the strip is there at every start of that day without asking
    again. The app starts the check itself (``ui.app``); a window made by a test or a
    smoke run never does.
"""

from __future__ import annotations

import concurrent.futures
import datetime
import logging
import threading
from collections.abc import Callable

import msgspec
from PySide6 import QtCore, QtWidgets

from anticline import __version__
from anticline.settings.prefs import UpdatePrefs
from anticline.ui.notice_bar import NoticeBar
from anticline.ui.theme import TOKENS, Tokens
from anticline.updates import (
    UpdateCheckError,
    Version,
    current_version,
    newest_release,
    version_to_offer,
)

log = logging.getLogger(__name__)

POLL_MS = 200
"""How often the window looks whether GitHub has answered."""


class UpdateNotice(NoticeBar):
    """The strip that says there is a newer version: Download, Not today, Ignore this update.

    Args:
        parent: The window's central widget.
        tokens: Design tokens.
    """

    def __init__(self, parent: QtWidgets.QWidget | None = None, tokens: Tokens = TOKENS) -> None:
        super().__init__(parent, tokens)
        self.setObjectName("UpdateNotice")
        self.setAccessibleName("Update")
        self.download_button = self._add_button("Download", "Open the download page")
        self.later_button = self._add_button("Not today", "Say it again tomorrow")
        self.ignore_button = self._add_button(
            "Ignore this update", "Say nothing until there is an even newer version"
        )

    def _add_button(self, text: str, tip: str) -> QtWidgets.QToolButton:
        """Add a button before the close button."""
        button = QtWidgets.QToolButton(self)
        button.setObjectName("NoticeAction")
        button.setText(text)
        button.setToolTip(tip)
        button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.row.insertWidget(self.row.count() - 1, button)
        return button


class UpdateChecker(QtCore.QObject):
    """Asks for the newest version in the background and runs the strip's buttons.

    Args:
        window: The main window; messages belong to it.
        notice: The strip.
        load: Gets what is remembered (``UpdatePrefs``).
        save: Remembers it.
        open_page: Opens a web page in the browser; False if that failed.
        tell: Shows a message (title, text); for a check the user asked for.
        find: Finds the newest version (``updates.newest_release``); replaced in tests.
        today: The user's date; replaced in tests.
    """

    def __init__(
        self,
        window: QtWidgets.QWidget,
        notice: UpdateNotice,
        *,
        load: Callable[[], UpdatePrefs],
        save: Callable[[UpdatePrefs], None],
        open_page: Callable[[str], bool],
        tell: Callable[[str, str], None],
        find: Callable[[Version], Version | None] = newest_release,
        today: Callable[[], datetime.date] = datetime.date.today,
    ) -> None:
        super().__init__(window)
        self._notice = notice
        self._load, self._save = load, save
        self._open_page, self._tell = open_page, tell
        self._find, self._today = find, today
        self._offered: Version | None = None
        self._asked_for = False
        self._answer: concurrent.futures.Future[Version | None] | None = None
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self._poll)
        notice.download_button.clicked.connect(self._download)
        notice.later_button.clicked.connect(self._not_today)
        notice.ignore_button.clicked.connect(self._ignore)

    def at_startup(self) -> None:
        """Tell about a newer version; ask GitHub first if it wasn't asked today.

        Does nothing if the user switched it off in Preferences.
        """
        known = self._load()
        if not known.at_startup:
            return
        if known.checked_on == self._today().isoformat():
            self._offer()
        else:
            self._ask()

    def now(self) -> None:
        """Check because the user asked (menu): always ask GitHub, and always answer."""
        self._asked_for = True
        self._ask()

    def _ask(self) -> None:
        """Ask GitHub on a thread; ``_poll`` picks up the answer. One question at a time."""
        current = current_version()
        if current is None:
            if self._asked_for:
                self._asked_for = False
                self._tell("Check for updates", "This is not a released version of Anticline.")
            return
        if self._answer is not None:
            return
        answer: concurrent.futures.Future[Version | None] = concurrent.futures.Future()

        def run() -> None:
            try:
                answer.set_result(self._find(current))
            except BaseException as exc:
                answer.set_exception(exc)

        self._answer = answer
        # A daemon: closing the app doesn't wait for the network.
        threading.Thread(target=run, name="anticline-updates", daemon=True).start()
        self._timer.start()

    def _poll(self) -> None:
        answer = self._answer
        if answer is None or not answer.done():
            return
        self._timer.stop()
        self._answer = None
        asked_for, self._asked_for = self._asked_for, False
        today = self._today().isoformat()
        try:
            newest = answer.result()
        except Exception as exc:
            if not isinstance(exc, UpdateCheckError):
                log.error("the update check failed", exc_info=exc)
            else:
                log.info("no update check: %s", exc)
                if exc.answered:  # once a day, also if the answer was no use
                    self._remember(checked_on=today)
            if asked_for:
                why = str(exc) if isinstance(exc, UpdateCheckError) else "something went wrong"
                self._tell("Check for updates", f"The check didn't work: {why}.")
            return
        self._remember(checked_on=today, found=str(newest) if newest is not None else "")
        log.info("update check: %s", f"{newest} is available" if newest else "up to date")
        if asked_for and newest is None:
            self._tell("Check for updates", f"Anticline {__version__} is the newest version.")
        self._offer(asked_for)

    def _remember(self, **changes: str) -> None:
        self._save(msgspec.structs.replace(self._load(), **changes))

    def _offer(self, asked_for: bool = False) -> None:
        """Show the strip if there is something to tell; ``asked_for`` shows it regardless."""
        known = self._load()
        if asked_for:
            known = msgspec.structs.replace(known, quiet_on="", ignored="")
        self._offered = version_to_offer(known, self._today())
        self._notice.show_text(
            f"Anticline {self._offered} is available. You have {__version__}."
            if self._offered is not None
            else ""
        )

    def _download(self) -> None:
        """Open the release's page; its address comes from us, never from an answer."""
        if self._offered is None:
            return
        page = self._offered.page
        if self._open_page(page):
            self._notice.clear()
        else:
            self._tell("Check for updates", f"The browser didn't open. The page is:\n{page}")

    def _not_today(self) -> None:
        self._remember(quiet_on=self._today().isoformat())
        self._notice.clear()

    def _ignore(self) -> None:
        if self._offered is not None:
            self._remember(ignored=str(self._offered))
        self._notice.clear()
