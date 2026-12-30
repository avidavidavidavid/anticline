"""The floating settings panel (ui-spec "Left floating panel").

Context:
    ADR-0003's screen-present canvas is a native surface, so no Qt widget can sit on
    top of it. The panel is therefore a frameless, translucent top-level tool window
    that follows the viewport (overlay-panel spike, research/overlay-panel-spike.md).
    Production fixes from the owner's hands-on test:

    - **max height with a scroll area**, so the panel never hangs below a short window;
    - **hide and re-place across snap and maximise**: a state change or a big one-step
      resize hides the panel until the geometry has settled, so it never flashes
      outside the window.

    Sections collapse to a flat title bar; the panel itself is generic and the main
    window fills the sections.
"""

from __future__ import annotations

from typing import Final

from PySide6 import QtCore, QtGui, QtWidgets

from anticline.ui.theme import TOKENS, Tokens

SHADOW_MARGIN: Final = 10
CORNER_INSET: Final = 4
"""Gap between the painted rounded edge and the content. A rectangle inset by at least
r·(1 - 1/√2) ≈ 3.5 px stays inside a 12 px corner, so nothing pokes out (owner review)."""
"""Transparent margin around the painted panel for its soft shadow, logical px."""
VIEWPORT_INSET: Final = 12
"""Gap between the viewport's top-left corner and the panel, logical px."""
SETTLE_MS: Final = 160
"""Delay before re-showing the panel after a snap, maximise or restore."""
JUMP_PX: Final = 48
"""A one-step resize bigger than this is treated as a snap or maximise."""


class PanelSection(QtWidgets.QWidget):
    """A titled section that collapses to its header bar.

    Signals:
        toggled(bool): The section opened (True) or closed.
    """

    toggled = QtCore.Signal(bool)

    def __init__(self, title: str, body: QtWidgets.QWidget, *, open_: bool = True) -> None:
        super().__init__()
        self.title = title
        column = QtWidgets.QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.header = QtWidgets.QPushButton(self)
        self.header.setObjectName("PanelHeader")
        self.header.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.header.clicked.connect(self.toggle)
        column.addWidget(self.header)
        self.body = body
        body.setObjectName("PanelBody")
        column.addWidget(body)
        self._open = open_
        self._summary = ""
        self._refresh()

    @property
    def is_open(self) -> bool:
        """True while the body is shown."""
        return self._open

    def set_summary(self, text: str) -> None:
        """Set the dim text shown after the title (e.g. the selected preset)."""
        self._summary = text
        self._refresh()

    def set_open(self, open_: bool) -> None:
        """Open or close the section."""
        if open_ != self._open:
            self._open = open_
            self._refresh()
            self.toggled.emit(open_)

    def toggle(self) -> None:
        """Flip open/closed."""
        self.set_open(not self._open)

    def _refresh(self) -> None:
        chevron = "▾" if self._open else "▸"
        summary = f"   {self._summary}" if self._summary else ""
        self.header.setText(f"{chevron}  {self.title}{summary}")
        self.header.setAccessibleName(self.title)
        self.body.setVisible(self._open)


class FloatingPanel(QtWidgets.QWidget):
    """Translucent, rounded panel window pinned to the viewport's top-left corner.

    Args:
        window: The main window (the panel's owner, so it stays above it).
        anchor: The viewport widget the panel follows.
        tokens: Design tokens.
    """

    def __init__(
        self, window: QtWidgets.QWidget, anchor: QtWidgets.QWidget, tokens: Tokens = TOKENS
    ) -> None:
        super().__init__(
            window, QtCore.Qt.WindowType.Tool | QtCore.Qt.WindowType.FramelessWindowHint
        )
        self._t = tokens
        self.anchor = anchor
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating)
        outer = QtWidgets.QVBoxLayout(self)
        edge = SHADOW_MARGIN + CORNER_INSET
        outer.setContentsMargins(edge, edge, edge, edge)
        self.scroll_area = QtWidgets.QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.scroll_area.viewport().setAutoFillBackground(False)
        self.content = QtWidgets.QWidget()
        self.content.setAutoFillBackground(False)
        self._column = QtWidgets.QVBoxLayout(self.content)
        self._column.setContentsMargins(4, 6, 4, 8)
        self._column.setSpacing(2)
        self._column.addStretch(1)
        self.scroll_area.setWidget(self.content)
        outer.addWidget(self.scroll_area)
        self.sections: list[PanelSection] = []

    def add_section(self, section: PanelSection) -> PanelSection:
        """Append a section and re-fit the panel when it opens or closes."""
        self._column.insertWidget(self._column.count() - 1, section)
        section.toggled.connect(lambda _open: self.refit())
        self.sections.append(section)
        self.refit()
        return section

    def wanted_height(self) -> int:
        """Content height, capped so the panel fits inside the viewport."""
        self.content.adjustSize()
        content_h = self.content.sizeHint().height()
        available = max(self.anchor.height() - 2 * VIEWPORT_INSET, 80)
        return min(content_h, available) + 2 * (SHADOW_MARGIN + CORNER_INSET)

    def refit(self) -> None:
        """Resize to the content (capped) and move to the anchor corner."""
        self.resize(self._t.panel_width + 2 * SHADOW_MARGIN, self.wanted_height())
        self.follow()

    def expected_pos(self) -> QtCore.QPoint:
        """Global position of the panel window for the anchor's current geometry."""
        offset = VIEWPORT_INSET - SHADOW_MARGIN
        return self.anchor.mapToGlobal(QtCore.QPoint(offset, offset))

    def follow(self) -> None:
        """Move to the anchor corner (only when both are visible)."""
        if self.anchor.isVisible() and self.isVisible():
            target = self.expected_pos()
            if self.pos() != target:
                self.move(target)

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:  # noqa: N802
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        m = SHADOW_MARGIN
        rect = QtCore.QRectF(self.rect()).adjusted(m, m, -m, -m)
        radius = float(self._t.panel_radius)
        for i in range(m, 0, -1):  # soft shadow: expanding low-alpha rings
            alpha = int(34 * (1 - i / m) ** 2)
            p.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0, alpha), 1))
            p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(rect.adjusted(-i, -i, i, i), radius + i, radius + i)
        p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 18), 1))
        p.setBrush(QtGui.QColor(*self._t.panel_fill_rgba))
        p.drawRoundedRect(rect, radius, radius)
        p.end()


class FloatingToolbar(QtWidgets.QWidget):
    """The plate toolbar: a pill of icon buttons floating at the viewport's top centre.

    Context:
        Like the panel, a separate frameless translucent tool window, because no Qt
        widget can sit over the screen-present canvas (ADR-0003). ``PanelTracker``
        keeps it in place.

    Args:
        window: The main window (owner).
        anchor: The viewport widget it follows.
        tokens: Design tokens.
    """

    def __init__(
        self, window: QtWidgets.QWidget, anchor: QtWidgets.QWidget, tokens: Tokens = TOKENS
    ) -> None:
        super().__init__(
            window, QtCore.Qt.WindowType.Tool | QtCore.Qt.WindowType.FramelessWindowHint
        )
        self._t = tokens
        self.anchor = anchor
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.row = QtWidgets.QHBoxLayout(self)
        edge = SHADOW_MARGIN + CORNER_INSET
        self.row.setContentsMargins(edge + 4, edge, edge + 4, edge)
        self.row.setSpacing(2)
        self.buttons: dict[str, QtWidgets.QToolButton] = {}

    def add_button(
        self, key: str, icon: QtGui.QIcon, tooltip: str, *, checkable: bool = False
    ) -> QtWidgets.QToolButton:
        """Append an icon button (its own parent from the start: no flashing window)."""
        button = QtWidgets.QToolButton(self)
        button.setIcon(icon)
        button.setIconSize(QtCore.QSize(18, 18))
        button.setToolTip(tooltip)
        button.setAccessibleName(tooltip.split(":")[0])
        button.setCheckable(checkable)
        button.setAutoRaise(True)
        button.setFixedSize(32, 32)
        button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.row.addWidget(button)
        self.buttons[key] = button
        return button

    def expected_pos(self) -> QtCore.QPoint:
        """Global position: centred horizontally, ``VIEWPORT_INSET`` below the top."""
        self.adjustSize()
        x = (self.anchor.width() - self.width()) // 2
        return self.anchor.mapToGlobal(QtCore.QPoint(x, VIEWPORT_INSET - SHADOW_MARGIN))

    def refit(self) -> None:
        """Move to the top centre of the anchor (only when both are visible)."""
        if self.anchor.isVisible() and self.isVisible():
            target = self.expected_pos()
            if self.pos() != target:
                self.move(target)

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:  # noqa: N802
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        m = SHADOW_MARGIN
        rect = QtCore.QRectF(self.rect()).adjusted(m, m, -m, -m)
        radius = rect.height() / 2
        p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 18), 1))
        p.setBrush(QtGui.QColor(*self._t.panel_fill_rgba))
        p.drawRoundedRect(rect, radius, radius)
        p.end()


class PanelTracker(QtCore.QObject):
    """Keeps the panel glued to the viewport through moves, resizes and state changes.

    Args:
        panel: The floating panel.
        window: The main window.
    """

    def __init__(self, panel: FloatingPanel, window: QtWidgets.QWidget) -> None:
        super().__init__(window)
        self.panel = panel
        self.followers: list[FloatingPanel | FloatingToolbar] = [panel]
        """Every floating window kept glued to the viewport (panel, toolbars)."""
        self._workspaces: dict[QtWidgets.QWidget, frozenset[str]] = {panel: frozenset({"Prepare"})}
        """Which workspaces each follower is shown in (the panel: Prepare only)."""
        self.window = window
        self.workspace = "Prepare"
        """The workspace on screen; only its followers are shown."""
        self._last_size = window.size()
        self._settle = QtCore.QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(SETTLE_MS)
        self._settle.timeout.connect(self._reshow)
        window.installEventFilter(self)
        panel.anchor.installEventFilter(self)

    def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:  # noqa: N802
        kind = event.type()
        e = QtCore.QEvent.Type
        if kind == e.WindowStateChange and watched is self.window:
            self._hide_until_settled()
        elif kind == e.Resize and watched is self.window:
            size = self.window.size()
            jump = max(
                abs(size.width() - self._last_size.width()),
                abs(size.height() - self._last_size.height()),
            )
            self._last_size = size
            if jump > JUMP_PX:
                self._hide_until_settled()
            elif not self._settle.isActive():
                self._refit_all()
        elif kind in (e.Move, e.Resize) and not self._settle.isActive():
            self._refit_all()
        elif kind == e.Hide and watched is self.window:
            self._hide_all()
        elif kind == e.Show and watched is self.window:
            self._hide_until_settled()
        return False

    @property
    def enabled(self) -> bool:
        """True if anything is shown in the current workspace."""
        return bool(self._active())

    def add_follower(
        self, follower: FloatingPanel | FloatingToolbar, workspaces: tuple[str, ...] = ("Prepare",)
    ) -> None:
        """Keep another floating window glued to the viewport, shown in ``workspaces``."""
        self.followers.append(follower)
        self._workspaces[follower] = frozenset(workspaces)
        if self.workspace in workspaces and self.window.isVisible():
            follower.show()
            follower.refit()

    def _active(self) -> list[FloatingPanel | FloatingToolbar]:
        """The followers that belong to the current workspace."""
        return [f for f in self.followers if self.workspace in self._workspaces[f]]

    def _refit_all(self) -> None:
        for follower in self._active():
            follower.refit()

    def _hide_all(self) -> None:
        for follower in self.followers:
            follower.hide()

    def _hide_until_settled(self) -> None:
        self._hide_all()
        self._settle.start()

    def _reshow(self) -> None:
        if self.window.isVisible() and not self.window.isMinimized():
            for follower in self._active():
                follower.show()
                follower.refit()

    def set_workspace(self, name: str) -> None:
        """Show the floating windows of workspace ``name`` and hide the others."""
        self.workspace = name
        self._settle.stop()
        self._hide_all()
        self._reshow()
