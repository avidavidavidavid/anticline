"""Where the plates of a project lie next to each other, and which one a part is over.

Context:
    ADR-0027: every body is stored in its own plate's bed coordinates, so the plates
    have no place in the world of their own. To show them side by side, and to let a
    part be dragged from one to another, they are laid out in a grid like a page is
    read: left to right, then the next row towards the front. The spacing is a share
    of the bed, so it looks the same for every printer.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Collection
from dataclasses import dataclass
from typing import Final

from anticline.model.body import Body
from anticline.model.project import Project

PLATE_GAP_SHARE: Final = 0.2
"""Space between two plates, as a share of the bed's size in that direction."""


@dataclass(frozen=True, slots=True)
class PlateLayout:
    """The grid the plates are shown in.

    Attributes:
        size_mm: The bed's size (x, y), mm.
        count: How many plates there are, at least 1.
    """

    size_mm: tuple[float, float]
    count: int

    @property
    def columns(self) -> int:
        """Plates per row: the grid stays about square, wider rather than deeper."""
        return math.ceil(math.sqrt(self.count))

    def offset(self, index: int, origin: int = 0) -> tuple[float, float]:
        """Where a plate's front-left corner is, seen from another plate's, mm.

        Args:
            index: The plate.
            origin: The plate whose bed coordinates are used (the active one on screen).
        """
        (row, column), (row0, column0) = (divmod(i, self.columns) for i in (index, origin))
        step_x, step_y = (side * (1.0 + PLATE_GAP_SHARE) for side in self.size_mm)
        return (column - column0) * step_x, (row0 - row) * step_y

    def plate_at(self, x: float, y: float, origin: int = 0) -> int | None:
        """The plate under a point, or None between and beside the plates.

        Args:
            x: Position in the bed coordinates of plate ``origin``, mm.
            y: Likewise, mm.
            origin: The plate whose bed coordinates ``x`` and ``y`` are in.
        """
        for i in range(self.count):
            left, front = self.offset(i, origin)
            if 0.0 <= x - left <= self.size_mm[0] and 0.0 <= y - front <= self.size_mm[1]:
                return i
        return None


def footprint_centre(body: Body) -> tuple[float, float]:
    """The centre of a body's bounding box seen from above, in its plate's bed mm."""
    low, high = body.world_bounds()
    return float(low[0] + high[0]) / 2.0, float(low[1] + high[1]) / 2.0


def _shifted(by_mm: tuple[float, float, float]) -> Callable[[Body], Body]:
    """An edit that moves a body by ``by_mm`` (for ``Project.move_body``)."""
    return lambda body: body.with_transform(body.transform.translated(by_mm))


def settle(
    project: Project,
    body_ids: Collection[str],
    size_mm: tuple[float, float],
    onto: int | None = None,
) -> Project:
    """Move bodies that lie over another plate to that plate, without moving them on screen.

    Context:
        ADR-0027: where a part lies decides its plate. Called for the bodies an edit
        placed, so a part dragged onto the next plate becomes part of it. A part over
        no plate at all stays on its own (and is left out of the slice).

    Args:
        project: The project after the edit.
        body_ids: The bodies to look at; the others stay where they are.
        size_mm: The bed's size (x, y), mm.
        onto: Only move bodies to this plate (a plate that was just added).

    Returns:
        The project with those bodies on their new plates; ``project`` itself if
        nothing had to move. The active plate stays the same.
    """
    layout = PlateLayout(size_mm, len(project.plates))
    if layout.count == 1:
        return project
    moves: list[tuple[str, int, tuple[float, float, float]]] = []
    for origin, plate in enumerate(project.plates):
        for body in plate.bodies:
            if body.id not in body_ids:
                continue
            target = layout.plate_at(*footprint_centre(body), origin)
            if target is None or target == origin or (onto is not None and target != onto):
                continue
            left, front = layout.offset(target, origin)
            moves.append((body.id, target, (-left, -front, 0.0)))
    for body_id, target, shift in moves:
        project = project.move_body(body_id, target, _shifted(shift))
    return project
