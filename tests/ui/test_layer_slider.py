"""Tests for ``LayerSlider``: wheel and Up/Down step by layer, Left/Right by segment."""

from __future__ import annotations

import numpy as np
import pytest
from PySide6 import QtCore, QtGui
from pytestqt.qtbot import QtBot

from anticline.ui.layer_slider import LayerSlider

pytestmark = pytest.mark.gui

STOPS = [10, 25, 40]


def _slider(qtbot: QtBot, stops: list[int] | None = STOPS) -> LayerSlider:
    s = LayerSlider()
    qtbot.addWidget(s)
    s.setRange(0, 40)
    s.setSingleStep(1)
    s.setPageStep(5)
    if stops is not None:
        s.set_stops(np.array(stops, dtype=np.int64))
    return s


def _wheel(
    delta: int, modifiers: QtCore.Qt.KeyboardModifier = QtCore.Qt.KeyboardModifier.NoModifier
) -> QtGui.QWheelEvent:
    return QtGui.QWheelEvent(
        QtCore.QPointF(5, 5),
        QtCore.QPointF(5, 5),
        QtCore.QPoint(0, 0),
        QtCore.QPoint(0, delta),
        QtCore.Qt.MouseButton.NoButton,
        modifiers,
        QtCore.Qt.ScrollPhase.NoScrollPhase,
        False,
    )


def _key(key: QtCore.Qt.Key) -> QtGui.QKeyEvent:
    return QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, key, QtCore.Qt.KeyboardModifier.NoModifier)


class TestStepLayers:
    def test_up_walks_the_stops_and_clamps(self, qtbot: QtBot) -> None:
        s = _slider(qtbot)
        seen = []
        for _ in range(4):
            s.step_layers(1)
            seen.append(s.value())
        assert seen == [10, 25, 40, 40]

    def test_down_walks_back_to_zero_and_clamps(self, qtbot: QtBot) -> None:
        s = _slider(qtbot)
        s.setValue(40)
        seen = []
        for _ in range(4):
            s.step_layers(-1)
            seen.append(s.value())
        assert seen == [25, 10, 0, 0]

    def test_between_stops_goes_to_the_neighbours(self, qtbot: QtBot) -> None:
        s = _slider(qtbot)
        s.setValue(15)
        s.step_layers(1)
        assert s.value() == 25
        s.setValue(15)
        s.step_layers(-1)
        assert s.value() == 10

    def test_several_steps_at_once_and_clamping(self, qtbot: QtBot) -> None:
        s = _slider(qtbot)
        s.step_layers(2)
        assert s.value() == 25
        s.step_layers(50)
        assert s.value() == 40
        s.step_layers(-2)
        assert s.value() == 10
        s.step_layers(-50)
        assert s.value() == 0

    def test_zero_steps_do_nothing(self, qtbot: QtBot) -> None:
        s = _slider(qtbot)
        s.setValue(7)
        s.step_layers(0)
        assert s.value() == 7

    def test_without_stops_it_takes_single_steps(self, qtbot: QtBot) -> None:
        s = _slider(qtbot, stops=None)
        s.step_layers(1)
        assert s.value() == 1
        s.step_layers(3)
        assert s.value() == 4
        s.step_layers(-2)
        assert s.value() == 2


class TestWheel:
    def test_one_notch_is_one_layer(self, qtbot: QtBot) -> None:
        s = _slider(qtbot)
        s.wheelEvent(_wheel(120))
        assert s.value() == 10
        s.wheelEvent(_wheel(-120))
        assert s.value() == 0

    def test_small_deltas_accumulate(self, qtbot: QtBot) -> None:
        s = _slider(qtbot)
        for _ in range(3):
            s.wheelEvent(_wheel(30))
        assert s.value() == 0
        s.wheelEvent(_wheel(30))
        assert s.value() == 10

    def test_big_delta_steps_several_layers(self, qtbot: QtBot) -> None:
        s = _slider(qtbot)
        s.wheelEvent(_wheel(240))
        assert s.value() == 25

    def test_ctrl_wheel_keeps_qt_per_segment_steps(self, qtbot: QtBot) -> None:
        s = _slider(qtbot)
        s.wheelEvent(_wheel(120, QtCore.Qt.KeyboardModifier.ControlModifier))
        assert 0 < s.value() < STOPS[0]


class TestKeys:
    def test_up_and_down_step_layers(self, qtbot: QtBot) -> None:
        s = _slider(qtbot)
        s.keyPressEvent(_key(QtCore.Qt.Key.Key_Up))
        assert s.value() == 10
        s.keyPressEvent(_key(QtCore.Qt.Key.Key_Up))
        assert s.value() == 25
        s.keyPressEvent(_key(QtCore.Qt.Key.Key_Down))
        assert s.value() == 10

    def test_left_and_right_step_one_segment(self, qtbot: QtBot) -> None:
        s = _slider(qtbot)
        s.setValue(12)
        s.keyPressEvent(_key(QtCore.Qt.Key.Key_Right))
        assert s.value() == 13
        s.keyPressEvent(_key(QtCore.Qt.Key.Key_Left))
        s.keyPressEvent(_key(QtCore.Qt.Key.Key_Left))
        assert s.value() == 11
