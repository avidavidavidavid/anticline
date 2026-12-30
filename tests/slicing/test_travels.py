"""Tests for ``anticline.slicing.travels.clear_other_parts``: travels over higher parts.

Small toolpaths are built with ``ToolpathBuilder``: every "job" is one planned layer of one
part (a square of extrusions at one height), and a lifted travel is three moves (up, across,
down) ending the job it belongs to, as the planner makes them.
"""

from __future__ import annotations

import dataclasses
import math

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.slicing.travels import clear_other_parts
from anticline.toolpath.ir import Feature, Toolpath, ToolpathBuilder

F64 = NDArray[np.float64]
HOP = 0.4
FEED = 100.0


class Scene:
    """A toolpath in the making: jobs of parts, in print order."""

    def __init__(self) -> None:
        self.builder = ToolpathBuilder()
        self.ends: list[int] = []
        self.parts: list[int] = []
        self.lifted: list[tuple[int, int, int]] = []
        """(row ending the "up" move, row ending the "across" move, job) of each lift."""

    def job(self, part: int) -> None:
        """Close the job that was being built."""
        self.ends.append(self.builder.rows)
        self.parts.append(part)

    def go(self, x: float, y: float, z: float) -> None:
        self.builder.travel_to([[x, y, z]], feed=FEED)

    def square(self, x0: float, y0: float, size: float, z: float, label: float = 0.0) -> None:
        """Extrude a closed square from (x0, y0, z), which the nozzle is at already."""
        points = [
            [x0, y0, z],
            [x0 + size, y0, z],
            [x0 + size, y0 + size, z],
            [x0, y0 + size, z],
            [x0, y0, z],
        ]
        self.builder.extrude(
            points,
            width=0.42,
            height=0.2,
            feed=50.0,
            feature=Feature.OUTER_WALL,
            layer=label,
            region_id=3,
        )

    def line(self, x0: float, x1: float, y: float, z: float) -> None:
        self.builder.extrude(
            [[x0, y, z], [x1, y, z]],
            width=0.45,
            height=0.2,
            feed=60.0,
            feature=Feature.SPARSE_INFILL,
            layer=1.0,
        )

    def lift(
        self, x: float, y: float, to_x: float, to_y: float, z: float, to_z: float, hop: float = HOP
    ) -> None:
        """A lifted travel from (x, y, z), where the nozzle is, to (to_x, to_y, to_z)."""
        top = max(z, to_z) + hop
        up = self.builder.rows
        self.builder.travel_to([[x, y, top], [to_x, to_y, top], [to_x, to_y, to_z]], feed=FEED)
        self.lifted.append((up, up + 1, len(self.parts)))

    def build(self) -> Toolpath:
        return self.builder.build()


def call(
    scene: Scene, tp: Toolpath | None = None, *, hop: float = HOP, limit: float | None = None
) -> Toolpath:
    return clear_other_parts(
        tp if tp is not None else scene.build(),
        scene.ends,
        scene.parts,
        hop_mm=hop,
        slope_limit_deg=limit,
    )


def over_a_box(hop: float = HOP, *, y: float = 0.0, flat: bool = False) -> Scene:
    """Part 1 stands 5 mm high at x 20..30, y 0..10. Part 0 then travels along y over it."""
    s = Scene()
    s.go(20.0, 0.0, 5.0)
    s.square(20.0, 0.0, 10.0, 5.0)
    s.job(1)
    s.go(0.0, y, 0.2)
    s.line(0.0, 5.0, y, 0.2)
    if not flat:
        s.lift(5.0, y, 45.0, y, 0.2, 0.2, hop)
    s.line(45.0, 50.0, y, 0.2)
    s.job(0)
    return s


def same_apart_from_z(before: Toolpath, after: Toolpath) -> None:
    assert len(after) == len(before)
    assert after.pos[:, :2] == pytest.approx(before.pos[:, :2], abs=0.0)
    for name in (
        "width",
        "height",
        "feed",
        "feature",
        "layer",
        "region_id",
        "tool_id",
        "tool_axis",
    ):
        assert np.array_equal(getattr(after, name), getattr(before, name), equal_nan=True), name


# ------------------------------------------------------------------------- same object back
def test_an_empty_toolpath_comes_back_as_it_is() -> None:
    empty = ToolpathBuilder().build()
    assert clear_other_parts(empty, [], [], hop_mm=HOP, slope_limit_deg=None) is empty
    assert clear_other_parts(empty, [0], [0, 1], hop_mm=HOP, slope_limit_deg=10.0) is empty


def test_one_part_comes_back_as_it_is() -> None:
    s = Scene()
    s.go(20.0, 0.0, 5.0)
    s.square(20.0, 0.0, 10.0, 5.0)
    s.lift(20.0, 0.0, 45.0, 0.0, 5.0, 0.2)
    s.line(45.0, 50.0, 0.0, 0.2)
    s.job(0)
    s.line(0.0, 3.0, 0.0, 9.0)
    s.job(0)
    tp = s.build()
    assert call(s, tp) is tp


def test_a_toolpath_without_travels_comes_back_as_it_is() -> None:
    s = Scene()
    s.go(20.0, 0.0, 5.0)
    s.square(20.0, 0.0, 10.0, 5.0)
    s.job(1)
    s.go(0.0, 0.0, 0.2)
    s.square(0.0, 0.0, 5.0, 0.2)
    s.job(0)
    tp = s.build()
    assert call(s, tp) is tp


# ------------------------------------------------------------------------------ the lift
def test_a_lifted_travel_over_a_higher_part_goes_over_it() -> None:
    s = over_a_box()
    before = s.build()
    after = call(s, before)
    (up, across, _job) = s.lifted[0]
    assert after is not before
    assert after.pos[up, 2] == pytest.approx(5.0 + HOP, abs=1e-9)
    assert after.pos[across, 2] == pytest.approx(5.0 + HOP, abs=1e-9)
    assert before.pos[up, 2] == pytest.approx(0.2 + HOP)  # it was low


def test_only_the_two_ends_of_the_level_part_move() -> None:
    s = over_a_box()
    before = s.build()
    after = call(s, before)
    (up, across, _job) = s.lifted[0]
    changed = np.flatnonzero(after.pos[:, 2] != before.pos[:, 2])
    assert changed.tolist() == [up, across]
    assert after.pos[across + 1, 2] == pytest.approx(0.2)  # the way down still ends on the part
    assert after.pos[up - 1, 2] == pytest.approx(0.2)  # and the way up starts on it


def test_xy_end_extrusions_labels_widths_and_feeds_do_not_change() -> None:
    s = over_a_box()
    before = s.build()
    after = call(s, before)
    same_apart_from_z(before, after)
    assert after.pos[-1] == pytest.approx(before.pos[-1], abs=0.0)  # the end of the travel
    extruding = before.extruding
    assert after.pos[1:][extruding] == pytest.approx(before.pos[1:][extruding], abs=0.0)


def test_the_input_toolpath_is_not_changed() -> None:
    s = over_a_box()
    before = s.build()
    copy = before.pos.copy()
    call(s, before)
    assert np.array_equal(before.pos, copy)


def test_a_travel_across_a_higher_part_that_does_not_reach_it_is_left_alone() -> None:
    s = over_a_box(y=40.0)  # far beside the box, and no slope: the box is still too high
    before = s.build()
    # With no limit the head's shape is unknown, so it clears everything on the plate.
    assert call(s, before, limit=None) is not before
    # With a limit, 40 mm away the box's height is no problem any more.
    assert call(s, before, limit=10.0) is before


def test_the_travel_goes_over_the_highest_of_several_parts() -> None:
    s = Scene()
    s.go(20.0, 0.0, 5.0)
    s.square(20.0, 0.0, 10.0, 5.0)
    s.job(1)
    s.go(32.0, 0.0, 8.0)
    s.square(32.0, 0.0, 10.0, 8.0)
    s.job(2)
    s.go(0.0, 0.0, 0.2)
    s.line(0.0, 5.0, 0.0, 0.2)
    s.lift(5.0, 0.0, 60.0, 0.0, 0.2, 0.2)
    s.line(60.0, 65.0, 0.0, 0.2)
    s.job(0)
    after = call(s)
    (up, across, _job) = s.lifted[0]
    assert after.pos[up, 2] == pytest.approx(8.0 + HOP)
    assert after.pos[across, 2] == pytest.approx(8.0 + HOP)


# ----------------------------------------------------------------------------- print order
def test_a_part_that_gets_higher_only_later_does_not_lift_earlier_travels() -> None:
    s = Scene()
    s.go(0.0, 0.0, 0.2)
    s.line(0.0, 5.0, 0.0, 0.2)
    s.lift(5.0, 0.0, 45.0, 0.0, 0.2, 0.2)
    s.line(45.0, 50.0, 0.0, 0.2)
    s.job(0)
    s.go(20.0, 0.0, 5.0)
    s.square(20.0, 0.0, 10.0, 5.0)
    s.job(1)
    tp = s.build()
    assert call(s, tp) is tp


def test_it_is_the_height_reached_by_that_job_that_counts() -> None:
    """Part 1 is 3 mm high in the first job and 9 mm in the third. A travel of the second job
    has to clear 3 mm, not 9."""
    s = Scene()
    s.go(20.0, 0.0, 3.0)
    s.square(20.0, 0.0, 10.0, 3.0)
    s.job(1)
    s.go(0.0, 0.0, 0.2)
    s.line(0.0, 5.0, 0.0, 0.2)
    s.lift(5.0, 0.0, 45.0, 0.0, 0.2, 0.2)
    s.line(45.0, 50.0, 0.0, 0.2)
    s.job(0)
    s.go(20.0, 0.0, 9.0)
    s.square(20.0, 0.0, 10.0, 9.0)
    s.job(1)
    after = call(s)
    (up, across, _job) = s.lifted[0]
    assert after.pos[up, 2] == pytest.approx(3.0 + HOP)
    assert after.pos[across, 2] == pytest.approx(3.0 + HOP)


def test_a_travel_that_is_high_enough_is_not_changed() -> None:
    s = over_a_box()
    tp = s.build()
    high = call(s, tp)  # now every travel clears the box
    assert call(s, high) is high
    same = call(s, high)
    assert np.array_equal(same.pos, high.pos)


def test_a_travel_that_was_planned_higher_than_needed_stays_where_it_is() -> None:
    s = Scene()
    s.go(20.0, 0.0, 5.0)
    s.square(20.0, 0.0, 10.0, 5.0)
    s.job(1)
    s.go(0.0, 0.0, 0.2)
    s.line(0.0, 5.0, 0.0, 0.2)
    s.lift(5.0, 0.0, 45.0, 0.0, 0.2, 0.2, hop=9.0)
    s.line(45.0, 50.0, 0.0, 0.2)
    s.job(0)
    tp = s.build()
    assert call(s, tp, hop=HOP) is tp
    assert tp.pos[s.lifted[0][0], 2] == pytest.approx(9.2)


def test_a_travel_exactly_at_the_needed_height_is_not_changed() -> None:
    s = Scene()
    s.go(20.0, 0.0, 5.0)
    s.square(20.0, 0.0, 10.0, 5.0)
    s.job(1)
    s.go(0.0, 0.0, 5.0 + HOP)
    s.lift(0.0, 0.0, 45.0, 0.0, 5.0 + HOP - HOP, 5.0 + HOP - HOP)
    s.job(0)
    tp = s.build()
    assert call(s, tp) is tp or np.allclose(call(s, tp).pos, tp.pos, atol=1e-9)


# ------------------------------------------------------------------------------ the slope
def tan_deg(deg: float) -> float:
    return math.tan(math.radians(deg))


@pytest.mark.parametrize("distance", [1.0, 4.0, 10.0])
@pytest.mark.parametrize("limit", [5.0, 10.0, 30.0])
def test_the_need_falls_by_tan_of_the_limit_per_mm_from_the_box(
    distance: float, limit: float
) -> None:
    s = over_a_box(y=-distance)
    after = call(s, limit=limit)
    (up, across, _job) = s.lifted[0]
    expected = max(0.2 + HOP, 5.0 - tan_deg(limit) * distance + HOP)
    assert after.pos[up, 2] == pytest.approx(expected, abs=1e-9)
    assert after.pos[across, 2] == pytest.approx(expected, abs=1e-9)


def test_without_a_limit_the_distance_does_not_help() -> None:
    near = call(over_a_box(y=-1.0))
    far_scene = over_a_box(y=-30.0)
    far = call(far_scene)
    assert near.pos[far_scene.lifted[0][0], 2] == pytest.approx(5.0 + HOP)
    assert far.pos[far_scene.lifted[0][0], 2] == pytest.approx(5.0 + HOP)


def test_the_distance_is_to_the_box_of_the_part_not_to_its_nearest_point() -> None:
    """The box is around everything the part prints. Beside its corner the distance is the
    straight distance to the corner."""
    s = over_a_box(y=-3.0)
    # The path along y = -3 from x = 5 to 45 passes x 20..30 straight below the box: 3 mm.
    after = call(s, limit=10.0)
    assert after.pos[s.lifted[0][0], 2] == pytest.approx(5.0 - tan_deg(10.0) * 3.0 + HOP)


def test_a_smaller_limit_asks_for_a_higher_travel() -> None:
    low = call(over_a_box(y=-4.0), limit=5.0)
    high = call(over_a_box(y=-4.0), limit=25.0)
    row = over_a_box(y=-4.0).lifted[0][0]
    assert low.pos[row, 2] > high.pos[row, 2]


def test_a_limit_of_zero_is_the_same_as_none() -> None:
    a = call(over_a_box(y=-4.0), limit=0.0)
    b = call(over_a_box(y=-4.0), limit=None)
    assert np.allclose(a.pos, b.pos, atol=1e-12)


# --------------------------------------------------------------------------- its own part
def test_its_own_part_never_lifts_a_travel() -> None:
    s = Scene()
    s.go(20.0, 0.0, 8.0)
    s.square(20.0, 0.0, 10.0, 8.0)
    s.job(0)
    s.go(0.0, 5.0, 0.2)
    s.line(0.0, 5.0, 5.0, 0.2)
    s.lift(5.0, 5.0, 45.0, 5.0, 0.2, 0.2)
    s.line(45.0, 50.0, 5.0, 0.2)
    s.job(0)
    s.go(100.0, 100.0, 0.2)  # a second, low part, only so that there are two
    s.line(100.0, 105.0, 100.0, 0.2)
    s.job(1)
    tp = s.build()
    assert call(s, tp) is tp


def test_another_parts_height_lifts_it_but_the_own_one_does_not_add_to_it() -> None:
    s = Scene()
    s.go(20.0, 0.0, 8.0)
    s.square(20.0, 0.0, 10.0, 8.0)
    s.job(0)  # its own part, 8 mm high
    s.go(40.0, 0.0, 5.0)
    s.square(40.0, 0.0, 10.0, 5.0)
    s.job(1)  # another one, 5 mm
    s.go(0.0, 5.0, 0.2)
    s.line(0.0, 5.0, 5.0, 0.2)
    s.lift(5.0, 5.0, 60.0, 5.0, 0.2, 0.2)
    s.line(60.0, 65.0, 5.0, 0.2)
    s.job(0)
    after = call(s)
    assert after.pos[s.lifted[0][0], 2] == pytest.approx(5.0 + HOP)  # not 8


# ------------------------------------------------------------------------------- hop of 0
def test_a_hop_of_zero_still_clears_the_other_part() -> None:
    s = over_a_box(hop=0.0)
    before = s.build()
    (up, across, _job) = s.lifted[0]
    assert before.pos[up, 2] == pytest.approx(0.2)
    assert before.pos[up - 1, 2] == pytest.approx(before.pos[up, 2])  # the "up" has no length
    after = call(s, before, hop=0.0)
    assert after.pos[up, 2] == pytest.approx(5.0)
    assert after.pos[across, 2] == pytest.approx(5.0)
    same_apart_from_z(before, after)


def test_a_hop_of_zero_beside_a_part_with_a_limit() -> None:
    s = over_a_box(hop=0.0, y=-4.0)
    after = call(s, hop=0.0, limit=10.0)
    assert after.pos[s.lifted[0][0], 2] == pytest.approx(5.0 - tan_deg(10.0) * 4.0, abs=1e-9)


# ------------------------------------------------------------------------ short travels
def test_a_travel_without_a_lift_stays_as_it_is() -> None:
    """A plain level travel across the box, with no "up" move before it."""
    s = Scene()
    s.go(20.0, 0.0, 5.0)
    s.square(20.0, 0.0, 10.0, 5.0)
    s.job(1)
    s.go(0.0, 0.0, 0.2)
    s.line(0.0, 5.0, 0.0, 0.2)
    s.builder.travel_to([[45.0, 0.0, 0.2]], feed=FEED)
    s.line(45.0, 50.0, 0.0, 0.2)
    s.job(0)
    plain = s.build()
    assert call(s, plain) is plain


def test_a_slanting_travel_is_not_a_lift() -> None:
    s = Scene()
    s.go(20.0, 0.0, 5.0)
    s.square(20.0, 0.0, 10.0, 5.0)
    s.job(1)
    s.go(0.0, 0.0, 0.2)
    s.line(0.0, 5.0, 0.0, 0.2)
    s.builder.travel_to([[5.0, 0.0, 0.6], [45.0, 0.0, 0.8], [45.0, 0.0, 0.2]], feed=FEED)
    s.line(45.0, 50.0, 0.0, 0.2)
    s.job(0)
    tp = s.build()
    assert call(s, tp) is tp


def test_a_travel_that_only_goes_up_or_down_is_not_a_lift() -> None:
    s = Scene()
    s.go(20.0, 0.0, 5.0)
    s.square(20.0, 0.0, 10.0, 5.0)
    s.job(1)
    s.go(25.0, 5.0, 0.2)
    s.builder.travel_to([[25.0, 5.0, 0.6], [25.0, 5.0, 0.2]], feed=FEED)
    s.job(0)
    tp = s.build()
    assert call(s, tp) is tp


# ------------------------------------------------------------------------ several lifts
def test_every_lifted_travel_is_handled_by_itself() -> None:
    s = Scene()
    s.go(20.0, 0.0, 5.0)
    s.square(20.0, 0.0, 10.0, 5.0)
    s.job(1)
    s.go(0.0, 0.0, 0.2)
    s.line(0.0, 5.0, 0.0, 0.2)
    s.lift(5.0, 0.0, 45.0, 0.0, 0.2, 0.2)  # over the box
    s.line(45.0, 50.0, 0.0, 0.2)
    s.lift(50.0, 0.0, 50.0, 40.0, 0.2, 0.2)  # beside it, far
    s.line(50.0, 55.0, 40.0, 0.2)
    s.job(0)
    after = call(s, limit=10.0)
    first, second = s.lifted
    assert after.pos[first[0], 2] == pytest.approx(5.0 + HOP)
    # 20 mm from the box at its nearest, where the head has a free cone of that size:
    assert after.pos[second[0], 2] == pytest.approx(5.0 - tan_deg(10.0) * 20.0 + HOP)


def test_two_parts_stand_in_the_way_at_different_places_along_the_travel() -> None:
    s = Scene()
    s.go(20.0, 0.0, 5.0)
    s.square(20.0, 0.0, 6.0, 5.0)
    s.job(1)
    s.go(50.0, 0.0, 9.0)
    s.square(50.0, 0.0, 6.0, 9.0)
    s.job(2)
    s.go(0.0, 0.0, 0.2)
    s.line(0.0, 5.0, 0.0, 0.2)
    s.lift(5.0, 0.0, 80.0, 0.0, 0.2, 0.2)
    s.line(80.0, 85.0, 0.0, 0.2)
    s.job(0)
    after = call(s, limit=10.0)
    assert after.pos[s.lifted[0][0], 2] == pytest.approx(9.0 + HOP)


# ---------------------------------------------------------------------- the property test
@st.composite
def random_scenes(draw: st.DrawFn) -> tuple[Scene, list[tuple[int, float, float, float, float]]]:
    """Jobs of up to three parts at random places and heights, lifted travels between them.

    Returns:
        The scene and, for every job, (part, x0, y0, size, z).
    """
    count = draw(st.integers(2, 8))
    jobs = [
        (
            draw(st.integers(0, 2)),
            draw(st.floats(0.0, 100.0)),
            draw(st.floats(0.0, 100.0)),
            draw(st.floats(3.0, 30.0)),
            draw(st.floats(0.2, 15.0)),
        )
        for _ in range(count)
    ]
    s = Scene()
    part, x0, y0, size, z = jobs[0]
    s.go(x0, y0, z)
    for i, (part, x0, y0, size, z) in enumerate(jobs):
        s.square(x0, y0, size, z)
        if i + 1 < len(jobs):
            _part, nx, ny, _size, nz = jobs[i + 1]
            if (nx, ny) != (x0, y0):
                s.lift(x0, y0, nx, ny, z, nz)
            else:
                s.go(nx, ny, nz)
        s.job(part)
    return s, jobs


@settings(max_examples=120, deadline=None)
@given(random_scenes(), st.one_of(st.none(), st.floats(0.5, 40.0)))
def test_after_the_call_every_lifted_travel_clears_every_other_part(
    scene_and_jobs: tuple[Scene, list[tuple[int, float, float, float, float]]],
    limit: float | None,
) -> None:
    s, jobs = scene_and_jobs
    before = s.build()
    after = call(s, before, limit=limit)
    slope = 0.0 if limit is None else tan_deg(limit)
    tolerance = slope * 0.5 + 1e-6

    # Boxes of the parts (everything they print) and heights reached so far.
    boxes: dict[int, tuple[float, float, float, float]] = {}
    for part, x0, y0, size, _z in jobs:
        lo_x, lo_y, hi_x, hi_y = boxes.get(part, (math.inf, math.inf, -math.inf, -math.inf))
        boxes[part] = (min(lo_x, x0), min(lo_y, y0), max(hi_x, x0 + size), max(hi_y, y0 + size))

    for up, across, job in s.lifted:
        own = jobs[job][0] if job < len(jobs) else -1
        a, b = after.pos[up], after.pos[across]
        assert a[2] == b[2]  # both ends of the level move are raised together
        length = float(np.linalg.norm(b[:2] - a[:2]))
        for share in np.linspace(0.0, 1.0, max(int(length / 0.1), 1) + 1):
            point = a[:2] + share * (b[:2] - a[:2])
            for part, (lo_x, lo_y, hi_x, hi_y) in boxes.items():
                if part == own:
                    continue
                reached = max(
                    (jobs[k][4] for k in range(job + 1) if jobs[k][0] == part), default=-math.inf
                )
                dx = max(lo_x - point[0], point[0] - hi_x, 0.0)
                dy = max(lo_y - point[1], point[1] - hi_y, 0.0)
                need = reached - slope * math.hypot(dx, dy) + HOP
                assert a[2] >= need - tolerance

    assert (after.pos[:, 2] >= before.pos[:, 2] - 1e-12).all()  # never lower
    assert np.array_equal(after.pos[:, :2], before.pos[:, :2])
    for name in ("width", "feed", "feature", "layer", "region_id"):
        assert np.array_equal(getattr(after, name), getattr(before, name), equal_nan=True)
    again = call(s, after, limit=limit)
    assert np.array_equal(again.pos, after.pos)


@settings(max_examples=60, deadline=None)
@given(random_scenes())
def test_a_smaller_limit_never_gives_a_lower_travel(
    scene_and_jobs: tuple[Scene, list[tuple[int, float, float, float, float]]],
) -> None:
    s, _jobs = scene_and_jobs
    steep = call(s, limit=40.0)
    gentle = call(s, limit=5.0)
    none = call(s, limit=None)
    assert (gentle.pos[:, 2] >= steep.pos[:, 2] - 1e-9).all()
    assert (none.pos[:, 2] >= gentle.pos[:, 2] - 1e-9).all()


def test_the_result_is_a_toolpath_with_the_same_fields() -> None:
    s = over_a_box()
    after = call(s)
    assert dataclasses.fields(after) == dataclasses.fields(s.build())
    assert after.pos.shape == s.build().pos.shape
