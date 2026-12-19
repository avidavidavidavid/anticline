"""Tests for anticline.model.overhangs: the S13 part overhang warning."""

from __future__ import annotations

import functools

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from anticline.io.step_mesh import TriMesh
from anticline.model.body import Body, body_from_mesh
from anticline.model.overhangs import (
    ON_BED_MM,
    OVERHANG_ANGLE_DEG,
    OverhangStats,
    overhang_card_line,
    overhang_mask,
    overhang_stats,
)
from anticline.model.placement import set_rotation, set_scale
from anticline.ui.startup import load_dev_models


@functools.cache
def _cube() -> Body:
    bodies, problems = load_dev_models()
    assert not problems
    return bodies[0]


def _tilted_facet(angle_deg: float, z0: float) -> Body:
    """One triangle facing down, its normal ``angle_deg`` from straight down, base at z0."""
    a = np.radians(angle_deg)
    # Edge u along X; edge v tilted about X so the downward normal leans by ``a``.
    u = np.array([10.0, 0.0, 0.0])
    v = np.array([0.0, 10.0 * np.cos(a), 10.0 * np.sin(a)])
    p0 = np.array([0.0, 0.0, z0])
    verts = np.array([p0, p0 + u, p0 + v])
    faces = np.array([[0, 2, 1]], dtype=np.int32)  # u x v points +Z; reversed -> down
    return body_from_mesh("f", "f", TriMesh(vertices=verts, faces=faces))


def test_upright_cube_has_no_overhang() -> None:
    """The cube on the bed has only its bottom face down, and that rests on the bed."""
    assert not overhang_mask(_cube()).any()
    assert overhang_stats(_cube()) is None


def test_flipped_cube_notch_floor_overhangs() -> None:
    """Upside down, the cube's notch floor is 25 mm2 of overhang from Z 5.0."""
    flipped = set_rotation(_cube(), (180.0, 0.0, 0.0))
    stats = overhang_stats(flipped)
    assert stats is not None
    assert stats.area_mm2 == pytest.approx(25.0, abs=1e-6)
    assert stats.lowest_z_mm == pytest.approx(5.0, abs=1e-6)
    assert overhang_card_line(stats) == "Warning: 25.0 mm2 overhangs from Z 5.0 (no supports yet)"


def test_angle_constant_is_the_usual_rule() -> None:
    """The rule is the 45 deg overhang angle."""
    assert OVERHANG_ANGLE_DEG == 45.0


def test_face_exactly_45_degrees_from_down_does_not_count() -> None:
    """The boundary is exclusive: 45 deg from straight down is printable."""
    assert not overhang_mask(_tilted_facet(OVERHANG_ANGLE_DEG, 5.0)).any()


def test_face_30_degrees_from_down_counts() -> None:
    """A face 30 deg from straight down overhangs."""
    body = _tilted_facet(30.0, 5.0)
    assert overhang_mask(body).all()
    stats = overhang_stats(body)
    assert stats is not None
    assert stats.lowest_z_mm == pytest.approx(5.0, abs=1e-9)


def test_face_60_degrees_from_down_does_not_count() -> None:
    """A steeper face is not an overhang."""
    assert not overhang_mask(_tilted_facet(60.0, 5.0)).any()


def test_downward_face_on_the_bed_does_not_count() -> None:
    """A down-facing triangle at or below ON_BED_MM rests on the bed."""
    assert not overhang_mask(_tilted_facet(0.0, 0.0)).any()
    assert not overhang_mask(_tilted_facet(0.0, ON_BED_MM)).any()
    assert overhang_mask(_tilted_facet(0.0, ON_BED_MM + 0.5)).all()


def test_degenerate_triangle_is_not_an_overhang() -> None:
    """A zero-area triangle never counts."""
    verts = np.array([[0, 0, 5], [1, 1, 5], [2, 2, 5]], np.float64)
    body = body_from_mesh("d", "d", TriMesh(verts, np.array([[0, 1, 2]], dtype=np.int32)))
    assert not overhang_mask(body).any()


def test_card_line_formats_thousands() -> None:
    """The card line groups thousands and keeps one decimal."""
    line = overhang_card_line(OverhangStats(1234.56, 7.25))
    assert line == "Warning: 1,234.6 mm2 overhangs from Z 7.2 (no supports yet)"


@given(
    rot=st.tuples(*[st.floats(-180, 180)] * 3),
    scale=st.floats(0.5, 3.0),
)
def test_overhang_area_never_exceeds_downward_area(
    rot: tuple[float, float, float], scale: float
) -> None:
    """Overhanging area is part of, never more than, the total downward-facing area."""
    body = set_rotation(_cube(), rot)
    body = set_scale(body, (scale, scale, scale))
    tri = body.world_vertices()[body.mesh.faces]
    normal = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    area = np.linalg.norm(normal, axis=1) / 2.0
    down = float(area[normal[:, 2] < 0].sum())
    mask = overhang_mask(body)
    assert float(area[mask].sum()) <= down + 1e-9
    assert not (mask & (normal[:, 2] >= 0)).any()
    stats = overhang_stats(body)
    assert (stats is None) == (not mask.any())
