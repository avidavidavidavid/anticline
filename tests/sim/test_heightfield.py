"""Tests for ``anticline.sim.heightfield``: the deposited-material height map (S10)."""

from __future__ import annotations

import math

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.sim.heightfield import DEFAULT_CELL_MM, Heightfield, _raise_cells


def _xy(*points: tuple[float, float]) -> NDArray[np.float64]:
    return np.array(points, dtype=np.float64)


def _bead(
    *rows: tuple[float, float, float, float, float, float, float],
) -> tuple[NDArray[np.float64], NDArray[np.float64], NDArray[np.float64]]:
    """Beads as (x0, y0, z0, x1, y1, z1, width) rows -> (starts, ends, widths)."""
    a = np.array(rows, dtype=np.float64)
    return a[:, 0:3].copy(), a[:, 3:6].copy(), a[:, 6].copy()


def _centres(hf: Heightfield) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """Cell-centre coordinates (X, Y), each shaped like ``hf.heights``."""
    ny, nx = hf.shape
    xs = hf.x0 + np.arange(nx) * hf.cell
    ys = hf.y0 + np.arange(ny) * hf.cell
    gx, gy = np.meshgrid(xs, ys)
    return gx, gy


def _dist_to_segment(
    gx: NDArray[np.float64],
    gy: NDArray[np.float64],
    a: NDArray[np.float64],
    b: NDArray[np.float64],
) -> NDArray[np.float64]:
    """Distance (mm) from every cell centre to the XY segment a-b."""
    d = b[:2] - a[:2]
    length2 = float(d @ d)
    if length2 == 0.0:
        return np.asarray(np.hypot(gx - a[0], gy - a[1]))
    t = np.clip(((gx - a[0]) * d[0] + (gy - a[1]) * d[1]) / length2, 0.0, 1.0)
    return np.asarray(np.hypot(gx - (a[0] + t * d[0]), gy - (a[1] + t * d[1])))


def _field(size: float = 20.0, cell: float = DEFAULT_CELL_MM) -> Heightfield:
    return Heightfield.covering(np.array([0.0, 0.0]), np.array([size, size]), cell)


# ---------------------------------------------------------------- covering


def test_covering_origin_is_one_cell_before_the_box() -> None:
    """The window starts one cell before the low corner."""
    hf = Heightfield.covering(np.array([2.0, 3.0]), np.array([10.0, 5.0]), 0.5)
    assert hf.x0 == pytest.approx(1.5, abs=1e-9)
    assert hf.y0 == pytest.approx(2.5, abs=1e-9)
    assert hf.cell == 0.5


def test_covering_shape_spans_the_padded_box() -> None:
    """The grid reaches one cell past the high corner, with at most a cell or two to spare."""
    hf = Heightfield.covering(np.array([0.0, 0.0]), np.array([10.0, 5.0]), 0.5)
    ny, nx = hf.shape
    assert hf.heights.shape == (ny, nx)
    assert hf.x0 + (nx - 1) * hf.cell >= 10.5 - 1e-9
    assert hf.y0 + (ny - 1) * hf.cell >= 5.5 - 1e-9
    assert nx <= 10.5 / 0.5 + 1 + 3
    assert ny <= 5.5 / 0.5 + 1 + 3
    assert nx > ny


def test_covering_is_empty_float32_and_default_cell() -> None:
    """A new map is all bed (0), float32, and the default cell is used when omitted."""
    hf = Heightfield.covering(np.array([0.0, 0.0]), np.array([1.0, 1.0]))
    assert hf.cell == DEFAULT_CELL_MM
    assert hf.heights.dtype == np.float32
    assert not hf.heights.any()
    assert hf.max_height == 0.0


def test_covering_accepts_a_degenerate_point_box() -> None:
    """A box of zero size is valid and still gets cells around the point."""
    hf = Heightfield.covering(np.array([4.0, 4.0]), np.array([4.0, 4.0]), 0.5)
    assert hf.shape[0] >= 3
    assert hf.shape[1] >= 3


@pytest.mark.parametrize("cell", [0.0, -0.2, math.nan, math.inf])
def test_covering_refuses_bad_cells(cell: float) -> None:
    """A non-positive (or non-finite) cell is a ValueError."""
    with pytest.raises(ValueError, match="cell"):
        Heightfield.covering(np.array([0.0, 0.0]), np.array([1.0, 1.0]), cell)


def test_covering_refuses_an_inverted_box() -> None:
    """hi below lo in either axis is a ValueError."""
    with pytest.raises(ValueError, match="inverted"):
        Heightfield.covering(np.array([5.0, 0.0]), np.array([1.0, 1.0]))
    with pytest.raises(ValueError, match="inverted"):
        Heightfield.covering(np.array([0.0, 5.0]), np.array([1.0, 1.0]))


# ------------------------------------------------------- cell_of and sample


def test_cell_of_takes_the_nearest_cell() -> None:
    """A point maps to the cell whose centre is nearest."""
    hf = Heightfield.covering(np.array([0.0, 0.0]), np.array([10.0, 10.0]), 1.0)
    iy, ix = hf.cell_of(_xy((3.4, 2.6), (0.0, 0.0)))
    # x0 = y0 = -1, so x = 3.4 is 4.4 cells along (nearest 4) and y = 2.6 is 3.6 (nearest 4).
    assert (int(iy[0]), int(ix[0])) == (4, 4)
    assert (int(iy[1]), int(ix[1])) == (1, 1)


def test_cell_of_clips_outside_the_window() -> None:
    """Points outside the window land on the nearest edge cell."""
    hf = Heightfield.covering(np.array([0.0, 0.0]), np.array([10.0, 10.0]), 1.0)
    ny, nx = hf.shape
    iy, ix = hf.cell_of(_xy((-100.0, 1000.0), (1000.0, -100.0)))
    assert (int(iy[0]), int(ix[0])) == (ny - 1, 0)
    assert (int(iy[1]), int(ix[1])) == (0, nx - 1)


def test_sample_reads_the_nearest_cell_and_the_edge_outside() -> None:
    """``sample`` returns H of the nearest cell; outside points read the edge cell."""
    hf = Heightfield.covering(np.array([0.0, 0.0]), np.array([10.0, 10.0]), 1.0)
    hf.heights[4, 4] = 7.0
    hf.heights[:, 0] = 3.0
    values = hf.sample(_xy((3.4, 2.6), (-50.0, 5.0), (5.0, 5.0)))
    assert values.dtype == np.float32
    assert values[0] == pytest.approx(7.0, abs=1e-6)
    assert values[1] == pytest.approx(3.0, abs=1e-6)
    assert values[2] == pytest.approx(0.0, abs=1e-6)


def test_sample_of_no_points_is_empty() -> None:
    """Sampling zero points gives an empty array."""
    hf = _field(5.0)
    assert hf.sample(np.zeros((0, 2))).shape == (0,)


# ------------------------------------------------------------------ deposit


def test_deposit_raises_cells_along_the_bead_and_leaves_far_cells() -> None:
    """Cells within width/2 of a straight bead reach its z; cells further than that stay 0."""
    hf = _field()
    starts, ends, widths = _bead((5.0, 10.0, 1.0, 15.0, 10.0, 1.0, 1.0))
    hf.deposit(starts, ends, widths)
    gx, gy = _centres(hf)
    dist = _dist_to_segment(gx, gy, starts[0], ends[0])
    inside = dist <= 0.5 - hf.cell
    far = dist > 0.5 + 2 * hf.cell
    assert inside.any()
    assert np.all(hf.heights[inside] >= 1.0 - 1e-6)
    assert np.all(hf.heights[far] == 0.0)
    assert hf.max_height == pytest.approx(1.0, abs=1e-6)


def test_deposit_heights_never_exceed_the_bead_z() -> None:
    """A level bead never raises anything above its own z."""
    hf = _field()
    hf.deposit(*_bead((5.0, 10.0, 1.3, 15.0, 12.0, 1.3, 0.8)))
    assert hf.max_height == pytest.approx(1.3, abs=1e-6)


def test_deposit_two_beads_take_the_max_not_the_sum() -> None:
    """Where beads cross, a cell holds the highest z, and equal beads don't stack."""
    hf = _field()
    hf.deposit(
        *_bead(
            (5.0, 10.0, 1.0, 15.0, 10.0, 1.0, 1.0),
            (10.0, 5.0, 2.0, 10.0, 15.0, 2.0, 1.0),
        )
    )
    assert float(hf.sample(_xy((10.0, 10.0)))[0]) == pytest.approx(2.0, abs=1e-6)
    assert float(hf.sample(_xy((7.0, 10.0)))[0]) == pytest.approx(1.0, abs=1e-6)
    assert hf.max_height == pytest.approx(2.0, abs=1e-6)
    same = _field()
    same.deposit(
        *_bead(
            (5.0, 10.0, 1.0, 15.0, 10.0, 1.0, 1.0),
            (5.0, 10.0, 1.0, 15.0, 10.0, 1.0, 1.0),
        )
    )
    assert same.max_height == pytest.approx(1.0, abs=1e-6)


def test_deposit_a_lower_bead_never_lowers_material() -> None:
    """A later, lower bead over existing material leaves it alone."""
    hf = _field()
    hf.deposit(*_bead((5.0, 10.0, 3.0, 15.0, 10.0, 3.0, 1.0)))
    hf.deposit(*_bead((5.0, 10.0, 1.0, 15.0, 10.0, 1.0, 1.0)))
    assert float(hf.sample(_xy((10.0, 10.0)))[0]) == pytest.approx(3.0, abs=1e-6)


def test_deposit_sloped_bead_interpolates_along_its_length() -> None:
    """The height along a rising bead follows its z (within the bead's own reach)."""
    hf = _field()
    hf.deposit(*_bead((5.0, 10.0, 1.0, 15.0, 10.0, 2.0, 0.42)))
    xs = np.linspace(5.5, 14.5, 10)
    h = hf.sample(np.column_stack([xs, np.full_like(xs, 10.0)]))
    expected = 1.0 + (xs - 5.0) / 10.0
    # Each cell also sees beads up to ~width/2 ahead, which adds at most ~0.1 mm/mm * 0.5 mm.
    assert np.all(h >= expected - 0.02)
    assert np.all(h <= expected + 0.07)
    assert np.all(np.diff(h) >= -1e-6)


def test_deposit_nothing_does_nothing() -> None:
    """Empty inputs leave the map unchanged."""
    hf = _field(5.0)
    hf.deposit(np.zeros((0, 3)), np.zeros((0, 3)), np.zeros(0))
    assert hf.max_height == 0.0
    assert not hf.heights.any()


def test_deposit_zero_length_bead_marks_a_disc() -> None:
    """A bead with equal start and end still marks the cells around the point."""
    hf = _field(10.0)
    hf.deposit(*_bead((5.0, 5.0, 0.6, 5.0, 5.0, 0.6, 1.0)))
    assert float(hf.sample(_xy((5.0, 5.0)))[0]) == pytest.approx(0.6, abs=1e-6)
    assert float(hf.sample(_xy((6.0, 5.0)))[0]) == 0.0


def test_deposit_mixed_widths() -> None:
    """Wide and narrow beads in one call each get their own reach."""
    hf = _field()
    hf.deposit(
        *_bead(
            (3.0, 5.0, 1.0, 8.0, 5.0, 1.0, 0.4),
            (3.0, 15.0, 1.0, 8.0, 15.0, 1.0, 2.0),
        )
    )
    x = 5.5
    on_narrow = float(hf.sample(_xy((x, 5.0)))[0])
    near_narrow = float(hf.sample(_xy((x, 5.0 + 0.8)))[0])
    on_wide_edge = float(hf.sample(_xy((x, 15.0 + 0.8)))[0])
    past_wide = float(hf.sample(_xy((x, 15.0 + 1.4)))[0])
    assert on_narrow == pytest.approx(1.0, abs=1e-6)
    assert near_narrow == 0.0
    assert on_wide_edge == pytest.approx(1.0, abs=1e-6)
    assert past_wide == 0.0


def test_deposit_partly_outside_the_window_is_safe() -> None:
    """A bead partly outside the window doesn't crash or wrap around."""
    hf = _field(5.0)
    hf.deposit(*_bead((-20.0, 2.0, 1.0, 2.0, 2.0, 1.0, 1.0)))
    assert float(hf.sample(_xy((1.0, 2.0)))[0]) == pytest.approx(1.0, abs=1e-6)
    assert hf.max_height == pytest.approx(1.0, abs=1e-6)


def test_max_height_is_the_highest_cell() -> None:
    """``max_height`` reports the tallest material."""
    hf = _field(5.0)
    assert hf.max_height == 0.0
    hf.heights[2, 3] = 4.5
    hf.heights[1, 1] = 2.0
    assert hf.max_height == pytest.approx(4.5, abs=1e-6)


# ------------------------------------------------------------- properties

_coord = st.floats(min_value=2.0, max_value=18.0, allow_nan=False, allow_infinity=False)
_bead_row = st.tuples(
    _coord,
    _coord,
    st.floats(min_value=0.2, max_value=5.0),
    _coord,
    _coord,
    st.floats(min_value=0.2, max_value=5.0),
    st.floats(min_value=0.3, max_value=1.2),
)


@settings(max_examples=40, deadline=None)
@given(rows=st.lists(_bead_row, min_size=1, max_size=4))
def test_deposit_covers_near_cells_and_spares_far_cells(
    rows: list[tuple[float, float, float, float, float, float, float]],
) -> None:
    """Cells near a bead get >= its min z; cells beyond width/2 + 2 cells stay 0."""
    hf = _field()
    starts, ends, widths = _bead(*rows)
    hf.deposit(starts, ends, widths)
    gx, gy = _centres(hf)
    near_any = np.zeros(hf.heights.shape, dtype=bool)
    for a, b, w in zip(starts, ends, widths, strict=True):
        dist = _dist_to_segment(gx, gy, a, b)
        near = dist <= w / 2.0 - hf.cell
        floor = np.float32(min(a[2], b[2]))
        assert np.all(hf.heights[near] >= floor - 1e-6)
        near_any |= dist <= w / 2.0 + 2.0 * hf.cell
    assert np.all(hf.heights[~near_any] == 0.0)


# ---------------------------------------------------------------- _raise_cells (S20)


@settings(max_examples=60, deadline=None)
@given(
    ny=st.integers(1, 12),
    nx=st.integers(1, 12),
    data=st.data(),
)
def test_raise_cells_equals_maximum_at_on_2d_indices(ny: int, nx: int, data: st.DataObject) -> None:
    """The flat-index form matches ``np.maximum.at`` with (row, column) indices."""
    n = data.draw(st.integers(0, 60))
    rows = np.array(data.draw(st.lists(st.integers(0, ny - 1), min_size=n, max_size=n)), np.intp)
    cols = np.array(data.draw(st.lists(st.integers(0, nx - 1), min_size=n, max_size=n)), np.intp)
    vals = np.array(
        data.draw(st.lists(st.floats(0.0, 50.0, width=32), min_size=n, max_size=n)), np.float32
    )
    start = np.array(
        data.draw(st.lists(st.floats(0.0, 50.0, width=32), min_size=ny * nx, max_size=ny * nx)),
        np.float32,
    ).reshape(ny, nx)
    expected = start.copy()
    np.maximum.at(expected, (rows, cols), vals)
    actual = start.copy()
    _raise_cells(actual, rows * nx + cols, vals)
    assert np.array_equal(actual, expected)


def test_raise_cells_duplicate_indices_keep_the_largest() -> None:
    """Several values for one cell leave the maximum, never the last or the sum."""
    heights = np.zeros((2, 3), dtype=np.float32)
    flat = np.array([4, 4, 4], dtype=np.intp)
    _raise_cells(heights, flat, np.array([1.0, 3.0, 2.0], dtype=np.float32))
    assert heights[1, 1] == pytest.approx(3.0, abs=1e-6)
    assert np.count_nonzero(heights) == 1


def test_raise_cells_empty_input_changes_nothing() -> None:
    """No indices, no change."""
    heights = np.full((3, 3), 1.5, dtype=np.float32)
    _raise_cells(heights, np.empty(0, dtype=np.intp), np.empty(0, dtype=np.float32))
    assert np.all(heights == 1.5)


def test_raise_cells_never_lowers_a_cell() -> None:
    """A value below the existing height leaves it as is."""
    heights = np.full((2, 2), 2.0, dtype=np.float32)
    _raise_cells(heights, np.array([0, 3], dtype=np.intp), np.array([1.0, 5.0], dtype=np.float32))
    assert heights[0, 0] == pytest.approx(2.0, abs=1e-6)
    assert heights[1, 1] == pytest.approx(5.0, abs=1e-6)


def test_deposit_single_bead_matches_a_reference() -> None:
    """A straight bead raises every cell of a conservative reference, and only nearby ones.

    The docstring fixes the sample spacing (half a cell) and the radius (ceil(w/2) in
    cells) but not the disc's rim, so the result must lie between the cells within
    radius - 1 of a sample (all raised) and the square of radius around it (the
    most that may be raised), and every raised cell holds exactly z.
    """
    cell, z, width = 0.2, 0.3, 0.8
    hf = Heightfield(0.0, 0.0, cell, np.zeros((40, 40), dtype=np.float32))
    hf.deposit(
        np.array([[2.0, 4.0, z]]), np.array([[6.0, 4.0, z]]), np.array([width], dtype=np.float64)
    )
    radius = math.ceil(width / 2 / cell)
    cy = round(4.0 / cell)
    inner = np.zeros((40, 40), dtype=bool)
    outer = np.zeros((40, 40), dtype=bool)
    for x in np.arange(2.0, 6.0 + 1e-9, cell / 2):
        cx = int(np.rint(x / cell))
        for dy in range(-radius, radius + 1):
            for dx in range(-radius, radius + 1):
                outer[cy + dy, cx + dx] = True
                if dx * dx + dy * dy <= (radius - 1) ** 2:
                    inner[cy + dy, cx + dx] = True
    raised = hf.heights > 0.0
    assert np.all(raised[inner])
    assert not np.any(raised[~outer])
    assert np.all(hf.heights[raised] == np.float32(z))
