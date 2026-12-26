"""Tests for ``anticline.slicing.blend``: blend sizing, anchor range and blend layers (S15)."""

from __future__ import annotations

import math

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.model.anchors import toggle_anchor_face
from anticline.model.body import Body
from anticline.slicing.blend import (
    BlendedField,
    BlendError,
    BlendSurface,
    FlatLevel,
    Level,
    OffsetLevel,
    ZoneSurface,
    anchor_range,
    is_single_plane,
    size_above,
    size_blend,
)
from anticline.slicing.geometry import Region, Solid
from anticline.slicing.surface import AnchorSurface

F64 = NDArray[np.float64]
ROOF_FACE = 2


def _square_region(x0: float, y0: float, size: float) -> Region:
    """A square region, counter-clockwise."""
    pts = np.array([[x0, y0], [x0 + size, y0], [x0 + size, y0 + size], [x0, y0 + size]])
    return Region.from_polygons([pts])


def _plane_anchor(
    a: float, b: float, c: float, x0: float = -20, x1: float = 40, y0: float = -20, y1: float = 40
) -> AnchorSurface:
    """The plane z = a·x + b·y + c over a rectangle, as two triangles."""

    def p(x: float, y: float) -> list[float]:
        return [x, y, a * x + b * y + c]

    tri = [[p(x0, y0), p(x1, y0), p(x1, y1)], [p(x0, y0), p(x1, y1), p(x0, y1)]]
    return AnchorSurface.from_triangles(np.array(tri))


def _ridge_anchor() -> AnchorSurface:
    """An inverted V: z = 5 - 0.5·|x - 5|, ridge along x = 5, over x -10..20, y -10..20."""
    left = [
        [[-10, -10, -2.5], [5, -10, 5], [5, 20, 5]],
        [[-10, -10, -2.5], [5, 20, 5], [-10, 20, -2.5]],
    ]
    right = [
        [[5, -10, 5], [20, -10, -2.5], [20, 20, -2.5]],
        [[5, -10, 5], [20, 20, -2.5], [5, 20, 5]],
    ]
    return AnchorSurface.from_triangles(np.array(left + right, dtype=np.float64))


# --- size_blend -------------------------------------------------------------------------


def test_size_roof_example() -> None:
    """PLAN §2.1: the roof gives 11 blend layers from z0 = 2.8 after 13 flat layers."""
    s = size_blend(4.125, 5.0, layer_height=0.2, min_layer=0.12, first_layer=0.2)
    assert s.count == 11
    assert s.z0 == pytest.approx(2.8, abs=1e-9)
    assert s.flat_layers == 13


def test_size_angled_pillar_needs_two_more_than_closed_form() -> None:
    """The closed form says 22; the boundary search adds 2, giving 24 from z0 = 6.2."""
    assert math.ceil((10.875 - 9.125) / (0.2 - 0.12)) == 22
    s = size_blend(9.125, 10.875, layer_height=0.2, min_layer=0.12, first_layer=0.2)
    assert s.count == 24
    assert s.z0 == pytest.approx(6.2, abs=1e-9)


def test_size_min_height_stretches_zone() -> None:
    """A minimum blend height makes the zone at least that tall, with more layers."""
    base = size_blend(4.125, 5.0, layer_height=0.2, min_layer=0.12, first_layer=0.2)
    tall = size_blend(4.125, 5.0, layer_height=0.2, min_layer=0.12, first_layer=0.2, min_height=3.0)
    assert 5.0 - tall.z0 >= 3.0 - 1e-9
    assert tall.count > base.count
    assert tall.z0 < base.z0


def test_size_flat_anchor() -> None:
    """A flat anchor (t_lo == t_hi) still blends: all gaps equal and within [t_min, h]."""
    s = size_blend(5.0, 5.0, layer_height=0.2, min_layer=0.12, first_layer=0.2)
    gap = (5.0 - s.z0) / s.count
    assert 0.12 - 1e-9 <= gap <= 0.2 + 1e-9
    assert s.z0 == pytest.approx(0.2 + s.flat_layers * 0.2, abs=1e-9)


def test_size_too_close_to_bed_raises() -> None:
    """An anchor lower than the first layer plus one thin layer can't be blended to."""
    with pytest.raises(BlendError, match="bed"):
        size_blend(0.3, 0.3, layer_height=0.2, min_layer=0.12, first_layer=0.2)


@pytest.mark.parametrize(
    ("t_lo", "t_hi", "h", "t_min", "first"),
    [
        (4.0, 5.0, 0.2, 0.2, 0.2),  # t_min == h
        (4.0, 5.0, 0.2, 0.3, 0.2),  # t_min > h
        (4.0, 5.0, 0.2, 0.0, 0.2),  # t_min == 0
        (4.0, 5.0, 0.2, -0.1, 0.2),  # t_min < 0
        (4.0, 5.0, 0.2, 0.12, 0.0),  # first == 0
        (4.0, 5.0, 0.2, 0.12, -0.2),  # first < 0
        (5.0, 4.0, 0.2, 0.12, 0.2),  # t_lo > t_hi
    ],
)
def test_size_inconsistent_arguments_raise(
    t_lo: float, t_hi: float, h: float, t_min: float, first: float
) -> None:
    """Inconsistent arguments raise ``BlendError``."""
    with pytest.raises(BlendError):
        size_blend(t_lo, t_hi, layer_height=h, min_layer=t_min, first_layer=first)


def test_blend_error_is_value_error() -> None:
    """``BlendError`` is a ``ValueError``."""
    assert issubclass(BlendError, ValueError)


def _boundary_exists(
    n: int, t_lo: float, t_hi: float, h: float, t_min: float, first: float, min_height: float
) -> bool:
    """Brute force: is there a flat-layer boundary z0 = first + j·h valid for N = n?"""
    eps = 1e-9
    for j in range(0, int(t_hi / h) + 3):
        z0 = first + j * h
        if (
            z0 >= t_hi - n * h - eps
            and z0 <= t_lo - n * t_min + eps
            and z0 <= t_hi - min_height + eps
        ):
            return True
    return False


@settings(deadline=None, max_examples=300)
@given(
    h=st.floats(0.1, 0.4),
    r=st.floats(0.3, 0.95),
    first=st.floats(0.05, 0.4),
    t_lo=st.floats(0.5, 30.0),
    span=st.floats(0.0, 10.0),
    min_height=st.floats(0.0, 5.0),
)
def test_size_properties(
    h: float, r: float, first: float, t_lo: float, span: float, min_height: float
) -> None:
    """Valid sizings keep every gap in [t_min, h], sit on a boundary and use the fewest layers."""
    t_min = r * h
    t_hi = t_lo + span
    try:
        s = size_blend(
            t_lo, t_hi, layer_height=h, min_layer=t_min, first_layer=first, min_height=min_height
        )
    except BlendError:
        return
    assert s.count >= 1
    assert (t_hi - s.z0) / s.count <= h + 1e-9
    assert (t_lo - s.z0) / s.count >= t_min - 1e-9
    assert s.z0 == pytest.approx(first + s.flat_layers * h, abs=1e-9)
    assert s.z0 >= first - 1e-12
    assert t_hi - s.z0 >= min_height - 1e-9
    for fewer in range(1, s.count):
        assert not _boundary_exists(fewer, t_lo, t_hi, h, t_min, first, min_height)


# --- anchor_range -----------------------------------------------------------------------


def test_anchor_range_tilted_plane_is_corner_extremes() -> None:
    """Over a square inside a larger plane the range is the plane's min/max at the corners."""
    anchor = _plane_anchor(0.1, 0.2, 1.0)
    lo, hi = anchor_range(anchor, _square_region(0.0, 0.0, 10.0))
    assert lo == pytest.approx(1.0, abs=1e-9)  # (0, 0)
    assert hi == pytest.approx(4.0, abs=1e-9)  # (10, 10)


def test_anchor_range_ignores_uncovered_region() -> None:
    """Parts of the region the anchor doesn't cover (NaN) are ignored."""
    anchor = _plane_anchor(0.1, 0.2, 1.0, x0=-5, x1=5, y0=-5, y1=15)
    lo, hi = anchor_range(anchor, _square_region(0.0, 0.0, 10.0))
    assert lo == pytest.approx(1.0, abs=1e-9)
    assert hi == pytest.approx(0.5 + 2.0 + 1.0, abs=1e-9)  # (5, 10), where coverage ends


def test_anchor_range_no_coverage_raises() -> None:
    """A region far from the anchor raises ``BlendError``."""
    anchor = _plane_anchor(0.1, 0.2, 1.0, x0=100, x1=110, y0=100, y1=110)
    with pytest.raises(BlendError):
        anchor_range(anchor, _square_region(0.0, 0.0, 10.0))


def test_anchor_range_finds_ridge_crossing_region_edge() -> None:
    """The ridge's peak lies where it crosses the region edge, not at any vertex."""
    lo, hi = anchor_range(_ridge_anchor(), _square_region(0.0, 0.0, 10.0))
    assert hi == pytest.approx(5.0, abs=1e-9)
    assert lo == pytest.approx(2.5, abs=1e-9)


# --- is_single_plane --------------------------------------------------------------------


def test_is_single_plane() -> None:
    """True for one plane split in triangles, False for a V."""
    assert is_single_plane(_plane_anchor(0.1, 0.2, 1.0))
    assert not is_single_plane(_ridge_anchor())


# --- BlendSurface -----------------------------------------------------------------------

SAMPLE_XY = np.array([[0.0, 0.0], [3.5, 7.25], [10.0, 10.0], [-4.0, 12.0]])


def _surface(k: int, count: int = 10, z0: float = 2.0) -> BlendSurface:
    return BlendSurface(_plane_anchor(0.1, 0.2, 4.0), z0, k, count)


def test_surface_last_layer_is_exactly_the_anchor() -> None:
    """z at k = N is bit-for-bit the anchor's height."""
    surf = _surface(10)
    assert np.array_equal(surf.z(SAMPLE_XY), surf.anchor.z(SAMPLE_XY))


def test_surface_z_interpolates_from_z0_to_anchor() -> None:
    """S_k = z0 + k/N (T - z0)."""
    t = _surface(10).anchor.z(SAMPLE_XY)
    assert _surface(4).z(SAMPLE_XY) == pytest.approx(2.0 + 0.4 * (t - 2.0), abs=1e-9)


def test_surface_gap_is_anchor_minus_z0_over_n() -> None:
    """gap = (T - z0) / N, the same for every k."""
    t = _surface(10).anchor.z(SAMPLE_XY)
    for k in (1, 5, 10):
        assert _surface(k).gap(SAMPLE_XY) == pytest.approx((t - 2.0) / 10, abs=1e-12)


def test_surface_mid_is_halfway_between_layers() -> None:
    """mid is the mean of S_(k-1) and S_k (S_0 is the flat plane z0)."""
    flat = np.full(len(SAMPLE_XY), 2.0)
    for k in range(1, 11):
        below = flat if k == 1 else _surface(k - 1).z(SAMPLE_XY)
        expected = 0.5 * (below + _surface(k).z(SAMPLE_XY))
        assert _surface(k).mid(SAMPLE_XY) == pytest.approx(expected, abs=1e-9)


def test_surface_gap_gradient_is_anchor_gradient_over_n() -> None:
    """The gap's gradient is the anchor's slope divided by N."""
    surf = _surface(3)
    assert surf.gap_gradient(SAMPLE_XY) == pytest.approx(surf.anchor.gradient(SAMPLE_XY) / 10)
    assert surf.gap_gradient(SAMPLE_XY)[0] == pytest.approx([0.01, 0.02], abs=1e-9)


def test_surface_slope_is_k_over_n_of_anchor_slope() -> None:
    """Finite differences of S_k give (k / N) times the anchor's slope (0.1, 0.2)."""
    d = 0.01
    base = np.array([[3.0, 4.0], [7.0, 1.0]])
    dx, dy = np.array([d, 0.0]), np.array([0.0, d])
    for k in (1, 4, 10):
        surf = _surface(k)
        dzdx = (surf.z(base + dx) - surf.z(base - dx)) / (2 * d)
        dzdy = (surf.z(base + dy) - surf.z(base - dy)) / (2 * d)
        assert dzdx == pytest.approx(0.1 * k / 10, abs=1e-6)
        assert dzdy == pytest.approx(0.2 * k / 10, abs=1e-6)


# --- BlendedField on the roof -----------------------------------------------------------


@pytest.fixture(scope="module")
def roof_field(dev_bodies: tuple[Body, Body]) -> BlendedField:
    """The blend field for the dev roof piece, sized as in PLAN §2.1."""
    roof = dev_bodies[1]
    roof = toggle_anchor_face(roof, int(np.flatnonzero(roof.face_ids == ROOF_FACE)[0]))
    anchor = AnchorSurface.from_body(roof)
    t_lo, t_hi = anchor_range(anchor, Solid.from_bodies([roof]).footprint())
    sizing = size_blend(t_lo, t_hi, layer_height=0.2, min_layer=0.12, first_layer=0.2)
    return BlendedField(anchor, sizing, t_lo, t_hi, 0.2, 0.2)


@pytest.fixture(scope="module")
def roof_grid() -> F64:
    """Grid (n, 2) over the roof's 10 x 10 mm footprint (x 110..120, y 85..95)."""
    ax = np.linspace(110.01, 119.99, 15)
    ay = np.linspace(85.01, 94.99, 15)
    gx, gy = np.meshgrid(ax, ay)
    return np.column_stack([gx.ravel(), gy.ravel()])


def test_roof_range_and_sizing(roof_field: BlendedField) -> None:
    """The roof's anchor runs 4.125..5.0 and sizes to 11 blend layers over 13 flat ones."""
    assert roof_field.t_lo == pytest.approx(4.125, abs=1e-3)
    assert roof_field.t_hi == pytest.approx(5.0, abs=1e-9)
    assert roof_field.sizing.count == 11
    assert roof_field.sizing.flat_layers == 13


def test_roof_layer_structure(roof_field: BlendedField) -> None:
    """1 + 13 flat layers topping at 0.2, 0.4 ... 2.8, then 11 curved ones."""
    layers = roof_field.layers(5.0)
    assert len(layers) == 25
    assert [layer.index for layer in layers] == list(range(25))
    assert [layer.top_z for layer in layers[:14]] == pytest.approx(
        [0.2 * (j + 1) for j in range(14)], abs=1e-9
    )
    assert all(layer.planar for layer in layers[:14])
    assert not any(layer.planar for layer in layers[14:])
    assert all(layer.surface is not None for layer in layers[14:])
    assert layers[-1].top_z == pytest.approx(5.0, abs=1e-9)


def test_roof_gaps_stay_within_limits(roof_field: BlendedField, roof_grid: F64) -> None:
    """Every curved layer's gap, everywhere on the footprint, is in [0.12, 0.2]."""
    for layer in roof_field.layers(5.0)[14:]:
        assert layer.surface is not None
        gap = layer.surface.gap(roof_grid)
        assert np.isfinite(gap).all()
        assert gap.min() >= 0.12 - 1e-6
        assert gap.max() <= 0.2 + 1e-6
        assert layer.thickness <= 0.2 + 1e-9


def test_roof_last_layer_is_the_roof(roof_field: BlendedField, roof_grid: F64) -> None:
    """The last curved layer equals the anchor roof within 0.01 mm."""
    last = roof_field.layers(5.0)[-1].surface
    assert last is not None
    assert last.z(roof_grid) == pytest.approx(roof_field.anchor.z(roof_grid), abs=0.01)


def test_roof_layers_rise_strictly_in_every_column(
    roof_field: BlendedField, roof_grid: F64
) -> None:
    """In each column z0 < S_1 < ... < S_N."""
    layers = roof_field.layers(5.0)
    stack = [np.full(len(roof_grid), roof_field.sizing.z0)]
    for layer in layers[14:]:
        assert layer.surface is not None
        stack.append(layer.surface.z(roof_grid))
    assert (np.diff(np.stack(stack), axis=0) > 0.0).all()


def test_roof_part_above_anchor_raises(roof_field: BlendedField) -> None:
    """A z_top more than 1e-3 mm above the anchor's top raises ``BlendError``."""
    with pytest.raises(BlendError):
        roof_field.layers(roof_field.t_hi + 0.01)
    assert roof_field.layers(roof_field.t_hi + 5e-4)


# --- size_above(force_fade=True) (S16) -----------------------------------------------------


@pytest.mark.parametrize(
    ("t_lo", "t_hi", "part_top"),
    [(6.0, 6.4, 20.0), (6.0, 6.0, 30.0), (4.0, 5.0, 50.0), (9.5, 10.0, 14.0)],
)
def test_size_above_force_fade_always_fades_into_the_top(
    t_lo: float, t_hi: float, part_top: float
) -> None:
    """Even with plenty of room for flat layers, ``force_fade`` ends on the part's top."""
    plain = size_above(
        t_lo, t_hi, layer_height=0.2, min_layer=0.12, first_layer=0.2, part_top=part_top
    )
    faded = size_above(
        t_lo,
        t_hi,
        layer_height=0.2,
        min_layer=0.12,
        first_layer=0.2,
        part_top=part_top,
        force_fade=True,
    )
    assert not plain.fade
    assert faded.fade
    assert faded.z1 == part_top
    # Every gap (z1 - T) / M lies in [t_min, h] for the anchor's whole range.
    assert (part_top - t_lo) / faded.count <= 0.2 + 1e-9
    assert (part_top - t_hi) / faded.count >= 0.12 - 1e-9


def test_size_above_force_fade_raises_when_the_top_is_too_close() -> None:
    with pytest.raises(BlendError):
        size_above(
            6.0,
            6.4,
            layer_height=0.2,
            min_layer=0.12,
            first_layer=0.2,
            part_top=6.5,
            force_fade=True,
        )


def test_too_close_message_explains_the_height_range() -> None:
    """The refusal says how much the anchor varies and how many layers fit (Benchy rim)."""
    with pytest.raises(BlendError) as info:
        size_blend(10.36, 40.28, layer_height=0.2, min_layer=0.12, first_layer=0.2)
    message = str(info.value)
    assert "10.36 to 40.28 mm" in message
    assert "at least 374 layers" in message
    assert "only 84 fit below its lowest point" in message


# --- z_range and mid_range ---------------------------------------------------------------


def _bumpy_anchor(heights: list[float]) -> AnchorSurface:
    """A 3 x 3 grid of corners over x, y in 0..20 mm with the given 9 heights, 8 triangles."""
    grid = np.array(heights, dtype=np.float64).reshape(3, 3)
    tris = []
    for i in range(2):
        for j in range(2):
            p = [
                [10.0 * i, 10.0 * j, grid[i, j]],
                [10.0 * (i + 1), 10.0 * j, grid[i + 1, j]],
                [10.0 * (i + 1), 10.0 * (j + 1), grid[i + 1, j + 1]],
                [10.0 * i, 10.0 * (j + 1), grid[i, j + 1]],
            ]
            tris += [[p[0], p[1], p[2]], [p[0], p[2], p[3]]]
    return AnchorSurface.from_triangles(np.array(tris))


_heights = st.lists(st.floats(0.0, 30.0), min_size=9, max_size=9)
_over_anchor = st.lists(
    st.tuples(st.floats(0.0, 20.0), st.floats(0.0, 20.0)), min_size=1, max_size=12
).map(lambda pts: np.array(pts, dtype=np.float64))


def test_flat_level_z_range_is_its_height_twice() -> None:
    assert FlatLevel(3.5).z_range() == (3.5, 3.5)


@settings(deadline=None, max_examples=50)
@given(base=st.floats(0.0, 40.0), dz=st.floats(-20.0, 20.0))
def test_offset_level_z_range_contains_its_heights(base: float, dz: float) -> None:
    level = OffsetLevel(FlatLevel(base), dz)
    low, high = level.z_range()
    z = level.z(np.array([[1.0, 2.0], [3.0, 4.0]]))
    assert low - 1e-9 <= float(z.min())
    assert float(z.max()) <= high + 1e-9
    assert low == pytest.approx(base + dz, abs=1e-9)


@settings(deadline=None, max_examples=50)
@given(heights=_heights, dz=st.floats(-20.0, 20.0), xy=_over_anchor)
def test_offset_level_z_range_bounds_the_shifted_anchor(
    heights: list[float], dz: float, xy: F64
) -> None:
    anchor = _bumpy_anchor(heights)
    level = OffsetLevel(anchor, dz)
    low, high = level.z_range()
    z = level.z(xy)
    assert np.all(z >= low - 1e-9)
    assert np.all(z <= high + 1e-9)
    assert (low, high) == pytest.approx((anchor.z_range()[0] + dz, anchor.z_range()[1] + dz))


@settings(deadline=None, max_examples=60)
@given(
    a=_heights,
    b=_heights,
    count=st.integers(1, 12),
    data=st.data(),
    xy=_over_anchor,
    dz=st.floats(-10.0, 10.0),
)
def test_zone_surface_mid_stays_within_mid_range(
    a: list[float], b: list[float], count: int, data: st.DataObject, xy: F64, dz: float
) -> None:
    k = data.draw(st.integers(1, count))
    options: list[Level] = [_bumpy_anchor(a), OffsetLevel(_bumpy_anchor(a), dz), FlatLevel(dz + 10)]
    lower = data.draw(st.sampled_from(options))
    zone = ZoneSurface(lower, _bumpy_anchor(b), k, count)
    low, high = zone.mid_range()
    mid = zone.mid(xy)
    assert np.all(mid >= low - 1e-9)
    assert np.all(mid <= high + 1e-9)


@settings(deadline=None, max_examples=60)
@given(
    heights=_heights,
    z0=st.floats(0.0, 30.0),
    count=st.integers(1, 12),
    data=st.data(),
    xy=_over_anchor,
)
def test_blend_surface_mid_stays_within_mid_range(
    heights: list[float], z0: float, count: int, data: st.DataObject, xy: F64
) -> None:
    k = data.draw(st.integers(1, count))
    surf = BlendSurface(_bumpy_anchor(heights), z0, k, count)
    low, high = surf.mid_range()
    mid = surf.mid(xy)
    assert low <= high + 1e-12
    assert np.all(mid >= low - 1e-9)
    assert np.all(mid <= high + 1e-9)


def test_mid_range_exact_values_for_a_flat_zone_and_a_blend() -> None:
    zone = ZoneSurface(FlatLevel(2.0), FlatLevel(4.0), 1, 4)  # mid at 1/8 of the way
    assert zone.mid_range() == pytest.approx((2.25, 2.25), abs=1e-12)
    anchor = _plane_anchor(0.1, 0.0, 4.0, 0, 10, 0, 10)  # z from 4 to 5
    surf = BlendSurface(anchor, 2.0, 2, 4)  # fraction 3/8
    assert surf.mid_range() == pytest.approx((2.0 + 0.375 * 2.0, 2.0 + 0.375 * 3.0), abs=1e-9)
