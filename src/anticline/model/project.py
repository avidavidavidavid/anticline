"""Projects and plates: the immutable document the UI edits.

Context:
    A ``Project`` holds plates; a ``Plate`` holds bodies, placed in that plate's own bed
    coordinates (ADR-0027). One plate is the active one: the plate that is edited and
    sliced. Every edit returns a new project, so ``History`` can keep past states for
    undo/redo without any command classes.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

from anticline.model.body import Body

MAX_PLATES: Final = 36
"""Most build plates in one project (ADR-0027)."""


@dataclass(frozen=True, slots=True)
class Plate:
    """One build plate.

    Attributes:
        bodies: Bodies in list order (ids unique).
        plate_type: Machine-config plate name, e.g. "textured_pei".
        name: What the user called it; empty shows its number ("Plate 2").

    Raises:
        ValueError: From ``__post_init__`` if two bodies share an id.
    """

    bodies: tuple[Body, ...] = ()
    plate_type: str = "textured_pei"
    name: str = ""

    def __post_init__(self) -> None:
        ids = [b.id for b in self.bodies]
        if len(ids) != len(set(ids)):
            raise ValueError("body ids on a plate must be unique")

    def body(self, body_id: str) -> Body:
        """Look up a body.

        Raises:
            KeyError: If there is no body with that id.
        """
        for b in self.bodies:
            if b.id == body_id:
                return b
        raise KeyError(f"no body {body_id!r} on this plate")

    def with_body(self, body: Body) -> Plate:
        """Replace the body with the same id, or append a new one."""
        if any(b.id == body.id for b in self.bodies):
            return dataclasses.replace(
                self, bodies=tuple(body if b.id == body.id else b for b in self.bodies)
            )
        return dataclasses.replace(self, bodies=(*self.bodies, body))

    def without(self, body_id: str) -> Plate:
        """Remove a body (missing ids are ignored)."""
        return dataclasses.replace(self, bodies=tuple(b for b in self.bodies if b.id != body_id))

    def map_body(self, body_id: str, edit: Callable[[Body], Body]) -> Plate:
        """Apply ``edit`` to one body.

        Raises:
            KeyError: If there is no body with that id.
        """
        return self.with_body(edit(self.body(body_id)))


@dataclass(frozen=True, slots=True)
class Project:
    """The whole document.

    Context:
        ADR-0027: a body belongs to one plate and is stored in that plate's bed
        coordinates, so slicing and checking a plate need no offsets. ``active`` is a
        view choice, not content: two projects that differ only in it are equal, so
        choosing a plate is not an edit (no undo step, nothing to save).

    Attributes:
        plates: 1 to ``MAX_PLATES`` plates.
        machine_id: System-config machine entry the project targets.
        active: Index of the plate that is edited and sliced.

    Invariants:
        Body ids are unique across all plates, so an id finds a body wherever it is.

    Raises:
        ValueError: From ``__post_init__`` if there are no plates or too many, if
            ``active`` is not one of them, or if two bodies share an id.
    """

    plates: tuple[Plate, ...] = (Plate(),)
    machine_id: str = "a1_mini"
    active: int = dataclasses.field(default=0, compare=False)

    def __post_init__(self) -> None:
        if not 1 <= len(self.plates) <= MAX_PLATES:
            raise ValueError(f"a project has 1 to {MAX_PLATES} plates, not {len(self.plates)}")
        if not 0 <= self.active < len(self.plates):
            raise ValueError(f"there is no plate {self.active + 1}")
        ids = [b.id for b in self.bodies]
        if len(ids) != len(set(ids)):
            raise ValueError("body ids in a project must be unique")

    @property
    def plate(self) -> Plate:
        """The active plate."""
        return self.plates[self.active]

    @property
    def bodies(self) -> tuple[Body, ...]:
        """The bodies of all plates, plate by plate."""
        return tuple(b for plate in self.plates for b in plate.bodies)

    def plate_index(self, body_id: str) -> int:
        """Which plate a body is on.

        Raises:
            KeyError: If no plate has a body with that id.
        """
        for i, plate in enumerate(self.plates):
            if any(b.id == body_id for b in plate.bodies):
                return i
        raise KeyError(f"no body {body_id!r} in this project")

    def body(self, body_id: str) -> Body:
        """Look up a body on any plate.

        Raises:
            KeyError: If no plate has a body with that id.
        """
        return self.plates[self.plate_index(body_id)].body(body_id)

    def plate_label(self, index: int) -> str:
        """What a plate is called: its name, or "Plate 2" for the second one."""
        return self.plates[index].name or f"Plate {index + 1}"

    def with_active(self, index: int) -> Project:
        """The same document with another plate active.

        Raises:
            ValueError: If there is no such plate.
        """
        return self if index == self.active else dataclasses.replace(self, active=index)

    def with_plate(self, plate: Plate, index: int | None = None) -> Project:
        """Replace one plate: the active one, or the one at ``index``."""
        plates = list(self.plates)
        plates[self.active if index is None else index] = plate
        return dataclasses.replace(self, plates=tuple(plates))

    def with_new_plate(self, plate: Plate | None = None) -> Project:
        """Add a plate at the end and make it active.

        Args:
            plate: The plate to add; by default an empty one with the active plate's type.

        Raises:
            ValueError: If the project already has ``MAX_PLATES`` plates.
        """
        added = plate if plate is not None else Plate(plate_type=self.plate.plate_type)
        return dataclasses.replace(self, plates=(*self.plates, added), active=len(self.plates))

    def without_plate(self, index: int) -> Project:
        """Remove a plate with everything on it.

        The active plate stays active; if it is the one removed, the plate that takes
        its place becomes active (the last one if there is none after it).

        Raises:
            ValueError: If it is the only plate.
            IndexError: If there is no such plate.
        """
        if not 0 <= index < len(self.plates):
            raise IndexError(f"there is no plate {index + 1}")
        plates = self.plates[:index] + self.plates[index + 1 :]
        active = self.active - 1 if index < self.active else min(self.active, len(plates) - 1)
        return dataclasses.replace(self, plates=plates, active=max(active, 0))

    def move_body(self, body_id: str, index: int, edit: Callable[[Body], Body]) -> Project:
        """Move a body to another plate, placed there by ``edit``. The active plate stays.

        Args:
            body_id: The body to move.
            index: The plate it goes to (its own plate is allowed).
            edit: Gives the body its placement on that plate (``Body.with_transform``).

        Raises:
            KeyError: If no plate has a body with that id.
        """
        origin = self.plate_index(body_id)
        body = edit(self.plates[origin].body(body_id))
        if origin == index:
            return self.with_plate(self.plates[index].with_body(body), index)
        plates = list(self.plates)
        plates[origin] = plates[origin].without(body_id)
        plates[index] = plates[index].with_body(body)
        return dataclasses.replace(self, plates=tuple(plates))

    def edit_body(self, body_id: str, edit: Callable[[Body], Body]) -> Project:
        """Apply ``edit`` to a body, on whichever plate it is.

        Raises:
            KeyError: If there is no body with that id.
        """
        index = self.plate_index(body_id)
        return self.with_plate(self.plates[index].map_body(body_id, edit), index)


def showing_change(before: Project, after: Project) -> Project:
    """``after`` with a plate active on which it differs from ``before``.

    Context:
        Undo and redo must show what they changed (ADR-0027). A state remembers the
        plate that was active when it was left, which for redo can be another plate
        than the one the edit was made on.

    Returns:
        ``after`` itself if its active plate changed, or if no plate did. Otherwise
        ``after`` with the first changed plate active.
    """

    def changed(i: int) -> bool:
        return i >= len(before.plates) or before.plates[i] != after.plates[i]

    if changed(after.active):
        return after
    return next((after.with_active(i) for i in range(len(after.plates)) if changed(i)), after)


class History[T]:
    """Undo/redo over immutable states.

    Args:
        initial: The starting state.
        limit: Most undo steps kept.
    """

    def __init__(self, initial: T, limit: int = 200) -> None:
        self._past: list[T] = []
        self._present = initial
        self._future: list[T] = []
        self._limit = limit

    @property
    def present(self) -> T:
        """The current state."""
        return self._present

    @property
    def can_undo(self) -> bool:
        """True if there is a state to go back to."""
        return bool(self._past)

    @property
    def can_redo(self) -> bool:
        """True if an undone state can be restored."""
        return bool(self._future)

    def push(self, state: T) -> T:
        """Make ``state`` current and clear redo.

        A state equal to the current one is not recorded (content equality; unchanged
        bodies compare by identity, so the check is cheap).
        """
        if state == self._present:
            return state
        self._past.append(self._present)
        if len(self._past) > self._limit:
            self._past.pop(0)
        self._present = state
        self._future.clear()
        return state

    def replace(self, state: T) -> T:
        """Swap the current state for ``state`` without an undo step.

        Context:
            For changes that aren't edits, such as choosing a plate (ADR-0027). Undo
            and redo keep what they had.
        """
        self._present = state
        return state

    def undo(self) -> T:
        """Go back one state (no-op at the start)."""
        if self._past:
            self._future.append(self._present)
            self._present = self._past.pop()
        return self._present

    def redo(self) -> T:
        """Re-apply an undone state (no-op if none)."""
        if self._future:
            self._past.append(self._present)
            self._present = self._future.pop()
        return self._present
