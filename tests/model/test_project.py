"""Tests for anticline.model.project."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from anticline.io.step_mesh import TriMesh
from anticline.model.body import Body
from anticline.model.project import MAX_PLATES, History, Plate, Project, showing_change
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


# ------------------------------------------------------------- Project, plates
def _shift(x: float) -> Callable[[Body], Body]:
    return lambda b: b.with_transform(Transform.from_parts((x, 0, 0)))


def _three_plates(bodies: tuple[Body, Body, Body], active: int = 0) -> Project:
    a, b, c = bodies
    return Project(
        plates=(
            Plate(bodies=(a,), name="one"),
            Plate(bodies=(b,), plate_type="cool"),
            Plate(bodies=(c,)),
        ),
        active=active,
    )


def test_project_default_active_is_first() -> None:
    assert Project().active == 0


def test_project_needs_at_least_one_plate() -> None:
    with pytest.raises(ValueError, match="plate"):
        Project(plates=())


def test_project_accepts_max_plates_and_refuses_one_more() -> None:
    assert len(Project(plates=(Plate(),) * MAX_PLATES).plates) == MAX_PLATES
    with pytest.raises(ValueError, match="plate"):
        Project(plates=(Plate(),) * (MAX_PLATES + 1))


@pytest.mark.parametrize("active", [-1, 2, 99])
def test_project_active_must_be_in_range(active: int) -> None:
    with pytest.raises(ValueError, match="plate"):
        Project(plates=(Plate(), Plate()), active=active)


def test_project_body_ids_unique_across_plates(bodies: tuple[Body, Body, Body]) -> None:
    a = bodies[0]
    with pytest.raises(ValueError, match="unique"):
        Project(plates=(Plate(bodies=(a,)), Plate(bodies=(a,))))


def test_projects_differing_only_in_active_are_equal() -> None:
    p = Project(plates=(Plate(), Plate(name="x")))
    q = p.with_active(1)
    assert q.active == 1
    assert p == q
    assert hash(p) == hash(q)


def test_projects_with_different_plates_differ() -> None:
    assert Project(plates=(Plate(),)) != Project(plates=(Plate(name="x"),))


def test_project_bodies_runs_plate_by_plate(bodies: tuple[Body, Body, Body]) -> None:
    a, b, c = bodies
    pr = Project(plates=(Plate(bodies=(a, b)), Plate(), Plate(bodies=(c,))))
    assert pr.bodies == (a, b, c)


def test_plate_index_finds_body_on_any_plate(bodies: tuple[Body, Body, Body]) -> None:
    pr = _three_plates(bodies)
    assert [pr.plate_index(i) for i in "abc"] == [0, 1, 2]
    with pytest.raises(KeyError):
        pr.plate_index("zzz")


def test_project_body_finds_a_body_on_any_plate(bodies: tuple[Body, Body, Body]) -> None:
    a, b, c = bodies
    pr = _three_plates(bodies)
    assert (pr.body("a"), pr.body("b"), pr.body("c")) == (a, b, c)
    assert pr.body("c") is c
    with pytest.raises(KeyError):
        pr.body("zzz")


def test_plate_label_is_name_or_number() -> None:
    pr = Project(plates=(Plate(name="Lid"), Plate(), Plate()))
    assert pr.plate_label(0) == "Lid"
    assert pr.plate_label(1) == "Plate 2"
    assert pr.plate_label(2) == "Plate 3"


def test_plate_property_follows_active() -> None:
    pr = Project(plates=(Plate(name="x"), Plate(name="y")), active=1)
    assert pr.plate is pr.plates[1]


def test_with_active_same_index_returns_same_object() -> None:
    pr = Project(plates=(Plate(), Plate()))
    assert pr.with_active(0) is pr


def test_with_active_out_of_range_raises() -> None:
    pr = Project(plates=(Plate(), Plate()))
    for bad in (2, -1):
        with pytest.raises(ValueError, match="plate"):
            pr.with_active(bad)


def test_with_plate_replaces_the_active_plate_by_default() -> None:
    pr = Project(plates=(Plate(), Plate(name="y")), active=1)
    new = Plate(name="new")
    out = pr.with_plate(new)
    assert out.plates[1] is new
    assert out.plates[0] is pr.plates[0]
    assert out.active == 1


def test_with_new_plate_appends_activates_and_keeps_type() -> None:
    pr = Project(plates=(Plate(plate_type="cool"), Plate(plate_type="hot")), active=0)
    out = pr.with_new_plate()
    assert len(out.plates) == 3
    assert out.active == 2
    assert out.plates[2] == Plate(plate_type="cool")
    assert out.plates[:2] == pr.plates
    assert pr.active == 0


def test_with_new_plate_uses_the_given_plate() -> None:
    given_plate = Plate(name="mine", plate_type="x")
    out = Project().with_new_plate(given_plate)
    assert out.plates[1] is given_plate
    assert out.active == 1


def test_with_new_plate_refused_at_the_limit() -> None:
    pr = Project(plates=(Plate(),) * MAX_PLATES)
    with pytest.raises(ValueError, match="plate"):
        pr.with_new_plate()


def test_without_plate_removes_its_bodies(bodies: tuple[Body, Body, Body]) -> None:
    pr = _three_plates(bodies)
    out = pr.without_plate(1)
    assert [b.id for b in out.bodies] == ["a", "c"]
    assert len(pr.plates) == 3


def test_without_plate_before_active_keeps_the_same_active_plate(
    bodies: tuple[Body, Body, Body],
) -> None:
    pr = _three_plates(bodies, active=2)
    out = pr.without_plate(0)
    assert out.active == 1
    assert out.plate is pr.plates[2]


def test_without_plate_after_active_keeps_the_same_active_plate(
    bodies: tuple[Body, Body, Body],
) -> None:
    pr = _three_plates(bodies, active=0)
    out = pr.without_plate(2)
    assert out.active == 0
    assert out.plate is pr.plates[0]


def test_without_active_plate_next_one_takes_over(bodies: tuple[Body, Body, Body]) -> None:
    pr = _three_plates(bodies, active=0)
    out = pr.without_plate(0)
    assert out.active == 0
    assert out.plate is pr.plates[1]
    pr = _three_plates(bodies, active=1)
    out = pr.without_plate(1)
    assert out.plate is pr.plates[2]


def test_without_active_last_plate_makes_the_new_last_active(
    bodies: tuple[Body, Body, Body],
) -> None:
    pr = _three_plates(bodies, active=2)
    out = pr.without_plate(2)
    assert out.active == 1
    assert out.plate is pr.plates[1]


def test_without_plate_refuses_the_only_plate() -> None:
    with pytest.raises(ValueError, match="plate"):
        Project().without_plate(0)


@pytest.mark.parametrize("index", [3, 99, -1, -3])
def test_without_plate_wrong_index_raises_indexerror(
    bodies: tuple[Body, Body, Body], index: int
) -> None:
    with pytest.raises(IndexError):
        _three_plates(bodies).without_plate(index)


def test_move_body_to_another_plate(bodies: tuple[Body, Body, Body]) -> None:
    a, b, c = bodies
    pr = _three_plates(bodies, active=1)
    out = pr.move_body("a", 2, _shift(7))
    assert out.active == 1
    assert out.plates[0].bodies == ()
    assert [x.id for x in out.plates[2].bodies] == ["c", "a"]
    assert out.plate_index("a") == 2
    assert out.plates[2].body("a").transform.translation == (7.0, 0.0, 0.0)
    assert out.plates[1].bodies[0] is b
    assert out.plates[2].bodies[0] is c
    assert pr.plates[0].bodies == (a,)  # original unchanged
    assert [p.name for p in out.plates] == ["one", "", ""]


def test_move_body_to_its_own_plate_only_places_it(bodies: tuple[Body, Body, Body]) -> None:
    a, b, _c = bodies
    pr = Project(plates=(Plate(bodies=(a, b)), Plate()), active=1)
    out = pr.move_body("a", 0, _shift(3))
    assert out.active == 1
    assert [x.id for x in out.plates[0].bodies] == ["a", "b"]
    assert out.plates[0].body("a").transform.translation == (3.0, 0.0, 0.0)
    assert out.plates[0].body("b") is b
    assert out.plates[1] is pr.plates[1]


def test_move_body_unknown_raises_keyerror(bodies: tuple[Body, Body, Body]) -> None:
    with pytest.raises(KeyError):
        _three_plates(bodies).move_body("zzz", 0, _shift(1))


def test_edit_body_on_a_plate_that_is_not_active(bodies: tuple[Body, Body, Body]) -> None:
    pr = _three_plates(bodies, active=0)
    out = pr.edit_body("c", _shift(4))
    assert out.active == 0
    assert out.plates[2].body("c").transform.translation == (4.0, 0.0, 0.0)
    assert out.plates[0] is pr.plates[0]
    assert out.plates[1] is pr.plates[1]


# --------------------------------------------------------------- showing_change
def test_showing_change_no_change_returns_same_object(bodies: tuple[Body, Body, Body]) -> None:
    pr = _three_plates(bodies)
    assert showing_change(pr, pr) is pr
    assert showing_change(pr, pr.with_active(2)).active == 2


def test_showing_change_activates_the_changed_plate(bodies: tuple[Body, Body, Body]) -> None:
    before = _three_plates(bodies, active=0)
    after = before.edit_body("c", _shift(2))  # edit on plate 3, stored active is plate 1
    assert showing_change(before, after).active == 2
    # And in the other direction (undo): the plate that differs is shown too.
    assert showing_change(after, before.with_active(1)).active == 2


def test_showing_change_keeps_active_if_it_is_the_changed_one(
    bodies: tuple[Body, Body, Body],
) -> None:
    before = _three_plates(bodies, active=1)
    after = before.edit_body("b", _shift(2))
    assert showing_change(before, after) is after


def test_showing_change_for_a_move_shows_either_plate(bodies: tuple[Body, Body, Body]) -> None:
    before = _three_plates(bodies, active=0)
    after = before.move_body("a", 2, _shift(1))
    shown = showing_change(before, after)
    assert shown.active in (0, 2)
    assert shown == after


def test_showing_change_new_plate_counts_as_changed(bodies: tuple[Body, Body, Body]) -> None:
    before = _three_plates(bodies, active=0)
    after = before.with_new_plate().with_active(0)
    assert showing_change(before, after).active == 3


# ------------------------------------------------- Project invariants (property)
_OPS = st.tuples(
    st.sampled_from(["new", "remove", "active", "move", "edit"]),
    st.integers(0, 40),
    st.integers(0, 40),
)


# The fixtures are immutable, so sharing them between examples is safe.
@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(ops=st.lists(_OPS, max_size=40))
def test_plate_operations_keep_the_invariants(
    ops: list[tuple[str, int, int]],
    box_mesh: TriMesh,
    make_body: Callable[[TriMesh, str], Body],
) -> None:
    """Whatever the order of edits, ids stay unique, nothing is lost and active is valid."""
    ids = ["a", "b", "c", "d"]
    pr = Project(plates=(Plate(bodies=tuple(make_body(box_mesh, i) for i in ids)),))
    for op, x, y in ops:
        n = len(pr.plates)
        try:
            if op == "new":
                pr = pr.with_new_plate()
            elif op == "remove":
                removed = {b.id for b in pr.plates[x % n].bodies}
                pr = pr.without_plate(x % n)
                ids = [i for i in ids if i not in removed]
            elif op == "active":
                pr = pr.with_active(x % n)
            elif op == "move":
                pr = pr.move_body(ids[x % len(ids)], y % n, _shift(float(y))) if ids else pr
            else:
                pr = pr.edit_body(ids[x % len(ids)], _shift(float(y))) if ids else pr
        except ValueError:
            # Only "last plate" and "limit" are allowed to refuse an operation.
            assert (op == "remove" and n == 1) or (op == "new" and n == MAX_PLATES)
        assert 1 <= len(pr.plates) <= MAX_PLATES
        assert 0 <= pr.active < len(pr.plates)
        assert sorted(b.id for b in pr.bodies) == sorted(ids)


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


def test_history_replace_is_no_undo_step_and_keeps_redo() -> None:
    h = History(0)
    h.push(1)
    h.push(2)
    h.undo()
    assert h.replace(10) == 10
    assert h.present == 10
    assert _can_redo(h)
    assert h.redo() == 2
    assert h.undo() == 10
    assert h.undo() == 0


def test_history_replace_alone_does_not_enable_undo() -> None:
    h = History(0)
    h.replace(5)
    assert h.present == 5
    assert not _can_undo(h)
    assert not _can_redo(h)


def test_history_replace_with_active_plate_keeps_earlier_states() -> None:
    pr = Project(plates=(Plate(), Plate(name="x")))
    edited = pr.with_plate(Plate(name="y"), 1)
    h = History(pr)
    h.push(edited)
    h.replace(h.present.with_active(1))
    assert h.present.active == 1
    assert h.undo() == pr
    assert h.redo() == edited
