"""The "Center of mass" display in Preview: the mark, the viewport's marks, the card and the window.

The viewport is a GPU-free fake in the window tests, and slicing is a fake that returns at once
with a bead in the middle of every part, so the masses are the real ``balance.mass`` ones.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pygfx as gfx
import pytest
from hypothesis import given
from hypothesis import strategies as st
from numpy.typing import NDArray
from PySide6 import QtWidgets
from pytestqt.qtbot import QtBot

from anticline.balance import mass as mass_module
from anticline.balance.mass import Mass
from anticline.io.step_mesh import TriMesh
from anticline.model.body import Body, body_from_mesh
from anticline.model.placement import set_position
from anticline.model.project import History, Plate, Project
from anticline.slicing.planner import SliceResult, printable_bodies
from anticline.toolpath.ir import Feature, ToolpathBuilder
from anticline.ui import window as window_module
from anticline.ui.startup import load_startup
from anticline.ui.viewport import (
    CENTER_LINE_COLOR,
    CENTER_SIZE_PX,
    PLATE_CENTER_COLOR,
    PLATE_CENTER_SIZE_PX,
    Viewport,
    center_of_mass_symbol,
)
from anticline.ui.window import CENTER_LINES, center_lines

pytestmark = pytest.mark.gui

F64 = NDArray[np.float64]
_QUADS = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))
HEADING = "Center of mass, from the bed's front left corner:"


# ------------------------------------------------------------ center_of_mass_symbol
def test_the_symbol_has_the_shape_and_type_of_an_rgba_image() -> None:
    image = center_of_mass_symbol()
    assert image.shape == (64, 64, 4)
    assert image.dtype == np.uint8
    assert center_of_mass_symbol(100).shape == (100, 100, 4)


@pytest.mark.parametrize("size", [8, 16, 33, 64, 65])
def test_the_corners_are_see_through_and_the_centre_is_opaque(size: int) -> None:
    alpha = center_of_mass_symbol(size)[..., 3]
    assert [int(alpha[0, 0]), int(alpha[0, -1]), int(alpha[-1, 0]), int(alpha[-1, -1])] == [0] * 4
    mid = size // 2
    assert alpha[mid - 1 : mid + 1, mid - 1 : mid + 1].min() == 255
    assert alpha.max() == 255


def test_the_edge_is_smooth_not_a_hard_step() -> None:
    alpha = center_of_mass_symbol(64)[32, :, 3].astype(int)
    assert ((alpha > 0) & (alpha < 255)).any()


def test_opposite_quarters_are_equal_and_neighbouring_ones_differ() -> None:
    size = 64
    image = center_of_mass_symbol(size)
    q = size // 4
    top_left, top_right = image[q, q, :3], image[q, size - q, :3]
    bottom_left, bottom_right = image[size - q, q, :3], image[size - q, size - q, :3]
    assert np.array_equal(top_left, bottom_right)
    assert np.array_equal(top_right, bottom_left)
    assert not np.array_equal(top_left, top_right)
    assert not np.array_equal(top_left, bottom_left)
    assert min(int(top_left[0]), int(top_right[0])) < 40  # one quarter is dark
    assert max(int(top_left[0]), int(top_right[0])) > 215  # and one is white


def test_the_symbol_looks_the_same_after_a_half_turn() -> None:
    image = center_of_mass_symbol(64).astype(int)
    assert np.abs(image - image[::-1, ::-1]).max() <= 1


@pytest.mark.parametrize("size", [1, 2, 3, 4, 5, 7, 9, 15, 31])
def test_small_and_odd_sizes_work(size: int) -> None:
    image = center_of_mass_symbol(size)
    assert image.shape == (size, size, 4)
    assert image.dtype == np.uint8


@given(st.integers(2, 80))
def test_every_size_is_symmetric_under_a_half_turn(size: int) -> None:
    image = center_of_mass_symbol(size).astype(int)
    assert np.abs(image - image[::-1, ::-1]).max() <= 1
    assert image[0, 0, 3] == 0 or size < 4


def test_the_color_fills_the_light_quarters_only() -> None:
    plain = center_of_mass_symbol(64)
    blue = center_of_mass_symbol(64, PLATE_CENTER_COLOR)
    assert np.array_equal(blue[..., 3], plain[..., 3])
    light, dark = (20, 20), (20, 44)  # the middle of two neighbouring quarters
    assert plain[light][:3].tolist() == [255, 255, 255]
    assert blue[light][:3].tolist() == [round(255 * c) for c in PLATE_CENTER_COLOR]
    assert np.array_equal(blue[dark], plain[dark])


# --------------------------------------------------------------------- set_centers
def _bare() -> Viewport:
    vp = Viewport.__new__(Viewport)
    vp._toolpath_group = gfx.Group()
    vp._center_marks = None
    return vp


def _marks(vp: Viewport) -> list[Any]:
    return list(vp._center_marks.children)


PARTS = np.array([[10.0, 20.0, 3.0], [50.0, 60.0, 4.0]])


def test_marks_and_lines_are_made_for_every_part() -> None:
    vp = _bare()
    vp.set_centers(PARTS)
    line, points = _marks(vp)
    assert isinstance(line, gfx.Line)
    assert isinstance(points, gfx.Points)
    assert np.allclose(points.geometry.positions.data, PARTS)
    assert points.material.size == CENTER_SIZE_PX
    assert isinstance(points.material, gfx.PointsSpriteMaterial)
    # One line per mark, from the center straight down to the bed.
    ends = np.asarray(line.geometry.positions.data)
    assert len(ends) == 2 * len(PARTS)
    assert np.allclose(ends[0::2], PARTS)
    assert np.allclose(ends[1::2, :2], PARTS[:, :2])
    assert (ends[1::2, 2] == 0.0).all()
    assert tuple(line.material.color) == pytest.approx(CENTER_LINE_COLOR)


def test_the_plates_mark_is_larger_and_blue() -> None:
    vp = _bare()
    whole = np.array([30.0, 40.0, 3.5])
    vp.set_centers(PARTS, whole)
    line, parts, plate = _marks(vp)
    assert plate.material.size == PLATE_CENTER_SIZE_PX > parts.material.size == CENTER_SIZE_PX
    assert np.array_equal(parts.material.sprite.data, center_of_mass_symbol())
    blue = center_of_mass_symbol(color=PLATE_CENTER_COLOR)
    assert np.array_equal(plate.material.sprite.data, blue)
    assert np.allclose(plate.geometry.positions.data, whole[None])
    assert len(np.asarray(line.geometry.positions.data)) == 2 * (len(PARTS) + 1)


def test_the_plates_mark_alone_is_still_drawn() -> None:
    vp = _bare()
    vp.set_centers(np.zeros((0, 3)), np.array([1.0, 2.0, 3.0]))
    line, plate = _marks(vp)
    assert plate.material.size == PLATE_CENTER_SIZE_PX
    assert len(np.asarray(line.geometry.positions.data)) == 2


def test_no_plate_leaves_it_out() -> None:
    vp = _bare()
    vp.set_centers(PARTS, None)
    assert len(_marks(vp)) == 2


def test_nothing_clears_the_marks() -> None:
    vp = _bare()
    vp.set_centers(PARTS, np.array([1.0, 2.0, 3.0]))
    assert vp._center_marks is not None
    vp.set_centers(np.zeros((0, 3)))
    assert vp._center_marks is None
    assert list(vp._toolpath_group.children) == []
    vp.set_centers(np.zeros((0, 3)))  # clearing nothing is fine
    assert vp._center_marks is None


def test_calling_twice_leaves_one_group() -> None:
    vp = _bare()
    vp.set_centers(PARTS)
    first = vp._center_marks
    vp.set_centers(PARTS[:1])
    assert len(vp._toolpath_group.children) == 1
    assert vp._center_marks is not first
    assert first not in vp._toolpath_group.children
    assert len(_marks(vp)[1].geometry.positions.data) == 1


def test_a_flat_list_of_one_center_is_accepted() -> None:
    vp = _bare()
    vp.set_centers(np.array([1.0, 2.0, 3.0]))
    assert np.allclose(_marks(vp)[1].geometry.positions.data, [[1.0, 2.0, 3.0]])


# --------------------------------------------------------------------- center_lines
def _mass(volume: float = 1000.0, at: tuple[float, float, float] = (10.0, 20.0, 5.0)) -> Mass:
    return Mass(volume, np.array(at))


def test_no_parts_no_lines() -> None:
    assert center_lines([], 1.24, 0.98) == []


def test_one_part_has_a_heading_and_its_line_and_no_whole_plate() -> None:
    lines = center_lines([("Lid", _mass())], 1.24, 0.98)
    assert lines[0] == HEADING
    assert lines == [HEADING, "Lid: X 10.00  Y 20.00  Z 5.00 mm, 1.2 g"]


def test_several_parts_start_with_the_whole_plate() -> None:
    parts = [("A", _mass(1000.0, (0.0, 0.0, 0.0))), ("B", _mass(3000.0, (40.0, 20.0, 8.0)))]
    lines = center_lines(parts, 1.0, 1.0)
    assert lines[0] == HEADING
    assert lines[1] == "Whole plate (blue): X 30.00  Y 15.00  Z 6.00 mm, 4.0 g"
    assert lines[2].startswith("A: X 0.00")
    assert lines[3] == "B: X 40.00  Y 20.00  Z 8.00 mm, 3.0 g"
    assert len(lines) == 4


def test_the_weight_follows_density_and_flow_ratio() -> None:
    plain = center_lines([("A", _mass(2000.0))], 1.0, 1.0)[1]
    dense = center_lines([("A", _mass(2000.0))], 2.0, 1.0)[1]
    thin = center_lines([("A", _mass(2000.0))], 1.0, 0.5)[1]
    assert plain.endswith("2.0 g")
    assert dense.endswith("4.0 g")
    assert thin.endswith("1.0 g")


def test_exactly_the_most_listed_parts_have_no_more_line() -> None:
    parts = [(f"p{i}", _mass()) for i in range(CENTER_LINES)]
    lines = center_lines(parts, 1.24, 1.0)
    assert len(lines) == 1 + 1 + CENTER_LINES
    assert not any(line.startswith("and ") for line in lines)


def test_more_parts_are_counted_not_listed() -> None:
    parts = [(f"p{i}", _mass()) for i in range(CENTER_LINES + 3)]
    lines = center_lines(parts, 1.24, 1.0)
    assert len(lines) == 1 + 1 + CENTER_LINES + 1
    assert lines[-1] == "and 3 more parts"
    assert f"p{CENTER_LINES - 1}:" in lines[-2]
    assert not any(f"p{CENTER_LINES}:" in line for line in lines)
    assert "Whole plate" in lines[1]  # the whole plate counts every part


def test_the_whole_plate_counts_the_parts_that_are_not_listed() -> None:
    parts = [(f"p{i}", _mass(100.0, (float(i), 0.0, 0.0))) for i in range(CENTER_LINES + 4)]
    whole = center_lines(parts, 1.0, 1.0)[1]
    count = CENTER_LINES + 4
    assert f"X {(count - 1) / 2.0:.2f}" in whole
    assert f"{100.0 * count / 1000.0:.1f} g" in whole


def test_names_are_cleaned_and_cut() -> None:
    nasty = "Bo\x1b[31mlt\u202e\n" + "x" * 100
    lines = center_lines([(nasty, _mass())], 1.24, 1.0)
    name = lines[1].split(":")[0]
    assert "\x1b" not in lines[1]
    assert "\u202e" not in lines[1]
    assert "\n" not in lines[1]
    assert len(name) <= 28
    assert name.startswith("Bo[31mlt")


# ----------------------------------------------------------------------- the window
class _FakeViewport:
    def __init__(self, parent: QtWidgets.QWidget, *_args: Any) -> None:
        self.widget = QtWidgets.QWidget(parent)
        self.toolpath: Any = None
        self.centers: list[tuple[F64, F64 | None]] = []
        self.info: list[str] | None = None

    def set_toolpath(self, toolpath: Any, *_args: Any, **_kw: Any) -> None:
        self.toolpath = toolpath

    def set_centers(self, parts: Any, plate: Any = None) -> None:
        self.centers.append((np.asarray(parts), None if plate is None else np.asarray(plate)))

    def set_info(self, lines: Any) -> None:
        self.info = None if lines is None else list(lines)

    @property
    def toolpath_segment_count(self) -> int:
        return 0 if self.toolpath is None else int(self.toolpath.extruding.sum())

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *_a, **_k: None


class _Slicer:
    """Stands in for ``_slice_and_check``: a bead through the middle of every printable part."""

    def __call__(self, plate: Any, settings: Any, machine: Any, cancel: Any = None) -> Any:
        builder = ToolpathBuilder()
        for body in printable_bodies(plate):
            lo, hi = body.world_bounds()
            c = (lo + hi) / 2.0
            builder.extrude(
                [[c[0] - 1.0, c[1], c[2] + 0.1], [c[0] + 1.0, c[1], c[2] + 0.1]],
                width=0.42,
                height=0.2,
                feed=50,
                feature=Feature.OUTER_WALL,
                layer=0,
            )
        result = SliceResult(builder.build(), 1, 1.0)
        return result, SimpleNamespace(ok=True, total=0, violations=())


def _box(body_id: str, x: float) -> Body:
    corners = np.array([[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], np.float64)
    tris = [t for a, b, c, d in _QUADS for t in ((a, b, c), (a, c, d))]
    mesh = TriMesh(corners * (10.0, 20.0, 30.0), np.array(tris, dtype=np.int32))
    return set_position(body_from_mesh(body_id, f"part {body_id}", mesh), x, 50.0, 0.0)


def _plate(*ids: str) -> Plate:
    return Plate(bodies=tuple(_box(body_id, 30.0 + 40.0 * i) for i, body_id in enumerate(ids)))


class _Calls:
    def __init__(self) -> None:
        self.count = 0


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> _Calls:
    seen = _Calls()
    real = mass_module.part_masses

    def counting(*args: Any, **kwargs: Any) -> Any:
        seen.count += 1
        return real(*args, **kwargs)

    monkeypatch.setattr(window_module, "part_masses", counting)
    return seen


@pytest.fixture
def win(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, calls: _Calls
) -> window_module.MainWindow:
    monkeypatch.setattr(window_module, "Viewport", _FakeViewport)
    monkeypatch.setattr(window_module, "_slice_and_check", _Slicer())
    monkeypatch.setattr(window_module, "_estimate_safely", lambda *_a: None)
    monkeypatch.setattr(window_module, "warn", lambda *_a: None)
    w = window_module.MainWindow(load_startup(tmp_path, with_models=False), "test GPU")
    qtbot.addWidget(w)
    return w


def _load(w: window_module.MainWindow, *plates: Plate, active: int = 0) -> None:
    project = Project(plates=plates, active=active)
    w.history = History(project)
    w._saved_project = project
    w.selected_id = None
    w._slices.clear()
    w.refresh_project()


def _vp(w: window_module.MainWindow) -> _FakeViewport:
    assert isinstance(w.viewport, _FakeViewport)
    return w.viewport


def _last(w: window_module.MainWindow) -> tuple[F64, F64 | None]:
    return _vp(w).centers[-1]


def _slice(qtbot: QtBot, w: window_module.MainWindow, index: int | None = None) -> None:
    if index is not None:
        w.activate_plate(index)
    w.slice_now()
    qtbot.waitUntil(lambda: w._job is None, timeout=10_000)


def test_the_button_is_off_by_default_and_checkable(win: window_module.MainWindow) -> None:
    assert win.center_button.isCheckable()
    assert not win.center_button.isChecked()


def test_nothing_is_computed_while_the_button_is_off(
    qtbot: QtBot, win: window_module.MainWindow, calls: _Calls
) -> None:
    _load(win, _plate("a", "b"))
    _slice(qtbot, win)
    win.refresh_project()
    win.show_workspace("Preview")
    assert calls.count == 0
    parts, plate = _last(win)
    assert parts.shape == (0, 3)
    assert plate is None


def test_on_every_printable_part_is_marked_and_the_whole_plate_only_with_several(
    qtbot: QtBot, win: window_module.MainWindow
) -> None:
    _load(win, _plate("a", "b", "c"))
    _slice(qtbot, win)
    win.center_button.setChecked(True)
    parts, plate = _last(win)
    assert parts.shape == (3, 3)
    assert plate is not None
    assert plate == pytest.approx(parts.mean(axis=0), abs=1e-6)  # equal parts: the plain mean
    boxes = [b.world_bounds() for b in win.project.plate.bodies]
    for centre, (lo, hi) in zip(parts, boxes, strict=True):
        assert centre == pytest.approx((lo + hi) / 2.0, abs=0.2)


def test_a_single_part_has_no_whole_plate_mark(qtbot: QtBot, win: window_module.MainWindow) -> None:
    _load(win, _plate("a"))
    _slice(qtbot, win)
    win.center_button.setChecked(True)
    parts, plate = _last(win)
    assert parts.shape == (1, 3)
    assert plate is None


def test_parts_that_slicing_does_not_print_are_not_marked(
    qtbot: QtBot, win: window_module.MainWindow
) -> None:
    import dataclasses

    from anticline.model.body import Role

    shown = _plate("a", "b", "c")
    bodies = (
        shown.bodies[0],
        dataclasses.replace(shown.bodies[1], visible=False),
        dataclasses.replace(shown.bodies[2], role=Role.MODIFIER),
    )
    _load(win, Plate(bodies=bodies))
    _slice(qtbot, win)
    win.center_button.setChecked(True)
    assert _last(win)[0].shape == (1, 3)


def test_the_masses_are_worked_out_once_per_slice(
    qtbot: QtBot, win: window_module.MainWindow, calls: _Calls
) -> None:
    _load(win, _plate("a", "b"))
    _slice(qtbot, win)
    win.center_button.setChecked(True)
    assert calls.count == 1
    win.refresh_project()
    win.center_button.setChecked(False)
    win.center_button.setChecked(True)
    win.show_workspace("Preview")
    win._preview_card()
    assert calls.count == 1


def test_a_new_slice_works_them_out_again(
    qtbot: QtBot, win: window_module.MainWindow, calls: _Calls
) -> None:
    _load(win, _plate("a", "b"))
    _slice(qtbot, win)
    win.center_button.setChecked(True)
    assert calls.count == 1
    win.commit(win.project.edit_body("a", lambda b: set_position(b, 100.0, 120.0, 0.0)))
    assert win._shown is None
    _slice(qtbot, win)
    assert calls.count == 2
    parts, _plate_mark = _last(win)
    assert parts.shape == (2, 3)
    assert any(abs(parts[:, 1] - 120.0) < 0.5)


def test_the_marks_go_away_when_the_slice_is_dropped(
    qtbot: QtBot, win: window_module.MainWindow
) -> None:
    _load(win, _plate("a", "b"))
    _slice(qtbot, win)
    win.center_button.setChecked(True)
    assert len(_last(win)[0]) == 2
    win.settings_view.values_changed.emit()
    parts, plate = _last(win)
    assert parts.shape == (0, 3)
    assert plate is None


def test_the_marks_go_away_when_the_button_is_switched_off(
    qtbot: QtBot, win: window_module.MainWindow
) -> None:
    _load(win, _plate("a", "b"))
    _slice(qtbot, win)
    win.center_button.setChecked(True)
    win.center_button.setChecked(False)
    parts, plate = _last(win)
    assert parts.shape == (0, 3)
    assert plate is None


def test_the_marks_go_away_when_the_plate_is_emptied(
    qtbot: QtBot, win: window_module.MainWindow
) -> None:
    _load(win, _plate("a", "b"))
    _slice(qtbot, win)
    win.center_button.setChecked(True)
    win.commit(win.project.with_plate(Plate()))
    assert _last(win)[0].shape == (0, 3)
    assert _last(win)[1] is None


def test_switching_plates_shows_the_active_plates_centers(
    qtbot: QtBot, win: window_module.MainWindow
) -> None:
    _load(win, _plate("a"), _plate("b", "c"))
    win.center_button.setChecked(True)
    win.slice_all()
    qtbot.waitUntil(lambda: win._job is None, timeout=10_000)
    win.activate_plate(0)
    assert _last(win)[0].shape == (1, 3)
    assert _last(win)[1] is None
    win.activate_plate(1)
    assert _last(win)[0].shape == (2, 3)
    assert _last(win)[1] is not None
    win.activate_plate(0)
    assert _last(win)[0].shape == (1, 3)


def test_a_plate_that_is_not_sliced_has_no_marks(
    qtbot: QtBot, win: window_module.MainWindow
) -> None:
    _load(win, _plate("a"), _plate("b"))
    _slice(qtbot, win, 0)
    win.center_button.setChecked(True)
    win.activate_plate(1)
    assert _last(win)[0].shape == (0, 3)


def test_the_card_has_the_lines_only_while_the_button_is_on(
    qtbot: QtBot, win: window_module.MainWindow
) -> None:
    _load(win, _plate("a", "b"))
    _slice(qtbot, win)
    assert HEADING not in win._preview_card()
    win.center_button.setChecked(True)
    card = win._preview_card()
    assert HEADING in card
    assert any(line.startswith("Whole plate (blue):") for line in card)
    assert any(line.startswith("part a:") for line in card)
    win.center_button.setChecked(False)
    assert HEADING not in win._preview_card()


def test_toggling_in_preview_updates_the_card_on_screen(
    qtbot: QtBot, win: window_module.MainWindow
) -> None:
    _load(win, _plate("a"))
    _slice(qtbot, win)
    win.show_workspace("Preview")
    assert HEADING not in (_vp(win).info or [])
    win.center_button.setChecked(True)
    assert HEADING in (_vp(win).info or [])
    win.center_button.setChecked(False)
    assert HEADING not in (_vp(win).info or [])


def test_the_slider_keeps_its_place_when_the_button_is_toggled(
    qtbot: QtBot, win: window_module.MainWindow
) -> None:
    _load(win, _plate("a", "b", "c"))
    _slice(qtbot, win)
    top = win.preview_slider.maximum()
    assert top == 3
    win.preview_slider.setValue(1)
    win.center_button.setChecked(True)
    assert (win.preview_slider.value(), win.preview_slider.maximum()) == (1, top)
    win.center_button.setChecked(False)
    assert (win.preview_slider.value(), win.preview_slider.maximum()) == (1, top)


def test_a_new_slice_still_resets_the_slider(qtbot: QtBot, win: window_module.MainWindow) -> None:
    _load(win, _plate("a", "b", "c"))
    _slice(qtbot, win)
    win.center_button.setChecked(True)
    win.preview_slider.setValue(1)
    win.commit(win.project.edit_body("a", lambda b: set_position(b, 90.0, 120.0, 0.0)))
    _slice(qtbot, win)
    assert win.preview_slider.value() == win.preview_slider.maximum() == 3


def test_the_card_reads_the_filaments_density_and_flow(
    qtbot: QtBot, win: window_module.MainWindow
) -> None:
    _load(win, _plate("a"))
    _slice(qtbot, win)
    win.center_button.setChecked(True)
    line = next(x for x in win._preview_card() if x.startswith("part a:"))
    assert line.endswith(" g")
