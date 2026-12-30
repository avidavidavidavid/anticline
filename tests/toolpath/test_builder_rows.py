"""Tests for ``ToolpathBuilder.rows``: how many rows the toolpath has so far."""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from anticline.toolpath.ir import Feature, ToolpathBuilder


def test_a_new_builder_has_no_rows() -> None:
    builder = ToolpathBuilder()
    assert builder.rows == 0
    assert len(builder.build()) == 0


def test_rows_count_travels_and_extrusions() -> None:
    builder = ToolpathBuilder()
    builder.travel_to([[0.0, 0.0, 1.0], [5.0, 0.0, 1.0], [5.0, 0.0, 0.2]], feed=100.0)
    assert builder.rows == 3
    builder.extrude(
        [[5.0, 0.0, 0.2], [10.0, 0.0, 0.2]],
        width=0.4,
        height=0.2,
        feed=50.0,
        feature=Feature.OUTER_WALL,
    )
    assert builder.rows == len(builder.build())


def test_an_automatic_travel_to_the_first_point_is_counted_too() -> None:
    builder = ToolpathBuilder()
    builder.travel_to([[0.0, 0.0, 0.2]], feed=100.0)
    before = builder.rows
    builder.extrude(
        [[20.0, 0.0, 0.2], [30.0, 0.0, 0.2]],
        width=0.4,
        height=0.2,
        feed=50.0,
        feature=Feature.OUTER_WALL,
    )
    assert builder.rows - before >= 2
    assert builder.rows == len(builder.build())


def test_an_empty_travel_adds_nothing() -> None:
    builder = ToolpathBuilder()
    builder.travel_to([[0.0, 0.0, 0.2]], feed=100.0)
    builder.travel_to([], feed=100.0)
    assert builder.rows == 1


def test_building_does_not_reset_the_count() -> None:
    builder = ToolpathBuilder()
    builder.travel_to([[0.0, 0.0, 0.2], [1.0, 0.0, 0.2]], feed=100.0)
    builder.build()
    assert builder.rows == 2
    builder.travel_to([[2.0, 0.0, 0.2]], feed=100.0)
    assert builder.rows == 3 == len(builder.build())


@settings(max_examples=60, deadline=None)
@given(
    st.lists(
        st.one_of(
            st.tuples(st.just("travel"), st.integers(1, 6)),
            st.tuples(st.just("extrude"), st.integers(2, 6)),
        ),
        max_size=10,
    )
)
def test_rows_always_equal_the_length_of_what_is_built(
    steps: list[tuple[str, int]],
) -> None:
    builder = ToolpathBuilder()
    x = 0.0
    for kind, n in steps:
        points = [[x + k, 0.0, 0.2] for k in range(n)]
        x += n
        if kind == "travel":
            builder.travel_to(points, feed=100.0)
        else:
            builder.extrude(points, width=0.4, height=0.2, feed=50.0, feature=Feature.INNER_WALL)
        assert builder.rows == len(builder.build())
