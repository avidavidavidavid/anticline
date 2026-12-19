"""The deposited-material height map H(x, y) (S10, PLAN §4.4).

Context:
    For a 3-axis printer, everything printed so far can be summarised by the top of
    the material at each bed position: H(x, y). The collision check (S10) compares
    the toolhead against it; travel planning (ADR-0005) will use it to lift over
    printed parts. It is a regular grid in the bed's XY plane covering a chosen
    window, with heights in mm (Z up, machine coordinates, ADR-0004). Cells nobody
    printed on are at the bed, 0.

    Deposition is conservative: a bead marks every cell whose centre lies within
    half the bead width of the bead's centre line, at the nozzle height (the top of
    the bead). Over-estimating H can only make the collision check stricter.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final

import numpy as np
from numpy.typing import NDArray

DEFAULT_CELL_MM: Final = 0.2
"""Grid spacing used by the collision check, mm (PLAN §4.4 suggests about 0.1)."""


@dataclass
class Heightfield:
    """A height map over an axis-aligned window of the bed.

    Attributes:
        x0: X of the centre of cell column 0, mm.
        y0: Y of the centre of cell row 0, mm.
        cell: Cell size, mm (> 0).
        heights: Top of the material per cell, mm, float32 (ny, nx); 0 = bare bed.
            Indexed ``heights[iy, ix]`` with x = x0 + ix * cell.
    """

    x0: float
    y0: float
    cell: float
    heights: NDArray[np.float32]

    @staticmethod
    def covering(
        lo: NDArray[np.float64], hi: NDArray[np.float64], cell: float = DEFAULT_CELL_MM
    ) -> Heightfield:
        """An empty height map covering the XY box ``lo``..``hi`` (mm), padded one cell.

        Raises:
            ValueError: For a non-positive cell or an empty/inverted box.
        """
        if cell <= 0.0 or not math.isfinite(cell):
            raise ValueError(f"cell size must be positive, got {cell!r}")
        if not np.all(hi[:2] >= lo[:2]):
            raise ValueError("the box is inverted")
        x0, y0 = float(lo[0]) - cell, float(lo[1]) - cell
        nx = math.ceil((float(hi[0]) + cell - x0) / cell) + 1
        ny = math.ceil((float(hi[1]) + cell - y0) / cell) + 1
        return Heightfield(x0, y0, cell, np.zeros((ny, nx), dtype=np.float32))

    @property
    def shape(self) -> tuple[int, int]:
        """(ny, nx)."""
        ny, nx = self.heights.shape
        return int(ny), int(nx)

    @property
    def max_height(self) -> float:
        """The highest material anywhere, mm (0 for an empty map)."""
        return float(self.heights.max()) if self.heights.size else 0.0

    def cell_of(self, xy: NDArray[np.float64]) -> tuple[NDArray[np.intp], NDArray[np.intp]]:
        """Cell indices (iy, ix) of points (k, 2), mm, clipped to the window."""
        ix = np.rint((xy[:, 0] - self.x0) / self.cell).astype(np.intp)
        iy = np.rint((xy[:, 1] - self.y0) / self.cell).astype(np.intp)
        ny, nx = self.shape
        return np.clip(iy, 0, ny - 1), np.clip(ix, 0, nx - 1)

    def sample(self, xy: NDArray[np.float64]) -> NDArray[np.float32]:
        """H at points (k, 2), mm (nearest cell; points outside read the edge)."""
        iy, ix = self.cell_of(xy)
        values: NDArray[np.float32] = self.heights[iy, ix]
        return values

    def deposit(
        self,
        starts: NDArray[np.float64],
        ends: NDArray[np.float64],
        widths: NDArray[np.float64],
    ) -> None:
        """Raise H under extrusion beads to their top.

        Args:
            starts: Bead start points, mm (k, 3); z is the nozzle (bead top) height.
            ends: Bead end points, mm (k, 3).
            widths: Bead widths, mm (k,).

        Algorithm:
            Each bead's centre line is sampled every half cell; around each sample,
            every cell centre within ``width/2`` (rounded up to whole cells) is
            raised to the sample's z (``_raise_cells``). Beads of the same
            (rounded) width share one disc of cell offsets, so the work is fully
            vectorized per width.

        Invariants:
            Conservative, never thinner than the bead: with whole-cell rounding
            and samples snapped to cells, material can reach up to about
            ``width/2 + 1.5 * cell`` from the centre line. Bead points outside the
            window are clipped to its edge cells (so they still raise the edge);
            callers size the window to cover every move.

        Complexity:
            O(total bead length / cell × disc cells), vectorized.
        """
        if len(starts) == 0:
            return
        step = self.cell / 2.0
        lengths = np.linalg.norm((ends - starts)[:, :2], axis=1)
        counts = np.maximum(np.ceil(lengths / step).astype(np.intp), 0) + 1
        bead = np.repeat(np.arange(len(starts)), counts)
        first = np.repeat(np.cumsum(counts) - counts, counts)
        t = (np.arange(len(bead)) - first) / np.maximum(counts[bead] - 1, 1)
        points = starts[bead] + (ends[bead] - starts[bead]) * t[:, None]
        radius_cells = np.ceil(widths / 2.0 / self.cell).astype(np.intp)
        ny, nx = self.shape
        for radius in np.unique(radius_cells):
            chosen = radius_cells[bead] == radius
            offsets = _disc(int(radius))
            iy, ix = self.cell_of(points[chosen, :2])
            z = points[chosen, 2].astype(np.float32)
            all_y = (iy[:, None] + offsets[None, :, 0]).ravel()
            all_x = (ix[:, None] + offsets[None, :, 1]).ravel()
            inside = (all_y >= 0) & (all_y < ny) & (all_x >= 0) & (all_x < nx)
            values = np.repeat(z, len(offsets))
            _raise_cells(self.heights, all_y[inside] * nx + all_x[inside], values[inside])


def _raise_cells(
    heights: NDArray[np.float32], flat: NDArray[np.intp], values: NDArray[np.float32]
) -> None:
    """Raise ``heights`` (2D, C-contiguous) at flat cell indices to at least ``values``.

    ``np.maximum.at`` with one flat index is about 4x faster than with a (row,
    column) pair of index arrays (S20 profile of the print head's collision check).
    """
    np.maximum.at(heights.reshape(-1), flat, values)


def _disc(radius: int) -> NDArray[np.intp]:
    """Cell offsets (k, 2) (dy, dx) within ``radius`` cells of the centre (inclusive)."""
    span = np.arange(-radius, radius + 1)
    dy, dx = np.meshgrid(span, span, indexing="ij")
    keep = dy**2 + dx**2 <= radius**2 + radius  # a little round, never thinner
    offsets: NDArray[np.intp] = np.column_stack([dy[keep], dx[keep]]).astype(np.intp)
    return offsets
