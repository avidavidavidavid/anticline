"""Tests for ``anticline.slicing.waves``: overhang detection and ring growth."""

from __future__ import annotations

import numpy as np
import pytest

from anticline.slicing.geometry import Region
from anticline.slicing.waves import (
    BEAD_HEIGHT_MM,
    RING_SPACING_MM,
    SPAN_LIMIT_MM,
    WaveLine,
    clip_lines,
    detect_overhang,
    wave_band,
)


def _box(x0: float, y0: float, x1: float, y1: float) -> Region:
    return Region.from_polygons([np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], float)])


def test_detect_overhang_of_a_step() -> None:
    below = _box(0, 0, 10, 10)
    outline = _box(0, 0, 13, 10)
    over = detect_overhang(outline, below, 0.2)
    assert over.area == pytest.approx(2.8 * 10.0, rel=1e-6)


def test_detect_overhang_is_empty_on_a_45_degree_step() -> None:
    below = _box(0, 0, 10, 10)
    outline = _box(0, 0, 10.2, 10)
    assert detect_overhang(outline, below, 0.2).is_empty


def test_detect_overhang_of_a_smaller_layer_is_empty() -> None:
    below = _box(0, 0, 10, 10)
    outline = _box(2, 2, 8, 8)
    assert detect_overhang(outline, below, 0.2).is_empty


def test_wave_band_covers_a_short_strip() -> None:
    below = _box(0, 0, 10, 10)
    outline = _box(0, 0, 12, 10)
    over = detect_overhang(outline, below, 0.2)
    band = wave_band(over, below, outline)
    assert band.lines
    assert band.fallback.is_empty
    points = np.concatenate([line.points for line in band.lines])
    assert points[:, 0].max() == pytest.approx(10 + 5 * RING_SPACING_MM, abs=0.2)
    assert points[:, 0].min() >= 0.0


def test_wave_band_flags_a_span_past_the_limit() -> None:
    below = _box(0, 0, 10, 10)
    outline = _box(0, 0, 10 + SPAN_LIMIT_MM + 5.0, 10)
    over = detect_overhang(outline, below, 0.2)
    band = wave_band(over, below, outline)
    assert band.fallback.area == pytest.approx(5.0 * 10.0, rel=0.05)


def test_wave_band_never_reaches_a_disconnected_island() -> None:
    below = _box(0, 0, 10, 10)
    outline = Region(_box(0, 0, 15, 10).cross_section + _box(20, 0, 25, 10).cross_section)
    over = detect_overhang(outline, below, 0.2)
    band = wave_band(over, below, outline)
    island = _box(20, 0, 25, 10)
    assert band.fallback.area >= island.area * 0.9


def test_wave_band_flags_a_fold_back_corner() -> None:
    # A mushroom cap on a stem: the corners are further than the span limit.
    below = _box(4, 4, 6, 6)
    outline = _box(0, 0, 10, 10)
    over = detect_overhang(outline, below, 0.2)
    band = wave_band(over, below, outline)
    assert band.fallback.area > 0.0


def test_clip_lines_splits_at_the_boundary() -> None:
    line = WaveLine(np.array([[0.0, 5.0], [10.0, 5.0]]))
    clipped = clip_lines([line], _box(3, 0, 7, 10))
    assert len(clipped) == 1
    assert clipped[0].points[0, 0] == pytest.approx(3.0)
    assert clipped[0].points[-1, 0] == pytest.approx(7.0, abs=0.15)


def test_clip_lines_keeps_a_closed_loop_closed() -> None:
    square = np.array([[0.0, 0.0], [4.0, 0.0], [4.0, 4.0], [0.0, 4.0]])
    clipped = clip_lines([WaveLine(square, closed=True)], _box(-1, -1, 5, 5))
    assert len(clipped) == 1
    assert clipped[0].closed


def test_bead_height_is_a_monolayer_at_the_nozzle() -> None:
    # ADR-0014: the band is thicker than a normal layer on purpose.
    assert pytest.approx(0.4) == BEAD_HEIGHT_MM
