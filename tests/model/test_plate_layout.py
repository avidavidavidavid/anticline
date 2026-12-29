"""Tests for anticline.model.plate_layout: the plate grid and moving parts between plates."""

from __future__ import annotations

import math
from collections.abc import Callable

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from anticline.io.step_mesh import TriMesh
from anticline.model.body import Body, body_from_mesh
from anticline.model.placement import set_position
from anticline.model.plate_layout import (
    PLATE_GAP_SHARE,
    PlateLayout,
    footprint_centre,
    settle,
)
from anticline.model.project import MAX_PLATES, Plate, Project

BED = (180.0, 180.0)
STEP = 180.0 * 1.2

sizes = st.floats(50.0, 400.0)
counts = st.integers(1, MAX_PLATES)


# ------------------------------------------------------------------ PlateLayout
def test_the_gap_is_20_percent_of_the_bed() -> None:
    assert pytest.approx(0.2, abs=1e-12) == PLATE_GAP_SHARE


@pytest.mark.parametrize(
    ("count", "columns"), [(1, 1), (2, 2), (3, 2), (4, 2), (5, 3), (9, 3), (10, 4), (36, 6)]
)
def test_columns_keep_the_grid_about_square(count: int, columns: int) -> None:
    assert PlateLayout(BED, count).columns == columns


@given(count=counts)
def test_columns_fit_every_plate_in_a_grid_no_deeper_than_wide(count: int) -> None:
    columns = PlateLayout(BED, count).columns
    rows = math.ceil(count / columns)
    assert 1 <= columns <= count
    assert columns * rows >= count
    assert rows <= columns


def test_the_first_plate_is_at_the_origin() -> None:
    assert PlateLayout(BED, 4).offset(0) == (0.0, 0.0)


def test_the_next_plate_lies_to_the_right_and_the_next_row_to_the_front() -> None:
    layout = PlateLayout((100.0, 200.0), 4)
    assert layout.offset(1) == pytest.approx((120.0, 0.0), abs=1e-9)
    assert layout.offset(2) == pytest.approx((0.0, -240.0), abs=1e-9)  # towards the front
    assert layout.offset(3) == pytest.approx((120.0, -240.0), abs=1e-9)


def test_a_third_plate_starts_a_new_row_after_two_columns_of_three() -> None:
    layout = PlateLayout(BED, 5)  # three columns
    assert layout.offset(2)[1] == 0.0
    assert layout.offset(3) == pytest.approx((0.0, -STEP), abs=1e-9)


@given(count=counts, size=st.tuples(sizes, sizes), data=st.data())
def test_offset_to_itself_is_zero_and_antisymmetric(
    count: int, size: tuple[float, float], data: st.DataObject
) -> None:
    layout = PlateLayout(size, count)
    i = data.draw(st.integers(0, count - 1))
    j = data.draw(st.integers(0, count - 1))
    assert layout.offset(i, i) == (0.0, 0.0)
    forward, back = layout.offset(i, j), layout.offset(j, i)
    assert forward[0] == pytest.approx(-back[0], abs=1e-9)
    assert forward[1] == pytest.approx(-back[1], abs=1e-9)


@given(count=counts, data=st.data())
def test_offsets_add_up_through_the_first_plate(count: int, data: st.DataObject) -> None:
    layout = PlateLayout(BED, count)
    i = data.draw(st.integers(0, count - 1))
    j = data.draw(st.integers(0, count - 1))
    a, b, c = layout.offset(i, j), layout.offset(i), layout.offset(j)
    assert a[0] == pytest.approx(b[0] - c[0], abs=1e-9)
    assert a[1] == pytest.approx(b[1] - c[1], abs=1e-9)


@given(
    count=counts,
    size=st.tuples(sizes, sizes),
    fx=st.floats(0.0, 1.0),
    fy=st.floats(0.0, 1.0),
    data=st.data(),
)
def test_a_point_on_a_plate_is_found_from_any_origin(
    count: int, size: tuple[float, float], fx: float, fy: float, data: st.DataObject
) -> None:
    layout = PlateLayout(size, count)
    i = data.draw(st.integers(0, count - 1))
    origin = data.draw(st.integers(0, count - 1))
    left, front = layout.offset(i, origin)
    # Keep clear of the edges: rounding there is not what is being tested.
    x = left + 0.01 * size[0] + fx * 0.98 * size[0]
    y = front + 0.01 * size[1] + fy * 0.98 * size[1]
    assert layout.plate_at(x, y, origin) == i


@given(
    count=st.integers(2, MAX_PLATES),
    size=st.tuples(sizes, sizes),
    fx=st.floats(0.02, 0.98),
    data=st.data(),
)
def test_a_point_in_the_gap_between_plates_is_on_none(
    count: int, size: tuple[float, float], fx: float, data: st.DataObject
) -> None:
    layout = PlateLayout(size, count)
    origin = data.draw(st.integers(0, count - 1))
    left, front = layout.offset(0, origin)
    gap_x = left + size[0] * (1.0 + PLATE_GAP_SHARE * fx)  # right of plate 0, before plate 1
    # The gap column holds no plate in any row.
    assert layout.plate_at(gap_x, front + size[1] / 2, origin) is None


def test_points_outside_the_grid_are_on_no_plate() -> None:
    layout = PlateLayout(BED, 2)
    assert layout.plate_at(-1.0, 90.0) is None
    assert layout.plate_at(90.0, -1.0) is None
    assert layout.plate_at(90.0, 181.0) is None
    assert layout.plate_at(2 * STEP, 90.0) is None
    assert layout.plate_at(190.0, 90.0) is None  # in the gap


def test_the_bed_edges_belong_to_the_plate() -> None:
    layout = PlateLayout(BED, 2)
    assert layout.plate_at(0.0, 0.0) == 0
    assert layout.plate_at(180.0, 180.0) == 0
    assert layout.plate_at(STEP, 0.0) == 1


def test_plate_at_respects_the_origin() -> None:
    layout = PlateLayout(BED, 2)
    assert layout.plate_at(90.0, 90.0, origin=1) == 1
    assert layout.plate_at(-STEP + 90.0, 90.0, origin=1) == 0


def test_a_one_plate_layout_has_only_its_own_bed() -> None:
    layout = PlateLayout(BED, 1)
    assert layout.plate_at(90.0, 90.0) == 0
    assert layout.plate_at(250.0, 90.0) is None


# -------------------------------------------------------------- footprint_centre
def test_footprint_centre_is_the_middle_of_the_bounding_box(
    box_mesh: TriMesh, make_body: Callable[[TriMesh, str], Body]
) -> None:
    body = set_position(make_body(box_mesh, "a"), 40.0, 60.0, 0.0)
    assert footprint_centre(body) == pytest.approx((40.0, 60.0), abs=1e-6)


# ------------------------------------------------------------------------ settle
@pytest.fixture
def placed(
    box_mesh: TriMesh, make_body: Callable[[TriMesh, str], Body]
) -> Callable[[str, float, float], Body]:
    def _placed(body_id: str, x: float, y: float) -> Body:
        return set_position(make_body(box_mesh, body_id), x, y, 0.0)

    return _placed


def _centre(project: Project, body_id: str) -> tuple[float, float]:
    return footprint_centre(project.body(body_id))


def test_a_part_over_the_next_plate_moves_there_and_keeps_its_place_on_screen(
    placed: Callable[[str, float, float], Body],
) -> None:
    project = Project(
        plates=(Plate(bodies=(placed("a", STEP + 50.0, 60.0), placed("stay", 90.0, 90.0))), Plate())
    )
    out = settle(project, {"a"}, BED)
    assert out.plate_index("a") == 1
    assert _centre(out, "a") == pytest.approx((50.0, 60.0), abs=1e-6)
    assert out.plate_index("stay") == 0
    assert out.plates[0].body("stay") is project.plates[0].body("stay")


def test_the_height_is_not_changed_by_moving(placed: Callable[[str, float, float], Body]) -> None:
    body = placed("a", STEP + 50.0, 60.0)
    out = settle(Project(plates=(Plate(bodies=(body,)), Plate())), {"a"}, BED)
    assert out.body("a").world_bounds()[0][2] == pytest.approx(body.world_bounds()[0][2], abs=1e-9)


def test_a_part_dragged_back_to_an_earlier_plate_gets_that_plates_coordinates(
    placed: Callable[[str, float, float], Body],
) -> None:
    project = Project(plates=(Plate(), Plate(bodies=(placed("a", -STEP + 70.0, 20.0),))))
    out = settle(project, {"a"}, BED)
    assert out.plate_index("a") == 0
    assert _centre(out, "a") == pytest.approx((70.0, 20.0), abs=1e-6)


def test_a_part_in_the_next_row_moves_by_the_row_offset(
    placed: Callable[[str, float, float], Body],
) -> None:
    project = Project(plates=(Plate(bodies=(placed("a", 40.0, -STEP + 30.0),)), Plate(), Plate()))
    out = settle(project, {"a"}, BED)
    assert out.plate_index("a") == 2
    assert _centre(out, "a") == pytest.approx((40.0, 30.0), abs=1e-6)


def test_a_part_between_plates_stays_where_it_is(
    placed: Callable[[str, float, float], Body],
) -> None:
    project = Project(plates=(Plate(bodies=(placed("a", 190.0, 90.0),)), Plate()))
    assert settle(project, {"a"}, BED) is project


def test_a_part_off_every_plate_stays_where_it_is(
    placed: Callable[[str, float, float], Body],
) -> None:
    project = Project(plates=(Plate(bodies=(placed("a", 900.0, 90.0),)), Plate()))
    assert settle(project, {"a"}, BED) is project


def test_only_the_named_bodies_move(placed: Callable[[str, float, float], Body]) -> None:
    project = Project(
        plates=(
            Plate(bodies=(placed("a", STEP + 50.0, 60.0), placed("b", STEP + 50.0, 100.0))),
            Plate(),
        )
    )
    out = settle(project, {"a"}, BED)
    assert out.plate_index("a") == 1
    assert out.plate_index("b") == 0
    assert out.plates[0].body("b") is project.plates[0].body("b")
    assert settle(project, set(), BED) is project
    assert settle(project, {"nope"}, BED) is project


def test_onto_moves_only_to_that_plate(placed: Callable[[str, float, float], Body]) -> None:
    project = Project(
        plates=(
            Plate(bodies=(placed("a", STEP + 50.0, 60.0), placed("b", 40.0, -STEP + 60.0))),
            Plate(),
            Plate(),
        )
    )
    out = settle(project, {"a", "b"}, BED, onto=2)
    assert out.plate_index("a") == 0
    assert out.plate_index("b") == 2
    both = settle(project, {"a", "b"}, BED)
    assert (both.plate_index("a"), both.plate_index("b")) == (1, 2)


def test_one_plate_gives_the_same_object_back(
    placed: Callable[[str, float, float], Body],
) -> None:
    project = Project(plates=(Plate(bodies=(placed("a", STEP + 50.0, 60.0),)),))
    assert settle(project, {"a"}, BED) is project


def test_the_active_plate_stays_the_same(placed: Callable[[str, float, float], Body]) -> None:
    project = Project(plates=(Plate(bodies=(placed("a", STEP + 50.0, 60.0),)), Plate()), active=0)
    assert settle(project, {"a"}, BED).active == 0
    project = project.with_active(1)
    assert settle(project, {"a"}, BED).active == 1


def test_settle_twice_changes_nothing_more(placed: Callable[[str, float, float], Body]) -> None:
    project = Project(
        plates=(
            Plate(bodies=(placed("a", STEP + 50.0, 60.0), placed("b", 40.0, -STEP + 60.0))),
            Plate(),
            Plate(),
        )
    )
    once = settle(project, {"a", "b"}, BED)
    assert settle(once, {"a", "b"}, BED) is once


# The box mesh is never changed, so sharing it between examples is safe.
@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    x=st.floats(-500.0, 900.0),
    y=st.floats(-500.0, 500.0),
    count=st.integers(1, 9),
    origin=st.integers(0, 8),
)
def test_settle_keeps_the_world_position_and_the_ids(
    x: float, y: float, count: int, origin: int, box_mesh: TriMesh
) -> None:
    origin = origin % count
    body = set_position(body_from_mesh("a", "a", box_mesh), x, y, 0.0)
    plates = [Plate() for _ in range(count)]
    plates[origin] = Plate(bodies=(body,))
    project = Project(plates=tuple(plates))
    out = settle(project, {"a"}, BED)
    layout = PlateLayout(BED, count)
    new = out.plate_index("a")
    left, front = layout.offset(new, origin)
    cx, cy = footprint_centre(out.body("a"))
    assert (cx + left, cy + front) == pytest.approx(footprint_centre(body), abs=1e-6)
    assert [b.id for b in out.bodies] == ["a"]
