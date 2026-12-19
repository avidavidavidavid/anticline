"""Tests for ``anticline.slicing.blend.size_fade_from`` (ADR-0013 fade from bottom)."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from anticline.slicing.blend import BlendError, BlendSizing, size_fade_from

H = 0.2
T_MIN = 0.12
Z0 = 0.2
TOL = 1e-6


def _fade(t_lo: float, t_hi: float, z0: float = Z0) -> BlendSizing:
    return size_fade_from(t_lo, t_hi, layer_height=H, min_layer=T_MIN, z0=z0)


def test_flat_anchor_uses_the_fewest_layers() -> None:
    """A flat anchor 6 mm above z0 needs 6 / 0.2 = 30 layers, with no flat layers below."""
    sizing = _fade(6.2, 6.2)
    assert sizing == BlendSizing(30, Z0, 0)


def test_sloped_anchor_count_follows_the_highest_point() -> None:
    """The highest point sets the layer count: (6.4 - 0.2) / 0.2 = 31."""
    sizing = _fade(6.2, 6.4)
    assert sizing.count == 31
    assert sizing.z0 == pytest.approx(Z0, abs=1e-9)
    assert sizing.flat_layers == 0


def test_anchor_just_above_one_layer_needs_one_layer() -> None:
    sizing = _fade(0.35, 0.35)
    assert sizing.count == 1


def test_anchor_too_close_to_z0_raises() -> None:
    with pytest.raises(BlendError, match="Blend from flat"):
        _fade(Z0 + 0.1, Z0 + 0.1)


def test_anchor_below_z0_raises() -> None:
    with pytest.raises(BlendError):
        _fade(Z0 - 1.0, Z0 - 0.5)


def test_anchor_varying_too_much_raises() -> None:
    """Heights 1 and 10 mm above z0: 50 layers would make the low side 0.02 mm thick."""
    with pytest.raises(BlendError, match="varies too much"):
        _fade(Z0 + 1.0, Z0 + 10.0)


@given(
    z0=st.floats(min_value=0.1, max_value=5.0),
    lo_above=st.floats(min_value=0.0, max_value=40.0),
    span=st.floats(min_value=0.0, max_value=8.0),
)
def test_when_it_returns_every_gap_fits_and_the_count_is_minimal(
    z0: float, lo_above: float, span: float
) -> None:
    t_lo = z0 + lo_above
    t_hi = t_lo + span
    try:
        sizing = _fade(t_lo, t_hi, z0)
    except BlendError:
        return
    assert sizing.z0 == pytest.approx(z0, abs=1e-9)
    assert sizing.flat_layers == 0
    assert sizing.count >= 1
    for t in (t_lo, t_hi):
        gap = (t - z0) / sizing.count
        assert T_MIN - TOL <= gap <= H + TOL
    if sizing.count > 1:
        # One layer fewer would make the thickest gap exceed h.
        assert (t_hi - z0) / (sizing.count - 1) > H - TOL
