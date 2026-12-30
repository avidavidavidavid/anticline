"""The top bar (ui-spec "Top bar"): file actions, workspace tabs, Slice and output.

Context:
    - Left: app mark and name, then New, Open, Save, Import, Settings, Undo, Redo.
      Each is icon-only at rest and slides its name open on hover or keyboard focus.
    - Centre: Prepare | Preview | Printers, fixed at the bar's horizontal centre so
      expanding labels never move them (owner feedback).
    - Right: Slice, whose menu also slices all plates (ADR-0027), and an output split
      button whose menu picks the destination.

    Narrow windows (owner feedback, 2026-12-05, e.g. a half-screen snap): the bar
    degrades in steps until nothing overlaps: the tabs collapse into one "Prepare ▾"
    menu, then the app name hides, then the Slice and output buttons shorten their
    texts. Hover labels only open when the opened label would not reach the tabs.

    Actions whose features don't exist yet stay enabled (so hover labels work); a click
    shows a tooltip naming the stage that brings them.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Final

from PySide6 import QtCore, QtGui, QtSvg, QtWidgets

from anticline.ui.assets import LOADING_FRAMES, TOP_BAR_LOGO, tinted
from anticline.ui.icons import svg_markup
from anticline.ui.theme import TOKENS, Tokens

WORKSPACES: Final = ("Prepare", "Preview", "Printers")

LABEL_ANIM_MS: Final = 220
"""Hover-label open/close duration (owner: a little slower than the mockup's 150 ms)."""
COLLAPSED_PX: Final = 32
"""Width of an icon-only top-bar button."""
ICON_PX: Final = 18
GAP_PX: Final = 16
"""Smallest gap kept between the side groups and the tabs."""

# (icon, label, tooltip, ready)
FILE_ACTIONS: Final = (
    (
        "new",
        "New",
        "New project: start an empty plate with the current presets (Ctrl+N).",
        True,
    ),
    (
        "open",
        "Open",
        "Open project: load a saved .anticline project (Ctrl+O). Its embedded models are "
        "re-imported in a separate, contained process.",
        True,
    ),
    (
        "save",
        "Save",
        "Save project: save the plate, its source models and setting overrides in one "
        ".anticline file (Ctrl+S; Ctrl+Shift+S saves as a new file).",
        True,
    ),
    (
        "import_model",
        "Import",
        "Import model: add STEP, IGES, BREP, STL or OBJ files to the plate (Ctrl+I). Each file "
        "opens in a separate, contained process; solids become parts, open surfaces anchors.",
        True,
    ),
    (
        "settings",
        "Settings",
        "Preferences: how Anticline behaves for you, such as how the Anchor face tool picks "
        "surfaces on meshes. Printer, filament and process settings are in the side panel.",
        True,
    ),
    ("undo", "Undo", "Undo the last change to the plate (Ctrl+Z).", True),
    ("redo", "Redo", "Redo the change you just undid (Ctrl+Y).", True),
)

# (full label, short label for narrow windows, tooltip, ready)
OUTPUTS: Final = (
    (
        "Export G-code file",
        "Export",
        "Write plain .gcode for the printer's SD card (Ctrl+E). Slice the plate first.",
        True,
    ),
    (
        "Export all plates",
        "Export all",
        "Write one plain .gcode file per plate into a folder of your choice. Slice all of "
        "them first (the arrow on Slice plate).",
        True,
    ),
    (
        "Export air-print test G-code",
        "Air test",
        "Write the S11 air-print test: the print raised 10 mm with no extrusion and the bed "
        "unheated, to watch the start sequence and motion safely. Unload the filament first.",
        True,
    ),
    (
        "Export models (STEP or STL)",
        "Models",
        "Save the parts on this plate as one STEP or STL file, placed as on the bed. No slicing "
        "needed. STEP keeps the exact shapes of parts that came from CAD.",
        True,
    ),
    ("Send to printer", "Send", "Upload to a printer in your system config (phase 5).", False),
)
MODELS_OUTPUT: Final = 3
"""Index of "Export models" in ``OUTPUTS``: the entry that doesn't need a slice."""


SLICE_ALL_TOOLTIP: Final = (
    "Slice every plate that has parts on it, one after the other. Plates that are already "
    "sliced are skipped."
)


def svg_icon(name: str, color: str, size_px: int = ICON_PX) -> QtGui.QIcon:
    """Render a top-bar icon in ``color`` (sharp on high-DPI screens)."""
    renderer = QtSvg.QSvgRenderer(QtCore.QByteArray(svg_markup(name, color, size_px)))
    scale = 3
    image = QtGui.QImage(
        size_px * scale, size_px * scale, QtGui.QImage.Format.Format_ARGB32_Premultiplied
    )
    image.fill(QtCore.Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(image)
    renderer.render(painter)
    painter.end()
    pixmap = QtGui.QPixmap.fromImage(image)
    pixmap.setDevicePixelRatio(scale)
    return QtGui.QIcon(pixmap)


def _explain(widget: QtWidgets.QWidget) -> None:
    """Show a not-yet-available control's tooltip right away, below it."""
    QtWidgets.QToolTip.showText(
        widget.mapToGlobal(QtCore.QPoint(0, widget.height() + 4)), widget.toolTip(), widget
    )


class HoverLabelButton(QtWidgets.QToolButton):
    """Icon button whose name slides open beside the icon on hover or focus.

    Args:
        icon: Icon at rest.
        hover_icon: Icon while hovered or focused.
        label: The name shown when open.
        tooltip: Verbose description.
        parent: Parent widget.
        can_expand: Asked with the extra width before opening; False keeps it closed.
        tokens: Design tokens.
    """

    def __init__(
        self,
        icon: QtGui.QIcon,
        hover_icon: QtGui.QIcon,
        label: str,
        tooltip: str,
        parent: QtWidgets.QWidget,
        can_expand: Callable[[int], bool] = lambda _extra: True,
        tokens: Tokens = TOKENS,
    ) -> None:
        super().__init__(parent)
        self._icon, self._hover_icon = icon, hover_icon
        self._label = label
        self._can_expand = can_expand
        self._t = tokens
        self._expanded = False
        self._keyboard_focus = False
        """True only for focus reached with Tab/Shift+Tab (owner: New stuck highlighted)."""
        self.setToolTip(tooltip)
        self.setAccessibleName(label)
        self.setFixedSize(COLLAPSED_PX, 32)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.TabFocus)
        self._anim = QtCore.QVariantAnimation(self)
        self._anim.setDuration(LABEL_ANIM_MS)
        self._anim.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(lambda v: self.setFixedWidth(int(v)))

    @property
    def label(self) -> str:
        """The button's name."""
        return self._label

    @property
    def label_visible(self) -> bool:
        """True while the label is open or opening."""
        return self._expanded

    def expanded_width(self) -> int:
        """Width with the label fully open."""
        return 7 + ICON_PX + 6 + self.fontMetrics().horizontalAdvance(self._label) + 10

    def set_expanded(self, on: bool, *, animate: bool = True) -> None:
        """Open or close the label (opening is refused when ``can_expand`` says no room)."""
        if on and not self._can_expand(self.expanded_width() - COLLAPSED_PX):
            on = False
        if on == self._expanded:
            return
        self._expanded = on
        end = self.expanded_width() if on else COLLAPSED_PX
        self._anim.stop()
        if animate:
            self._anim.setStartValue(self.width())
            self._anim.setEndValue(end)
            self._anim.start()
        else:
            self.setFixedWidth(end)

    def enterEvent(self, event: QtGui.QEnterEvent) -> None:  # noqa: N802 (Qt override)
        self.set_expanded(True)
        super().enterEvent(event)

    def leaveEvent(self, event: QtCore.QEvent) -> None:  # noqa: N802
        self.set_expanded(self._keyboard_focus)
        super().leaveEvent(event)

    def focusInEvent(self, event: QtGui.QFocusEvent) -> None:  # noqa: N802
        # Only keyboard navigation counts: when the window is activated Qt focuses the
        # first button, which must not light it up (owner review).
        reason = event.reason()
        self._keyboard_focus = reason in (
            QtCore.Qt.FocusReason.TabFocusReason,
            QtCore.Qt.FocusReason.BacktabFocusReason,
        )
        if self._keyboard_focus:
            self.set_expanded(True)
        super().focusInEvent(event)

    def focusOutEvent(self, event: QtGui.QFocusEvent) -> None:  # noqa: N802
        self._keyboard_focus = False
        self.set_expanded(self.underMouse())
        super().focusOutEvent(event)

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:  # noqa: N802
        # Painted by hand: QToolButton centres icon+text, which would slide the icon
        # out of view while the width animates. Here the icon stays put and the label
        # is revealed by the growing width.
        t = self._t
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        active = self.underMouse() or self._keyboard_focus or self.isDown()
        if active:
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(QtGui.QColor(t.surface))
            p.drawRoundedRect(QtCore.QRectF(self.rect()), t.radius, t.radius)
        icon = self._hover_icon if active else self._icon
        top = (self.height() - ICON_PX) // 2
        icon.paint(p, QtCore.QRect(7, top, ICON_PX, ICON_PX))
        if self.width() > COLLAPSED_PX + 2:
            p.setClipRect(QtCore.QRect(0, 0, self.width() - 4, self.height()))
            p.setPen(QtGui.QColor(t.text if active else t.text_muted))
            p.setFont(self.font())
            text_rect = QtCore.QRect(7 + ICON_PX + 6, 0, 400, self.height())
            p.drawText(text_rect, int(QtCore.Qt.AlignmentFlag.AlignVCenter), self._label)
        p.end()


class AppMark(QtWidgets.QLabel):
    """The owner's single-colour logo, tinted for the dark top bar; it animates while busy.

    Context:
        Owner wishlist (2026-12-06): the logo doubles as the loading indicator.
        While ``set_busy(True)`` it steps through ``LOADING_FRAMES`` every
        ``FRAME_MS``; otherwise it shows ``TOP_BAR_LOGO``. The pixmaps are tinted
        once, up front, so each step only swaps a pixmap.
    """

    FRAME_MS: Final = 250
    """Time per loading frame, ms."""

    clicked = QtCore.Signal()
    """The logo was clicked (the window opens its menu: Report bug, log folders)."""

    def __init__(self, color: str, parent: QtWidgets.QWidget, size_px: int = 22) -> None:
        super().__init__(parent)
        self.setFixedSize(size_px, size_px)
        ratio = max(parent.devicePixelRatioF(), 2.0)
        self._idle = tinted(TOP_BAR_LOGO, color, size_px, ratio)
        self._frames = [tinted(name, color, size_px, ratio) for name in LOADING_FRAMES]
        self._frame = 0
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(self.FRAME_MS)
        self._timer.timeout.connect(self._next_frame)
        self.setPixmap(self._idle)
        self.setScaledContents(False)
        self.setAccessibleName("Anticline")
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Anticline: report a bug (Ctrl+Shift+B), open the log folders")

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:  # noqa: N802 (Qt override)
        """A left click on the logo emits ``clicked``."""
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    @property
    def busy(self) -> bool:
        """True while the loading animation runs."""
        return self._timer.isActive()

    def set_busy(self, busy: bool) -> None:
        """Start the loading animation (from its first frame) or return to the logo."""
        if busy == self.busy:
            return
        if busy:
            self._frame = 0
            self.setPixmap(self._frames[0])
            self._timer.start()
        else:
            self._timer.stop()
            self.setPixmap(self._idle)

    def _next_frame(self) -> None:
        self._frame = (self._frame + 1) % len(self._frames)
        self.setPixmap(self._frames[self._frame])


class TopBar(QtWidgets.QWidget):
    """The window's top bar.

    Signals:
        workspace_changed(str): A tab was chosen ("Prepare", "Preview", "Printers").
    """

    workspace_changed = QtCore.Signal(str)

    def __init__(self, parent: QtWidgets.QWidget, tokens: Tokens = TOKENS) -> None:
        super().__init__(parent)
        self.setObjectName("TopBar")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(tokens.top_bar_height)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(12, 0, 12, 0)
        row.setSpacing(2)

        self.mark = AppMark(tokens.text, self)
        row.addWidget(self.mark)
        row.addSpacing(8)  # owner: a little more room between the mark and the name
        self.name_label = QtWidgets.QLabel("Anticline", self)
        self.name_label.setObjectName("AppName")
        row.addWidget(self.name_label)
        self._name_gap = QtWidgets.QSpacerItem(18, 1)
        row.addItem(self._name_gap)
        self.file_buttons: dict[str, HoverLabelButton] = {}
        for icon, label, tip, ready in FILE_ACTIONS:
            if icon == "undo":
                sep = QtWidgets.QFrame(self)
                sep.setFixedSize(1, 20)
                sep.setStyleSheet(f"background: {tokens.border};")
                row.addSpacing(6)
                row.addWidget(sep)
                row.addSpacing(6)
            button = HoverLabelButton(
                svg_icon(icon, tokens.text_muted),
                svg_icon(icon, tokens.text),
                label,
                tip,
                self,
                can_expand=self.can_expand,
                tokens=tokens,
            )
            if not ready:
                button.clicked.connect(lambda _checked=False, b=button: _explain(b))
            self.file_buttons[icon] = button
            row.addWidget(button)
        row.addStretch(1)

        # Like Orca's (owner, 2026-12-28): the button slices the plate you're on, its
        # menu can slice them all.
        self.slice_button = QtWidgets.QToolButton(self)
        self.slice_button.setObjectName("SliceButton")
        self.slice_button.setText("Slice plate")
        self.slice_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.slice_button.setToolTip(
            "Slice the plate into toolpaths and show them in Preview (Ctrl+R)"
        )
        slice_menu = QtWidgets.QMenu(self.slice_button)
        self.slice_plate_action = slice_menu.addAction("Slice plate")
        self.slice_all_action = slice_menu.addAction("Slice all")
        self.slice_all_action.setToolTip(SLICE_ALL_TOOLTIP)
        slice_menu.setToolTipsVisible(True)
        self.slice_button.setMenu(slice_menu)
        row.addWidget(self.slice_button)
        row.addSpacing(8)
        self.output_button = QtWidgets.QToolButton(self)
        self.output_button.setObjectName("OutputButton")
        self.output_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.output_button.setToolTip(
            "G-code needs a sliced plate; the models can be exported any time. The arrow shows "
            "every choice."
        )
        menu = QtWidgets.QMenu(self.output_button)
        self.output_actions: list[QtGui.QAction] = []
        """One menu action per ``OUTPUTS`` entry; the window connects the live ones."""
        for full, _short, tip, ready in OUTPUTS:
            action = menu.addAction(full)
            action.setToolTip(tip)
            action.setEnabled(ready)
            self.output_actions.append(action)
        menu.setToolTipsVisible(True)
        self.output_button.setMenu(menu)
        self._output_index = 0
        row.addWidget(self.output_button)

        # Full tabs float above the row, re-centred on every resize (owner feedback).
        self.tabs = QtWidgets.QWidget(self)
        tab_row = QtWidgets.QHBoxLayout(self.tabs)
        tab_row.setContentsMargins(0, 0, 0, 0)
        tab_row.setSpacing(4)
        self._tab_group = QtWidgets.QButtonGroup(self)
        self._tab_group.setExclusive(True)
        self.tab_buttons: dict[str, QtWidgets.QPushButton] = {}
        for title in WORKSPACES:
            tab = QtWidgets.QPushButton(title, self.tabs)
            tab.setObjectName("Tab")
            tab.setCheckable(True)
            tab.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            tab.clicked.connect(lambda _checked=False, t=title: self._choose(t))
            self._tab_group.addButton(tab)
            self.tab_buttons[title] = tab
            tab_row.addWidget(tab)
        self.tab_buttons["Prepare"].setChecked(True)

        # Compact form for narrow windows: one button with a menu of workspaces.
        self.compact_tabs = QtWidgets.QToolButton(self)
        self.compact_tabs.setObjectName("CompactTabs")
        self.compact_tabs.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.compact_tabs.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.compact_tabs.setToolTip("Workspace")
        compact_menu = QtWidgets.QMenu(self.compact_tabs)
        for title in WORKSPACES:
            action = compact_menu.addAction(title)
            action.triggered.connect(lambda _checked=False, t=title: self._choose(t))
        self.compact_tabs.setMenu(compact_menu)
        self.compact_tabs.setText("Prepare")
        self.compact_tabs.hide()
        self.level = 0
        """Current narrow-window step: 0 full tabs, 1 compact tabs, 2 + no app name,
        3 + short Slice and output texts."""
        self._apply_level(0)

    # ---------------------------------------------------------------- workspaces
    def _choose(self, title: str) -> None:
        self.tab_buttons[title].setChecked(True)
        self.compact_tabs.setText(title)
        self.workspace_changed.emit(title)

    def set_workspace(self, title: str) -> None:
        """Show ``title`` as the current workspace without emitting a signal."""
        self.tab_buttons[title].setChecked(True)
        self.compact_tabs.setText(title)

    # ---------------------------------------------------------------- layout
    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.relayout()

    def showEvent(self, event: QtGui.QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self.relayout()

    def set_outputs(self, *, sliced: bool, models: bool) -> None:
        """Enable what can be exported now.

        Args:
            sliced: A plate is sliced, so there is G-code to export.
            models: The active plate has parts, so there are models to export.
        """
        for i, (action, entry) in enumerate(zip(self.output_actions, OUTPUTS, strict=True)):
            action.setEnabled(entry[3] and (models if i == MODELS_OUTPUT else sliced))
        self.output_button.setEnabled(sliced or models)

    def _apply_level(self, level: int) -> None:
        self.level = level
        compact = level >= 1
        self.tabs.setVisible(not compact)
        self.compact_tabs.setVisible(compact)
        self.name_label.setVisible(level < 2)
        self._name_gap.changeSize(18 if level < 2 else 6, 1)
        full, short, _tip, _ready = OUTPUTS[self._output_index]
        self.output_button.setText(short if level >= 3 else full)
        self.slice_button.setText("Slice" if level >= 3 else "Slice plate")
        layout = self.layout()
        if layout is not None:
            layout.invalidate()
            layout.activate()

    def _active_tabs(self) -> QtWidgets.QWidget:
        return self.compact_tabs if self.level >= 1 else self.tabs

    def _left_edge(self) -> int:
        """Right edge of the left group (app mark, name, file buttons)."""
        return max(b.geometry().right() for b in self.file_buttons.values())

    def _right_edge(self) -> int:
        """Left edge of the right group (Slice, output)."""
        return self.slice_button.geometry().left()

    def _tabs_fit(self) -> bool:
        width = self._active_tabs().sizeHint().width()
        x = (self.width() - width) // 2
        return x >= self._left_edge() + GAP_PX and x + width <= self._right_edge() - GAP_PX

    def relayout(self) -> None:
        """Pick the widest step that fits, then centre the tabs."""
        for button in self.file_buttons.values():
            button.set_expanded(False, animate=False)
        for level in range(4):
            self._apply_level(level)
            if self._tabs_fit():
                break
        active = self._active_tabs()
        active.adjustSize()
        x = (self.width() - active.width()) // 2
        active.move(x, (self.height() - active.height()) // 2)
        active.raise_()

    def can_expand(self, extra: int) -> bool:
        """True if a hover label ``extra`` px wide fits without reaching the tabs."""
        tabs_left = self._active_tabs().geometry().left()
        return self._left_edge() + extra + GAP_PX <= tabs_left
