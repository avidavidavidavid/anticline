"""Tests for before-anchor modes in ``build_stack`` (ADR-0013)."""

from __future__ import annotations

import numpy as np
import pytest

from anticline.model.body import AnchorBeforeMode, AnchorMode
from anticline.slicing.blend import FlatLevel
from anticline.slicing.geometry import Region
from anticline.slicing.stack import FlatRun, StackAnchor, StackedField, Zone, build_stack
from anticline.slicing.surface import AnchorSurface

H = 0.2
T_MIN = 0.12
FIRST = 0.2
TOP = 20.0
SIDE = 20.0

Summary = list[tuple[str, int, float, float]]


def _plane(a: float, b: float, c: float, lo: float = -10.0, hi: float = 30.0) -> AnchorSurface:
    """The plane z = a·x + b·y + c over the square lo..hi, as two triangles."""

    def p(x: float, y: float) -> list[float]:
        return [x, y, a * x + b * y + c]

    tri = [[p(lo, lo), p(hi, lo), p(hi, hi)], [p(lo, lo), p(hi, hi), p(lo, hi)]]
    return AnchorSurface.from_triangles(np.array(tri))


LOWER = _plane(0.02, 0.0, 6.0)
"""Lower anchor: 6.0 .. 6.4 over the shadow."""
UPPER = _plane(0.0, 0.03, 12.0)
"""Upper anchor: 12.0 .. 12.6 over the shadow."""

BEFORE_MODES = list(AnchorBeforeMode)


def _stack(anchors: list[StackAnchor]) -> StackedField:
    pts = np.array([[0.0, 0.0], [SIDE, 0.0], [SIDE, SIDE], [0.0, SIDE]])
    return build_stack(
        anchors,
        Region.from_polygons([pts]),
        TOP,
        layer_height=H,
        min_layer=T_MIN,
        first_layer=FIRST,
    )


def _summary(field: StackedField) -> Summary:
    """The layout as comparable tuples: kind, layer count, start/lower height, end/top height."""
    out: Summary = []
    for s in field.segments:
        if isinstance(s, FlatRun):
            out.append(("flat", s.count, s.start, s.end))
        else:
            out.append(("zone", s.count, s.lower_top, s.top))
    return out


def _zones(field: StackedField) -> list[Zone]:
    return [s for s in field.segments if isinstance(s, Zone)]


def _anchor(
    surface: AnchorSurface,
    name: str,
    before: AnchorBeforeMode = AnchorBeforeMode.BLEND_FROM_FLAT,
    mode: AnchorMode = AnchorMode.BLEND_TO_FLAT,
) -> StackAnchor:
    return StackAnchor(surface, mode, name, before)


def _direct(field: StackedField) -> bool:
    """True when a zone runs from the lower anchor straight to the upper one."""
    return any(
        z.lower is LOWER and z.upper is UPPER for z in _zones(field)
    )  # identity: the same surface objects


# ------------------------------------------------------------------ one anchor


def test_one_anchor_fade_from_bottom_starts_at_the_first_layer() -> None:
    field = _stack([_anchor(LOWER, "a", AnchorBeforeMode.FADE_FROM_BOTTOM)])
    first = field.segments[0]
    assert isinstance(first, Zone)  # no FlatRun before it
    assert isinstance(first.lower, FlatLevel)
    assert first.lower.height == pytest.approx(FIRST, abs=1e-9)
    assert first.lower_top == pytest.approx(FIRST, abs=1e-9)
    assert first.top == pytest.approx(6.4, abs=1e-6)
    # Every gap (T - first) / count lies in [t_min, h].
    assert (6.0 - FIRST) / first.count >= T_MIN - 1e-6
    assert (6.4 - FIRST) / first.count <= H + 1e-6


def test_one_anchor_blend_from_flat_has_flat_layers_first() -> None:
    field = _stack([_anchor(LOWER, "a")])
    assert isinstance(field.segments[0], FlatRun)
    assert field.segments[0].start == pytest.approx(FIRST, abs=1e-9)
    zone = _zones(field)[0]
    assert zone.lower_top > FIRST + 1.0  # the shortest blend starts well above the first layer


def test_one_anchor_blend_from_flat_is_the_unchanged_default() -> None:
    """The explicit mode and the dataclass default give the same layout."""
    explicit = _stack([_anchor(LOWER, "a", AnchorBeforeMode.BLEND_FROM_FLAT)])
    default = _stack([StackAnchor(LOWER, AnchorMode.BLEND_TO_FLAT, "a")])
    assert _summary(explicit) == _summary(default)


def test_one_anchor_from_last_anchor_behaves_like_blend_from_flat() -> None:
    flat = _stack([_anchor(LOWER, "a")])
    last = _stack([_anchor(LOWER, "a", AnchorBeforeMode.FROM_LAST_ANCHOR)])
    assert _summary(last) == _summary(flat)


def test_fade_from_bottom_zone_is_taller_than_blend_from_flat() -> None:
    fade = _stack([_anchor(LOWER, "a", AnchorBeforeMode.FADE_FROM_BOTTOM)])
    flat = _stack([_anchor(LOWER, "a")])
    assert _zones(fade)[0].count > _zones(flat)[0].count


# ------------------------------------------------------------------ two anchors


def test_two_anchors_default_modes_return_to_flat_between() -> None:
    """The old layout: LOWER blends back to flat, then UPPER blends up from flat."""
    field = _stack([_anchor(LOWER, "lower"), _anchor(UPPER, "upper")])
    assert not _direct(field)
    assert any(isinstance(z.upper, FlatLevel) and z.lower is LOWER for z in _zones(field))


def test_upper_from_last_anchor_joins_the_two_directly() -> None:
    field = _stack(
        [_anchor(LOWER, "lower"), _anchor(UPPER, "upper", AnchorBeforeMode.FROM_LAST_ANCHOR)]
    )
    assert _direct(field)


def test_upper_from_last_anchor_equals_lower_blend_to_next_anchor() -> None:
    from_last = _stack(
        [_anchor(LOWER, "lower"), _anchor(UPPER, "upper", AnchorBeforeMode.FROM_LAST_ANCHOR)]
    )
    to_next = _stack(
        [
            _anchor(LOWER, "lower", mode=AnchorMode.NEXT_ANCHOR),
            _anchor(UPPER, "upper"),
        ]
    )
    assert _summary(from_last) == _summary(to_next)


def test_upper_fade_from_bottom_equals_from_last_anchor() -> None:
    fade = _stack(
        [_anchor(LOWER, "lower"), _anchor(UPPER, "upper", AnchorBeforeMode.FADE_FROM_BOTTOM)]
    )
    from_last = _stack(
        [_anchor(LOWER, "lower"), _anchor(UPPER, "upper", AnchorBeforeMode.FROM_LAST_ANCHOR)]
    )
    assert _direct(fade)
    assert _summary(fade) == _summary(from_last)


def test_lowest_anchor_before_mode_from_last_anchor_is_blend_from_flat_with_two() -> None:
    """From last anchor on the lowest anchor changes nothing for the zone below it."""
    a = _stack([_anchor(LOWER, "lower"), _anchor(UPPER, "upper")])
    b = _stack(
        [_anchor(LOWER, "lower", AnchorBeforeMode.FROM_LAST_ANCHOR), _anchor(UPPER, "upper")]
    )
    assert _summary(a) == _summary(b)


def test_lower_fade_from_bottom_with_an_upper_default_still_returns_to_flat() -> None:
    field = _stack(
        [_anchor(LOWER, "lower", AnchorBeforeMode.FADE_FROM_BOTTOM), _anchor(UPPER, "upper")]
    )
    first = field.segments[0]
    assert isinstance(first, Zone)
    assert first.lower_top == pytest.approx(FIRST, abs=1e-9)
    assert not _direct(field)
