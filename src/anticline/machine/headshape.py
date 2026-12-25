"""The measured shape of a print head: meshes to draw and boxes to test (ADR-0023).

Context:
    The clearance cone (``machine.clearance``) is one angle all the way round, taken
    from the owner's goniometer. That is the slope limit and stays so. But a print
    head isn't round: a fan duct that is fine to the right and fine to the front can
    still be too low on the diagonal between them. So a machine config may also
    describe the head as a few convex solids (``config.HeadPart``), each given by its
    corner points relative to the nozzle tip. This module turns those into:

    - ``part_mesh``: a closed triangle mesh, to draw in Preview;
    - ``head_boxes``: upright boxes that contain the parts, which the collision check
      (``sim.collision``) can test against the height map cheaply;
    - ``uncovered_boxes``: only the boxes the cone doesn't already account for.

Frames and units:
    mm, relative to the nozzle tip, axes parallel to the bed's (ADR-0004): +X right,
    +Y to the back, +Z up. Every part is above the tip (z > 0); the nozzle isn't a part
    (``config.HeadPart`` says why).
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

import numpy as np
from numpy.typing import NDArray

# scipy ships without type stubs; only ConvexHull and its error are used here.
from scipy.spatial import ConvexHull, QhullError  # type: ignore[import-untyped]

from anticline.machine.clearance import ClearanceCone
from anticline.machine.config import HeadPart

BAND_MM: Final = 1.0
"""Most height of one step when a slanted underside is replaced by upright boxes, mm."""
MAX_BOXES: Final = 256
"""Most boxes per head, shared equally by its parts; a part that would need more gets
higher steps. Each box costs the collision check a pass over the height map, and a
config file is untrusted: without a limit for the whole head, one could make every
slice take hours."""
MIN_VOLUME_MM3: Final = 1e-3
"""A part with less volume than this is flat, not a solid."""


class HeadShapeError(ValueError):
    """A head part's points don't make a solid."""


@dataclass(frozen=True, slots=True)
class HeadBox:
    """An upright box with a flat underside and no top: part of the head from below.

    Attributes:
        name: The head part it belongs to.
        x0_mm: Left edge relative to the nozzle axis, mm.
        x1_mm: Right edge, mm (>= x0).
        y0_mm: Front edge, mm.
        y1_mm: Back edge, mm (>= y0).
        bottom_mm: Underside above the nozzle tip, mm (> 0).
    """

    name: str
    x0_mm: float
    x1_mm: float
    y0_mm: float
    y1_mm: float
    bottom_mm: float

    @property
    def far_radius_mm(self) -> float:
        """Distance from the nozzle axis to the box's farthest corner, mm."""
        return math.hypot(
            max(abs(self.x0_mm), abs(self.x1_mm)), max(abs(self.y0_mm), abs(self.y1_mm))
        )


def _hull(part: HeadPart) -> tuple[NDArray[np.float64], ConvexHull]:
    """The part's points (n, 3) and their convex hull; ``HeadShapeError`` if it is flat."""
    points = np.asarray(part.points_mm, dtype=np.float64)
    try:
        hull = ConvexHull(points)
    except (QhullError, ValueError) as exc:
        raise HeadShapeError(f"the points of {part.name} don't make a solid") from exc
    if hull.volume < MIN_VOLUME_MM3:
        raise HeadShapeError(f"the points of {part.name} don't make a solid")
    return points, hull


def part_mesh(part: HeadPart) -> tuple[NDArray[np.float64], NDArray[np.int32]]:
    """A closed triangle mesh of one head part.

    Args:
        part: The part (its convex hull is the solid; inner points are ignored).

    Returns:
        ``(vertices, faces)``: float64 (n, 3) in mm relative to the nozzle tip, and
        int32 (m, 3) indices, counter-clockwise seen from outside.

    Raises:
        HeadShapeError: If the points are all in one plane (no solid).

    Algorithm:
        Qhull gives unoriented triangles plus each one's outward plane normal. A
        triangle whose own normal points against that one is flipped.
    """
    points, hull = _hull(part)
    faces = np.asarray(hull.simplices, dtype=np.int32)
    a, b, c = points[faces[:, 0]], points[faces[:, 1]], points[faces[:, 2]]
    inward = np.einsum("ij,ij->i", np.cross(b - a, c - a), hull.equations[:, :3]) < 0.0
    faces[inward] = faces[inward][:, [0, 2, 1]]
    used, renumbered = np.unique(faces, return_inverse=True)
    return points[used], renumbered.reshape(-1, 3).astype(np.int32)


def _outline_below(
    points: NDArray[np.float64], edges: NDArray[np.intp], height: float
) -> tuple[float, float, float, float]:
    """XY bounding box (x0, x1, y0, y1) of the part of a convex solid at or below ``height``.

    That part's corners are the solid's corners at or below ``height`` plus the points
    where its edges cross ``height``. (Hull triangles add some edges inside a face;
    their crossings lie in the solid too, so they change nothing.)
    """
    low = points[points[:, 2] <= height]
    a, b = points[edges[:, 0]], points[edges[:, 1]]
    crossing = (a[:, 2] <= height) != (b[:, 2] <= height)
    a, b = a[crossing], b[crossing]
    t = (height - a[:, 2]) / (b[:, 2] - a[:, 2])
    corners = np.vstack([low[:, :2], a[:, :2] + (b[:, :2] - a[:, :2]) * t[:, None]])
    (x0, y0), (x1, y1) = corners.min(axis=0), corners.max(axis=0)
    return float(x0), float(x1), float(y0), float(y1)


def head_boxes(shape: Sequence[HeadPart]) -> tuple[HeadBox, ...]:
    """Upright boxes that together contain everything the head parts reach down to.

    Context:
        The collision check asks "how low is the head over this spot?" for every spot.
        For a box that is one number over a rectangle, which a sliding maximum answers
        fast. Slanted undersides (chamfered ducts) become a staircase.

    Args:
        shape: The head's parts (``ExtruderToolhead.shape``).

    Returns:
        The boxes, parts in order, lowest box of a part first.

    Raises:
        HeadShapeError: If a part isn't a solid.

    Algorithm:
        For each part, equal height bands of at most ``BAND_MM`` from its lowest point
        up. Everything the part has at or below a band's top is inside that band's XY
        bounding box, so a box with that outline and the *band's bottom* as its underside is never
        higher than the part there. It stops when the outline is the part's whole
        footprint: higher bands add nothing. Bands get higher than ``BAND_MM`` where a
        part would otherwise use more than its share of ``MAX_BOXES``.

    Invariants:
        Conservative: for each point of a part's underside at (x, y, z), some box
        covers (x, y) with ``bottom_mm <= z``.
    """
    boxes: list[HeadBox] = []
    share = max(MAX_BOXES // max(len(shape), 1), 1)
    for part in shape:
        points, hull = _hull(part)
        triangles = np.asarray(hull.simplices, dtype=np.intp)
        edges = np.vstack([triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]]])
        low, high = float(points[:, 2].min()), float(points[:, 2].max())
        bands = min(math.ceil((high - low) / BAND_MM), share)
        levels = np.linspace(low, high, bands + 1).tolist()
        whole = _outline_below(points, edges, high)
        for bottom, top in itertools.pairwise(levels):
            outline = _outline_below(points, edges, top)
            boxes.append(HeadBox(part.name, *outline, bottom))
            if np.allclose(outline, whole, rtol=0.0, atol=1e-6):
                break
    return tuple(boxes)


def uncovered_boxes(boxes: Sequence[HeadBox], cone: ClearanceCone) -> tuple[HeadBox, ...]:
    """The boxes that reach below the clearance cone somewhere.

    Context:
        Material that would touch a box lying wholly above the cone touches the cone
        first, and the cone check already reports it. Skipping those boxes keeps the
        added check free for a head whose cone is the tighter limit everywhere.

    Args:
        boxes: From ``head_boxes``.
        cone: The toolhead's clearance cone.

    Returns:
        The boxes whose underside is lower than the cone at their farthest corner, where
        the cone is highest over the box. Boxes at or above the gantry are left out too:
        the cone is capped there, and the gantry check covers them.
    """
    return tuple(
        b for b in boxes if float(cone.height_at(b.far_radius_mm, 0.0)) > b.bottom_mm + 1e-9
    )
