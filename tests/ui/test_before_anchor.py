"""Tests for the Before anchor row (ADR-0013): the PlacementView and the main window."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PySide6 import QtWidgets
from pytestqt.qtbot import QtBot

from anticline.io.step_mesh import TriMesh
from anticline.model.body import AnchorBeforeMode, Body, BodyKind, Role, body_from_mesh
from anticline.model.placement import set_position
from anticline.ui import window as window_module
from anticline.ui.placement_view import PlacementView
from anticline.ui.startup import load_startup

pytestmark = pytest.mark.gui

_QUADS = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))
_SIZE = (10.0, 20.0, 30.0)


class _FakeViewport:
    """Stands in for the GPU viewport so the window can be built offscreen."""

    def __init__(self, parent: QtWidgets.QWidget, *_args: Any) -> None:
        self.widget = QtWidgets.QWidget(parent)
        self.on_pick: Any = None
        self.on_hover: Any = None
        self.on_transformed: Any = None
        self.bodies: tuple[Any, ...] = ()
        self.selected: Any = None
        self.info: Any = None
        self.stop_link = False
        self.handles: Any = "unset"

    def set_bodies(self, bodies: Any, selected: Any = None, *_args: Any) -> None:
        self.bodies, self.selected = tuple(bodies), selected

    def set_estimate(self, *_args: Any) -> None:
        pass

    def set_estimate_top(self, top_px: float) -> None:
        self.estimate_top = top_px

    def celebrate(self) -> None:
        self.celebrations = getattr(self, "celebrations", 0) + 1

    def set_info(self, lines: Any) -> None:
        self.info = lines

    def set_stop_link(self, visible: bool) -> None:
        self.stop_link = visible

    def set_handles(self, selection: Any) -> None:
        self.handles = selection

    def set_view(self, *_args: Any) -> None:
        pass

    def set_machine(self, *_args: Any) -> None:
        pass

    def set_centers(self, *_args: Any) -> None:
        pass

    def set_plates(self, *_args: Any) -> None:
        pass

    def frame_plates(self, covered_px: float = 0.0) -> None:
        pass

    def set_preview(self, *_args: Any) -> None:
        pass

    def set_toolpath(self, *_args: Any, **_kw: Any) -> None:
        pass

    def set_violations(self, *_args: Any) -> None:
        pass

    def show_up_to(self, *_args: Any) -> None:
        pass

    toolpath_segment_count = 0

    def set_toolhead(self, *_args: Any) -> None:
        pass

    def set_toolhead_enabled(self, *_args: Any) -> None:
        pass

    def warm_up_toolhead(self, *_args: Any) -> None:
        pass


def _box(body_id: str, x: float) -> Body:
    corners = np.array([[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], np.float64)
    tris = [t for a, b, c, d in _QUADS for t in ((a, b, c), (a, c, d))]
    mesh = TriMesh(vertices=corners * _SIZE, faces=np.array(tris, dtype=np.int32))
    return set_position(body_from_mesh(body_id, f"box {body_id}", mesh), x, 50.0, 0.0)


@pytest.fixture
def win(qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> window_module.MainWindow:
    """A window with three boxes a, b, c (x = 10, 60, 110) and nothing selected."""
    monkeypatch.setattr(window_module, "Viewport", _FakeViewport)
    w = window_module.MainWindow(load_startup(tmp_path, with_models=False), "test GPU")
    qtbot.addWidget(w)
    plate = w.project.plate
    for body in (_box("a", 10.0), _box("b", 60.0), _box("c", 110.0)):
        plate = plate.with_body(body)
    w.commit(w.project.with_plate(plate))
    w.select(None)
    return w


def _tetra() -> TriMesh:
    verts = np.array([[0, 0, 0], [10, 0, 0], [0, 10, 0], [0, 0, 10]], dtype=np.float64)
    faces = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]], dtype=np.int32)
    return TriMesh(vertices=verts, faces=faces)


def _plain() -> Body:
    return body_from_mesh("b", "plain", _tetra())


def _anchored_part() -> Body:
    return dataclasses.replace(
        body_from_mesh("a", "anchored", _tetra()), anchor_triangles=frozenset({3})
    )


def _anchor_surface() -> Body:
    return body_from_mesh("s", "surface", _tetra(), kind=BodyKind.SURFACE, role=Role.ANCHOR)


def test_before_anchor_row_is_hidden_for_a_plain_part(qtbot: QtBot) -> None:
    view = PlacementView()
    qtbot.addWidget(view)
    view.show()
    view.show_body(_plain())
    assert not view.before_row.isVisible()


@pytest.mark.parametrize("make", [_anchored_part, _anchor_surface])
def test_before_anchor_row_is_shown_for_bodies_with_anchors(
    qtbot: QtBot, make: Callable[[], Body]
) -> None:
    view = PlacementView()
    qtbot.addWidget(view)
    view.show()
    view.show_body(_plain())
    assert not view.before_row.isVisible()
    view.show_body(make())
    assert view.before_row.isVisible()
    view.show_body(_plain())
    assert not view.before_row.isVisible()


def test_before_anchor_offers_the_three_modes(qtbot: QtBot) -> None:
    view = PlacementView()
    qtbot.addWidget(view)
    values = [str(view.before_combo.itemData(i)) for i in range(view.before_combo.count())]
    assert values == [m.value for m in AnchorBeforeMode]


@pytest.mark.parametrize("mode", list(AnchorBeforeMode))
def test_show_body_selects_the_mode_without_emitting(qtbot: QtBot, mode: AnchorBeforeMode) -> None:
    view = PlacementView()
    qtbot.addWidget(view)
    chosen: list[str] = []
    view.anchor_before_mode_chosen.connect(chosen.append)
    view.show_body(dataclasses.replace(_anchored_part(), anchor_before_mode=mode))
    assert view.before_combo.currentData() == mode.value
    assert chosen == []


@pytest.mark.parametrize("index", [0, 1, 2])
def test_choosing_an_item_emits_its_value(qtbot: QtBot, index: int) -> None:
    view = PlacementView()
    qtbot.addWidget(view)
    view.show()
    view.show_body(_anchored_part())
    chosen: list[str] = []
    view.anchor_before_mode_chosen.connect(chosen.append)
    # ``activated`` is what a user's pick fires; setCurrentIndex alone does not.
    view.before_combo.setCurrentIndex(index)
    view.before_combo.activated.emit(index)
    assert chosen == [list(AnchorBeforeMode)[index].value]


def test_window_sets_the_selected_bodys_mode_in_one_undo_step(
    win: window_module.MainWindow,
) -> None:
    win.select("b")
    win._anchor_before_mode_chosen("fade_from_bottom")
    assert win.project.plate.body("b").anchor_before_mode is AnchorBeforeMode.FADE_FROM_BOTTOM
    assert win.project.plate.body("a").anchor_before_mode is AnchorBeforeMode.BLEND_FROM_FLAT
    win.undo()
    assert win.project.plate.body("b").anchor_before_mode is AnchorBeforeMode.BLEND_FROM_FLAT


def test_window_ignores_an_unknown_mode_and_no_selection(win: window_module.MainWindow) -> None:
    before = win.project
    win._anchor_before_mode_chosen("fade_from_bottom")  # nothing selected
    assert win.project is before
    win.select("b")
    win._anchor_before_mode_chosen("sideways")
    assert win.project is before
