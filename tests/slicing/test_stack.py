"""Tests for ``anticline.slicing.stack``: gap sizing and the bottom-up layer stack (S16)."""

from __future__ import annotations

import itertools

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.model.body import AnchorMode
from anticline.slicing.blend import BlendError
from anticline.slicing.field import Layer
from anticline.slicing.geometry import Region
from anticline.slicing.stack import (
    FlatRun,
    StackAnchor,
    StackedField,
    Zone,
    build_stack,
    difference_range,
    size_between,
)
from anticline.slicing.surface import AnchorSurface

F64 = NDArray[np.float64]

H = 0.2
T_MIN = 0.12
FIRST = 0.2
TOP = 20.0
TOL = 1e-6
SIDE = 20.0
"""The shadow is the square 0..SIDE in x and y."""


# ------------------------------------------------------------------ helpers


def _square(x0: float, y0: float, size: float) -> Region:
    """A counter-clockwise square region."""
    pts = np.array([[x0, y0], [x0 + size, y0], [x0 + size, y0 + size], [x0, y0 + size]])
    return Region.from_polygons([pts])


def _plane(a: float, b: float, c: float, lo: float = -10.0, hi: float = 30.0) -> AnchorSurface:
    """The plane z = a·x + b·y + c over the square lo..hi, as two triangles."""

    def p(x: float, y: float) -> list[float]:
        return [x, y, a * x + b * y + c]

    tri = [[p(lo, lo), p(hi, lo), p(hi, hi)], [p(lo, lo), p(hi, hi), p(lo, hi)]]
    return AnchorSurface.from_triangles(np.array(tri))


def _ridge(slope: float, peak: float, axis: int, convex: bool) -> AnchorSurface:
    """A V (``convex`` False, valley) or inverted V (ridge) with its crease on 5 along ``axis``.

    The height is ``peak -/+ slope · |t - 5|`` where t is x (axis 0) or y (axis 1),
    over the square -10..20.
    """
    sign = -1.0 if convex else 1.0

    def p(t: float, s: float) -> list[float]:
        z = peak + sign * slope * abs(t - 5.0)
        return [t, s, z] if axis == 0 else [s, t, z]

    tri = []
    for t0, t1 in ((-10.0, 5.0), (5.0, 20.0)):
        tri.append([p(t0, -10.0), p(t1, -10.0), p(t1, 20.0)])
        tri.append([p(t0, -10.0), p(t1, 20.0), p(t0, 20.0)])
    return AnchorSurface.from_triangles(np.array(tri, dtype=np.float64))


def _grid(n: int = 9) -> F64:
    """An n x n grid of points over the shadow, corners included, float64 (n², 2)."""
    xs = np.linspace(0.0, SIDE, n)
    gx, gy = np.meshgrid(xs, xs)
    return np.stack([gx.ravel(), gy.ravel()], axis=1)


def _heights(layer: Layer, xy: F64) -> F64:
    """The layer's z at each point, flat or curved."""
    if layer.surface is None:
        return np.full(len(xy), layer.top_z)
    return np.asarray(layer.surface.z(xy), dtype=np.float64)


def _landing(layers: list[Layer], anchor: AnchorSurface, xy: F64) -> int | None:
    """Index of the layer lying exactly on ``anchor`` over every point, or None."""
    target = anchor.z(xy)
    for layer in layers:
        if layer.surface is not None and np.allclose(_heights(layer, xy), target, atol=1e-9):
            return layer.index
    return None


def _stack(anchors: list[StackAnchor], top: float = TOP, min_height: float = 0.0) -> StackedField:
    return build_stack(
        anchors,
        _square(0.0, 0.0, SIDE),
        top,
        layer_height=H,
        min_layer=T_MIN,
        first_layer=FIRST,
        min_height=min_height,
    )


LOWER = _plane(0.02, 0.0, 6.0)
"""Lower anchor: 6.0 .. 6.4 over the shadow."""
UPPER = _plane(0.0, 0.03, 12.0)
"""Upper anchor: 12.0 .. 12.6 over the shadow."""


def _two(lower_mode: AnchorMode, last_mode: AnchorMode, top: float = TOP) -> StackedField:
    return _stack(
        [StackAnchor(LOWER, lower_mode, "lower"), StackAnchor(UPPER, last_mode, "upper")], top
    )


LOWER_MODES = [AnchorMode.BLEND_TO_FLAT, AnchorMode.NEXT_ANCHOR, AnchorMode.FADE_TO_TOP]
LAST_MODES = [AnchorMode.BLEND_TO_FLAT, AnchorMode.FADE_TO_TOP]
COMBOS = list(itertools.product(LOWER_MODES, LAST_MODES))


# ------------------------------------------------------------------ size_between


def test_size_between_constant_gap() -> None:
    """A 1 mm gap needs 5 layers of 0.2 (the thickest allowed)."""
    assert size_between(1.0, 1.0, layer_height=H, min_layer=T_MIN) == 5


def test_size_between_picks_the_smallest_count() -> None:
    """Gaps 5.6..6.6 mm: 33 layers keep the thickest at 0.2 and the thinnest above 0.12."""
    assert size_between(5.6, 6.6, layer_height=H, min_layer=T_MIN) == 33


def test_size_between_one_layer() -> None:
    assert size_between(0.2, 0.2, layer_height=H, min_layer=T_MIN) == 1
    assert size_between(0.15, 0.2, layer_height=H, min_layer=T_MIN) == 1


@pytest.mark.parametrize("d_lo", [0.0, -0.5, 1e-12])
def test_size_between_touching_or_crossing_raises(d_lo: float) -> None:
    with pytest.raises(BlendError):
        size_between(d_lo, 1.0, layer_height=H, min_layer=T_MIN)


def test_size_between_gap_varying_too_much_raises() -> None:
    """1..2 mm varies by a factor of 2, more than h / t_min = 1.67."""
    with pytest.raises(BlendError, match="varies"):
        size_between(1.0, 2.0, layer_height=H, min_layer=T_MIN)


def test_size_between_gap_thinner_than_tmin_raises() -> None:
    """A 0.1 mm gap can't hold even one layer of at least t_min = 0.12."""
    with pytest.raises(BlendError):
        size_between(0.1, 0.1, layer_height=H, min_layer=T_MIN)


def test_size_between_ratio_exactly_at_the_limit_works() -> None:
    """d_hi / d_lo = h / t_min exactly: the one count where both ends just fit."""
    n = size_between(0.6, 1.0, layer_height=H, min_layer=T_MIN)
    assert n == 5
    assert 1.0 / n <= H + 1e-9
    assert 0.6 / n >= T_MIN - 1e-9


@given(
    d_lo=st.floats(min_value=0.01, max_value=30.0, allow_nan=False, allow_infinity=False),
    spread=st.floats(min_value=1.0, max_value=2.5, allow_nan=False, allow_infinity=False),
)
def test_size_between_is_the_smallest_feasible_count(d_lo: float, spread: float) -> None:
    """Every gap in [t_min, h] for N, and N - 1 fails; a raise means no N works at all."""
    d_hi = d_lo * spread
    try:
        n = size_between(d_lo, d_hi, layer_height=H, min_layer=T_MIN)
    except BlendError:
        feasible = [k for k in range(1, 3000) if d_hi / k <= H - 1e-6 and d_lo / k >= T_MIN + 1e-6]
        assert not feasible
        return
    assert n >= 1
    assert d_hi / n <= H + TOL
    assert d_lo / n >= T_MIN - TOL
    if n > 1:
        assert d_hi / (n - 1) > H - TOL


# ------------------------------------------------------------------ difference_range


def test_difference_range_parallel_planes_is_constant() -> None:
    lo, hi = difference_range(_plane(0.1, 0.05, 2.0), _plane(0.1, 0.05, 5.0), _square(0, 0, 10))
    assert lo == pytest.approx(3.0, abs=1e-6)
    assert hi == pytest.approx(3.0, abs=1e-6)


def test_difference_range_plane_and_v_gives_the_extremes() -> None:
    """Flat floor at 1, ridge z = 5 - 0.5·|x - 5| above it: gap 2.5 + 1 .. 5 - 1 over x 0..10."""
    lower = _plane(0.0, 0.0, 1.0)
    upper = _ridge(0.5, 5.0, axis=0, convex=True)
    lo, hi = difference_range(lower, upper, _square(0, 0, 10))
    assert lo == pytest.approx(1.5, abs=1e-6)
    assert hi == pytest.approx(4.0, abs=1e-6)


def test_difference_range_includes_where_the_creases_cross() -> None:
    """The gap's maximum sits on neither anchor's vertex: the crossing of their creases.

    Upper z = 5 - 0.5·|x - 5| (crease along x = 5), lower z = 0.25·|y - 5| (crease along
    y = 5). Over the square 0..10 the gap is largest at (5, 5): 5 - 0 = 5. The smallest
    is at the four corners: 2.5 - 1.25 = 1.25.
    """
    upper = _ridge(0.5, 5.0, axis=0, convex=True)
    lower = _ridge(0.25, 0.0, axis=1, convex=False)
    lo, hi = difference_range(lower, upper, _square(0, 0, 10))
    assert hi == pytest.approx(5.0, abs=1e-6)
    assert lo == pytest.approx(1.25, abs=1e-6)


def test_difference_range_crease_between_region_corners_counts() -> None:
    """The ridge z = 5 - 0.5·|x - 5| over a square 3..7 above the floor z = 0.

    The region's corners sit at x = 3 and 7 (gap 4) but the crease at x = 5 gives 5.
    """
    lo, hi = difference_range(
        _plane(0.0, 0.0, 0.0), _ridge(0.5, 5.0, axis=0, convex=True), _square(3, 3, 4)
    )
    assert hi == pytest.approx(5.0, abs=1e-6)
    assert lo == pytest.approx(4.0, abs=1e-6)


def test_difference_range_no_common_coverage_raises() -> None:
    far = _plane(0.0, 0.0, 3.0, lo=100.0, hi=120.0)
    with pytest.raises(BlendError):
        difference_range(far, _plane(0.0, 0.0, 6.0), _square(0, 0, 10))
    with pytest.raises(BlendError):
        difference_range(_plane(0.0, 0.0, 6.0), far, _square(0, 0, 10))


def test_difference_range_empty_region_raises() -> None:
    with pytest.raises(BlendError):
        difference_range(_plane(0, 0, 1), _plane(0, 0, 2), Region.empty())


# ------------------------------------------------------------------ build_stack


@pytest.mark.parametrize(("lower_mode", "last_mode"), COMBOS)
def test_stack_layers_satisfy_the_invariants(lower_mode: AnchorMode, last_mode: AnchorMode) -> None:
    field = _two(lower_mode, last_mode)
    layers = field.layers(TOP)
    xy = _grid()

    # The first layer is flat at first_layer.
    assert layers[0].planar
    assert layers[0].top_z == pytest.approx(FIRST, abs=1e-9)
    assert [layer.index for layer in layers] == list(range(len(layers)))

    # Heights per layer and column; layers rise strictly, with every gap in [t_min, h].
    z = np.stack([_heights(layer, xy) for layer in layers])
    gaps = np.diff(z, axis=0)
    assert (gaps > 0.0).all()
    assert gaps.min() >= T_MIN - TOL
    assert gaps.max() <= H + TOL

    # Flat runs sit on the first + j·h grid (the run that ends at the part's top excepted).
    runs = [s for s in field.segments if isinstance(s, FlatRun)]
    assert runs
    for run in runs:
        j = (run.start - FIRST) / H
        assert j == pytest.approx(round(j), abs=1e-6)
        if run.end < TOP - 1e-9:
            j = (run.end - FIRST) / H
            assert j == pytest.approx(round(j), abs=1e-6)

    # Some layer lands exactly on each anchor.
    assert _landing(layers, LOWER, xy) is not None
    assert _landing(layers, UPPER, xy) is not None

    # The last layer reaches the part's top.
    assert layers[-1].top_z == pytest.approx(TOP, abs=1e-6)
    assert _heights(layers[-1], xy) == pytest.approx(TOP, abs=1e-6)


@pytest.mark.parametrize("last_mode", LAST_MODES)
def test_blend_to_flat_has_flat_layers_between_the_anchors(last_mode: AnchorMode) -> None:
    layers = _two(AnchorMode.BLEND_TO_FLAT, last_mode).layers(TOP)
    xy = _grid()
    a = _landing(layers, LOWER, xy)
    b = _landing(layers, UPPER, xy)
    assert a is not None
    assert b is not None
    assert any(layer.planar for layer in layers[a + 1 : b])


@pytest.mark.parametrize("lower_mode", [AnchorMode.NEXT_ANCHOR, AnchorMode.FADE_TO_TOP])
@pytest.mark.parametrize("last_mode", LAST_MODES)
def test_next_anchor_has_no_flat_layers_between(
    lower_mode: AnchorMode, last_mode: AnchorMode
) -> None:
    layers = _two(lower_mode, last_mode).layers(TOP)
    xy = _grid()
    a = _landing(layers, LOWER, xy)
    b = _landing(layers, UPPER, xy)
    assert a is not None
    assert b is not None
    assert not any(layer.planar for layer in layers[a + 1 : b])
    assert b > a


def test_fade_to_top_below_another_anchor_behaves_like_next_anchor() -> None:
    xy = _grid()
    for last in LAST_MODES:
        fade = _two(AnchorMode.FADE_TO_TOP, last).layers(TOP)
        nxt = _two(AnchorMode.NEXT_ANCHOR, last).layers(TOP)
        assert len(fade) == len(nxt)
        for a, b in zip(fade, nxt, strict=True):
            assert a.planar == b.planar
            assert _heights(a, xy) == pytest.approx(_heights(b, xy), abs=1e-9)


def test_fade_to_top_on_the_last_anchor_has_no_flat_layers_above() -> None:
    layers = _two(AnchorMode.BLEND_TO_FLAT, AnchorMode.FADE_TO_TOP).layers(TOP)
    xy = _grid()
    b = _landing(layers, UPPER, xy)
    assert b is not None
    above = layers[b + 1 :]
    assert above
    assert not any(layer.planar for layer in above)
    assert _heights(layers[-1], xy) == pytest.approx(TOP, abs=1e-6)


def test_blend_to_flat_on_the_last_anchor_ends_in_flat_layers() -> None:
    layers = _two(AnchorMode.BLEND_TO_FLAT, AnchorMode.BLEND_TO_FLAT, top=24.0).layers(24.0)
    assert layers[-1].planar
    assert layers[-1].top_z == pytest.approx(24.0, abs=1e-6)


def test_last_layer_reaches_an_off_grid_part_top() -> None:
    """A top that isn't on the first + j·h grid is still reached, with thinned flat layers."""
    layers = _two(AnchorMode.BLEND_TO_FLAT, AnchorMode.BLEND_TO_FLAT, top=23.93).layers(23.93)
    assert layers[-1].top_z == pytest.approx(23.93, abs=1e-6)
    xy = _grid()
    z = np.stack([_heights(layer, xy) for layer in layers])
    gaps = np.diff(z, axis=0)
    assert gaps.min() >= T_MIN - TOL
    assert gaps.max() <= H + TOL


def test_blend_to_flat_with_no_room_above_fades_into_the_top() -> None:
    """The top is only 1 mm above the anchor's highest point: no flat run fits, so it fades."""
    top = 12.6 + 1.0
    layers = _two(AnchorMode.NEXT_ANCHOR, AnchorMode.BLEND_TO_FLAT, top=top).layers(top)
    xy = _grid()
    b = _landing(layers, UPPER, xy)
    assert b is not None
    assert not any(layer.planar for layer in layers[b + 1 :])
    assert _heights(layers[-1], xy) == pytest.approx(top, abs=1e-6)


def test_too_close_anchors_for_blend_to_flat_name_the_fix() -> None:
    near = _plane(0.0, 0.0, 6.3)
    anchors = [
        StackAnchor(_plane(0.0, 0.0, 6.0), AnchorMode.BLEND_TO_FLAT, "lower"),
        StackAnchor(near, AnchorMode.BLEND_TO_FLAT, "upper"),
    ]
    with pytest.raises(BlendError, match="Blend to next anchor"):
        _stack(anchors)
    # With blend-to-next-anchor the same pair works: 0.3 mm over 2 layers of 0.15.
    anchors[0] = StackAnchor(_plane(0.0, 0.0, 6.0), AnchorMode.NEXT_ANCHOR, "lower")
    layers = _stack(anchors).layers(TOP)
    assert _landing(layers, near, _grid()) is not None


def test_crossing_anchors_raise() -> None:
    """The upper anchor dips below the lower one in places: no stack can be laid out."""
    anchors = [
        StackAnchor(_plane(0.0, 0.0, 8.0), AnchorMode.NEXT_ANCHOR, "lower"),
        StackAnchor(_plane(0.5, 0.0, 2.0), AnchorMode.BLEND_TO_FLAT, "upper"),
    ]
    with pytest.raises(BlendError):
        _stack(anchors)


def test_single_roof_anchor_has_no_zone_above() -> None:
    """One anchor that is the part's top: the stack ends on it."""
    roof = _plane(0.02, 0.0, 9.6)  # 9.6 .. 10.0
    for mode in AnchorMode:
        field = _stack([StackAnchor(roof, mode, "roof")], top=10.0)
        layers = field.layers(10.0)
        xy = _grid()
        assert layers[-1].surface is not None
        assert _heights(layers[-1], xy) == pytest.approx(roof.z(xy), abs=1e-9)
        zones = [s for s in field.segments if isinstance(s, Zone)]
        assert len(zones) == 1
        assert field.zone_range is not None
        assert field.zone_range[1] == pytest.approx(10.0, abs=1e-6)
        z = np.stack([_heights(layer, xy) for layer in layers])
        gaps = np.diff(z, axis=0)
        assert gaps.min() >= T_MIN - TOL
        assert gaps.max() <= H + TOL


def test_single_anchor_with_room_above_blends_back_up() -> None:
    field = _stack([StackAnchor(LOWER, AnchorMode.BLEND_TO_FLAT, "a")], top=TOP)
    zones = [s for s in field.segments if isinstance(s, Zone)]
    assert len(zones) == 2
    layers = field.layers(TOP)
    assert layers[-1].top_z == pytest.approx(TOP, abs=1e-6)


def test_min_height_stretches_the_blend() -> None:
    """A minimum blend height makes the first zone at least that tall."""
    anchor = [StackAnchor(LOWER, AnchorMode.BLEND_TO_FLAT, "a")]
    plain = _stack(anchor)
    stretched = _stack(anchor, min_height=3.0)
    first = next(s for s in stretched.segments if isinstance(s, Zone))
    base = next(s for s in plain.segments if isinstance(s, Zone))
    assert first.count >= base.count
    assert first.top - first.lower_top >= 3.0 - 1e-6


@pytest.mark.parametrize(("lower_mode", "last_mode"), COMBOS)
def test_zone_range_spans_the_first_and_last_zones(
    lower_mode: AnchorMode, last_mode: AnchorMode
) -> None:
    field = _two(lower_mode, last_mode)
    zones = [s for s in field.segments if isinstance(s, Zone)]
    assert field.zone_range is not None
    assert field.zone_range == (zones[0].lower_top, zones[-1].top)
    bottom, top = field.zone_range
    assert bottom < LOWER.z(np.array([[0.0, 0.0]]))[0]
    assert top <= TOP + 1e-9
    # The first zone starts on a flat boundary below the lower anchor.
    assert (bottom - FIRST) / H == pytest.approx(round((bottom - FIRST) / H), abs=1e-6)


def test_zone_range_none_without_zones() -> None:
    assert StackedField(0.2, (FlatRun(0.2, 2.0, 9),)).zone_range is None


def test_stacked_field_layers_of_a_flat_run() -> None:
    layers = StackedField(0.2, (FlatRun(0.2, 1.0, 4),)).layers(0.0)
    assert [layer.top_z for layer in layers] == pytest.approx([0.2, 0.4, 0.6, 0.8, 1.0])
    assert all(layer.planar for layer in layers)
    assert layers[-1].thickness == pytest.approx(0.2, abs=1e-9)
