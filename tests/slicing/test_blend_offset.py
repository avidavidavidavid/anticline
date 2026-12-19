"""Tests for ``OffsetLevel``, a level moved straight up or down (ADR-0013)."""

from __future__ import annotations

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from anticline.slicing.blend import FlatLevel, OffsetLevel
from anticline.slicing.surface import AnchorSurface


def _slope() -> AnchorSurface:
    """The plane z = 0.1·x + 0.05·y + 3 over a 40 mm square."""

    def p(x: float, y: float) -> list[float]:
        return [x, y, 0.1 * x + 0.05 * y + 3.0]

    tri = [[p(0, 0), p(40, 0), p(40, 40)], [p(0, 0), p(40, 40), p(0, 40)]]
    return AnchorSurface.from_triangles(np.array(tri))


XY = np.array([[1.0, 2.0], [10.0, 5.0], [30.0, 35.0]])


@given(dz=st.floats(min_value=-50.0, max_value=50.0, allow_nan=False))
def test_z_is_base_plus_dz(dz: float) -> None:
    base = _slope()
    level = OffsetLevel(base, dz)
    assert level.z(XY) == pytest.approx(base.z(XY) + dz, abs=1e-9)


def test_gradient_equals_the_bases() -> None:
    base = _slope()
    level = OffsetLevel(base, -3.2)
    assert level.gradient(XY) == pytest.approx(base.gradient(XY), abs=1e-12)


def test_flat_base_is_just_shifted() -> None:
    level = OffsetLevel(FlatLevel(2.0), 0.6)
    assert level.z(XY) == pytest.approx(2.6, abs=1e-9)
    assert level.gradient(XY) == pytest.approx(0.0, abs=1e-12)


def test_zero_offset_is_the_base() -> None:
    base = _slope()
    assert OffsetLevel(base, 0.0).z(XY) == pytest.approx(base.z(XY), abs=1e-12)
