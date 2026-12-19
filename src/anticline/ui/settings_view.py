"""Settings rows generated from the catalog (ui-spec "Process" and "Setting rows").

Context:
    PLAN S4: "widgets are generated from the schema, never hand-built per setting".
    ``SettingsView`` lists the settings of some scopes from ``anticline.settings`` and
    edits them through a ``SettingsSession``:

    - **Quick Access** (Advanced off): only pinned settings, groups expanded;
    - **Advanced**: every setting; group headers are an accordion, all closed at
      first, at most one open (owner feedback);
    - **Search**: every matching setting, groups expanded;
    - each row: modified dot, label with a help card on hover (title, preset value,
      rule, description), a reset button while modified, an editor chosen by value
      type (number field, dropdown for choices, checkbox), the unit and a pin.

    The same view, without Quick Access, fills the filament and printer dialogs.
"""

from __future__ import annotations

import functools
import html
from collections.abc import Callable, Iterable
from typing import Final

from PySide6 import QtCore, QtGui, QtWidgets

from anticline.settings.catalog import Catalog
from anticline.settings.schema import Group, Scope, SettingDef, SettingError, SettingValue
from anticline.settings.session import SettingsSession
from anticline.ui.theme import TOKENS, Tokens
from anticline.ui.topbar import svg_icon
from anticline.ui.widgets import NoWheelComboBox, NoWheelDoubleSpinBox, NoWheelSpinBox, ToggleSwitch

HELP_CARD_WIDTH_PX: Final = 300
EDITOR_WIDTH_PX: Final = 86
UNIT_WIDTH_PX: Final = 46
"""Unit column, wide enough for "mm/s²" and "mm³/s"."""
ROW_SPACING_PX: Final = 6
ROW_MARGINS: Final = (14, 0, 12, 0)
"""Left, top, right, bottom margins of a setting row (the panel's 14/12 px sides)."""
EDITOR_HEIGHT_PX: Final = 24
"""Fits the 30 px row with room to spare (owner: the fields looked broken when taller)."""
MAX_DECIMALS: Final = 4
MIN_MM_DECIMALS: Final = 2
"""Fewest decimals a length setting (unit mm) shows, so 0.25 mm can be typed."""


@functools.cache
def _icon(name: str, color: str) -> QtGui.QIcon:
    return svg_icon(name, color, 14)


def _repolish(widget: QtWidgets.QWidget) -> None:
    """Re-apply the stylesheet after a dynamic property (modified, error) changed."""
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def format_value(definition: SettingDef, value: SettingValue) -> str:
    """Human-readable value with its unit, e.g. "0.2 mm", "Aligned", "on"."""
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, str):
        # Free-text (pattern) settings show their text; choice settings their label.
        return definition.label_for(value) if definition.choices else value
    text = f"{value:g}"
    return f"{text} {definition.unit}".strip()


def help_card_html(
    definition: SettingDef, preset_value: SettingValue, tokens: Tokens = TOKENS
) -> str:
    """Rich-text tooltip: title and preset value, a rule, then the verbose help.

    Context:
        ui-spec "Help card layout": fixed width (about 300 px) so long help wraps
        downward; Qt tooltips honour a fixed-width table.
    """
    title = html.escape(definition.label)
    preset = html.escape(f"Preset {format_value(definition, preset_value)}")
    body = html.escape(definition.help)
    return (
        f'<table width="{HELP_CARD_WIDTH_PX}" cellspacing="0" cellpadding="0">'
        f'<tr><td><b style="color:{tokens.text}">{title}</b></td>'
        f'<td align="right" style="color:{tokens.text_dim}">{preset}</td></tr>'
        f'<tr><td colspan="2"><hr/>{body}</td></tr></table>'
    )


def text_summary(value: str) -> str:
    """What a multi-line text setting's button says: built-in, or how long the custom text is."""
    if not value.strip():
        return "Built-in  \u00b7  Edit\u2026"
    lines = len(value.splitlines())
    return f"Custom, {lines} line{'s' if lines != 1 else ''}  \u00b7  Edit\u2026"


class TextSettingDialog(QtWidgets.QDialog):
    """A plain-text editor for a multi-line setting (start and end G-code).

    Args:
        parent: Owner widget.
        title: The setting's label.
        help_text: The setting's help, shown above the editor.
        text: Text to start from: the current value, or the built-in text.
        default: The built-in text, for "Reset to built-in".

    Context:
        Owner (2026-12-12): editable start/end G-code with the printer's defaults,
        separate from the end tune. The text goes to the printer as written
        (SEC-045), so the help says so; the catalog pattern refuses control
        characters when it is stored.
    """

    def __init__(
        self, parent: QtWidgets.QWidget, title: str, help_text: str, text: str, default: str
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self._default = default
        column = QtWidgets.QVBoxLayout(self)
        note = QtWidgets.QLabel(help_text, self)
        note.setWordWrap(True)
        column.addWidget(note)
        self.editor = QtWidgets.QPlainTextEdit(self)
        self.editor.setLineWrapMode(QtWidgets.QPlainTextEdit.LineWrapMode.NoWrap)
        mono = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont)
        self.editor.setFont(mono)
        self.editor.setPlainText(text)
        column.addWidget(self.editor, 1)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        reset = buttons.addButton(
            "Reset to built-in", QtWidgets.QDialogButtonBox.ButtonRole.ResetRole
        )
        reset.clicked.connect(lambda: self.editor.setPlainText(self._default))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        column.addWidget(buttons)
        self.resize(720, 560)

    def text(self) -> str:
        """The edited text."""
        return self.editor.toPlainText()


def decimals_for(definition: SettingDef) -> int:
    """Decimals a float editor shows: enough for the default and bounds, at least one.

    Context:
        Lengths in mm get at least two decimals (owner, 2026-12-12): the support
        interface Z distance defaults to 0.2 mm, which gave one decimal and
        refused 0.25 mm. Gaps, offsets and radii are tuned in hundredths.
    """
    digits = MIN_MM_DECIMALS if definition.unit == "mm" else 1
    for number in (definition.default, definition.minimum, definition.maximum):
        if isinstance(number, float):
            text = f"{number:.6f}".rstrip("0")
            digits = max(digits, len(text.split(".")[1]) if "." in text else 0)
    return min(digits, MAX_DECIMALS)


class SettingRow(QtWidgets.QWidget):
    """One generated setting row.

    Signals:
        edited(str, object): The user committed a new raw value for the key.
        reset_requested(str): The reset button was pressed.
        pin_toggled(str, bool): The pin button was toggled.
        text_edit_requested(str): Edit... was pressed on a multi-line text setting.
    """

    edited = QtCore.Signal(str, object)
    text_edit_requested = QtCore.Signal(str)
    reset_requested = QtCore.Signal(str)
    pin_toggled = QtCore.Signal(str, bool)

    def __init__(self, definition: SettingDef, *, pinnable: bool, tokens: Tokens = TOKENS) -> None:
        super().__init__()
        self.definition = definition
        self._t = tokens
        # Free-text settings (the end-of-print tune) get their own full-width line
        # under the label, so the whole value is readable (owner, 2026-12-06).
        wide = definition.value_type is str and bool(definition.pattern)
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(*ROW_MARGINS)
        outer.setSpacing(2)
        grid = QtWidgets.QHBoxLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(ROW_SPACING_PX)
        outer.addLayout(grid)
        self.setFixedHeight(60 if wide else 30)

        # Children get their parent at creation: a parentless widget that is shown
        # (setVisible) before it is added to a layout flashes as its own window.
        self.dot = QtWidgets.QLabel(self)
        self.dot.setFixedSize(7, 7)
        grid.addWidget(self.dot)
        self.label = QtWidgets.QLabel(definition.label, self)
        self.label.setCursor(QtCore.Qt.CursorShape.WhatsThisCursor)
        self.label.setMinimumWidth(40)
        self.label.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred
        )
        grid.addWidget(self.label, 1)
        self.reset_button = QtWidgets.QToolButton(self)
        self.reset_button.setText("↺")
        self.reset_button.setAutoRaise(True)
        self.reset_button.setStyleSheet(f"color: {tokens.modified}; border: 0; padding: 0 2px;")
        self.reset_button.clicked.connect(lambda: self.reset_requested.emit(definition.key))
        grid.addWidget(self.reset_button)

        self.editor = self._make_editor()
        self.unit = QtWidgets.QLabel(
            definition.unit if definition.value_type is not str else "", self
        )
        self.unit.setObjectName("Caption")
        self.unit.setFixedWidth(UNIT_WIDTH_PX)
        if wide:
            grid.addStretch(0)
            self.unit.setVisible(False)
        else:
            grid.addWidget(self.editor)
            grid.addWidget(self.unit)
            # Dropdowns span the editor and unit columns, so every right edge lines up.
            self.unit.setVisible(definition.value_type is not str)

        self.pin = QtWidgets.QToolButton(self)
        self.pin.setCheckable(True)
        self.pin.setAutoRaise(True)
        self.pin.setFixedWidth(22)
        self.pin.setStyleSheet("border: 0; background: transparent;")
        self.pin.toggled.connect(lambda on: self.pin_toggled.emit(definition.key, on))
        self.pin.setVisible(pinnable)
        grid.addWidget(self.pin)
        if wide:
            line = QtWidgets.QHBoxLayout()
            line.setContentsMargins(13, 0, 0, 0)  # under the label (past the dot)
            line.addWidget(self.editor)
            outer.addLayout(line)

    def _make_editor(self) -> QtWidgets.QWidget:
        d = self.definition
        width = EDITOR_WIDTH_PX + (UNIT_WIDTH_PX + ROW_SPACING_PX if d.value_type is str else 0)
        editor: QtWidgets.QWidget
        if d.value_type is bool:
            box = QtWidgets.QCheckBox(self)
            box.toggled.connect(lambda on: self.edited.emit(d.key, on))
            editor = box
        elif d.multiline:
            # Start/end G-code (owner, 2026-12-12): too long for a line; the button
            # shows whether it is the built-in text and opens the editor.
            button = QtWidgets.QPushButton(text_summary(""), self)
            button.clicked.connect(lambda: self.text_edit_requested.emit(d.key))
            editor = button
        elif d.value_type is str and d.pattern:
            # Free text limited by a pattern (e.g. the end-of-print tune).
            line = QtWidgets.QLineEdit(self)
            line.setMaxLength(400)
            line.editingFinished.connect(lambda: self.edited.emit(d.key, line.text().strip()))
            editor = line
        elif d.value_type is str:
            combo = NoWheelComboBox(self)
            for value in d.choices:
                combo.addItem(d.label_for(value), value)
            combo.activated.connect(lambda i: self.edited.emit(d.key, combo.itemData(i)))
            editor = combo
        elif d.value_type is int:
            spin = NoWheelSpinBox(self)
            spin.setRange(
                int(d.minimum if d.minimum is not None else -1_000_000),
                int(d.maximum if d.maximum is not None else 1_000_000),
            )
            spin.setKeyboardTracking(False)
            spin.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
            spin.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight)
            spin.valueChanged.connect(lambda v: self.edited.emit(d.key, int(v)))
            editor = spin
        else:
            fspin = NoWheelDoubleSpinBox(self)
            fspin.setDecimals(decimals_for(d))
            fspin.setRange(
                d.minimum if d.minimum is not None else -1e6,
                d.maximum if d.maximum is not None else 1e6,
            )
            fspin.setKeyboardTracking(False)
            fspin.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
            fspin.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight)
            fspin.valueChanged.connect(lambda v: self.edited.emit(d.key, float(v)))
            editor = fspin
        if d.value_type is str and d.pattern:
            editor.setFixedHeight(EDITOR_HEIGHT_PX)  # stretches across its own line
        else:
            editor.setFixedSize(width, EDITOR_HEIGHT_PX)
        editor.setAccessibleName(d.label)
        return editor

    def show_value(self, value: SettingValue) -> None:
        """Put ``value`` into the editor without emitting ``edited``."""
        e = self.editor
        e.blockSignals(True)
        try:
            if isinstance(e, QtWidgets.QCheckBox):
                e.setChecked(bool(value))
            elif isinstance(e, QtWidgets.QComboBox):
                e.setCurrentIndex(e.findData(value))
            elif isinstance(e, QtWidgets.QLineEdit) and isinstance(value, str):
                e.setText(value)
            elif isinstance(e, QtWidgets.QPushButton) and isinstance(value, str):
                e.setText(text_summary(value))
            elif isinstance(e, QtWidgets.QSpinBox) and isinstance(value, int):
                e.setValue(value)
            elif isinstance(e, QtWidgets.QDoubleSpinBox) and isinstance(value, (int, float)):
                e.setValue(float(value))
        finally:
            e.blockSignals(False)

    def refresh(
        self, value: SettingValue, preset_value: SettingValue, *, modified: bool, pinned: bool
    ) -> None:
        """Show the current value and the modified/pinned state."""
        t = self._t
        d = self.definition
        self.show_value(value)
        self.dot.setStyleSheet(
            f"background: {t.modified if modified else 'transparent'}; border-radius: 3px;"
        )
        self.dot.setToolTip(
            f"Changed from the preset value ({format_value(d, preset_value)})" if modified else ""
        )
        self.reset_button.setVisible(modified)
        self.reset_button.setToolTip(
            f"Reset {d.label} to the preset value ({format_value(d, preset_value)})"
        )
        self.label.setToolTip(help_card_html(d, preset_value, t))
        self.editor.setToolTip(help_card_html(d, preset_value, t))
        self.editor.setProperty("modified", modified)
        self.editor.setProperty("error", False)
        _repolish(self.editor)
        self.pin.blockSignals(True)
        self.pin.setChecked(pinned)
        self.pin.blockSignals(False)
        self.pin.setIcon(_icon("pin", t.accent) if pinned else _icon("plus", t.text_muted))
        self.pin.setToolTip(
            f'Remove "{d.label}" from Quick Access'
            if pinned
            else f'Add "{d.label}" to Quick Access'
        )

    def show_error(self, message: str) -> None:
        """Flag a rejected value on the editor (red border and the reason as tooltip)."""
        self.editor.setProperty("error", True)
        _repolish(self.editor)
        self.editor.setToolTip(message)


class SettingsView(QtWidgets.QWidget):
    """Generated settings for some scopes, edited through a session.

    Args:
        session: The settings being edited.
        scopes: Which settings to list.
        quick_access: True for the panel's Process view (pins, Advanced toggle,
            accordion); False for dialogs (every setting, groups expanded).
        pins: Initial Quick Access keys.
        advanced: Initial Advanced state.
        tokens: Design tokens.

    Signals:
        values_changed(): A value was edited or reset.
        layout_changed(): Rows appeared or disappeared (the panel re-fits).
        prefs_changed(object, bool): New pins (frozenset[str]) and Advanced state.
    """

    values_changed = QtCore.Signal()
    layout_changed = QtCore.Signal()
    prefs_changed = QtCore.Signal(object, bool)

    def __init__(
        self,
        session: SettingsSession,
        scopes: Iterable[Scope],
        *,
        quick_access: bool,
        pins: frozenset[str] = frozenset(),
        advanced: bool = False,
        tokens: Tokens = TOKENS,
    ) -> None:
        super().__init__()
        self.session = session
        self.catalog: Catalog = session.catalog
        self.scopes = frozenset(scopes)
        self.quick_access = quick_access
        self.pins = set(pins)
        self.advanced = advanced or not quick_access
        self.query = ""
        self.open_group: Group | None = None
        self._t = tokens
        self.rows: dict[str, SettingRow] = {}
        self.text_defaults: Callable[[str], str] | None = None
        """The built-in text of a multi-line setting (the printer's start/end G-code)."""

        column = QtWidgets.QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        header = QtWidgets.QHBoxLayout()
        header.setContentsMargins(12, 0, 12, 0)
        self.search = QtWidgets.QLineEdit(self)
        self.search.setPlaceholderText("Search settings")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._search_changed)
        header.addWidget(self.search, 1)
        advanced_label = QtWidgets.QLabel("Advanced", self)
        advanced_label.setObjectName("FieldLabel")
        self.advanced_box = ToggleSwitch(self, tokens)
        self.advanced_box.setChecked(self.advanced)
        self.advanced_box.setAccessibleName("Advanced")
        for widget in (advanced_label, self.advanced_box):
            widget.setToolTip("Show every setting, in collapsible groups")
            widget.setVisible(quick_access)
        self.advanced_box.toggled.connect(self._advanced_toggled)
        header.addSpacing(6)
        header.addWidget(advanced_label)
        header.addWidget(self.advanced_box)
        column.addLayout(header)
        self.body = QtWidgets.QWidget()
        self.body_layout = QtWidgets.QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(0)
        column.addWidget(self.body)
        self.rebuild()

    # ---------------------------------------------------------------- structure
    def visible_keys(self) -> list[str]:
        """Keys listed in the current mode, in catalog order."""
        in_scope = [k for k, d in self.catalog.items() if d.scope in self.scopes]
        if self.query:
            hits = {d.key for d in self.catalog.search(self.query)}
            return [k for k in in_scope if k in hits]
        if self.advanced:
            return in_scope
        return [k for k in in_scope if k in self.pins]

    def collapsible(self) -> bool:
        """Accordion groups: only in the panel, with Advanced on and no search."""
        return self.quick_access and self.advanced and not self.query

    def rebuild(self) -> None:
        """Recreate group headers and rows for the current mode."""
        while self.body_layout.count():
            item = self.body_layout.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.deleteLater()
        self.rows.clear()
        groups = self.catalog.groups(self.visible_keys())
        if not groups:
            empty = QtWidgets.QLabel(
                "No settings match."
                if self.query
                else "Nothing pinned. Turn on Advanced and press + to pin settings."
            )
            empty.setObjectName("Caption")
            empty.setWordWrap(True)
            empty.setContentsMargins(14, 6, 14, 6)
            self.body_layout.addWidget(empty)
        for group, defs in groups:
            self.body_layout.addWidget(self._group_header(group, len(defs)))
            if self.collapsible() and self.open_group is not group:
                continue
            for d in defs:
                row = SettingRow(d, pinnable=self.quick_access, tokens=self._t)
                row.edited.connect(self._edited)
                row.reset_requested.connect(self._reset)
                row.pin_toggled.connect(self._pin_toggled)
                row.text_edit_requested.connect(self._edit_text)
                self.rows[d.key] = row
                self.body_layout.addWidget(row)
        # Keep the spare height at the bottom. Without it, a short list of
        # collapsed group headers stretches and spreads apart (owner, 2026-12-08);
        # an open group fills the space and the spacing looks normal again.
        self.body_layout.addStretch(1)
        self.refresh_values()
        self.layout_changed.emit()

    def _group_header(self, group: Group, count: int) -> QtWidgets.QWidget:
        name = group.value.upper()
        if not self.collapsible():
            label = QtWidgets.QLabel(name)
            label.setStyleSheet(
                f"color: {self._t.heading}; font-size: 12px; font-weight: 600; "
                "letter-spacing: 0.6px;"
            )
            label.setContentsMargins(14, 8, 0, 4)
            return label
        is_open = self.open_group is group
        button = QtWidgets.QPushButton(
            f"{'▾' if is_open else '▸'}  {name}" + ("" if is_open else f"   {count} settings")
        )
        button.setObjectName("PanelHeader")
        button.setStyleSheet(f"color: {self._t.heading}; font-size: 12px; min-height: 28px;")
        button.setToolTip(
            f"Collapse {group.value}"
            if is_open
            else f"Expand {group.value} (the other groups close)"
        )
        button.clicked.connect(lambda _c=False, g=group: self.toggle_group(g))
        return button

    def toggle_group(self, group: Group) -> None:
        """Open ``group`` (closing any other) or close it if it is open."""
        self.open_group = None if self.open_group is group else group
        self.rebuild()

    # ---------------------------------------------------------------- values
    def refresh_values(self) -> None:
        """Re-read every visible row's value and state from the session."""
        s = self.session
        for key, row in self.rows.items():
            row.refresh(
                s.value(key),
                s.preset_value(key),
                modified=s.is_modified(key),
                pinned=key in self.pins,
            )

    def _edited(self, key: str, raw: object) -> None:
        row = self.rows.get(key)
        try:
            self.session.set_value(key, raw)
        except SettingError as exc:
            if row is not None:
                row.show_value(self.session.value(key))
                row.show_error(exc.message)
            return
        if row is not None:
            s = self.session
            row.refresh(
                s.value(key),
                s.preset_value(key),
                modified=s.is_modified(key),
                pinned=key in self.pins,
            )
        self.values_changed.emit()

    def _edit_text(self, key: str) -> None:
        """Open the editor for a multi-line setting and store what the user keeps.

        Context:
            The editor starts from the current text, or from the built-in text when
            the setting is empty. Text equal to the built-in is stored as empty, so
            the printer's own G-code keeps applying (and later fixes to it reach
            the user).
        """
        d = self.catalog[key]
        current = self.session.value(key)
        default = self.text_defaults(key) if self.text_defaults is not None else ""
        start = current if isinstance(current, str) and current.strip() else default
        dialog = TextSettingDialog(self, d.label, d.help, start, default)
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        text = dialog.text()
        self._edited(key, "" if text.strip() == default.strip() else text)

    def _reset(self, key: str) -> None:
        self.session.reset(key)
        self._edited(key, self.session.value(key))

    # ---------------------------------------------------------------- modes
    def _search_changed(self, text: str) -> None:
        self.query = text.strip()
        self.rebuild()

    def _advanced_toggled(self, on: bool) -> None:
        self.advanced = on
        self.open_group = None
        self.rebuild()
        self.prefs_changed.emit(frozenset(self.pins), self.advanced)

    def _pin_toggled(self, key: str, on: bool) -> None:
        if on:
            self.pins.add(key)
        else:
            self.pins.discard(key)
        if not self.advanced and not self.query:
            self.rebuild()
        else:
            self.refresh_values()
        self.prefs_changed.emit(frozenset(self.pins), self.advanced)
