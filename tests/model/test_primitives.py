"""Tests for anticline.model.primitives (generated anchor surfaces, ADR-0021)."""

from __future__ import annotations

import dataclasses
import math
from typing import Any

import numpy as np
import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.io.step_mesh import TriMesh
from anticline.model.body import Body, BodyKind, Role, body_from_mesh
from anticline.model.placement import set_position
from anticline.model.primitives import (
    FIT_MARGIN_MM,
    FLAT_MM,
    LIMIT_MARGIN_DEG,
    MAX_CELLS,
    MESH_MARGIN_DEG,
    Shape,
    SurfaceSpec,
    default_spec,
    fit_to_part,
    mesh_slope_deg,
    surface_body,
    surface_mesh,
    with_spec,
)

# Slope check tolerance: a linear triangle over a curved surface can be slightly steeper
# than the analytic maximum gradient, so allow 5 % relative plus 0.3 degrees.
SLOPE_REL_TOL = 0.05
SLOPE_ABS_TOL_DEG = 0.3

_QUADS = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))
_BOX_SIZE = (10.0, 20.0, 30.0)

_size = st.floats(5.0, 60.0)
_direction = st.floats(-180.0, 180.0)


@st.composite
def specs(draw: st.DrawFn, shape: Shape | None = None) -> SurfaceSpec:
    """A valid, modest-size spec of ``shape`` (random shape if None)."""
    s = draw(st.sampled_from(list(Shape))) if shape is None else shape
    w, d, direction = draw(_size), draw(_size), draw(_direction)
    if s is Shape.PLANE:
        return SurfaceSpec(s, w, d, slope_deg=draw(st.floats(-60.0, 60.0)), direction_deg=direction)
    if s in (Shape.WAVE, Shape.RIPPLE):
        return SurfaceSpec(
            s,
            w,
            d,
            amplitude_mm=draw(st.floats(-5.0, 5.0)),
            wavelength_mm=draw(st.floats(15.0, 100.0)),
            direction_deg=direction,
        )
    if s is Shape.BARREL:
        t = math.radians(direction)
        across = (w / 2) * abs(math.sin(t)) + (d / 2) * abs(math.cos(t))
        frac = draw(st.floats(-0.6, 0.6))
        return SurfaceSpec(s, w, d, height_mm=frac * across, direction_deg=direction)
    return SurfaceSpec(s, w, d, height_mm=draw(st.floats(-30.0, 30.0)), direction_deg=direction)


def _triangle_slopes_deg(mesh: TriMesh) -> NDArray[np.float64]:
    tri = mesh.vertices[mesh.faces]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    return np.degrees(np.arctan2(np.hypot(n[:, 0], n[:, 1]), n[:, 2]))


def _box(body_id: str, x: float, y: float) -> Body:
    corners = np.array([[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], np.float64)
    tris = [t for a, b, c, d in _QUADS for t in ((a, b, c), (a, c, d))]
    mesh = TriMesh(vertices=corners * _BOX_SIZE, faces=np.array(tris, dtype=np.int32))
    return set_position(body_from_mesh(body_id, f"box {body_id}", mesh), x, y, 0.0)


# --------------------------------------------------------------------- validation
@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
@pytest.mark.parametrize(
    "field",
    [
        "width_mm",
        "depth_mm",
        "slope_deg",
        "amplitude_mm",
        "wavelength_mm",
        "height_mm",
        "direction_deg",
    ],
)
def test_non_finite_values_rejected(field: str, bad: float) -> None:
    kwargs: dict[str, Any] = {field: bad}
    base: dict[str, Any] = {"width_mm": 50.0, "depth_mm": 50.0}
    base.update(kwargs)
    with pytest.raises(ValueError, match=r".+"):
        SurfaceSpec(Shape.PLANE, **base)


@pytest.mark.parametrize("field", ["width_mm", "depth_mm"])
@pytest.mark.parametrize("bad", [0.999, 0.0, -5.0, 1000.001, 5000.0])
def test_size_out_of_range_rejected(field: str, bad: float) -> None:
    base: dict[str, Any] = {"width_mm": 50.0, "depth_mm": 50.0}
    base[field] = bad
    with pytest.raises(ValueError, match=r".+"):
        SurfaceSpec(Shape.PLANE, **base)


@pytest.mark.parametrize("slope", [60.001, -60.001, 90.0])
def test_slope_out_of_range_rejected(slope: float) -> None:
    with pytest.raises(ValueError, match=r".+"):
        SurfaceSpec(Shape.PLANE, 50.0, 50.0, slope_deg=slope)


@pytest.mark.parametrize("field", ["amplitude_mm", "height_mm"])
@pytest.mark.parametrize("bad", [100.001, -100.001, 1e6])
def test_amplitude_and_height_out_of_range_rejected(field: str, bad: float) -> None:
    kwargs: dict[str, Any] = {field: bad}
    with pytest.raises(ValueError, match=r".+"):
        SurfaceSpec(Shape.WAVE, 50.0, 50.0, **kwargs)


@pytest.mark.parametrize("bad", [0.999, 0.0, -1.0, 2000.001])
def test_wavelength_out_of_range_rejected(bad: float) -> None:
    with pytest.raises(ValueError, match=r".+"):
        SurfaceSpec(Shape.WAVE, 50.0, 50.0, wavelength_mm=bad)


def test_unknown_shape_rejected() -> None:
    with pytest.raises(ValueError, match=r".+"):
        SurfaceSpec("torus", 50.0, 50.0)  # type: ignore[arg-type]


@pytest.mark.parametrize("height", [20.0, -20.0, 25.0, 30.0])
def test_barrel_not_lower_than_half_span_rejected(height: float) -> None:
    # Direction 0: the span across is y, half of depth = 20 mm.
    with pytest.raises(ValueError, match=r".+"):
        SurfaceSpec(Shape.BARREL, 100.0, 40.0, height_mm=height, direction_deg=0.0)


def test_barrel_half_span_follows_direction() -> None:
    # Direction 90: across is x, half of width = 10 mm, so 15 mm is too tall.
    with pytest.raises(ValueError, match=r".+"):
        SurfaceSpec(Shape.BARREL, 20.0, 100.0, height_mm=15.0, direction_deg=90.0)
    SurfaceSpec(Shape.BARREL, 20.0, 100.0, height_mm=9.0, direction_deg=90.0)


def test_valid_edge_values_accepted() -> None:
    SurfaceSpec(Shape.PLANE, 1.0, 1.0, slope_deg=60.0)
    SurfaceSpec(Shape.PLANE, 1000.0, 1000.0, slope_deg=-60.0)
    SurfaceSpec(Shape.WAVE, 50.0, 50.0, amplitude_mm=100.0, wavelength_mm=1.0)
    SurfaceSpec(Shape.WAVE, 50.0, 50.0, amplitude_mm=-100.0, wavelength_mm=2000.0)
    SurfaceSpec(Shape.DOME, 50.0, 50.0, height_mm=-100.0)
    SurfaceSpec(Shape.DOME, 50.0, 50.0, height_mm=100.0)
    SurfaceSpec(Shape.BARREL, 100.0, 200.0, height_mm=99.9)  # just under half of 200


def test_string_shape_name_is_coerced_or_accepted() -> None:
    # Shape is a StrEnum, so a plain valid name compares equal and must validate.
    SurfaceSpec("plane", 50.0, 50.0)  # type: ignore[arg-type]


def test_spec_is_frozen() -> None:
    spec = SurfaceSpec(Shape.PLANE, 50.0, 50.0)
    with pytest.raises(dataclasses.FrozenInstanceError):
        spec.width_mm = 10.0  # type: ignore[misc]


def test_labels_exist_for_every_shape() -> None:
    for shape in Shape:
        assert SurfaceSpec(shape, 50.0, 50.0).label


# ------------------------------------------------------------------------- meshes
@pytest.mark.parametrize("shape", list(Shape))
@given(data=st.data())
@settings(max_examples=25, deadline=None)
def test_mesh_invariants(shape: Shape, data: st.DataObject) -> None:
    spec = data.draw(specs(shape))
    mesh = surface_mesh(spec)
    v = mesh.vertices
    assert np.isfinite(v).all()
    assert v[:, 0].min() == pytest.approx(-spec.width_mm / 2, abs=1e-9)
    assert v[:, 0].max() == pytest.approx(spec.width_mm / 2, abs=1e-9)
    assert v[:, 1].min() == pytest.approx(-spec.depth_mm / 2, abs=1e-9)
    assert v[:, 1].max() == pytest.approx(spec.depth_mm / 2, abs=1e-9)
    assert len(mesh.faces) <= MAX_CELLS**2 * 2
    assert mesh.faces.min() >= 0
    assert mesh.faces.max() < len(v)
    tri = v[mesh.faces]
    normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    assert (normals[:, 2] > 0.0).all()
    np.testing.assert_allclose(v[:, 2], spec.height_at(v[:, :2]), atol=1e-9)


@given(spec=specs(), spacing=st.floats(0.5, 5.0))
@settings(max_examples=25, deadline=None)
def test_mesh_triangle_count_matches_grid(spec: SurfaceSpec, spacing: float) -> None:
    mesh = surface_mesh(spec, spacing)
    nx = min(max(1, math.ceil(spec.width_mm / spacing)), MAX_CELLS)
    ny = min(max(1, math.ceil(spec.depth_mm / spacing)), MAX_CELLS)
    assert len(mesh.vertices) == (nx + 1) * (ny + 1)
    assert len(mesh.faces) == 2 * nx * ny


@pytest.mark.parametrize("spacing", [0.0, -1.0, math.nan])
def test_mesh_rejects_non_positive_spacing(spacing: float) -> None:
    with pytest.raises(ValueError, match=r".+"):
        surface_mesh(SurfaceSpec(Shape.PLANE, 50.0, 50.0), spacing)


@pytest.mark.slow
def test_mesh_is_capped_for_the_largest_surface() -> None:
    mesh = surface_mesh(SurfaceSpec(Shape.DOME, 1000.0, 1000.0, height_mm=10.0))
    assert len(mesh.faces) == MAX_CELLS**2 * 2
    assert len(mesh.vertices) == (MAX_CELLS + 1) ** 2


def test_tiny_surface_still_has_a_cell() -> None:
    mesh = surface_mesh(SurfaceSpec(Shape.PLANE, 1.0, 1.0, slope_deg=10.0), spacing_mm=50.0)
    assert len(mesh.faces) == 2


# ------------------------------------------------------------------------- slopes
@given(spec=specs())
@settings(max_examples=40, deadline=None)
def test_max_slope_in_range(spec: SurfaceSpec) -> None:
    assert 0.0 <= spec.max_slope_deg() < 90.0


@pytest.mark.parametrize("shape", list(Shape))
@given(data=st.data())
@settings(max_examples=25, deadline=None)
def test_mesh_triangles_no_steeper_than_max_slope(shape: Shape, data: st.DataObject) -> None:
    spec = data.draw(specs(shape))
    limit = spec.max_slope_deg() * (1.0 + SLOPE_REL_TOL) + SLOPE_ABS_TOL_DEG
    assert _triangle_slopes_deg(surface_mesh(spec)).max() <= limit


@given(
    w=_size,
    d=_size,
    slope=st.floats(-60.0, 60.0),
    direction=_direction,
)
def test_plane_max_slope_is_abs_tilt(w: float, d: float, slope: float, direction: float) -> None:
    spec = SurfaceSpec(Shape.PLANE, w, d, slope_deg=slope, direction_deg=direction)
    assert spec.max_slope_deg() == pytest.approx(abs(slope), abs=1e-6)


@given(
    w=st.floats(20.0, 100.0),
    d=st.floats(20.0, 100.0),
    amp=st.floats(-10.0, 10.0),
    wavelength=st.floats(5.0, 40.0),
    direction=_direction,
)
def test_wave_closed_form_slope(
    w: float, d: float, amp: float, wavelength: float, direction: float
) -> None:
    t = math.radians(direction)
    along = (w / 2) * abs(math.cos(t)) + (d / 2) * abs(math.sin(t))
    assume(2 * along >= wavelength)  # a whole wavelength fits along the direction
    spec = SurfaceSpec(
        Shape.WAVE, w, d, amplitude_mm=amp, wavelength_mm=wavelength, direction_deg=direction
    )
    expected = math.degrees(math.atan(2 * math.pi * abs(amp) / wavelength))
    assert spec.max_slope_deg() == pytest.approx(expected, rel=1e-6, abs=1e-6)


@given(
    w=st.floats(20.0, 100.0),
    d=st.floats(20.0, 100.0),
    amp=st.floats(-10.0, 10.0),
    wavelength=st.floats(5.0, 40.0),
)
def test_ripple_closed_form_slope(w: float, d: float, amp: float, wavelength: float) -> None:
    assume(min(w, d) / 2 >= wavelength / 2)  # a full radial wavelength fits
    spec = SurfaceSpec(Shape.RIPPLE, w, d, amplitude_mm=amp, wavelength_mm=wavelength)
    expected = math.degrees(math.atan(2 * math.pi * abs(amp) / wavelength))
    assert spec.max_slope_deg() == pytest.approx(expected, rel=0.02, abs=0.05)


def test_flat_surfaces_have_zero_slope() -> None:
    for shape in Shape:
        assert SurfaceSpec(shape, 40.0, 30.0).max_slope_deg() == pytest.approx(0.0, abs=1e-9)


# ------------------------------------------------------------------- closed forms
@given(w=_size, d=_size, h=st.floats(-50.0, 50.0))
def test_dome_centre_and_corners(w: float, d: float, h: float) -> None:
    spec = SurfaceSpec(Shape.DOME, w, d, height_mm=h)
    z = spec.height_at(
        np.array(
            [[0, 0], [w / 2, d / 2], [-w / 2, d / 2], [w / 2, -d / 2], [-w / 2, -d / 2]],
            dtype=np.float64,
        )
    )
    assert z[0] == pytest.approx(h, abs=1e-9)
    np.testing.assert_allclose(z[1:], 0.0, atol=1e-9)


@given(w=_size, d=_size, frac=st.floats(-0.9, 0.9))
def test_barrel_direction_zero(w: float, d: float, frac: float) -> None:
    h = frac * d / 2
    spec = SurfaceSpec(Shape.BARREL, w, d, height_mm=h, direction_deg=0.0)
    z = spec.height_at(
        np.array(
            [[0, 0], [w / 4, 0], [-w / 3, 0], [0, d / 2], [0, -d / 2], [w / 2, d / 2]],
            dtype=np.float64,
        )
    )
    crest = h if abs(h) >= FLAT_MM else 0.0  # a barrel under FLAT_MM is flat by design
    assert z[0] == pytest.approx(crest, abs=1e-9)
    # Constant along the direction of the barrel (x), zero at the far edges (y = +-b).
    assert z[1] == pytest.approx(crest, abs=1e-9)
    assert z[2] == pytest.approx(crest, abs=1e-9)
    assert z[3] == pytest.approx(0.0, abs=1e-9)
    assert z[4] == pytest.approx(0.0, abs=1e-9)
    assert z[5] == pytest.approx(0.0, abs=1e-9)


@given(w=_size, d=_size, h=st.floats(-50.0, 50.0))
def test_saddle_direction_zero(w: float, d: float, h: float) -> None:
    spec = SurfaceSpec(Shape.SADDLE, w, d, height_mm=h, direction_deg=0.0)
    z = spec.height_at(
        np.array([[w / 2, 0], [-w / 2, 0], [0, d / 2], [0, -d / 2], [0, 0]], dtype=np.float64)
    )
    assert z[0] == pytest.approx(h, abs=1e-9)
    assert z[1] == pytest.approx(h, abs=1e-9)
    assert z[2] == pytest.approx(-h, abs=1e-9)
    assert z[3] == pytest.approx(-h, abs=1e-9)
    assert z[4] == pytest.approx(0.0, abs=1e-9)


@given(w=_size, d=_size, slope=st.floats(-60.0, 60.0))
def test_plane_direction_zero_formula(w: float, d: float, slope: float) -> None:
    spec = SurfaceSpec(Shape.PLANE, w, d, slope_deg=slope)
    z = spec.height_at(np.array([[0, 0], [10.0, 7.0], [-4.0, 3.0]], dtype=np.float64))
    k = math.tan(math.radians(slope))
    np.testing.assert_allclose(z, [0.0, 10.0 * k, -4.0 * k], atol=1e-9)


def test_wave_and_ripple_formulas() -> None:
    wave = SurfaceSpec(Shape.WAVE, 100.0, 100.0, amplitude_mm=2.0, wavelength_mm=20.0)
    np.testing.assert_allclose(
        wave.height_at(np.array([[0, 5], [5, 0], [10, 3], [15, 0]], dtype=np.float64)),
        [0, 2, 0, -2],
        atol=1e-9,
    )
    ripple = SurfaceSpec(Shape.RIPPLE, 100.0, 100.0, amplitude_mm=2.0, wavelength_mm=20.0)
    np.testing.assert_allclose(
        ripple.height_at(np.array([[0, 0], [10, 0], [0, 5], [0, -20]], dtype=np.float64)),
        [2, -2, 0, 2],
        atol=1e-9,
    )


def test_height_at_accepts_single_point() -> None:
    spec = SurfaceSpec(Shape.DOME, 20.0, 20.0, height_mm=3.0)
    assert spec.height_at([0.0, 0.0]).shape == (1,)


# ------------------------------------------------------------------- default_spec
@given(shape=st.sampled_from(list(Shape)), w=st.floats(5.0, 200.0), d=st.floats(5.0, 200.0))
@settings(deadline=None)
def test_default_spec_respects_printer_limit(shape: Shape, w: float, d: float) -> None:
    spec = default_spec(shape, w, d, 11.5)
    assert spec.shape is shape
    # Just shy of the limit (owner, 2026-12-21): the curve and every mesh triangle.
    assert spec.max_slope_deg() <= 11.5 - LIMIT_MARGIN_DEG + 1e-6
    assert mesh_slope_deg(spec) <= 11.5 - MESH_MARGIN_DEG + 1e-6
    assert spec.max_slope_deg() >= 11.5 - LIMIT_MARGIN_DEG - 1.0  # uses the printer's range


@given(shape=st.sampled_from(list(Shape)), w=st.floats(5.0, 200.0), d=st.floats(5.0, 200.0))
@settings(deadline=None)
def test_default_spec_without_limit_is_gentle(shape: Shape, w: float, d: float) -> None:
    assert default_spec(shape, w, d).max_slope_deg() <= 7.0 + 1e-6


@given(shape=st.sampled_from(list(Shape)), w=st.floats(5.0, 200.0), d=st.floats(5.0, 200.0))
@settings(deadline=None)
def test_default_spec_is_not_flat(shape: Shape, w: float, d: float) -> None:
    spec = default_spec(shape, w, d, 11.5)
    if shape in (Shape.DOME, Shape.BARREL, Shape.SADDLE):
        assert spec.height_mm > 0.0
    elif shape in (Shape.WAVE, Shape.RIPPLE):
        assert spec.amplitude_mm > 0.0
    else:
        assert spec.slope_deg > 0.0


def test_default_spec_aims_just_under_the_limit() -> None:
    assert default_spec(Shape.PLANE, 50.0, 50.0, 11.5).slope_deg == pytest.approx(11.0)
    assert default_spec(Shape.PLANE, 50.0, 50.0, 20.0).slope_deg == pytest.approx(19.5)


def test_a_tiny_limit_keeps_half_of_it() -> None:
    assert default_spec(Shape.PLANE, 50.0, 50.0, 0.8).slope_deg == pytest.approx(0.4)


def test_default_spec_keeps_size() -> None:
    spec = default_spec(Shape.DOME, 33.0, 44.0)
    assert (spec.width_mm, spec.depth_mm) == (33.0, 44.0)


# ------------------------------------------------------------------- fit_to_part
def test_fit_to_part_footprint_and_centre() -> None:
    part = _box("p", 10.0, 50.0)  # footprint 10 x 20, height 30, centred (10, 50)
    spec, transform = fit_to_part(Shape.DOME, part)
    assert spec.width_mm == pytest.approx(10.0 + 2 * FIT_MARGIN_MM, abs=1e-6)
    assert spec.depth_mm == pytest.approx(20.0 + 2 * FIT_MARGIN_MM, abs=1e-6)
    assert transform.translation == pytest.approx((10.0, 50.0, 15.0), abs=1e-6)


def test_fit_to_part_default_margin_is_five_mm() -> None:
    assert FIT_MARGIN_MM == 5.0


@pytest.mark.parametrize("margin", [0.0, 2.5, 12.0])
def test_fit_to_part_custom_margin(margin: float) -> None:
    spec, _ = fit_to_part(Shape.PLANE, _box("p", 0.0, 0.0), margin_mm=margin)
    assert spec.width_mm == pytest.approx(max(10.0 + 2 * margin, 1.0), abs=1e-6)
    assert spec.depth_mm == pytest.approx(20.0 + 2 * margin, abs=1e-6)


@given(x=st.floats(-100.0, 200.0), y=st.floats(-100.0, 200.0), shape=st.sampled_from(list(Shape)))
@settings(deadline=None)
def test_fit_to_part_follows_placement(x: float, y: float, shape: Shape) -> None:
    spec, transform = fit_to_part(shape, _box("p", x, y), 11.5)
    assert transform.translation == pytest.approx((x, y, 15.0), abs=1e-6)
    assert spec.max_slope_deg() <= 11.5 - LIMIT_MARGIN_DEG + 1e-6


# ----------------------------------------------------- surface_body and with_spec
@pytest.mark.parametrize("shape", list(Shape))
def test_surface_body(shape: Shape) -> None:
    spec = default_spec(shape, 30.0, 20.0, 11.5)
    body = surface_body(spec, "s1")
    assert body.kind is BodyKind.SURFACE
    assert body.role is Role.ANCHOR
    assert body.generated is spec
    assert body.id == "s1"
    assert body.name == spec.label
    assert len(body.face_ids) == len(body.mesh.faces)
    assert (body.face_ids == 0).all()
    assert body.has_anchors
    assert body.transform == body.transform.identity()


def test_surface_body_custom_name() -> None:
    body = surface_body(SurfaceSpec(Shape.PLANE, 20.0, 20.0), "s", "my plane")
    assert body.name == "my plane"


def test_with_spec_keeps_identity_and_swaps_mesh() -> None:
    old = SurfaceSpec(Shape.PLANE, 20.0, 20.0, slope_deg=5.0)
    new = SurfaceSpec(Shape.DOME, 40.0, 30.0, height_mm=4.0)
    body = surface_body(old, "s", "mine")
    placed = dataclasses.replace(body, transform=body.transform.with_translation((5.0, 6.0, 7.0)))
    rebuilt = with_spec(placed, new)
    assert rebuilt.id == "s"
    assert rebuilt.name == "mine"
    assert rebuilt.transform == placed.transform
    assert rebuilt.generated is new
    assert rebuilt.kind is BodyKind.SURFACE
    assert rebuilt.role is Role.ANCHOR
    assert rebuilt.has_anchors
    assert len(rebuilt.mesh.faces) == len(surface_mesh(new).faces)
    assert rebuilt.mesh.vertices[:, 0].max() == pytest.approx(20.0, abs=1e-9)
    assert (rebuilt.face_ids == 0).all()
    assert len(rebuilt.face_ids) == len(rebuilt.mesh.faces)
