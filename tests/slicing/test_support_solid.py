"""Tests for ``anticline.slicing.support_solid``: overhang faces and bed-only support."""

from __future__ import annotations

import math

import manifold3d  # type: ignore[import-not-found]
import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from anticline.slicing.geometry import Solid
from anticline.slicing.support_solid import grid_support_solid, overhang_triangles


def _box(x0: float, y0: float, z0: float, dx: float, dy: float, dz: float) -> Solid:
    return Solid(manifold3d.Manifold.cube((dx, dy, dz), center=False).translate((x0, y0, z0)))


def _union(*solids: Solid) -> Solid:
    return Solid.union(list(solids))


def _t_part() -> Solid:
    """A T: a 4 mm stem on the bed, a 16 x 10 mm plate on top with 6 mm wings, underside z = 5."""
    return _union(_box(0, 0, 0, 4, 10, 8), _box(-6, 0, 5, 16, 10, 3))


def _wedge(slope_deg: float) -> Solid:
    """A block whose underside slopes ``slope_deg`` from horizontal (rising along +x)."""
    rise = 10.0 * math.tan(math.radians(slope_deg))
    pts = np.array(
        [
            [0, 0, 5],
            [0, 10, 5],
            [10, 0, 5 + rise],
            [10, 10, 5 + rise],
            [0, 0, 30],
            [0, 10, 30],
            [10, 0, 30],
            [10, 10, 30],
        ],
        dtype=float,
    )
    return Solid(manifold3d.Manifold.hull_points(pts))


def _projected_area(tris: np.ndarray) -> float:
    return float(
        0.5 * np.abs(np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])[:, 2]).sum()
    )


# --- overhang_triangles ----------------------------------------------------------------


def test_horizontal_underside_is_found_at_45() -> None:
    tris = overhang_triangles(_t_part(), 45.0)
    assert tris.shape[1:] == (3, 3)
    assert len(tris) > 0
    assert np.allclose(tris[:, :, 2], 5.0)
    assert _projected_area(tris) == pytest.approx(2 * 6 * 10, abs=1e-6)


def test_threshold_zero_finds_nothing() -> None:
    assert len(overhang_triangles(_t_part(), 0.0)) == 0


def test_faces_on_the_bed_are_never_returned() -> None:
    """Even at the most generous threshold the bed face of the stem is skipped."""
    tris = overhang_triangles(_t_part(), 90.0)
    assert len(tris) > 0
    assert (tris[:, :, 2].max(axis=1) > 1e-3).all()


def test_a_part_resting_on_the_bed_has_no_overhang() -> None:
    assert len(overhang_triangles(_box(0, 0, 0, 5, 5, 5), 45.0)) == 0


def test_empty_part_has_no_overhang() -> None:
    assert len(overhang_triangles(Solid(manifold3d.Manifold()), 45.0)) == 0


def test_a_30_degree_underside_needs_support_at_45_but_not_at_20() -> None:
    wedge = _wedge(30.0)
    needs = overhang_triangles(wedge, 45.0)
    assert len(needs) > 0
    # Only the sloped underside qualifies: its projected area is the 10 x 10 footprint.
    assert _projected_area(needs) == pytest.approx(100.0, abs=1e-6)
    assert len(overhang_triangles(wedge, 20.0)) == 0


# --- grid_support_solid ----------------------------------------------------------------


def test_overhang_over_the_bed_gets_a_support_to_the_bed() -> None:
    part = _t_part()
    built = grid_support_solid(part, 45.0)
    assert not built.solid.is_empty
    assert built.blocked_mm2 == 0.0
    for piece in built.solid.pieces():
        assert piece.bounds()[0][2] == pytest.approx(0.0, abs=1e-3)
    assert built.solid.intersection(part).volume == pytest.approx(0.0, abs=1e-4)
    assert built.solid.footprint().area == pytest.approx(120.0, rel=0.01)
    # The columns stop at the underside.
    assert built.solid.bounds()[1][2] == pytest.approx(5.0, abs=1e-3)


def test_no_overhang_gives_empty_support() -> None:
    built = grid_support_solid(_box(0, 0, 0, 5, 5, 5), 45.0)
    assert built.solid.is_empty
    assert built.blocked_mm2 == 0.0


def test_shadow_on_a_lower_step_is_dropped_and_reported() -> None:
    """A support that would stand on the part's own step is dropped (bed-only)."""
    part = _union(
        _box(0, 0, 0, 5, 10, 10),  # the stem
        _box(5, 0, 0, 10, 10, 2),  # a low step beside it
        _box(5, 0, 6, 10, 10, 2),  # an arm over the step, underside z = 6
    )
    built = grid_support_solid(part, 45.0)
    assert built.solid.is_empty
    assert built.blocked_mm2 == pytest.approx(100.0, rel=0.01)


@settings(max_examples=25, deadline=None)
@given(
    width=st.floats(2.0, 15.0),
    depth=st.floats(2.0, 12.0),
    height=st.floats(2.0, 15.0),
)
def test_box_overhang_support_never_overlaps_the_part(
    width: float, depth: float, height: float
) -> None:
    part = _union(_box(0, 0, 0, 4, depth, height + 2), _box(4, 0, height, width, depth, 2))
    built = grid_support_solid(part, 45.0)
    assert not built.solid.is_empty
    assert built.blocked_mm2 == 0.0
    assert built.solid.intersection(part).volume == pytest.approx(0.0, abs=1e-4)
    for piece in built.solid.pieces():
        assert piece.bounds()[0][2] == pytest.approx(0.0, abs=1e-3)
    assert built.solid.volume == pytest.approx(width * depth * height, rel=1e-3)
