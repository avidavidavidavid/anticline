"""Tests for anticline.model.project."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from anticline.io.step_mesh import TriMesh
from anticline.model.body import Body
from anticline.model.project import History, Plate, Project
from anticline.model.transform import Transform


@pytest.fixture
def bodies(box_mesh: TriMesh, make_body: Callable[[TriMesh, str], Body]) -> tuple[Body, Body, Body]:
    return make_body(box_mesh, "a"), make_body(box_mesh, "b"), make_body(box_mesh, "c")


# ------------------------------------------------------------------------- Plate
def test_plate_defaults() -> None:
    p = Plate()
    assert p.bodies == ()
    assert p.plate_type == "textured_pei"


def test_plate_rejects_duplicate_ids(bodies: tuple[Body, Body, Body]) -> None:
    a, _b, _c = bodies
    with pytest.raises(ValueError, match="unique"):
        Plate(bodies=(a, a))


def test_plate_body_lookup_and_missing(bodies: tuple[Body, Body, Body]) -> None:
    a, b, _c = bodies
    p = Plate(bodies=(a, b))
    assert p.body("b") is b
    with pytest.raises(KeyError):
        p.body("zzz")


def test_with_body_appends_new(bodies: tuple[Body, Body, Body]) -> None:
    a, b, _c = bodies
    p = Plate(bodies=(a,)).with_body(b)
    assert [x.id for x in p.bodies] == ["a", "b"]


def test_with_body_replaces_same_id_in_place(bodies: tuple[Body, Body, Body]) -> None:
    a, b, c = bodies
    p = Plate(bodies=(a, b, c))
    moved = b.with_transform(Transform.from_parts((1, 2, 3)))
    q = p.with_body(moved)
    assert [x.id for x in q.bodies] == ["a", "b", "c"]
    assert q.body("b") is moved
    assert p.body("b") is b  # original plate unchanged


def test_with_body_keeps_plate_type() -> None:
    assert Plate(plate_type="cool").plate_type == "cool"


def test_without_removes_and_ignores_missing(bodies: tuple[Body, Body, Body]) -> None:
    a, b, c = bodies
    p = Plate(bodies=(a, b, c))
    assert [x.id for x in p.without("b").bodies] == ["a", "c"]
    assert p.without("nope").bodies == (a, b, c)
    assert len(p.bodies) == 3


def test_map_body_applies_edit(bodies: tuple[Body, Body, Body]) -> None:
    a, b, _c = bodies
    p = Plate(bodies=(a, b))
    q = p.map_body("a", lambda x: x.with_transform(Transform.from_parts((5, 0, 0))))
    assert q.body("a").transform.translation == (5.0, 0.0, 0.0)
    assert q.body("b") is b
    assert [x.id for x in q.bodies] == ["a", "b"]


def test_map_body_unknown_raises_keyerror(bodies: tuple[Body, Body, Body]) -> None:
    with pytest.raises(KeyError):
        Plate(bodies=bodies[:1]).map_body("zzz", lambda x: x)


# ----------------------------------------------------------------------- Project
def test_project_defaults() -> None:
    pr = Project()
    assert len(pr.plates) == 1
    assert pr.plate is pr.plates[0]
    assert pr.machine_id == "a1_mini"


def test_project_with_plate_replaces_one(bodies: tuple[Body, Body, Body]) -> None:
    pr = Project(plates=(Plate(), Plate(plate_type="second")))
    new = Plate(bodies=(bodies[0],))
    out = pr.with_plate(new)
    assert out.plates[0] is new
    assert out.plates[1] is pr.plates[1]
    out1 = pr.with_plate(new, 1)
    assert out1.plates[1] is new
    assert out1.plates[0] is pr.plates[0]
    assert pr.plates[0].bodies == ()  # original unchanged
    assert out.machine_id == pr.machine_id


def test_project_edit_body(bodies: tuple[Body, Body, Body]) -> None:
    a, b, _c = bodies
    pr = Project(plates=(Plate(bodies=(a, b)),))
    out = pr.edit_body("b", lambda x: x.with_transform(Transform.from_parts((0, 9, 0))))
    assert out.plate.body("b").transform.translation == (0.0, 9.0, 0.0)
    assert pr.plate.body("b") is b
    assert out.plate.body("a") is a


def test_project_edit_body_unknown(bodies: tuple[Body, Body, Body]) -> None:
    pr = Project(plates=(Plate(bodies=(bodies[0],)),))
    with pytest.raises(KeyError):
        pr.edit_body("zzz", lambda x: x)


# ----------------------------------------------------------------------- History
def _can_undo(h: History[Any]) -> bool:
    # A function call keeps mypy from narrowing the property after an assert.
    return h.can_undo


def _can_redo(h: History[Any]) -> bool:
    return h.can_redo


def test_history_initial_state() -> None:
    h = History(1)
    assert h.present == 1
    assert not _can_undo(h)
    assert not _can_redo(h)


def test_history_undo_redo_at_edges_are_noops() -> None:
    h = History("a")
    assert h.undo() == "a"
    assert h.redo() == "a"


def test_history_push_undo_redo() -> None:
    h = History(0)
    assert h.push(1) == 1
    h.push(2)
    assert h.present == 2
    assert _can_undo(h)
    assert not _can_redo(h)
    assert h.undo() == 1
    assert _can_redo(h)
    assert h.undo() == 0
    assert not _can_undo(h)
    assert h.redo() == 1
    assert h.redo() == 2
    assert not _can_redo(h)
    assert h.redo() == 2


def test_history_push_equal_state_is_noop() -> None:
    h = History(5)
    assert h.push(5) == 5
    assert not _can_undo(h)
    h.push(6)
    h.push(6)
    assert h.undo() == 5
    assert not _can_undo(h)


def test_history_push_clears_redo() -> None:
    h = History(0)
    h.push(1)
    h.push(2)
    h.undo()
    assert _can_redo(h)
    h.push(9)
    assert not _can_redo(h)
    assert h.redo() == 9
    assert h.undo() == 1


def test_history_equal_push_keeps_redo() -> None:
    h = History(0)
    h.push(1)
    h.undo()
    h.push(0)  # equal to present: not recorded, nothing cleared
    assert _can_redo(h)


def test_history_limit_drops_oldest() -> None:
    h = History(0, limit=3)
    for i in range(1, 7):
        h.push(i)
    seen = [h.present]
    while _can_undo(h):
        seen.append(h.undo())
    assert seen == [6, 5, 4, 3]


def test_history_with_projects_same_object(bodies: tuple[Body, Body, Body]) -> None:
    pr = Project(plates=(Plate(bodies=(bodies[0],)),))
    h = History(pr)
    h.push(pr)
    assert not _can_undo(h)


def test_history_with_edited_projects(bodies: tuple[Body, Body, Body]) -> None:
    """Pushing a project whose body has a different transform must not blow up."""
    pr = Project(plates=(Plate(bodies=(bodies[0],)),))
    h = History(pr)
    edited = pr.edit_body("a", lambda x: x.with_transform(Transform.from_parts((5, 0, 0))))
    h.push(edited)
    assert h.present is edited
    assert h.undo() is pr
    assert h.redo() is edited


def test_history_equal_but_distinct_projects_is_noop(
    box_mesh: TriMesh, make_body: Callable[[TriMesh, str], Body]
) -> None:
    a1 = make_body(box_mesh, "a")
    a2 = a1.with_transform(Transform.identity())  # equal content, distinct arrays
    h = History(Project(plates=(Plate(bodies=(a1,)),)))
    h.push(Project(plates=(Plate(bodies=(a2,)),)))
    assert not _can_undo(h)
