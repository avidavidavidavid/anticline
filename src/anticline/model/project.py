"""Projects and plates: the immutable document the UI edits.

Context:
    A ``Project`` holds plates; a ``Plate`` holds bodies (MVP: one plate). Every edit
    returns a new project, so ``History`` can keep past states for undo/redo without
    any command classes. Save/load as a ``.anticline`` file arrives in S5 step 5.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from dataclasses import dataclass

from anticline.model.body import Body


@dataclass(frozen=True, slots=True)
class Plate:
    """One build plate.

    Attributes:
        bodies: Bodies in list order (ids unique).
        plate_type: Machine-config plate name, e.g. "textured_pei".

    Raises:
        ValueError: From ``__post_init__`` if two bodies share an id.
    """

    bodies: tuple[Body, ...] = ()
    plate_type: str = "textured_pei"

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

    Attributes:
        plates: At least one plate.
        machine_id: System-config machine entry the project targets.
    """

    plates: tuple[Plate, ...] = (Plate(),)
    machine_id: str = "a1_mini"

    @property
    def plate(self) -> Plate:
        """The first (MVP: only) plate."""
        return self.plates[0]

    def with_plate(self, plate: Plate, index: int = 0) -> Project:
        """Replace one plate."""
        plates = list(self.plates)
        plates[index] = plate
        return dataclasses.replace(self, plates=tuple(plates))

    def edit_body(self, body_id: str, edit: Callable[[Body], Body]) -> Project:
        """Apply ``edit`` to a body on the first plate.

        Raises:
            KeyError: If there is no body with that id.
        """
        return self.with_plate(self.plate.map_body(body_id, edit))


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
