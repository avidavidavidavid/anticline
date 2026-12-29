"""The Printers tab: the selected printer's own web page (ADR-0029).

Context:
    Owner (2026-12-29): Fluidd in the Printers tab, with its address in the printer's
    settings. Klipper printers serve such a page (Fluidd or Mainsail). Bambu Lab printers
    don't, so the tab says that, and still takes an address for people who run a tool
    that has a page. Nothing is loaded before the user opens the tab.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

from PySide6 import QtCore, QtWidgets

from anticline.settings.printer_address import PrinterAddressError, origin, printer_url
from anticline.ui.notice_bar import NoticeBar
from anticline.ui.theme import TOKENS, Tokens
from anticline.ui.web_view import PageView, can_show_pages, clean_web_data, forget_web_data

EXAMPLE: Final = "192.168.1.50"
WEBVIEW2_PAGE: Final = "https://developer.microsoft.com/microsoft-edge/webview2/"
MAX_LINK_CHARS: Final = 2000
"""A longer address that a page wanted to go to isn't offered to the browser."""
CLEAN_DELAY_MS: Final = 4000
"""How long the browser may need to let go of its folder after the page is closed."""
UNUSED_AFTER_MS: Final = 5 * 60_000
"""How long the page stays loaded after the user left the tab. Its camera picture keeps half
a processor core and the printer busy; long enough for an upload that was started there."""

CONNECTING_TITLE: Final = "Connecting to the printer…"
ASK_TITLE: Final = "Show your printer's page here"
ASK_TEXT: Final = (
    "Enter the IP address of the printer's Fluidd or Mainsail page. The printer shows it in "
    "its network settings, and it is what you type in your browser to open the page."
)
BAMBU_TITLE: Final = "This printer has no page of its own"
BAMBU_TEXT: Final = (
    "Bambu Lab printers have no web page that could be shown here. Use Bambu Studio or Bambu "
    "Handy to watch and control them.\n\nIf you run a tool that has a page for your printer, "
    "such as Home Assistant, you can enter its address."
)
FAILED_TITLE: Final = "No answer from the printer"
FAILED_TEXT: Final = (
    "Is the printer switched on, on the same network as this PC, and is this still its address?"
)
MISSING_TITLE: Final = "This PC can't show the page here"
MISSING_TEXT: Final = (
    "Showing web pages inside Anticline needs Microsoft Edge WebView2, which isn't installed. "
    "You can open the page in your browser instead."
)
CHANGE_TITLE: Final = "Change the address"


@dataclass(frozen=True, slots=True)
class PagePrinter:
    """The printer the tab is about.

    Attributes:
        id: The machine config's id.
        name: What it is called in the printer list.
        has_page: Whether printers of this kind serve a page themselves.
        address: From ``printer_address``, or "".
    """

    id: str
    name: str
    has_page: bool
    address: str


def site_name(scheme: str, host: str, port: int) -> str:
    """A site as the user should read it: a long name keeps its end, which says whose it is."""
    host = host if len(host) <= 60 else f"\u2026{host[-60:]}"
    host = f"[{host}]" if ":" in host else host
    usual = port == {"http": 80, "https": 443}.get(scheme)
    return f"{scheme}://{host}" if usual else f"{scheme}://{host}:{port}"


class AddressEdit(QtWidgets.QWidget):
    """A field for a printer's address that says what is wrong with it.

    Args:
        address: The address to start with, or "".
        parent: The card or the settings dialog.

    Signals:
        saved(str): A valid address, or "" if the user emptied the field.
    """

    saved = QtCore.Signal(str)

    def __init__(
        self,
        address: str = "",
        parent: QtWidgets.QWidget | None = None,
        tokens: Tokens = TOKENS,
    ) -> None:
        super().__init__(parent)
        column = QtWidgets.QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        self.field = QtWidgets.QLineEdit(address)
        self.field.setPlaceholderText(f"for example {EXAMPLE}")
        self.field.setAccessibleName("Address of the printer's web page")
        self.field.setMinimumHeight(28)
        column.addWidget(self.field)
        self.problem = QtWidgets.QLabel()
        self.problem.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.problem.setStyleSheet(f"color: {tokens.axis_x}; font-size: 12px;")
        self.problem.setWordWrap(True)
        self.problem.hide()
        column.addWidget(self.problem)
        self._saved = address
        self.field.textEdited.connect(lambda _text: self._say(""))

    def set_address(self, address: str) -> None:
        """Show the stored address; whatever was typed is dropped."""
        self._saved = address
        self.field.setText(address)
        self._say("")

    def _say(self, problem: str) -> None:
        self.problem.setText(problem)
        self.problem.setVisible(bool(problem))

    def commit(self, *, required: bool = False) -> bool:
        """Take what was typed; False (and the reason shown) if it isn't an address.

        Args:
            required: Whether an empty field is a mistake too.
        """
        text = self.field.text().strip()
        url = ""
        if text or required:
            try:
                url = printer_url(text)
            except PrinterAddressError as exc:
                self._say(str(exc))
                return False
        self._say("")
        self.field.setText(url)
        if url != self._saved:
            self._saved = url
            self.saved.emit(url)
        return True


def address_group(edit: AddressEdit, *, has_page: bool) -> QtWidgets.QWidget:
    """The address with its title and explanation, for the printer settings dialog."""
    group = QtWidgets.QWidget()
    column = QtWidgets.QVBoxLayout(group)
    column.setContentsMargins(12, 4, 12, 8)
    column.setSpacing(4)
    title = QtWidgets.QLabel(
        "IP address of the printer (Fluidd or Mainsail)"
        if has_page
        else "Address of a web page for this printer (Bambu Lab printers have none themselves)"
    )
    title.setWordWrap(True)
    column.addWidget(title)
    column.addWidget(edit)
    note = QtWidgets.QLabel(
        "For the Printers tab. Kept in your preferences, never in the preset or in projects."
    )
    note.setObjectName("Caption")
    note.setWordWrap(True)
    column.addWidget(note)
    return group


class PrinterPage(QtWidgets.QWidget):
    """The tab: a strip with the printer and its address, and below it the page or a card.

    Args:
        open_page: Opens a web address in the user's browser; False if that failed.
        tokens: Design tokens.
        make_view: Makes the view of a page; replaced in tests.
        ready: Whether this PC can show pages; replaced in tests.

    Signals:
        address_changed(str, str): The user gave the printer with this id this address.

    Invariants:
        There is a page only while the tab has been opened for a printer with an address.
        It stays loaded for a while when the user goes to another tab
        (``UNUSED_AFTER_MS``), and goes when the printer or its address changes.
    """

    address_changed = QtCore.Signal(str, str)

    def __init__(
        self,
        open_page: Callable[[str], bool],
        tokens: Tokens = TOKENS,
        *,
        make_view: Callable[[str, QtWidgets.QWidget], PageView] = PageView,
        ready: Callable[[], bool] = can_show_pages,
    ) -> None:
        super().__init__()
        self._open_page = open_page
        self._make_view, self._ready = make_view, ready
        self._printer = PagePrinter("", "", True, "")
        self._open = False
        self._elsewhere = ""  # where the page last wanted to go
        self.view: PageView | None = None
        self._unused = QtCore.QTimer(self)
        self._unused.setSingleShot(True)
        self._unused.setInterval(UNUSED_AFTER_MS)
        self._unused.timeout.connect(self.close_page)

        column = QtWidgets.QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self._build_strip())
        self.notice = NoticeBar(self, tokens)
        self.elsewhere_button = QtWidgets.QToolButton(self.notice)
        self.elsewhere_button.setObjectName("NoticeAction")
        self.elsewhere_button.setText("Open in browser")
        self.elsewhere_button.clicked.connect(lambda: self._open_page(self._elsewhere))
        self.notice.row.insertWidget(1, self.elsewhere_button)
        column.addWidget(self.notice)
        self.stack = QtWidgets.QStackedWidget(self)
        self.stack.addWidget(self._build_card(tokens))
        column.addWidget(self.stack, 1)
        self._show_card(ASK_TITLE, ASK_TEXT)

    # ------------------------------------------------------------------ parts
    def _build_strip(self) -> QtWidgets.QWidget:
        """The printer, its address and the page's buttons.

        The address is outside the page on purpose: a page can look like anything, so
        this is where the user sees whose page it is.
        """
        self.strip = QtWidgets.QFrame(self)
        self.strip.setObjectName("PrinterStrip")
        self.strip.setFixedHeight(40)  # the same with and without buttons
        row = QtWidgets.QHBoxLayout(self.strip)
        row.setContentsMargins(14, 6, 10, 6)
        row.setSpacing(10)
        self.name_label = QtWidgets.QLabel()
        self.name_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.address_label = QtWidgets.QLabel()
        self.address_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.address_label.setObjectName("Caption")
        self.address_label.setMinimumWidth(40)  # a long name is cut, the buttons stay
        self.open_label = QtWidgets.QLabel("not encrypted")
        self.open_label.setObjectName("Caption")
        self.open_label.setToolTip(
            "The page comes over your network as plain http, as most printers send it. "
            "Someone on the same network could read or change it."
        )
        row.addWidget(self.name_label)
        row.addWidget(self.address_label)
        row.addWidget(self.open_label)
        row.addStretch(1)
        self.reload_button = self._strip_button("Reload", "Load the printer's page again")
        self.reload_button.clicked.connect(self.reload)
        self.browser_button = self._strip_button(
            "Open in browser",
            "Open the page in your browser. Links that open a new window only work there",
        )
        self.browser_button.clicked.connect(lambda: self._open_page(self._printer.address))
        self.change_button = self._strip_button("Change address", "Enter another address")
        self.change_button.clicked.connect(self.ask_for_address)
        for button in (self.reload_button, self.browser_button, self.change_button):
            row.addWidget(button)
        return self.strip

    def _strip_button(self, text: str, tip: str) -> QtWidgets.QToolButton:
        button = QtWidgets.QToolButton(self.strip)
        button.setObjectName("NoticeAction")
        button.setText(text)
        button.setToolTip(tip)
        button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        return button

    def _build_card(self, tokens: Tokens) -> QtWidgets.QWidget:
        """The card shown while there is no page: what is going on, and the address."""
        page = QtWidgets.QWidget()
        outer = QtWidgets.QVBoxLayout(page)
        outer.addStretch(2)
        card = QtWidgets.QFrame()
        card.setObjectName("PrinterCard")
        card.setFixedWidth(460)
        column = QtWidgets.QVBoxLayout(card)
        column.setContentsMargins(24, 20, 24, 20)
        column.setSpacing(12)
        self.card_title = QtWidgets.QLabel()
        self.card_title.setStyleSheet("font-size: 16px; font-weight: 600;")
        self.card_title.setWordWrap(True)
        self.card_text = QtWidgets.QLabel()
        self.card_text.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.card_text.setWordWrap(True)
        self.card_text.setStyleSheet(f"color: {tokens.text_muted};")
        self.address_edit = AddressEdit(parent=card, tokens=tokens)
        self.address_edit.saved.connect(self._address_typed)
        self.address_edit.field.returnPressed.connect(self._show_pressed)
        self.show_button = QtWidgets.QPushButton("Show page")
        self.show_button.setObjectName("CardButton")
        self.show_button.clicked.connect(self._show_pressed)
        self.get_button = QtWidgets.QPushButton("Get WebView2 from Microsoft")
        self.get_button.clicked.connect(lambda: self._open_page(WEBVIEW2_PAGE))
        self.forget_button = QtWidgets.QPushButton("Clear what the pages saved")
        self.forget_button.setToolTip(
            "Delete the cookies, settings and cache that printers' pages stored on this PC"
        )
        self.forget_button.clicked.connect(self._forget)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.show_button)
        row.addWidget(self.get_button)
        row.addStretch(1)
        row.addWidget(self.forget_button)
        for widget in (self.card_title, self.card_text, self.address_edit):
            column.addWidget(widget)
        column.addLayout(row)
        # Centred by stretches: with an alignment flag, Qt ignores how tall wrapped text gets.
        middle = QtWidgets.QHBoxLayout()
        middle.addStretch(1)
        middle.addWidget(card)
        middle.addStretch(1)
        outer.addLayout(middle)
        outer.addStretch(3)
        return page

    # ------------------------------------------------------------------ what is shown
    def set_printer(self, printer: PagePrinter) -> None:
        """Change what the tab is about; the page of another printer is closed."""
        if printer == self._printer:
            return
        self.close_page()
        self._printer = printer
        self.notice.clear()
        if self._open:
            self.open()

    def open(self) -> None:
        """The user opened the tab: show the page, loading it if it isn't there yet."""
        self._open = True
        self._unused.stop()
        self._refresh_strip()
        if self.view is not None:
            return
        address = self._printer.address
        if not address:
            if self._printer.has_page:
                self._show_card(ASK_TITLE, ASK_TEXT)
            else:
                self._show_card(BAMBU_TITLE, BAMBU_TEXT)
        elif not self._ready():
            self._show_card(MISSING_TITLE, MISSING_TEXT, button="")
            self.get_button.show()
        else:
            self._show_card(CONNECTING_TITLE, address, button="")
            self.view = view = self._make_view(address, self)
            view.loaded.connect(lambda: self._page_loaded(view))
            view.failed.connect(self._page_failed)
            view.left.connect(self._page_left)
            # WebView2 decides once, as it starts, whether its page can be seen, and a page
            # that thinks it can't doesn't start its camera (Fluidd). So the view isn't
            # hidden behind the card: until the page is there, it is one pixel in the corner.
            view.setGeometry(0, 0, 1, 1)
            view.show()
            view.load()

    def leave(self) -> None:
        """The user went to another tab. The page stays loaded for a while."""
        self._open = False
        if self.view is not None and not self._unused.isActive():
            self._unused.start()

    def close_page(self) -> None:
        """Close the page, and with it its connection to the printer."""
        if self.view is not None:
            view, self.view = self.view, None
            view.blockSignals(True)  # its last words are no longer about what is shown
            view.hide()
            self.stack.setCurrentIndex(0)
            self.stack.removeWidget(view)
            view.deleteLater()

    def reload(self) -> None:
        """Load the page again, also after it failed."""
        self.notice.clear()
        if self.view is not None:
            self.view.load()
        else:
            self.open()

    def ask_for_address(self) -> None:
        """Show the card to change the address; the page is closed."""
        self.close_page()
        self.notice.clear()
        self._show_card(CHANGE_TITLE, ASK_TEXT if self._printer.has_page else BAMBU_TEXT)
        self.forget_button.show()
        self.address_edit.field.setFocus()
        self.address_edit.field.selectAll()

    # ------------------------------------------------------------------ inside
    def _page_loaded(self, view: PageView) -> None:
        """The page is there: it takes the card's place (also after a reload)."""
        if self.stack.indexOf(view) < 0:
            self.stack.addWidget(view)
        self.stack.setCurrentWidget(view)

    def _refresh_strip(self) -> None:
        address = self._printer.address
        self.name_label.setText(self._printer.name)
        self.address_label.setText(address)
        self.open_label.setVisible(address.startswith("http://"))
        for button in (self.reload_button, self.browser_button, self.change_button):
            button.setVisible(bool(address))

    def _show_card(self, title: str, text: str, *, button: str = "Show page") -> None:
        """Show the card; without ``button`` there is no address to enter either."""
        self.card_title.setText(title)
        self.card_text.setText(text)
        self.address_edit.set_address(self._printer.address)
        self.address_edit.setVisible(bool(button))
        self.show_button.setText(button)
        self.show_button.setVisible(bool(button))
        self.get_button.hide()
        self.forget_button.hide()
        self.stack.setCurrentIndex(0)

    def _show_pressed(self) -> None:
        """The green button or Enter. An address that didn't change is simply tried again."""
        if self.address_edit.commit(required=True) and self.view is None:
            self.open()

    def _address_typed(self, address: str) -> None:
        self.address_changed.emit(self._printer.id, address)

    def _page_failed(self) -> None:
        self.close_page()
        self._show_card(FAILED_TITLE, FAILED_TEXT, button="Try again")

    def _page_left(self, address: str) -> None:
        """Say where the page wanted to go. Only the site is named: the rest can be anything."""
        where = origin(address) if len(address) <= MAX_LINK_CHARS else None
        self._elsewhere = address if where is not None else ""
        self.elsewhere_button.setVisible(where is not None)
        if where is None:
            self.notice.show_text(
                "The page wanted to open something that isn't this printer. That was stopped."
            )
        else:
            self.notice.show_text(
                f"The page wanted to go to {site_name(*where)}, which isn't this printer's "
                "address. That was stopped."
            )

    def _forget(self) -> None:
        self.close_page()
        forget_web_data()
        QtCore.QTimer.singleShot(CLEAN_DELAY_MS, self, clean_web_data)
        self.notice.show_text("What the printers' pages saved on this PC is being deleted.")
        self.elsewhere_button.hide()
