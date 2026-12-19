"""The toolhead clearance cone and the layer-slope limit it allows (S6).

Context:
    Owner decisions (PLAN S6, 2026-12-05): caliper measurements are the final
    truth, and the toolhead is modelled as **everything above a cone that opens
    upwards from the nozzle tip** at the measured relief angle. For the A1 mini the
    owner measured 12° from the bed plane at the 0.4 mm nozzle with a goniometer on
    a flat surface, and set a 0.5° safety margin, so layers may slope up to 11.5°.
    CAD models of the print head are drawn for orientation only, never used here.

    This module turns ``machine.config.Clearance`` into numbers the slicer and the
    collision check (S10, PLAN §4.4) use:

    - ``ClearanceCone.height_at(dx, dy)``: how far above the nozzle tip the
      toolhead's underside is at a horizontal offset, mm. This is the clearance
      map C(dx, dy) of PLAN §4.4 (rotationally symmetric for a cone).
    - ``ClearanceCone.max_layer_slope_deg``: the steepest layer surface the field
      may produce: relief angle minus margin. A layer surface sloping less than
      the cone cannot rise into the toolhead next to the nozzle.
    - ``ClearanceCone.sample``: the map on a grid, for drawing and for S10.

Frames and units:
    Offsets are in the bed's XY plane relative to the nozzle tip, mm; heights are
    along +Z above the tip, mm. Angles are degrees at this boundary (they come from
    the config file) and radians inside, as code.md asks.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final

import numpy as np
from numpy.typing import ArrayLike, NDArray

from anticline.machine.config import ExtruderToolhead

MIN_SLOPE_DEG: Final = 0.0
"""A margin larger than the relief angle leaves no slope at all (planar only)."""


class ClearanceError(ValueError):
    """The toolhead's clearance cone isn't known or isn't usable."""


@dataclass(frozen=True, slots=True)
class ClearanceCone:
    """The measured clearance cone of one toolhead.

    Attributes:
        relief_angle_deg: Cone angle above the bed plane, degrees (0-90).
        margin_deg: Safety margin taken off the relief angle, degrees (>= 0).
        start_radius_mm: Distance from the nozzle axis where the cone starts, mm.
        height_to_rod_mm: Tip to the gantry's underside, mm. The cone is not
            followed above this height: the gantry spans the whole bed there.

    Invariants:
        ``0 < relief_angle_deg < 90``; ``margin_deg >= 0``; ``start_radius_mm >= 0``.
    """

    relief_angle_deg: float
    margin_deg: float
    start_radius_mm: float
    height_to_rod_mm: float

    def __post_init__(self) -> None:
        """Refuse impossible cones."""
        if not 0.0 < self.relief_angle_deg < 90.0:
            raise ClearanceError(
                f"relief angle must be between 0 and 90°, got {self.relief_angle_deg}"
            )
        if self.margin_deg < 0.0 or self.start_radius_mm < 0.0 or self.height_to_rod_mm <= 0.0:
            raise ClearanceError("margin and start radius must be >= 0, rod height > 0")

    @staticmethod
    def of(toolhead: ExtruderToolhead) -> ClearanceCone:
        """The cone described by a toolhead's config.

        Raises:
            ClearanceError: If the relief angle hasn't been measured yet (None):
                non-planar slicing must then refuse any slope.
        """
        c = toolhead.clearance
        if c.relief_angle_deg is None:
            raise ClearanceError(
                f"the relief angle of toolhead {toolhead.name} hasn't been measured; "
                "non-planar layers are not allowed until it is"
            )
        start = (
            c.cone_start_radius_mm
            if c.cone_start_radius_mm is not None
            else toolhead.nozzle_diameter_mm / 2.0
        )
        return ClearanceCone(c.relief_angle_deg, c.relief_margin_deg, start, c.height_to_rod_mm)

    @property
    def max_layer_slope_deg(self) -> float:
        """Steepest layer surface allowed, degrees: relief angle minus the margin."""
        return max(MIN_SLOPE_DEG, self.relief_angle_deg - self.margin_deg)

    @property
    def max_layer_slope(self) -> float:
        """The same limit as a gradient (rise per mm of horizontal run)."""
        return math.tan(math.radians(self.max_layer_slope_deg))

    def height_at(self, dx: ArrayLike, dy: ArrayLike) -> NDArray[np.float64]:
        """Height of the toolhead's underside above the nozzle tip, mm.

        Args:
            dx: Horizontal offsets from the nozzle axis along X, mm (any shape).
            dy: Offsets along Y, mm (broadcastable with ``dx``).

        Returns:
            ``max(0, r - start_radius) * tan(relief_angle)``, capped at
            ``height_to_rod_mm``, float64, broadcast shape of the inputs.

        Algorithm:
            r = hypot(dx, dy); the cone is linear in r beyond the nozzle tip.
        """
        r = np.hypot(np.asarray(dx, dtype=np.float64), np.asarray(dy, dtype=np.float64))
        rise = np.maximum(r - self.start_radius_mm, 0.0) * math.tan(
            math.radians(self.relief_angle_deg)
        )
        height: NDArray[np.float64] = np.minimum(rise, self.height_to_rod_mm)
        return height

    def radius_at(self, height_mm: float) -> float:
        """Horizontal distance from the nozzle axis where the cone reaches ``height_mm``."""
        h = min(max(height_mm, 0.0), self.height_to_rod_mm)
        return self.start_radius_mm + h / math.tan(math.radians(self.relief_angle_deg))

    def sample(
        self, half_width_mm: float, step_mm: float
    ) -> tuple[NDArray[np.float64], NDArray[np.float64], NDArray[np.float64]]:
        """The clearance map C(dx, dy) on a square grid centred on the nozzle.

        Args:
            half_width_mm: The grid spans -half_width..+half_width in X and Y, mm.
            step_mm: Grid spacing, mm (> 0).

        Returns:
            ``(xs, ys, heights)``: 1-D offsets (n,), (n,) and heights (n, n) in mm,
            indexed ``heights[iy, ix]``.

        Raises:
            ValueError: For a non-positive step or width.
        """
        if step_mm <= 0.0 or half_width_mm <= 0.0:
            raise ValueError("step and half width must be positive")
        count = round(half_width_mm / step_mm)
        xs = np.arange(-count, count + 1, dtype=np.float64) * step_mm
        grid_x, grid_y = np.meshgrid(xs, xs)
        return xs, xs.copy(), self.height_at(grid_x, grid_y)

    def cone_mesh(
        self, height_mm: float, segments: int = 48
    ) -> tuple[NDArray[np.float32], NDArray[np.int32]]:
        """A triangle mesh of the cone's surface up to ``height_mm`` above the tip.

        For drawing only (the S6 exit asks for the clearance to be visualized):
        apex ring at the start radius, rim at ``radius_at(height_mm)``.

        Returns:
            ``(vertices, faces)``: float32 (2*segments, 3) in mm relative to the
            nozzle tip, and int32 (2*segments, 3) triangle indices.
        """
        angles = np.linspace(0.0, 2.0 * math.pi, segments, endpoint=False)
        h = min(height_mm, self.height_to_rod_mm)
        inner, outer = self.start_radius_mm, self.radius_at(h)
        bottom = np.column_stack(
            [inner * np.cos(angles), inner * np.sin(angles), np.zeros(segments)]
        )
        top = np.column_stack(
            [outer * np.cos(angles), outer * np.sin(angles), np.full(segments, h)]
        )
        vertices = np.vstack([bottom, top]).astype(np.float32)
        i = np.arange(segments)
        j = (i + 1) % segments
        faces = np.vstack(
            [
                np.column_stack([i, j, segments + i]),
                np.column_stack([j, segments + j, segments + i]),
            ]
        ).astype(np.int32)
        return vertices, faces
