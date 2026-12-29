"""The Preferences dialog behind the top bar's gear: how the app behaves, per user.

Context:
    Printer, filament and process settings live in the side panel and presets.
    This dialog holds preferences that aren't slicing settings: the anchor selection
    group (owner, 2026-12-20): whether anchor-face picks on meshes grow across gently
    turning edges, and how steep they may get; and the switch of the update check at
    startup (ADR-0028). Values are stored in the user's preferences file
    (``settings.prefs``), never in presets or projects.
"""

from __future__ import annotations

from typing import Final

from PySide6 import QtWidgets

from anticline.settings.prefs import AnchorSelectionPrefs

SLOPE_MAX_DEG: Final = 90.0


class PreferencesDialog(QtWidgets.QDialog):
    """Edit the user preferences: anchor picks ("Selection") and the update check.

    Args:
        parent: The main window.
        selection: The current anchor selection preferences.
        printer_limit_deg: The selected printer's layer-slope limit, degrees, or
            None if not measured; shown as the default slope limit.
        check_updates: Whether the app looks for a newer version when it starts.

    Context:
        The slope limit spinbox's lowest value (0) reads "Printer limit" and
        means None: grow up to the printer's slope limit. A user value only ever
        lowers the limit (``model.anchors.selection_slope_limit_deg``).
    """

    def __init__(
        self,
        parent: QtWidgets.QWidget | None,
        selection: AnchorSelectionPrefs,
        printer_limit_deg: float | None,
        check_updates: bool = True,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Preferences")
        layout = QtWidgets.QVBoxLayout(self)
        group = QtWidgets.QGroupBox("Selection", self)
        form = QtWidgets.QHBoxLayout(group)
        self.expand_check = QtWidgets.QCheckBox("Expand anchor selections on meshes", group)
        self.expand_check.setToolTip(
            "On a mesh (STL, OBJ, 3MF), a click with the Anchor face tool also picks the "
            "connected triangles that turn gently from it, so a dense, nearly flat or "
            "gently curved surface is picked whole. Off: only the exactly flat region. "
            "CAD faces (STEP) are always picked whole."
        )
        self.expand_check.setChecked(selection.expand)
        form.addWidget(self.expand_check, 1)
        self.slope_spin = QtWidgets.QDoubleSpinBox(group)
        self.slope_spin.setRange(0.0, SLOPE_MAX_DEG)
        self.slope_spin.setDecimals(1)
        self.slope_spin.setSingleStep(1.0)
        self.slope_spin.setSuffix("°")
        limit = "not measured" if printer_limit_deg is None else f"{printer_limit_deg:g}°"
        self.slope_spin.setSpecialValueText(f"Printer limit ({limit})")
        self.slope_spin.setToolTip(
            "Slope limit: a grown selection stops where the surface gets steeper than "
            "this, measured from the bed. The lowest value uses the printer's "
            "layer-slope limit; a lower number keeps selections flatter. It never "
            "grows past the printer's limit."
        )
        self.slope_spin.setAccessibleName("Slope limit")
        self.slope_spin.setValue(selection.slope_limit_deg or 0.0)
        self.slope_spin.setEnabled(selection.expand)
        self.expand_check.toggled.connect(self.slope_spin.setEnabled)
        form.addWidget(QtWidgets.QLabel("Slope limit", group))
        form.addWidget(self.slope_spin)
        layout.addWidget(group)
        updates = QtWidgets.QGroupBox("Updates", self)
        column = QtWidgets.QVBoxLayout(updates)
        self.updates_check = QtWidgets.QCheckBox("Check for updates when Anticline starts", updates)
        self.updates_check.setChecked(check_updates)
        column.addWidget(self.updates_check)
        note = QtWidgets.QLabel(
            "Asks github.com for the newest version, at most once a day. It sends the app's "
            "name and version, and nothing about you, your printer or your projects. "
            "GitHub sees your IP address, as any website does. Nothing is downloaded.",
            updates,
        )
        note.setObjectName("Caption")
        note.setWordWrap(True)
        column.addWidget(note)
        layout.addWidget(updates)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def selection(self) -> AnchorSelectionPrefs:
        """The anchor selection preferences as edited (0 means the printer's limit)."""
        value = float(self.slope_spin.value())
        return AnchorSelectionPrefs(
            expand=self.expand_check.isChecked(),
            slope_limit_deg=value if value > 0.0 else None,
        )

    def check_updates(self) -> bool:
        """Whether to look for a newer version at every start, as edited."""
        return self.updates_check.isChecked()
