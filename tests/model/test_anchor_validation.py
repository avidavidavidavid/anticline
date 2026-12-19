"""Tests for the S13 anchor validation: signed slopes, steep mask, card wording."""

from __future__ import annotations

import functools
from pathlib import Path

import numpy as np
import pytest

from anticline.io.importer import import_file
from anticline.io.step_mesh import TriMesh
from anticline.model.anchors import (
    AnchorStats,
    anchor_card_lines,
    anchor_stats,
    steep_anchor_mask,
    toggle_anchor_face,
    triangle_slopes,
)
from anticline.model.body import Body, BodyKind, Role, body_from_mesh
from anticline.model.placement import set_rotation
from anticline.ui.startup import load_dev_models

LIMIT = 11.5
MODELS = Path(__file__).resolve().parents[2] / "3d_models"
ROOF_FACE = 2


@functools.cache
def _surface(name: str) -> Body:
    """An imported test surface as a free anchor body."""
    imported = import_file(MODELS / f"{name}.STEP").bodies[0]
    return body_from_mesh(
        name,
        name,
        imported.mesh,
        kind=BodyKind.SURFACE,
        role=Role.ANCHOR,
        face_ids=imported.face_ids,
    )


@functools.cache
def _dev() -> tuple[Body, Body]:
    bodies, problems = load_dev_models()
    assert not problems
    return bodies[0], bodies[1]


def _quad(flip: bool, role: Role = Role.ANCHOR) -> Body:
    """A flat 10 x 10 square in the XY plane, two triangles; normals up unless flipped."""
    verts = np.array([[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0]], np.float64)
    faces = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int32)
    if flip:
        faces = faces[:, [0, 2, 1]]
    return body_from_mesh(
        "q", "q", TriMesh(vertices=verts, faces=faces), kind=BodyKind.SURFACE, role=role
    )


def _roof_anchor() -> Body:
    roof = _dev()[1]
    return toggle_anchor_face(roof, int(np.flatnonzero(roof.face_ids == ROOF_FACE)[0]))


# ---------------------------------------------------------------- exit check


def test_collision_surface_is_flagged_everywhere_at_the_limit() -> None:
    """The 20 deg V is steeper than 11.5 deg in every triangle."""
    mask = steep_anchor_mask(_surface("collision_surface_test"), LIMIT)
    assert mask.shape == (4,)
    assert mask.all()


@pytest.mark.parametrize("name", ["angled_surface", "wave_surface"])
def test_gentle_surfaces_are_not_flagged(name: str) -> None:
    """The 5 deg and the wave surface (max about 7.3 deg) stay under 11.5 deg."""
    assert not steep_anchor_mask(_surface(name), LIMIT).any()


# ---------------------------------------------------------------- triangle_slopes


def test_flat_upward_surface_reads_zero() -> None:
    """A flat surface facing up has slope 0."""
    np.testing.assert_allclose(triangle_slopes(_quad(False)), 0.0, atol=1e-6)


def test_reversed_normals_still_read_zero_for_an_anchor_body() -> None:
    """A free anchor with reversed normals is still flat: the majority side is 'up'."""
    np.testing.assert_allclose(triangle_slopes(_quad(True)), 0.0, atol=1e-6)


def test_part_anchor_face_facing_down_reads_about_180() -> None:
    """A part's anchor face (outward normal) pointing down is a fold, near 180 deg."""
    flipped = set_rotation(_roof_anchor(), (180.0, 0.0, 0.0))
    slopes = triangle_slopes(flipped)[flipped.anchor_mask()]
    assert slopes.min() > 170.0
    assert slopes.max() == pytest.approx(175.0, abs=0.1)  # the roof face is 5 deg


def test_part_anchor_face_facing_up_reads_its_slope() -> None:
    """The roof face upright reads its 5 deg."""
    body = _roof_anchor()
    slopes = triangle_slopes(body)[body.anchor_mask()]
    np.testing.assert_allclose(slopes, 5.0, atol=0.05)


def test_vertical_face_reads_ninety() -> None:
    """A side face of the cube marked as an anchor reads 90 deg."""
    cube = _dev()[0]
    slopes = triangle_slopes(cube)
    side = int(np.flatnonzero(np.abs(slopes - 90.0) < 1e-6)[0])
    marked = toggle_anchor_face(cube, side)
    assert triangle_slopes(marked)[side] == pytest.approx(90.0, abs=1e-6)
    stats = anchor_stats(marked, LIMIT)
    assert stats is not None
    assert stats.max_slope_deg == pytest.approx(90.0, abs=1e-6)


def test_zero_area_triangle_is_nan_and_ignored_by_the_stats() -> None:
    """A degenerate triangle reads NaN and adds nothing to the anchor stats."""
    verts = np.array([[0, 0, 0], [2, 0, 0], [0, 2, 0], [5, 5, 5], [6, 6, 6], [7, 7, 7]], np.float64)
    faces = np.array([[0, 1, 2], [3, 4, 5]], dtype=np.int32)
    body = body_from_mesh("d", "d", TriMesh(verts, faces), kind=BodyKind.SURFACE, role=Role.ANCHOR)
    slopes = triangle_slopes(body)
    assert slopes[0] == pytest.approx(0.0, abs=1e-6)
    assert np.isnan(slopes[1])
    stats = anchor_stats(body, LIMIT)
    assert stats is not None
    assert stats.area_mm2 == pytest.approx(2.0, abs=1e-9)
    assert stats.steep_area_mm2 == 0.0


# ---------------------------------------------------------------- steep_anchor_mask


def test_mask_without_limit_marks_only_folds() -> None:
    """With limit None, a 20 deg surface is fine but a fold (over 90 deg) is marked."""
    assert not steep_anchor_mask(_surface("collision_surface_test"), None).any()
    flipped = set_rotation(_roof_anchor(), (180.0, 0.0, 0.0))
    mask = steep_anchor_mask(flipped, None)
    np.testing.assert_array_equal(mask, flipped.anchor_mask())


def test_mask_for_a_body_without_anchors_is_empty() -> None:
    """A plain part has no anchors, so nothing is marked."""
    assert not steep_anchor_mask(_dev()[1], LIMIT).any()


def test_mask_only_marks_anchor_triangles() -> None:
    """Non-anchor triangles of a part are never marked even if steep."""
    body = _roof_anchor()
    tilted = set_rotation(body, (0.0, 30.0, 0.0))
    mask = steep_anchor_mask(tilted, LIMIT)
    assert not (mask & ~tilted.anchor_mask()).any()
    assert mask.any()


# ---------------------------------------------------------------- card lines


def test_card_says_folds_back_over_ninety() -> None:
    """A max slope over 90 deg reads 'folds back (overhang)'."""
    lines = anchor_card_lines(AnchorStats(50.0, 175.0, 50.0, LIMIT))
    assert lines[0] == "Anchor: 50.0 mm2, folds back (overhang)"


def test_card_steep_line_ends_with_salmon() -> None:
    """The steep line carries the '(salmon)' suffix."""
    lines = anchor_card_lines(AnchorStats(100.0, 20.0, 100.0, LIMIT))
    assert lines[1] == "Too steep: 100% over the 11.5 deg limit (salmon)"


def test_card_without_limit_but_steep_says_folds() -> None:
    """With no limit and a steep area the limit reads '90 deg (folds)'."""
    lines = anchor_card_lines(AnchorStats(100.0, 120.0, 40.0, None))
    assert lines[1] == "Too steep: 40% over the 90 deg (folds) (salmon)"
