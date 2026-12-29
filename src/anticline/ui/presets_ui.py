"""Preset pickers and the settings dialog used by the panel's sections.

Context:
    ui-spec: Printer and Filament have a preset dropdown with a pencil (edit) icon;
    Process has a dropdown with a save icon and its settings in the panel. The pencil
    opens ``SettingsDialog``, which lists that preset kind's settings with the same
    generated rows as the panel.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence

from PySide6 import QtCore, QtWidgets

from anticline.settings.schema import Scope
from anticline.settings.session import SettingsSession
from anticline.ui.settings_view import SettingsView
from anticline.ui.theme import TOKENS, Tokens
from anticline.ui.topbar import svg_icon
from anticline.ui.widgets import NoWheelComboBox


def _message(
    parent: QtWidgets.QWidget, icon: QtWidgets.QMessageBox.Icon, title: str, text: str
) -> QtWidgets.QMessageBox:
    box = QtWidgets.QMessageBox(icon, title, text, parent=parent)
    # Preset names come from shared files: never let Qt interpret them as rich text,
    # which could load remote images or fake the dialog (SEC-011).
    box.setTextFormat(QtCore.Qt.TextFormat.PlainText)
    return box


def confirm(parent: QtWidgets.QWidget, title: str, text: str) -> bool:
    """Ask a yes/no question with plain (never rich) text; True for Yes."""
    box = _message(parent, QtWidgets.QMessageBox.Icon.Question, title, text)
    box.setStandardButtons(
        QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No
    )
    box.setDefaultButton(QtWidgets.QMessageBox.StandardButton.No)
    return box.exec() == QtWidgets.QMessageBox.StandardButton.Yes


def warn(parent: QtWidgets.QWidget, title: str, text: str) -> None:
    """Show a warning with plain (never rich) text."""
    _message(parent, QtWidgets.QMessageBox.Icon.Warning, title, text).exec()


def inform(parent: QtWidgets.QWidget, title: str, text: str) -> None:
    """Show information with plain (never rich) text."""
    _message(parent, QtWidgets.QMessageBox.Icon.Information, title, text).exec()


class PresetRow(QtWidgets.QWidget):
    """A preset dropdown with optional edit (pencil) and save buttons.

    Signals:
        chosen(str): The user picked a preset name.
        edit_clicked(): The pencil was pressed.
        save_clicked(): The save button was pressed.
    """

    chosen = QtCore.Signal(str)
    edit_clicked = QtCore.Signal()
    save_clicked = QtCore.Signal()

    def __init__(
        self, *, editable: bool, savable: bool, what: str, tokens: Tokens = TOKENS
    ) -> None:
        super().__init__()
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.combo = NoWheelComboBox(self)
        self.combo.setAccessibleName(f"{what} preset")
        self.combo.activated.connect(lambda i: self.chosen.emit(str(self.combo.itemData(i))))
        row.addWidget(self.combo, 1)
        self.edit_button = QtWidgets.QToolButton(self)
        self.edit_button.setText("✎")
        self.edit_button.setToolTip(
            f"Edit the {what} settings (temperatures, cooling, retraction ...)"
        )
        self.edit_button.clicked.connect(self.edit_clicked.emit)
        self.edit_button.setVisible(editable)
        row.addWidget(self.edit_button)
        self.save_button = QtWidgets.QToolButton(self)
        self.save_button.setIcon(svg_icon("save", tokens.text_muted))
        self.save_button.setToolTip(
            f"Save {what} preset: store the current settings, including changed ones, "
            "as a user preset"
        )
        self.save_button.clicked.connect(self.save_clicked.emit)
        self.save_button.setVisible(savable)
        row.addWidget(self.save_button)

    def set_presets(self, names: Sequence[str], selected: str, *, modified: bool) -> None:
        """Fill the dropdown; the selected entry shows "(modified)" while edits exist."""
        self.combo.blockSignals(True)
        self.combo.clear()
        for name in names:
            label = f"{name} (modified)" if modified and name == selected else name
            self.combo.addItem(label, name)
        self.combo.setCurrentIndex(self.combo.findData(selected))
        self.combo.blockSignals(False)


class SettingsDialog(QtWidgets.QDialog):
    """Every setting of some scopes, for the Printer and Filament pencil buttons.

    Args:
        parent: Owner window.
        title: Dialog title, e.g. "Filament settings: Generic PLA".
        session: The settings being edited (shared with the panel).
        scopes: Which settings to list.
        above: A widget to put above the settings, for something that belongs to the
            printer but not to its preset (its web address).
        finish: Asked when the user presses Close; False keeps the dialog open, because
            something in ``above`` is wrong. Esc always closes.

    Signals:
        save_clicked(): "Save as preset..." was pressed.
    """

    save_clicked = QtCore.Signal()

    def __init__(
        self,
        parent: QtWidgets.QWidget,
        title: str,
        session: SettingsSession,
        scopes: Iterable[Scope],
        above: QtWidgets.QWidget | None = None,
        finish: Callable[[], bool] | None = None,
    ) -> None:
        super().__init__(parent)
        self._finish = finish
        self.setWindowTitle(title)
        self.setMinimumWidth(460)
        column = QtWidgets.QVBoxLayout(self)
        if above is not None:
            column.addWidget(above)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.view = SettingsView(session, scopes, quick_access=False)
        scroll.setWidget(self.view)
        column.addWidget(scroll, 1)
        buttons = QtWidgets.QDialogButtonBox()
        save = buttons.addButton(
            "Save as preset…", QtWidgets.QDialogButtonBox.ButtonRole.ActionRole
        )
        save.clicked.connect(self.save_clicked.emit)
        self.close_button = buttons.addButton(QtWidgets.QDialogButtonBox.StandardButton.Close)
        self.close_button.clicked.connect(self.accept)
        for button in (save, self.close_button):
            button.setAutoDefault(False)  # Enter finishes a field; it doesn't press a button
        column.addWidget(buttons)
        self.resize(500, 560)

    def accept(self) -> None:
        """Close, unless something above the settings still has to be corrected."""
        if self._finish is None or self._finish():
            super().accept()
