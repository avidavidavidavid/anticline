"""Preview shows every sliced plate at once (ADR-0027): the viewport's part.

Pygfx objects can be made without a GPU, so ``ToolpathDrawing`` is tried as it is, and
``Viewport.set_toolpath`` on a bare ``Viewport`` that has only the attributes it touches.
"""

from __future__ import annotations

import numpy as np
import pygfx as gfx
import pytest
from hypothesis import given
from hypothesis import strategies as st

from anticline.machine.configfile import builtin_machine_configs
from anticline.model.plate_layout import PlateLayout
from anticline.toolpath.flow import move_flows
from anticline.toolpath.ir import Feature, Toolpath, ToolpathBuilder
from anticline.ui import viewport as viewport_module
from anticline.ui.viewport import (
    PLATE_PREFIX,
    ToolpathDrawing,
    ToolpathStyle,
    Viewport,
    color_range,
    ramp_colors,
    segment_count,
    toolpath_segments,
)

pytestmark = pytest.mark.gui

A1 = builtin_machine_configs()["bambu_a1_mini"]
BED = (A1.build_volume.x_mm, A1.build_volume.y_mm)


def _path(*beads: tuple[float, float], y: float = 10.0, feed: float = 50.0) -> Toolpath:
    """One chain of segments along x; each bead is (height, width), mm."""
    builder = ToolpathBuilder()
    for i, (height, width) in enumerate(beads):
        builder.extrude(
            [[5.0 * i, y, 0.2], [5.0 * i + 5.0, y, 0.2]],
            width=width,
            height=height,
            feed=feed,
            feature=Feature.OUTER_WALL,
            layer=0,
        )
    return builder.build()


def _travel_only() -> Toolpath:
    builder = ToolpathBuilder()
    builder.travel_to([[0.0, 0.0, 1.0], [10.0, 0.0, 1.0]], feed=100.0)
    return builder.build()


def _one_vertex() -> Toolpath:
    builder = ToolpathBuilder()
    builder.travel_to([[1.0, 2.0, 3.0]], feed=100.0)
    return builder.build()


EMPTY = ToolpathBuilder().build()
FLAT = (0.2, 0.42)


# ------------------------------------------------------------------ segment_count
@pytest.mark.parametrize("n", [1, 2, 7])
def test_segment_count_is_the_number_of_drawn_segments(n: int) -> None:
    path = _path(*[FLAT] * n)
    assert segment_count(path) == n
    assert segment_count(path) == len(toolpath_segments(path)[0]) // 2


@pytest.mark.parametrize("path", [EMPTY, _one_vertex(), _travel_only()])
def test_segment_count_is_zero_without_extrusion(path: Toolpath) -> None:
    assert segment_count(path) == 0
    assert len(toolpath_segments(path)[0]) == 0


# ------------------------------------------------------------------ color_range
def test_no_range_for_feature_colours_or_when_nothing_extrudes() -> None:
    assert color_range([_path(FLAT)], "feature") is None
    assert color_range([], "height") is None
    assert color_range([EMPTY, _travel_only()], "flow") is None


def test_an_unknown_mode_is_an_error_even_without_toolpaths() -> None:
    with pytest.raises(ValueError, match="bogus"):
        color_range([], "bogus")
    with pytest.raises(ValueError, match="bogus"):
        color_range([_path(FLAT)], "bogus")


def test_the_range_spans_all_toolpaths() -> None:
    a, b = _path((0.1, 0.4), (0.2, 0.4)), _path((0.3, 0.5), (0.15, 0.5))
    assert color_range([a, b], "height") == pytest.approx((0.1, 0.3), abs=1e-6)
    low, high = color_range([a, b], "flow") or (0.0, 0.0)
    flows = np.concatenate([np.r_[v.start, v.end] for v in map(move_flows, (a, b))])
    assert (low, high) == pytest.approx((flows.min(), flows.max()), abs=1e-6)


def test_a_toolpath_without_extrusion_does_not_matter() -> None:
    a = _path((0.1, 0.4), (0.3, 0.4))
    assert color_range([a, _travel_only(), EMPTY], "height") == color_range([a], "height")


@given(
    st.lists(
        st.lists(st.tuples(st.floats(0.05, 0.4), st.floats(0.3, 0.8)), min_size=1, max_size=4),
        min_size=1,
        max_size=4,
    ),
    st.sampled_from(["height", "flow"]),
)
def test_the_range_of_several_is_the_hull_of_each_ones_own(
    beads: list[list[tuple[float, float]]], mode: str
) -> None:
    paths = [_path(*b) for b in beads]
    own = [color_range([p], mode) for p in paths]
    assert all(r is not None for r in own)
    low, high = color_range(paths, mode) or (np.nan, np.nan)
    assert low == min(r[0] for r in own if r)
    assert high == max(r[1] for r in own if r)


# ------------------------------------------------- toolpath_segments with a range
def _colours(path: Toolpath, mode: str, span: tuple[float, float] | None) -> np.ndarray:
    return toolpath_segments(path, mode, span)[1]


def test_without_a_range_the_colours_use_the_toolpaths_own() -> None:
    path = _path((0.1, 0.4), (0.3, 0.4))
    own = color_range([path], "height")
    assert np.array_equal(_colours(path, "height", None), _colours(path, "height", own))
    colours = _colours(path, "height", None)
    assert np.allclose(colours[0], ramp_colors(np.array([0.1]), 0.1, 0.3)[0])
    assert np.allclose(colours[-1], ramp_colors(np.array([0.3]), 0.1, 0.3)[0])


def test_equal_heights_get_equal_colours_on_two_toolpaths_with_a_shared_range() -> None:
    a, b = _path((0.1, 0.4), (0.2, 0.4)), _path((0.2, 0.4), (0.3, 0.4))
    span = color_range([a, b], "height")
    assert span is not None
    # a's second bead and b's first one are both 0.2 mm high.
    assert np.allclose(_colours(a, "height", span)[2:], _colours(b, "height", span)[:2])
    # On their own ranges they would differ: top of the ramp against bottom of it.
    assert not np.allclose(_colours(a, "height", None)[2:], _colours(b, "height", None)[:2])


def test_a_range_does_not_change_the_feature_colours() -> None:
    path = _path(FLAT)
    assert np.array_equal(_colours(path, "feature", None), _colours(path, "feature", (0.0, 9.0)))


# ------------------------------------------------------------------ ToolpathDrawing
def _mesh(drawing: ToolpathDrawing) -> gfx.Mesh:
    mesh = drawing.group.children[0]
    assert isinstance(mesh, gfx.Mesh)
    return mesh


def test_a_solid_drawing_is_a_mesh_and_caps() -> None:
    drawing = ToolpathDrawing(_path(FLAT, FLAT, FLAT), ToolpathStyle(solid=True))
    kinds = [type(c) for c in drawing.group.children]
    assert kinds[0] is gfx.Mesh
    assert set(kinds) == {gfx.Mesh}
    assert 1 <= len(kinds) <= 2  # the strips, and the rounded run ends
    assert drawing.segment_count == 3
    assert not any(isinstance(c, gfx.Line) for c in drawing.group.children)


def test_a_flat_drawing_is_one_line_per_bead_width() -> None:
    path = _path((0.2, 0.4), (0.2, 0.5), (0.2, 0.4))
    drawing = ToolpathDrawing(path, ToolpathStyle(solid=False))
    assert [type(c) for c in drawing.group.children] == [gfx.Line, gfx.Line]
    assert drawing.segment_count == 3


def test_every_part_takes_clicks() -> None:
    for solid in (True, False):
        drawing = ToolpathDrawing(_path(FLAT, FLAT), ToolpathStyle(solid=solid))
        assert drawing.group.children
        assert all(c.material.pick_write for c in drawing.group.children)


@pytest.mark.parametrize("solid", [True, False])
def test_an_empty_drawing_has_no_parts(solid: bool) -> None:
    for path in (EMPTY, _travel_only(), _one_vertex()):
        drawing = ToolpathDrawing(path, ToolpathStyle(solid=solid))
        assert drawing.segment_count == 0
        assert list(drawing.group.children) == []
        assert drawing.show_up_to(5) == 0


def test_show_up_to_clamps_and_returns_the_count() -> None:
    drawing = ToolpathDrawing(_path(*[FLAT] * 4), ToolpathStyle())
    assert drawing.show_up_to(-3) == 0
    assert _mesh(drawing).geometry.indices.draw_range == (0, 0)
    assert drawing.show_up_to(2) == 2
    assert _mesh(drawing).geometry.indices.draw_range == (0, 12)  # 6 indices per segment
    assert drawing.show_up_to(4) == 4
    assert drawing.show_up_to(99) == 4
    assert _mesh(drawing).geometry.indices.draw_range == (0, 24)


def test_show_up_to_cuts_flat_lines_too() -> None:
    path = _path((0.2, 0.4), (0.2, 0.5), (0.2, 0.4), (0.2, 0.5))
    drawing = ToolpathDrawing(path, ToolpathStyle(solid=False))
    assert drawing.show_up_to(3) == 3
    ranges = sorted(c.geometry.positions.draw_range for c in drawing.group.children)
    assert ranges == [(0, 2), (0, 4)]  # width 0.4 has 2 of the first 3 segments, 0.5 has 1
    assert drawing.show_up_to(-1) == 0
    assert all(c.geometry.positions.draw_range == (0, 0) for c in drawing.group.children)


def test_put_moves_the_group_and_names_every_part() -> None:
    drawing = ToolpathDrawing(_path(FLAT, FLAT), ToolpathStyle())
    drawing.put("plate:3", 216.0, -216.0)
    assert tuple(drawing.group.local.position) == (216.0, -216.0, 0.0)
    assert [c.name for c in drawing.group.children] == ["plate:3"] * len(drawing.group.children)
    drawing.put("", 0.0, 0.0)
    assert all(not c.name for c in drawing.group.children)


# ------------------------------------------------------------ Viewport.set_toolpath
def _bare(active: int = 0, plates: int = 3) -> Viewport:
    vp = Viewport.__new__(Viewport)
    vp._plates = (tuple(f"P{i}" for i in range(plates)), active)
    vp._machine = A1
    vp._toolpath_group = gfx.Group()
    vp._drawing = None
    vp._other_drawings = {}
    vp._toolhead_group = gfx.Group()
    vp._toolhead_enabled = False
    vp._preview_on = False
    vp._violation_points = None
    return vp


def _offset(index: int, active: int, plates: int = 3) -> tuple[float, float]:
    return PlateLayout(BED, plates).offset(index, active)


def _active(vp: Viewport) -> ToolpathDrawing | None:
    return vp._drawing


def _drawn(vp: Viewport) -> list[ToolpathDrawing]:
    return [d for d in (vp._drawing, *vp._other_drawings.values()) if d is not None]


def _in_group(vp: Viewport) -> list[object]:
    return list(vp._toolpath_group.children)


A, B, C = _path(FLAT, FLAT), _path(FLAT, FLAT, FLAT), _path(FLAT)


def test_the_active_toolpath_is_at_the_origin_and_the_others_at_their_plates() -> None:
    vp = _bare(active=1)
    vp.set_toolpath(B, "feature", {0: A, 2: C})
    assert vp._drawing is not None
    assert vp._drawing.toolpath is B
    assert tuple(vp._drawing.group.local.position) == (0.0, 0.0, 0.0)
    assert all(not part.name for part in vp._drawing.group.children)
    assert sorted(vp._other_drawings) == [0, 2]
    for index, path in ((0, A), (2, C)):
        drawing = vp._other_drawings[index]
        assert drawing.toolpath is path
        left, front = _offset(index, 1)
        assert tuple(drawing.group.local.position) == pytest.approx((left, front, 0.0), abs=1e-6)
        assert {part.name for part in drawing.group.children} == {f"{PLATE_PREFIX}{index}"}


def test_only_the_active_plates_segments_are_counted() -> None:
    vp = _bare()
    vp.set_toolpath(A, "feature", {1: B, 2: C})
    assert vp.toolpath_segment_count == 2
    vp.set_toolpath(None, "feature", {1: B})
    assert vp.toolpath_segment_count == 0


def test_the_others_are_shown_without_an_active_toolpath() -> None:
    vp = _bare()
    vp.set_toolpath(None, "feature", {1: B})
    assert _active(vp) is None
    assert list(vp._other_drawings) == [1]
    assert len(_in_group(vp)) == 1
    vp.set_toolpath(None)
    assert vp._other_drawings == {}
    assert _in_group(vp) == []


def test_show_up_to_cuts_only_the_active_plate() -> None:
    vp = _bare()
    vp.set_toolpath(B, "feature", {1: A})
    vp.show_up_to(1)
    assert vp._drawing is not None
    assert _mesh(vp._drawing).geometry.indices.draw_range == (0, 6)
    assert _mesh(vp._other_drawings[1]).geometry.indices.draw_range == (0, 12)
    vp.show_up_to(0)
    assert _mesh(vp._other_drawings[1]).geometry.indices.draw_range == (0, 12)


def test_everything_is_shown_complete_until_cut() -> None:
    vp = _bare()
    vp.set_toolpath(B, "feature", {1: A})
    assert vp._drawing is not None
    assert _mesh(vp._drawing).geometry.indices.draw_range == (0, 18)


def test_the_same_toolpaths_are_reused_when_another_plate_becomes_active() -> None:
    vp = _bare(active=0)
    vp.set_toolpath(A, "feature", {1: B, 2: C})
    first, second, third = vp._drawing, vp._other_drawings[1], vp._other_drawings[2]
    assert first is not None
    vp.show_up_to(1)  # the active one is cut short...
    vp._plates = (vp._plates[0], 1)  # ...and then another plate becomes active
    vp.set_toolpath(B, "feature", {0: A, 2: C})
    assert vp._drawing is second
    assert vp._other_drawings[0] is first
    assert vp._other_drawings[2] is third
    assert _mesh(first).geometry.indices.draw_range == (0, 12)  # complete again
    assert tuple(second.group.local.position) == (0.0, 0.0, 0.0)
    assert {part.name for part in first.group.children} == {f"{PLATE_PREFIX}0"}
    assert all(not part.name for part in second.group.children)
    assert len(_in_group(vp)) == 3


def test_another_mode_or_range_builds_new_drawings() -> None:
    vp = _bare()
    vp.set_toolpath(A, "feature", {1: B})
    before = _drawn(vp)
    vp.set_toolpath(A, "height", {1: B})
    after_mode = _drawn(vp)
    assert all(new is not old for new in after_mode for old in before)
    vp.set_toolpath(A, "height", {1: B}, (0.1, 0.5))
    after_range = _drawn(vp)
    assert all(new is not old for new in after_range for old in after_mode)
    vp.set_toolpath(A, "height", {1: B}, (0.1, 0.5))
    assert _drawn(vp) == after_range  # the same again keeps them
    assert len(_in_group(vp)) == 2


def test_toolpaths_that_are_gone_leave_the_group() -> None:
    vp = _bare()
    vp.set_toolpath(A, "feature", {1: B, 2: C})
    gone = vp._other_drawings[1].group
    vp.set_toolpath(A, "feature", {2: C})
    assert gone not in _in_group(vp)
    assert sorted(vp._other_drawings) == [2]
    assert len(_in_group(vp)) == 2
    vp.set_toolpath(None)
    assert _in_group(vp) == []
    assert _drawn(vp) == []


def test_strips_go_to_the_active_plate_first_and_the_rest_are_lines_when_short_of_room(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(viewport_module, "BEAD_MESH_MAX_SEGMENTS", 3)
    vp = _bare()
    # 2 + 3 + 1 segments: the active one fits, the 3 don't (room 1 left), the 1 does.
    vp.set_toolpath(A, "feature", {1: B, 2: C})
    assert vp._drawing is not None
    assert vp._drawing.style.solid
    assert not vp._other_drawings[1].style.solid
    assert vp._other_drawings[2].style.solid
    assert all(isinstance(c, gfx.Line) for c in vp._other_drawings[1].group.children)


def test_an_active_plate_too_big_for_strips_is_lines_and_leaves_room_to_the_others(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(viewport_module, "BEAD_MESH_MAX_SEGMENTS", 3)
    vp = _bare()
    big = _path(*[FLAT] * 5)
    vp.set_toolpath(big, "feature", {1: B})
    assert vp._drawing is not None
    assert not vp._drawing.style.solid
    assert vp._other_drawings[1].style.solid


def test_the_active_plate_gets_strips_even_if_another_comes_first_in_the_mapping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(viewport_module, "BEAD_MESH_MAX_SEGMENTS", 3)
    vp = _bare(active=2)
    vp.set_toolpath(B, "feature", {0: B, 1: B})
    assert vp._drawing is not None
    assert vp._drawing.style.solid
    assert not vp._other_drawings[0].style.solid
    assert not vp._other_drawings[1].style.solid


def test_the_active_index_in_others_is_ignored() -> None:
    vp = _bare(active=1)
    vp.set_toolpath(B, "feature", {1: C, 0: A})
    assert vp._drawing is not None
    assert vp._drawing.toolpath is B
    assert list(vp._other_drawings) == [0]
    vp.set_toolpath(None, "feature", {1: C})
    assert _active(vp) is None
    assert vp._other_drawings == {}
    assert _in_group(vp) == []


def test_the_toolhead_follows_the_active_toolpath_only() -> None:
    vp = _bare()
    vp._toolhead_enabled = vp._preview_on = True
    vp.set_toolpath(None, "feature", {1: B})
    assert not vp._toolhead_group.visible
    vp.set_toolpath(A, "feature", {1: B})
    assert vp._toolhead_group.visible
    vp.show_up_to(1)
    assert tuple(vp._toolhead_group.local.position) == pytest.approx((5.0, 10.0, 0.2), abs=1e-6)


# ------------------------------------------------------------ Viewport.set_violations
def _points(vp: Viewport) -> np.ndarray:
    assert vp._violation_points is not None
    return np.asarray(vp._violation_points.geometry.positions.data)


def test_violations_of_other_plates_are_shifted_by_their_offsets() -> None:
    vp = _bare(active=1)
    active = np.array([[1.0, 2.0, 3.0]])
    vp.set_violations(active, {0: np.array([[4.0, 5.0, 6.0]]), 2: np.array([[7.0, 8.0, 9.0]])})
    left0, front0 = _offset(0, 1)
    left2, front2 = _offset(2, 1)
    expected = np.array(
        [[1.0, 2.0, 3.0], [4.0 + left0, 5.0 + front0, 6.0], [7.0 + left2, 8.0 + front2, 9.0]]
    )
    assert isinstance(vp._violation_points, gfx.Points)
    assert np.allclose(_points(vp), expected, atol=1e-3)
    assert len(_in_group(vp)) == 1  # one Points object for all


def test_other_plates_alone_still_show_their_points() -> None:
    vp = _bare(active=0)
    vp.set_violations(np.zeros((0, 3)), {1: np.array([[1.0, 1.0, 1.0]])})
    left, front = _offset(1, 0)
    assert np.allclose(_points(vp), [[1.0 + left, 1.0 + front, 1.0]], atol=1e-3)


def test_a_new_call_replaces_the_points_and_empty_everything_clears_them() -> None:
    vp = _bare()
    vp.set_violations(np.array([[1.0, 1.0, 1.0]]))
    vp.set_violations(np.array([[2.0, 2.0, 2.0]]), {1: np.array([[3.0, 3.0, 3.0]])})
    assert len(_points(vp)) == 2
    assert len(_in_group(vp)) == 1
    vp.set_violations(np.zeros((0, 3)), {1: np.zeros((0, 3))})
    assert vp._violation_points is None
    assert _in_group(vp) == []
    vp.set_violations(np.zeros((0, 3)))
    assert vp._violation_points is None
