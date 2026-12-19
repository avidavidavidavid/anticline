"""Small custom widgets shared by the panel.

Context:
    ``ToggleSwitch`` replaces checkboxes for on/off modes such as Advanced (owner
    feedback, 2026-12-05: "should be a slider instead of a checkbox").
"""

from __future__ import annotations

from typing import Final

from PySide6 import QtCore, QtGui, QtWidgets

from anticline.ui.theme import TOKENS, Tokens

SWITCH_W: Final = 34
SWITCH_H: Final = 18
SWITCH_ANIM_MS: Final = 140


class ToggleSwitch(QtWidgets.QAbstractButton):
    """A pill-shaped on/off switch with a sliding knob.

    Args:
        parent: Parent widget.
        tokens: Design tokens (accent when on, border colour when off).

    Signals:
        toggled(bool): Inherited; emitted when the state changes.
    """

    def __init__(self, parent: QtWidgets.QWidget | None = None, tokens: Tokens = TOKENS) -> None:
        super().__init__(parent)
        self._t = tokens
        self.setCheckable(True)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(SWITCH_W, SWITCH_H)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.TabFocus)
        self._pos = 0.0
        self._anim = QtCore.QVariantAnimation(self)
        self._anim.setDuration(SWITCH_ANIM_MS)
        self._anim.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._set_pos)
        self.toggled.connect(self._animate)

    @property
    def knob_position(self) -> float:
        """0.0 (off, left) to 1.0 (on, right); animates between them."""
        return self._pos

    def _set_pos(self, value: object) -> None:
        self._pos = float(value) if isinstance(value, (int, float)) else self._pos
        self.update()

    def _animate(self, on: bool) -> None:
        self._anim.stop()
        if not self.isVisible():
            self._set_pos(1.0 if on else 0.0)
            return
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def sizeHint(self) -> QtCore.QSize:  # noqa: N802
        return QtCore.QSize(SWITCH_W, SWITCH_H)

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:  # noqa: N802
        t = self._t
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        off, on = QtGui.QColor(t.border), QtGui.QColor(t.accent)
        k = self._pos
        track = QtGui.QColor(
            int(off.red() + (on.red() - off.red()) * k),
            int(off.green() + (on.green() - off.green()) * k),
            int(off.blue() + (on.blue() - off.blue()) * k),
        )
        if not self.isEnabled():
            track.setAlpha(110)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(track)
        radius = SWITCH_H / 2
        p.drawRoundedRect(QtCore.QRectF(0, 0, SWITCH_W, SWITCH_H), radius, radius)
        d = SWITCH_H - 4
        x = 2 + (SWITCH_W - d - 4) * k
        p.setBrush(QtGui.QColor(t.text))
        p.drawEllipse(QtCore.QRectF(x, 2, d, d))
        if self.hasFocus():
            p.setPen(QtGui.QPen(QtGui.QColor(t.accent), 1))
            p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QtCore.QRectF(0.5, 0.5, SWITCH_W - 1, SWITCH_H - 1), radius, radius)
        p.end()


# ---------------------------------------------------------------------------- wheel-safe inputs


def _wheel_only_when_focused(widget: QtWidgets.QWidget) -> None:
    """Make ``widget`` take focus by click or Tab only, never by the mouse wheel.

    Context:
        Qt's default for combo and spin boxes is ``WheelFocus``: turning the wheel
        over one focuses it *and* changes its value. In a scrolling panel that
        changes settings, presets or roles by accident (owner report, 2026-12-05:
        a part became an anchor while scrolling). With ``StrongFocus`` the
        ``wheelEvent`` guards below see an unfocused widget and pass the wheel on
        to the panel instead.
    """
    widget.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)


class NoWheelComboBox(QtWidgets.QComboBox):
    """A dropdown the mouse wheel only changes after it was clicked (focused)."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        _wheel_only_when_focused(self)

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:  # noqa: N802
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()  # let the panel scroll


class NoWheelDoubleSpinBox(QtWidgets.QDoubleSpinBox):
    """A number field the mouse wheel only changes after it was clicked (focused)."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        _wheel_only_when_focused(self)

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:  # noqa: N802
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class NoWheelSpinBox(QtWidgets.QSpinBox):
    """A whole-number field the mouse wheel only changes after it was clicked."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        _wheel_only_when_focused(self)

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:  # noqa: N802
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()
