"""Supports that would be printed into something beside them.

Context:
    Parts with anchors (ADR-0019) and balanced parts (ADR-0030) are planned one at a time,
    all others together. So the supports of one group don't know what stands beside them.
    The planner asks here before it goes on, because the export gate looks for a nozzle
    that hits something, not for plastic that is printed twice in the same place
    (SEC-062, found in the review of ADR-0030).

    Only overlaps count. Supports that touch a neighbor are left to the user, like parts
    that stand too close together.
"""

from __future__ import annotations

import itertools
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final

from anticline.slicing.geometry import Region, Solid

CLASH_MM: Final = 0.1
"""Overlaps up to this size, mm² of a layer or mm³ of a body, are rounding."""
_HEIGHT_DIGITS: Final = 6


@dataclass(frozen=True, slots=True, eq=False)
class SupportedParts:
    """Parts that were planned together, with their supports, where they are printed.

    Attributes:
        name: What to call them in a message.
        part: The parts.
        body: Their supports as one body, if they were made as a body and are cut by curved
            layers; otherwise None.
        layers: Their supports otherwise: the height of the middle of each flat layer, mm,
            and the area there.
    """

    name: str
    part: Solid
    body: Solid | None = None
    layers: tuple[tuple[float, Region], ...] = ()
    _by_height: dict[float, Region] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        by_height = {round(z, _HEIGHT_DIGITS): area for z, area in self.layers}
        object.__setattr__(self, "_by_height", by_height)

    def runs_into(self, other: SupportedParts) -> bool:
        """Whether these supports overlap the other parts or their supports."""
        if self.body is not None:
            if _overlap(self.body, other.part):
                return True
            if other.body is not None:
                return _overlap(self.body, other.body)
            return False  # flat layers beside a body: seen from the other side
        return any(
            _shared_mm2(area, beside) > CLASH_MM
            for z, area in self.layers
            for beside in (_section(other.part, z), other.supports_at(z))
        )

    def supports_at(self, z_mm: float) -> Region:
        """The area of the supports at a height."""
        if self.body is not None:
            return _section(self.body, z_mm)
        return self._by_height.get(round(z_mm, _HEIGHT_DIGITS), Region.empty())


def first_clash(groups: Sequence[SupportedParts]) -> tuple[str, str] | None:
    """The names of the first two groups of which one's supports run into the other."""
    for one, other in itertools.combinations(groups, 2):
        if one.runs_into(other) or other.runs_into(one):
            return one.name, other.name
    return None


def _overlap(one: Solid, other: Solid) -> bool:
    """Whether two bodies share space."""
    if one.is_empty or other.is_empty:
        return False
    return one.intersection(other).volume > CLASH_MM


def _section(solid: Solid, z_mm: float) -> Region:
    """A body's cross-section, without the work if it doesn't reach that height."""
    if solid.is_empty:
        return Region.empty()
    low, high = solid.bounds()
    return solid.section(z_mm) if low[2] < z_mm < high[2] else Region.empty()


def _shared_mm2(one: Region, other: Region) -> float:
    """The area in both."""
    if one.is_empty or other.is_empty:
        return 0.0
    return Region(one.cross_section ^ other.cross_section).area
