"""Tests for ``anticline.machine.clearance``: the toolhead cone and the slope limit."""

from __future__ import annotations

import math

import msgspec
import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from anticline.machine.clearance import ClearanceCone, ClearanceError
from anticline.machine.config import ExtruderToolhead
from anticline.machine.configfile import builtin_machine_configs


def _toolhead() -> ExtruderToolhead:
    return builtin_machine_configs()["bambu_a1_mini"].toolheads[0]


def _a1() -> ClearanceCone:
    return ClearanceCone.of(_toolhead())


def _with_clearance(**changes: float | None) -> ExtruderToolhead:
    head = _toolhead()
    return msgspec.structs.replace(
        head, clearance=msgspec.structs.replace(head.clearance, **changes)
    )


# ---------------------------------------------------------------- construction


def test_of_builtin_a1_mini() -> None:
    """The built-in A1 mini gives 12 deg, 0.5 deg margin, 0.2 mm start, 25 mm rod."""
    cone = _a1()
    assert cone.relief_angle_deg == 12.0
    assert cone.margin_deg == 0.5
    assert cone.start_radius_mm == pytest.approx(0.2, abs=1e-9)
    assert cone.height_to_rod_mm == 25.0


def test_unmeasured_relief_angle_raises() -> None:
    """A toolhead with no relief angle is refused, naming 'measured'."""
    with pytest.raises(ClearanceError, match="measured"):
        ClearanceCone.of(_with_clearance(relief_angle_deg=None))


def test_start_radius_defaults_to_half_nozzle() -> None:
    """Without cone_start_radius_mm the cone starts at half the nozzle diameter."""
    head = _with_clearance(cone_start_radius_mm=None)
    assert ClearanceCone.of(head).start_radius_mm == pytest.approx(
        head.nozzle_diameter_mm / 2.0, abs=1e-9
    )


def test_clearance_error_is_value_error() -> None:
    """ClearanceError can be caught as ValueError."""
    assert issubclass(ClearanceError, ValueError)


@pytest.mark.parametrize(
    ("angle", "margin", "start", "rod"),
    [
        (0.0, 0.5, 0.2, 25.0),
        (90.0, 0.5, 0.2, 25.0),
        (-5.0, 0.5, 0.2, 25.0),
        (12.0, -0.1, 0.2, 25.0),
        (12.0, 0.5, -0.1, 25.0),
        (12.0, 0.5, 0.2, 0.0),
    ],
)
def test_invalid_cones_raise(angle: float, margin: float, start: float, rod: float) -> None:
    """Impossible cone parameters raise ClearanceError."""
    with pytest.raises(ClearanceError):
        ClearanceCone(angle, margin, start, rod)


# ---------------------------------------------------------------- slope limit


def test_max_layer_slope_deg_is_11_5() -> None:
    """The A1 mini's steepest layer is 12 - 0.5 = 11.5 degrees."""
    assert _a1().max_layer_slope_deg == pytest.approx(11.5, abs=1e-9)


def test_max_layer_slope_is_tan() -> None:
    """The gradient form is tan(11.5 deg), about 0.2035."""
    assert _a1().max_layer_slope == pytest.approx(math.tan(math.radians(11.5)), abs=1e-12)
    assert _a1().max_layer_slope == pytest.approx(0.2035, abs=1e-4)


def test_margin_larger_than_angle_gives_zero_slope() -> None:
    """A margin beyond the relief angle leaves no slope at all."""
    cone = ClearanceCone(5.0, 8.0, 0.2, 25.0)
    assert cone.max_layer_slope_deg == 0.0
    assert cone.max_layer_slope == 0.0


# ---------------------------------------------------------------- height_at


@pytest.mark.parametrize(("r", "expected"), [(1.0, 0.17), (5.0, 1.02), (10.0, 2.08), (20.0, 4.21)])
def test_height_matches_doc_table(r: float, expected: float) -> None:
    """The heights match docs/machine/a1-mini-clearance.md (to 0.01 mm)."""
    assert float(_a1().height_at(r, 0.0)) == pytest.approx(expected, abs=0.01)


def test_height_ten_mm_near_47_2() -> None:
    """At r = 47.2 mm the cone is 10 mm up."""
    assert float(_a1().height_at(47.2, 0.0)) == pytest.approx(10.0, abs=0.05)


def test_height_zero_inside_start_radius() -> None:
    """Within the start radius the underside is at the tip (0)."""
    cone = _a1()
    assert float(cone.height_at(0.0, 0.0)) == 0.0
    assert float(cone.height_at(0.1, 0.1)) == 0.0
    assert float(cone.height_at(0.2, 0.0)) == pytest.approx(0.0, abs=1e-12)


def test_height_capped_at_rod() -> None:
    """Far away the cone is capped at 25 mm (the gantry)."""
    cone = _a1()
    assert float(cone.height_at(118.0, 0.0)) == pytest.approx(25.0, abs=0.1)
    assert float(cone.height_at(500.0, 500.0)) == 25.0


def test_height_uses_hypot_and_broadcasts() -> None:
    """dx and dy broadcast, and only the radius matters."""
    cone = _a1()
    dx = np.array([[3.0], [0.0]])
    dy = np.array([4.0, 5.0, 0.0])
    out = cone.height_at(dx, dy)
    assert out.shape == (2, 3)
    assert out.dtype == np.float64
    assert out[0, 0] == pytest.approx(float(cone.height_at(5.0, 0.0)), abs=1e-12)
    assert out[1, 1] == pytest.approx(float(cone.height_at(5.0, 0.0)), abs=1e-12)


_radius = st.floats(min_value=0.0, max_value=300.0, allow_nan=False)


@given(r1=_radius, r2=_radius)
def test_height_monotonic_in_radius(r1: float, r2: float) -> None:
    """Heights never decrease as r grows."""
    cone = _a1()
    lo, hi = sorted((r1, r2))
    assert float(cone.height_at(lo, 0.0)) <= float(cone.height_at(hi, 0.0)) + 1e-12


@given(r=_radius)
def test_height_never_exceeds_r_tan_alpha(r: float) -> None:
    """The cone never rises faster than r * tan(alpha)."""
    cone = _a1()
    bound = r * math.tan(math.radians(cone.relief_angle_deg))
    assert float(cone.height_at(r, 0.0)) <= bound + 1e-9


# ---------------------------------------------------------------- radius_at


@given(h=st.floats(min_value=0.0, max_value=25.0, allow_nan=False))
def test_radius_at_inverts_height_at(h: float) -> None:
    """height_at(radius_at(h)) == h for h within the cone's range."""
    cone = _a1()
    assert float(cone.height_at(cone.radius_at(h), 0.0)) == pytest.approx(h, abs=1e-6)


def test_radius_at_clamps() -> None:
    """Heights below 0 or above the rod are clamped."""
    cone = _a1()
    assert cone.radius_at(-3.0) == pytest.approx(cone.start_radius_mm, abs=1e-12)
    assert cone.radius_at(1000.0) == pytest.approx(cone.radius_at(25.0), abs=1e-12)


# ---------------------------------------------------------------- sample


def test_sample_shape_and_symmetry() -> None:
    """The grid is square, centred, and symmetric in both axes."""
    xs, ys, heights = _a1().sample(10.0, 0.5)
    assert xs.shape == ys.shape == (41,)
    assert heights.shape == (41, 41)
    assert xs[0] == pytest.approx(-10.0, abs=1e-9)
    assert xs[-1] == pytest.approx(10.0, abs=1e-9)
    assert heights[20, 20] == 0.0
    assert np.allclose(heights, heights[::-1, :], atol=1e-12)
    assert np.allclose(heights, heights[:, ::-1], atol=1e-12)


def test_sample_indexed_iy_ix() -> None:
    """heights[iy, ix] is the height at (xs[ix], ys[iy])."""
    cone = _a1()
    xs, ys, heights = cone.sample(4.0, 1.0)
    assert heights[2, 8] == pytest.approx(float(cone.height_at(xs[8], ys[2])), abs=1e-12)


@pytest.mark.parametrize(("half", "step"), [(10.0, 0.0), (10.0, -1.0), (0.0, 1.0), (-5.0, 1.0)])
def test_sample_rejects_non_positive(half: float, step: float) -> None:
    """A non-positive step or width raises ValueError."""
    with pytest.raises(ValueError, match="positive"):
        _a1().sample(half, step)


# ---------------------------------------------------------------- cone_mesh


def test_cone_mesh_rings_and_dtypes() -> None:
    """Bottom ring at the start radius (z=0), top ring at radius_at(h) (z=h)."""
    cone = _a1()
    segments = 24
    vertices, faces = cone.cone_mesh(3.0, segments)
    assert vertices.dtype == np.float32
    assert faces.dtype == np.int32
    assert vertices.shape == (2 * segments, 3)
    assert faces.shape == (2 * segments, 3)
    bottom, top = vertices[:segments], vertices[segments:]
    assert np.allclose(bottom[:, 2], 0.0, atol=1e-6)
    assert np.allclose(np.hypot(bottom[:, 0], bottom[:, 1]), cone.start_radius_mm, atol=1e-5)
    assert np.allclose(top[:, 2], 3.0, atol=1e-6)
    assert np.allclose(np.hypot(top[:, 0], top[:, 1]), cone.radius_at(3.0), atol=1e-5)


def test_cone_mesh_faces_valid_and_on_surface() -> None:
    """Face indices are in range and every vertex lies on the cone surface."""
    cone = _a1()
    vertices, faces = cone.cone_mesh(3.0)
    assert faces.min() >= 0
    assert faces.max() < len(vertices)
    r = np.hypot(vertices[:, 0], vertices[:, 1]).astype(np.float64)
    expected = cone.height_at(r, 0.0)
    assert np.allclose(vertices[:, 2], expected, atol=1e-4)


def test_cone_mesh_height_capped_at_rod() -> None:
    """A height above the rod is clipped to the rod height."""
    cone = _a1()
    vertices, _ = cone.cone_mesh(100.0, 8)
    assert float(vertices[:, 2].max()) == pytest.approx(25.0, abs=1e-4)
