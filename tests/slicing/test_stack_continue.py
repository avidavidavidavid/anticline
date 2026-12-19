"""Tests for the continue modes in ``build_stack`` (ADR-0013)."""

from __future__ import annotations

import math

import numpy as np
import pytest
from numpy.typing import NDArray

from anticline.model.body import AnchorBeforeMode, AnchorMode
from anticline.slicing.blend import BlendError, FlatLevel, OffsetLevel
from anticline.slicing.geometry import Region
from anticline.slicing.stack import (
    FlatRun,
    StackAnchor,
    StackedField,
    Zone,
    _continue_from_bottom,
    build_stack,
)
from anticline.slicing.surface import AnchorSurface

H = 0.2
T_MIN = 0.12
FIRST = 0.2
TOP = 20.0
SIDE = 20.0
SAMPLE_XY = np.array([[1.0, 1.0], [10.0, 3.0], [19.0, 18.0], [5.0, 15.0]])


def _plane(a: float, b: float, c: float, lo: float = -10.0, hi: float = 30.0) -> AnchorSurface:
    """The plane z = a·x + b·y + c over the square lo..hi, as two triangles."""

    def p(x: float, y: float) -> list[float]:
        return [x, y, a * x + b * y + c]

    tri = [[p(lo, lo), p(hi, lo), p(hi, hi)], [p(lo, lo), p(hi, hi), p(lo, hi)]]
    return AnchorSurface.from_triangles(np.array(tri))


LOWER = _plane(0.02, 0.0, 6.0)
"""6.0 .. 6.4 over the shadow."""
UPPER = _plane(0.0, 0.03, 12.0)
"""12.0 .. 12.6 over the shadow."""
LOW_FLAT = _plane(0.0, 0.0, 0.4)
"""Too close to the bed to lower at all."""


def _stack(anchors: list[StackAnchor], top: float = TOP) -> StackedField:
    pts = np.array([[0.0, 0.0], [SIDE, 0.0], [SIDE, SIDE], [0.0, SIDE]])
    return build_stack(
        anchors,
        Region.from_polygons([pts]),
        top,
        layer_height=H,
        min_layer=T_MIN,
        first_layer=FIRST,
    )


def _a(
    surface: AnchorSurface,
    name: str = "a",
    mode: AnchorMode = AnchorMode.BLEND_TO_FLAT,
    before: AnchorBeforeMode = AnchorBeforeMode.BLEND_FROM_FLAT,
) -> StackAnchor:
    return StackAnchor(surface, mode, name, before)


def _summary(field: StackedField) -> list[tuple[str, int, float, float]]:
    out: list[tuple[str, int, float, float]] = []
    for s in field.segments:
        if isinstance(s, FlatRun):
            out.append(("flat", s.count, s.start, s.end))
        else:
            out.append(("zone", s.count, s.lower_top, s.top))
    return out


def _tops(field: StackedField) -> list[NDArray[np.float64]]:
    """Every layer's height at the sample columns, bottom to top."""
    out: list[NDArray[np.float64]] = []
    for layer in field.layers(TOP):
        if layer.surface is None:
            out.append(np.full(len(SAMPLE_XY), layer.top_z))
        else:
            out.append(layer.surface.z(SAMPLE_XY))
    return out


# ------------------------------------------------------------- continue to top


def test_continue_to_top_ends_in_an_offset_zone() -> None:
    field = _stack([_a(LOWER, mode=AnchorMode.CONTINUE_TO_TOP)])
    last = field.segments[-1]
    assert isinstance(last, Zone)
    n = math.ceil((TOP - 6.0) / H - 1e-6)  # 70
    assert last.count == n
    assert last.lower is LOWER
    assert isinstance(last.upper, OffsetLevel)
    assert last.upper.base is LOWER
    assert last.upper.dz == pytest.approx(n * H, abs=1e-9)
    assert last.max_gap == pytest.approx(H, abs=1e-9)
    assert last.lower_top == pytest.approx(6.4, abs=1e-6)
    assert last.top == pytest.approx(6.4 + n * H, abs=1e-6)


def test_continue_to_top_goes_past_the_parts_top_at_the_anchors_lowest_point() -> None:
    field = _stack([_a(LOWER, mode=AnchorMode.CONTINUE_TO_TOP)])
    last = field.segments[-1]
    assert isinstance(last, Zone)
    assert last.upper.z(np.array([[0.0, 5.0]]))[0] >= TOP - 1e-6  # lowest point (x=0)
    # One layer fewer would not be past the top at the lowest point.
    assert 6.0 + (last.count - 1) * H < TOP + 1e-9


def test_continue_to_top_every_layer_is_exactly_h_above_the_previous() -> None:
    field = _stack([_a(LOWER, mode=AnchorMode.CONTINUE_TO_TOP)])
    last = field.segments[-1]
    assert isinstance(last, Zone)
    tops = _tops(field)
    for below, above in zip(tops[-last.count - 1 : -1], tops[-last.count :], strict=True):
        assert above - below == pytest.approx(H, abs=1e-9)


def test_continue_to_top_has_no_flat_run_after_the_zone() -> None:
    field = _stack([_a(LOWER, mode=AnchorMode.CONTINUE_TO_TOP)])
    assert isinstance(field.segments[-1], Zone)
    assert (
        sum(isinstance(s, Zone) and isinstance(s.upper, OffsetLevel) for s in field.segments) == 1
    )


def test_continue_to_top_on_a_roof_adds_nothing() -> None:
    """With the part's top at the anchor, the stack is the same as blend to flat."""
    roof = _stack([_a(LOWER, mode=AnchorMode.CONTINUE_TO_TOP)], top=6.4)
    plain = _stack([_a(LOWER)], top=6.4)
    assert _summary(roof) == _summary(plain)
    assert not any(isinstance(s, Zone) and isinstance(s.upper, OffsetLevel) for s in roof.segments)


def test_continue_to_top_below_another_anchor_is_blend_to_next_anchor() -> None:
    cont = _stack([_a(LOWER, "lo", AnchorMode.CONTINUE_TO_TOP), _a(UPPER, "up")])
    nxt = _stack([_a(LOWER, "lo", AnchorMode.NEXT_ANCHOR), _a(UPPER, "up")])
    assert _summary(cont) == _summary(nxt)
    assert any(isinstance(s, Zone) and s.lower is LOWER and s.upper is UPPER for s in cont.segments)


def test_continue_to_top_on_the_last_of_two_anchors() -> None:
    field = _stack(
        [_a(LOWER, "lo", AnchorMode.NEXT_ANCHOR), _a(UPPER, "up", AnchorMode.CONTINUE_TO_TOP)]
    )
    last = field.segments[-1]
    assert isinstance(last, Zone)
    assert last.lower is UPPER
    assert isinstance(last.upper, OffsetLevel)
    assert last.count == math.ceil((TOP - 12.0) / H - 1e-6)


# ---------------------------------------------------------- continue from bottom


def test_continue_from_bottom_blends_into_a_lowered_anchor_then_runs_parallel() -> None:
    field = _stack([_a(LOWER, before=AnchorBeforeMode.CONTINUE_FROM_BOTTOM)])
    zones = [s for s in field.segments if isinstance(s, Zone)]
    blend, parallel = zones[0], zones[1]
    m = parallel.count
    assert m >= 1
    assert isinstance(blend.lower, FlatLevel)
    assert isinstance(blend.upper, OffsetLevel)
    assert blend.upper.base is LOWER
    assert blend.upper.dz == pytest.approx(-m * H, abs=1e-9)
    assert parallel.lower is blend.upper
    assert parallel.upper is LOWER
    assert parallel.max_gap == pytest.approx(H, abs=1e-9)
    assert parallel.top == pytest.approx(6.4, abs=1e-6)
    assert parallel.lower_top == pytest.approx(6.4 - m * H, abs=1e-6)
    # The lowered copy stays above the first layer (its lowest point is 6.0 - m·h).
    assert 6.0 - m * H >= FIRST - 1e-6


def test_continue_from_bottom_parallel_layers_are_h_thick_in_every_column() -> None:
    field = _stack([_a(LOWER, before=AnchorBeforeMode.CONTINUE_FROM_BOTTOM)])
    parallel = [s for s in field.segments if isinstance(s, Zone)][1]
    tops = _tops(field)
    # The anchor itself is the last layer of the parallel zone.
    index = len(field.layers(TOP)) - 1
    # Locate the anchor layer: the first layer whose z matches the anchor at every column.
    anchor_z = LOWER.z(SAMPLE_XY)
    k = next(i for i, t in enumerate(tops) if np.allclose(t, anchor_z, atol=1e-9))
    assert k <= index
    for j in range(k - parallel.count, k):
        assert tops[j + 1] - tops[j] == pytest.approx(H, abs=1e-9)


def test_continue_from_bottom_starts_curving_near_the_first_layer() -> None:
    cont = _stack([_a(LOWER, before=AnchorBeforeMode.CONTINUE_FROM_BOTTOM)])
    plain = _stack([_a(LOWER)])
    first_zone = next(s for s in cont.segments if isinstance(s, Zone))
    plain_zone = next(s for s in plain.segments if isinstance(s, Zone))
    assert first_zone.lower_top < plain_zone.lower_top
    assert first_zone.lower_top <= FIRST + 2 * H + 1e-9


def test_continue_from_bottom_too_close_to_the_bed_has_no_parallel_zone() -> None:
    field = _stack([_a(LOW_FLAT, before=AnchorBeforeMode.CONTINUE_FROM_BOTTOM)])
    plain = _stack([_a(LOW_FLAT)])
    assert _summary(field) == _summary(plain)
    assert not any(isinstance(s, Zone) and isinstance(s.upper, OffsetLevel) for s in field.segments)


def test_continue_from_bottom_above_another_anchor_is_blend_from_last_anchor() -> None:
    cont = _stack([_a(LOWER, "lo"), _a(UPPER, "up", before=AnchorBeforeMode.CONTINUE_FROM_BOTTOM)])
    last = _stack([_a(LOWER, "lo"), _a(UPPER, "up", before=AnchorBeforeMode.FROM_LAST_ANCHOR)])
    assert _summary(cont) == _summary(last)
    assert any(isinstance(s, Zone) and s.lower is LOWER and s.upper is UPPER for s in cont.segments)


def test_both_continue_modes_on_one_anchor() -> None:
    field = _stack(
        [_a(LOWER, mode=AnchorMode.CONTINUE_TO_TOP, before=AnchorBeforeMode.CONTINUE_FROM_BOTTOM)]
    )
    offsets = [
        s for s in field.segments if isinstance(s, Zone) and isinstance(s.upper, OffsetLevel)
    ]
    assert len(offsets) == 2  # the lowered blend target and the raised copy


# ------------------------------------------------- _continue_from_bottom directly


def test_continue_from_bottom_helper_returns_the_largest_fitting_shift() -> None:
    sizing, m = _continue_from_bottom(
        6.0, 6.4, layer_height=H, min_layer=T_MIN, floor=FIRST, min_height=0.0
    )
    assert m == 26
    assert sizing.count >= 1
    assert sizing.z0 >= FIRST - 1e-9
    assert sizing.z0 <= 6.0 - m * H + 1e-9


def test_continue_from_bottom_helper_too_close_gives_zero() -> None:
    _, m = _continue_from_bottom(
        0.4, 0.4, layer_height=H, min_layer=T_MIN, floor=FIRST, min_height=0.0
    )
    assert m == 0


def test_continue_from_bottom_helper_raises_when_the_anchor_cannot_be_reached() -> None:
    with pytest.raises(BlendError):
        _continue_from_bottom(
            0.3, 0.3, layer_height=H, min_layer=T_MIN, floor=FIRST, min_height=0.0
        )


def test_continue_from_bottom_helper_shift_grows_with_anchor_height() -> None:
    shifts = [
        _continue_from_bottom(z, z, layer_height=H, min_layer=T_MIN, floor=FIRST, min_height=0.0)[1]
        for z in (0.6, 1.0, 2.0, 3.0, 6.0)
    ]
    assert shifts == sorted(shifts)
    assert shifts[-1] > shifts[0]
