"""The Preview's Show-up-to slider, with the mouse wheel stepping a layer at a time.

Context:
    Owner wishlist (2026-12-06): "scroll for the layer scrubbing". The slider counts
    extrusion segments in print order (ADR-0005: scrub by sequence, no layer
    slider). The wheel and the Up/Down keys jump to the next or previous layer stop
    (``viewport.layer_stops``); Left/Right, dragging and Ctrl+wheel keep the fine,
    per-segment steps. This is how Bambu Studio's layer slider scrolls.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray
from PySide6 import QtCore, QtGui, QtWidgets

WHEEL_NOTCH = 120
"""Wheel units per notch (Qt's ``angleDelta``: eighths of a degree, 15° a notch)."""


class LayerSlider(QtWidgets.QSlider):
    """A horizontal slider whose wheel and Up/Down keys step between layer stops."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(QtCore.Qt.Orientation.Horizontal, parent)
        self._stops: NDArray[np.int64] = np.zeros(0, dtype=np.int64)
        self._wheel = 0  # wheel units not yet turned into a step

    def set_stops(self, stops: NDArray[np.int64]) -> None:
        """Set the layer stops (ascending segment counts; see ``layer_stops``)."""
        self._stops = np.asarray(stops, dtype=np.int64)

    def step_layers(self, steps: int) -> None:
        """Move ``steps`` layer stops up (positive) or down (negative).

        Without stops (nothing sliced) it falls back to single steps. Down from the
        first stop goes to 0 (nothing shown).
        """
        if steps == 0:
            return
        if len(self._stops) == 0:
            self.setValue(self.value() + steps * self.singleStep())
            return
        stops = np.concatenate([[0], self._stops])
        value = self.value()
        if steps > 0:
            index = int(np.searchsorted(stops, value, side="right")) + steps - 1
        else:
            index = int(np.searchsorted(stops, value, side="left")) + steps
        index = max(0, min(index, len(stops) - 1))
        self.setValue(int(stops[index]))

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:  # noqa: N802 (Qt override)
        """One notch moves one layer; Ctrl+wheel keeps Qt's per-segment steps."""
        if event.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier:
            super().wheelEvent(event)
            return
        # 120 units per notch; high-resolution wheels and touchpads send smaller
        # deltas, which add up to a step.
        self._wheel += event.angleDelta().y() or event.angleDelta().x()
        steps = int(self._wheel / WHEEL_NOTCH)  # towards zero, keeping the remainder
        self._wheel -= steps * WHEEL_NOTCH
        self.step_layers(steps)
        event.accept()

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:  # noqa: N802 (Qt override)
        """Up/Down step a layer; every other key keeps the slider's own behaviour."""
        if event.key() == QtCore.Qt.Key.Key_Up:
            self.step_layers(1)
        elif event.key() == QtCore.Qt.Key.Key_Down:
            self.step_layers(-1)
        else:
            super().keyPressEvent(event)
