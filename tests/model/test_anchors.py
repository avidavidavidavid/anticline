"""Tests for anticline.model.anchors and the anchor parts of Body (S12)."""

from __future__ import annotations

import dataclasses
import functools

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.io.step_mesh import TriMesh
from anticline.model.anchors import (
    AnchorStats,
    anchor_card_lines,
    anchor_stats,
    set_anchor_mode,
    set_modifier_infill,
    set_modifier_walls,
    set_role,
    toggle_anchor_face,
)
from anticline.model.body import NO_FACE, AnchorMode, Body, BodyKind, Role, body_from_mesh
from anticline.model.placement import set_rotation, set_scale
from anticline.ui.startup import load_dev_models

from .conftest import make_box_mesh

LIMIT = 11.5
ROOF_FACE = 2


@functools.cache
def _dev() -> tuple[Body, Body]:
    bodies, problems = load_dev_models()
    assert not problems
    return bodies[0], bodies[1]


def _roof() -> Body:
    return _dev()[1]


def _cube() -> Body:
    return _dev()[0]


def _roof_triangle() -> int:
    return int(np.flatnonzero(_roof().face_ids == ROOF_FACE)[0])


def _anchored_roof() -> Body:
    return toggle_anchor_face(_roof(), _roof_triangle())


def _faces(body: Body) -> frozenset[int]:
    return body.anchor_faces


def _stl_box() -> Body:
    """A 10 x 20 x 30 box without face ids; triangles 2 and 3 are the top (+Z)."""
    return body_from_mesh("b", "box", make_box_mesh(10.0, 20.0, 30.0, (0.0, 0.0, 0.0)))


# ------------------------------------------------------------------ toggling


def test_toggle_cad_face_adds_then_removes() -> None:
    """Toggling a CAD face twice adds then removes its id."""
    roof, tri = _roof(), _roof_triangle()
    on = toggle_anchor_face(roof, tri)
    assert _faces(on) == {ROOF_FACE}
    assert on.anchor_triangles == frozenset()
    assert _faces(toggle_anchor_face(on, tri)) == frozenset()


def test_toggle_leaves_the_input_unchanged() -> None:
    """Toggling returns a new body; the original keeps its anchors."""
    roof = _roof()
    toggle_anchor_face(roof, _roof_triangle())
    assert roof.anchor_faces == frozenset()


def test_toggle_other_faces_are_independent() -> None:
    """Marking one face does not touch another, and each unmarks alone."""
    roof = _roof()
    other_id = next(int(f) for f in np.unique(roof.face_ids) if int(f) != ROOF_FACE)
    other_tri = int(np.flatnonzero(roof.face_ids == other_id)[0])
    both = toggle_anchor_face(toggle_anchor_face(roof, _roof_triangle()), other_tri)
    assert _faces(both) == {ROOF_FACE, other_id}
    assert _faces(toggle_anchor_face(both, other_tri)) == {ROOF_FACE}


def test_toggle_stl_marks_the_whole_coplanar_region() -> None:
    """On a mesh without face ids a top-face click marks both top triangles; again unmarks."""
    box = _stl_box()
    assert np.all(box.face_ids == NO_FACE)
    on = toggle_anchor_face(box, 2)
    assert on.anchor_triangles == {2, 3}
    assert on.anchor_faces == frozenset()
    assert toggle_anchor_face(on, 3).anchor_triangles == frozenset()


def test_toggle_stl_partly_marked_region_is_completed() -> None:
    """When only part of the region is marked, a toggle adds the rest."""
    box = dataclasses.replace(_stl_box(), anchor_triangles=frozenset({2}))
    assert toggle_anchor_face(box, 2).anchor_triangles == {2, 3}


def test_toggle_stl_keeps_other_regions() -> None:
    """Unmarking one region leaves a different marked region alone."""
    box = toggle_anchor_face(toggle_anchor_face(_stl_box(), 2), 0)
    assert box.anchor_triangles == {0, 1, 2, 3}
    assert toggle_anchor_face(box, 2).anchor_triangles == {0, 1}


@pytest.mark.parametrize("offset", [-1, 0, 1000])
def test_toggle_out_of_range_raises(offset: int) -> None:
    """A triangle outside the mesh is an IndexError, for both mesh kinds."""
    box_count = len(_stl_box().mesh.faces)
    roof_count = len(_roof().mesh.faces)
    with pytest.raises(IndexError):
        toggle_anchor_face(_stl_box(), box_count + offset if offset >= 0 else -1)
    with pytest.raises(IndexError):
        toggle_anchor_face(_roof(), roof_count + offset if offset >= 0 else -1)


# ------------------------------------------------------------------ roles


def test_set_role_keeps_anchor_faces() -> None:
    """Changing the role leaves anchor faces and triangles in place."""
    on = _anchored_roof()
    changed = set_role(on, Role.ANCHOR)
    assert changed.role is Role.ANCHOR
    assert _faces(changed) == {ROOF_FACE}
    assert set_role(changed, Role.PART).role is Role.PART
    assert on.role is Role.PART


# ------------------------------------------------------------------ mask


def test_mask_part_without_anchors_is_empty() -> None:
    """A plain part has no anchor triangles."""
    body = _roof()
    assert not body.anchor_mask().any()
    assert not body.has_anchors


def test_mask_anchor_role_is_everywhere() -> None:
    """A body with Role.ANCHOR is an anchor on every triangle."""
    body = set_role(_cube(), Role.ANCHOR)
    mask = body.anchor_mask()
    assert mask.shape == (len(body.mesh.faces),)
    assert mask.all()
    assert body.has_anchors


def test_mask_covers_only_the_face() -> None:
    """Anchor faces mask exactly that face's triangles."""
    on = _anchored_roof()
    np.testing.assert_array_equal(on.anchor_mask(), on.face_ids == ROOF_FACE)
    assert on.has_anchors


def test_mask_unions_faces_and_triangles() -> None:
    """Anchor triangles are added to the anchor-face triangles."""
    roof = _roof()
    other = int(np.flatnonzero(roof.face_ids != ROOF_FACE)[0])
    body = dataclasses.replace(_anchored_roof(), anchor_triangles=frozenset({other}))
    expected = roof.face_ids == ROOF_FACE
    expected[other] = True
    np.testing.assert_array_equal(body.anchor_mask(), expected)


def test_has_anchors_with_triangles_only() -> None:
    """Anchor triangles alone make has_anchors true."""
    assert toggle_anchor_face(_stl_box(), 0).has_anchors


# ------------------------------------------------------------------ validation / equality


def test_negative_anchor_face_id_is_refused() -> None:
    """Negative anchor face ids raise ValueError."""
    with pytest.raises(ValueError, match="anchor face"):
        dataclasses.replace(_stl_box(), anchor_faces=frozenset({-1}))


@pytest.mark.parametrize("bad", [-1, 12, 99])
def test_anchor_triangles_out_of_range_are_refused(bad: int) -> None:
    """Anchor triangle indices outside the mesh raise ValueError."""
    with pytest.raises(ValueError, match="anchor triangles"):
        dataclasses.replace(_stl_box(), anchor_triangles=frozenset({0, bad}))


def test_equality_includes_anchors() -> None:
    """Bodies that differ only in their anchors are not equal."""
    roof = _roof()
    on = _anchored_roof()
    twin = dataclasses.replace(roof, anchor_faces=frozenset({ROOF_FACE}))
    assert on == twin
    assert roof != on
    box = _stl_box()
    assert box != dataclasses.replace(box, anchor_triangles=frozenset({1}))


# ------------------------------------------------------------------ stats


def test_stats_roof_face() -> None:
    """The roof face is ~100.4 mm2 at 5 deg and within the limit."""
    stats = anchor_stats(_anchored_roof(), LIMIT)
    assert stats is not None
    assert stats.area_mm2 == pytest.approx(100.4, abs=0.1)
    assert stats.max_slope_deg == pytest.approx(5.0, abs=0.05)
    assert stats.steep_area_mm2 == 0.0
    assert stats.limit_deg == LIMIT


def test_stats_after_ten_degree_tilt_still_within() -> None:
    """Tilting 10 deg about Y puts the steepest near 11.2 deg, under the limit."""
    tilted = set_rotation(_anchored_roof(), (0.0, 10.0, 0.0))
    stats = anchor_stats(tilted, LIMIT)
    assert stats is not None
    assert stats.max_slope_deg == pytest.approx(11.2, abs=0.2)
    assert stats.steep_area_mm2 == 0.0


def test_stats_after_twenty_degree_tilt_is_over() -> None:
    """Tilting 20 deg exceeds the limit, with steep area counted."""
    tilted = set_rotation(_anchored_roof(), (0.0, 20.0, 0.0))
    stats = anchor_stats(tilted, LIMIT)
    assert stats is not None
    assert stats.max_slope_deg > LIMIT
    assert stats.steep_area_mm2 > 0.0
    assert stats.steep_area_mm2 <= stats.area_mm2 + 1e-9


def test_stats_without_a_limit_has_no_steep_area() -> None:
    """With no slope limit the steep area is 0 and the limit is None."""
    tilted = set_rotation(_anchored_roof(), (0.0, 20.0, 0.0))
    stats = anchor_stats(tilted, None)
    assert stats is not None
    assert stats.steep_area_mm2 == 0.0
    assert stats.limit_deg is None


def test_stats_none_without_anchors() -> None:
    """A body with no anchors has no stats."""
    assert anchor_stats(_roof(), LIMIT) is None


def test_stats_anchor_role_covers_the_whole_body() -> None:
    """An anchor-role body measures every triangle; a closed box folds (S13: > 90 deg)."""
    box = set_role(_stl_box(), Role.ANCHOR)
    stats = anchor_stats(box, LIMIT)
    assert stats is not None
    assert stats.area_mm2 == pytest.approx(2 * (10 * 20 + 10 * 30 + 20 * 30), abs=1e-6)
    # Top and bottom face opposite ways, so one of them folds back: 180 deg.
    assert stats.max_slope_deg == pytest.approx(180.0, abs=1e-6)


def _flat_with_degenerate() -> Body:
    verts = np.array([[0, 0, 0], [2, 0, 0], [0, 2, 0], [5, 5, 5], [6, 6, 6], [7, 7, 7]], float)
    faces = np.array([[0, 1, 2], [3, 4, 5]], dtype=np.int32)
    return set_role(body_from_mesh("d", "d", TriMesh(vertices=verts, faces=faces)), Role.ANCHOR)


def test_stats_ignore_degenerate_triangles() -> None:
    """A zero-area triangle adds no area and no slope."""
    stats = anchor_stats(_flat_with_degenerate(), LIMIT)
    assert stats is not None
    assert stats.area_mm2 == pytest.approx(2.0, abs=1e-9)
    assert stats.max_slope_deg == pytest.approx(0.0, abs=1e-6)


def test_stats_all_degenerate_is_zero() -> None:
    """A body of only degenerate triangles measures zero rather than failing."""
    verts = np.array([[0, 0, 0], [1, 1, 1], [2, 2, 2]], float)
    mesh = TriMesh(vertices=verts, faces=np.array([[0, 1, 2]], dtype=np.int32))
    body = set_role(body_from_mesh("d", "d", mesh, kind=BodyKind.SURFACE), Role.ANCHOR)
    assert anchor_stats(body, LIMIT) == AnchorStats(0.0, 0.0, 0.0, LIMIT)


# ------------------------------------------------------------------ card lines


def test_card_lines_within() -> None:
    """Within the limit: area/steepest line then the within line."""
    lines = anchor_card_lines(AnchorStats(100.4, 5.0, 0.0, 11.5))
    assert lines == ["Anchor: 100.4 mm2, steepest 5.0 deg", "Within the 11.5 deg slope limit"]


def test_card_lines_over_shows_a_percentage() -> None:
    """Over the limit: the line gives the share of area that is too steep."""
    lines = anchor_card_lines(AnchorStats(200.0, 20.0, 50.0, 11.5))
    assert lines[0] == "Anchor: 200.0 mm2, steepest 20.0 deg"
    assert lines[1] == "Too steep: 25% over the 11.5 deg limit (salmon)"


def test_card_lines_not_measured() -> None:
    """Without a limit the card says it was not measured."""
    lines = anchor_card_lines(AnchorStats(10.0, 3.0, 0.0, None))
    assert lines[1] == "Toolhead slope limit not measured"


# ------------------------------------------------------------------ property


@functools.cache
def _prop_body() -> Body:
    return set_role(_stl_box(), Role.PART)


@given(
    rot=st.tuples(*[st.floats(-180, 180)] * 3),
    scale=st.tuples(*[st.floats(0.25, 4.0)] * 3),
    top=st.booleans(),
)
def test_stats_area_equals_masked_triangle_areas(
    rot: tuple[float, float, float], scale: tuple[float, float, float], top: bool
) -> None:
    """Anchor area equals the placed area of the masked triangles; slopes stay in 0..180."""
    body = toggle_anchor_face(_prop_body(), 2 if top else 6)
    body = set_scale(set_rotation(body, rot), scale)
    stats = anchor_stats(body, LIMIT)
    assert stats is not None
    v: NDArray[np.float64] = body.world_vertices()
    tri = v[body.mesh.faces[body.anchor_mask()]]
    expected = 0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
    assert stats.area_mm2 == pytest.approx(float(expected.sum()), rel=1e-9)
    assert 0.0 <= stats.max_slope_deg <= 180.0 + 1e-9  # S13: folds read over 90
    assert 0.0 <= stats.steep_area_mm2 <= stats.area_mm2 + 1e-9


# ------------------------------------------------------------------ S16: per-anchor mode


def test_new_bodies_blend_to_flat() -> None:
    assert _roof().anchor_mode is AnchorMode.BLEND_TO_FLAT


def test_anchor_mode_values_are_the_file_strings() -> None:
    assert {m.value for m in AnchorMode} == {
        "blend_to_flat",
        "fade_to_top",
        "blend_to_next_anchor",
        "continue_to_top",  # ADR-0013, owner 2026-12-06
    }


@pytest.mark.parametrize("mode", list(AnchorMode))
def test_set_anchor_mode_sets_only_the_mode(mode: AnchorMode) -> None:
    roof = _roof()
    changed = set_anchor_mode(roof, mode)
    assert changed.anchor_mode is mode
    assert roof.anchor_mode is AnchorMode.BLEND_TO_FLAT  # the original is untouched
    assert changed.mesh is roof.mesh
    assert changed.anchor_faces == roof.anchor_faces
    assert changed.role is roof.role
    assert changed.id == roof.id


def test_body_equality_includes_the_anchor_mode() -> None:
    roof = _roof()
    other = set_anchor_mode(roof, AnchorMode.FADE_TO_TOP)
    assert roof != other
    assert set_anchor_mode(other, AnchorMode.BLEND_TO_FLAT) == roof
    assert set_anchor_mode(roof, AnchorMode.FADE_TO_TOP) == other


# ------------------------------------------------------------------ S19: modifier infill


def test_a_body_starts_with_no_infill_overrides() -> None:
    body = _cube()
    assert body.infill_density_pct is None
    assert body.infill_pattern is None


def test_set_modifier_infill_sets_both_fields_and_leaves_the_rest() -> None:
    body = _cube()
    edited = set_modifier_infill(body, 60.0, "gyroid")
    assert edited.infill_density_pct == 60.0
    assert edited.infill_pattern == "gyroid"
    assert (edited.id, edited.role, edited.mesh) == (body.id, body.role, body.mesh)
    assert body.infill_density_pct is None  # the original is untouched


def test_set_modifier_infill_none_clears_the_overrides() -> None:
    edited = set_modifier_infill(set_modifier_infill(_cube(), 60.0, "gyroid"), None, None)
    assert edited.infill_density_pct is None
    assert edited.infill_pattern is None
    assert edited == _cube()


def test_equality_includes_both_infill_fields() -> None:
    base = _cube()
    assert set_modifier_infill(base, 40.0, "grid") == set_modifier_infill(base, 40.0, "grid")
    assert set_modifier_infill(base, 40.0, "grid") != base
    assert set_modifier_infill(base, 40.0, "grid") != set_modifier_infill(base, 41.0, "grid")
    assert set_modifier_infill(base, 40.0, "grid") != set_modifier_infill(base, 40.0, "gyroid")
    assert set_modifier_infill(base, 40.0, None) != set_modifier_infill(base, None, None)
    assert set_modifier_infill(base, None, "grid") != set_modifier_infill(base, None, None)


# ------------------------------------------------------------------ S19: modifier walls


def test_a_body_starts_with_no_wall_override() -> None:
    assert _cube().wall_loops is None


def test_set_modifier_walls_sets_the_count_and_leaves_the_rest() -> None:
    body = _cube()
    edited = set_modifier_walls(body, 5)
    assert edited.wall_loops == 5
    assert (edited.id, edited.role, edited.mesh) == (body.id, body.role, body.mesh)
    assert (edited.infill_density_pct, edited.infill_pattern) == (None, None)
    assert body.wall_loops is None  # the original is untouched


def test_set_modifier_walls_none_clears_the_override() -> None:
    assert set_modifier_walls(set_modifier_walls(_cube(), 3), None) == _cube()


def test_equality_includes_wall_loops() -> None:
    base = _cube()
    assert set_modifier_walls(base, 4) == set_modifier_walls(base, 4)
    assert set_modifier_walls(base, 4) != base
    assert set_modifier_walls(base, 4) != set_modifier_walls(base, 5)
    assert set_modifier_walls(base, 0) != base  # zero walls is not "keep the plate's"
