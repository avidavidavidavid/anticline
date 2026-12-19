"""Tests for ``viewport.layer_stops``: where each run of one layer label ends (pure, no GPU)."""

from __future__ import annotations

import math

import numpy as np
from hypothesis import given
from hypothesis import strategies as st

from anticline.toolpath.ir import Feature, Toolpath, ToolpathBuilder
from anticline.ui.viewport import layer_stops, toolpath_segments


def _build(items: list[tuple[str, float]]) -> Toolpath:
    """One item per move group: ("e", label) is a 2-segment extrusion, ("t", label) a travel."""
    b = ToolpathBuilder()
    for i, (kind, label) in enumerate(items):
        x = 20.0 * i  # far apart, so every group starts with its own travel
        if kind == "e":
            b.extrude(
                [[x, 0, 0.2], [x + 5, 0, 0.2], [x + 10, 0, 0.2]],
                width=0.42,
                height=0.2,
                feed=50,
                feature=Feature.OUTER_WALL,
                layer=label,
            )
        else:
            b.travel_to([[x, 0, 0.2]], feed=100, layer=label)
    return b.build()


def test_empty_toolpath_has_no_stops() -> None:
    stops = layer_stops(ToolpathBuilder().build())
    assert stops.dtype == np.int64
    assert len(stops) == 0


def test_travel_only_has_no_stops() -> None:
    assert len(layer_stops(_build([("t", 0.0), ("t", 1.0)]))) == 0


def test_single_layer_has_one_stop_at_the_segment_count() -> None:
    tp = _build([("e", 3.0), ("e", 3.0)])
    assert layer_stops(tp).tolist() == [4]


def test_two_layers_stop_at_each_run_end() -> None:
    tp = _build([("e", 0.0), ("e", 0.0), ("e", 1.0)])
    stops = layer_stops(tp)
    assert stops.tolist() == [4, 6]
    assert stops[-1] == len(toolpath_segments(tp)[0]) // 2


def test_travel_moves_do_not_count_or_split_runs() -> None:
    tp = _build([("e", 0.0), ("t", 5.0), ("e", 0.0)])
    assert layer_stops(tp).tolist() == [4]


def test_a_label_that_returns_is_a_new_run() -> None:
    tp = _build([("e", 0.0), ("e", 1.0), ("e", 0.0)])
    assert layer_stops(tp).tolist() == [2, 4, 6]


def test_nan_labels_form_runs() -> None:
    nan = math.nan
    tp = _build([("e", nan), ("e", nan), ("e", 1.0), ("e", nan)])
    assert layer_stops(tp).tolist() == [4, 6, 8]


@given(
    st.lists(
        st.tuples(st.sampled_from("et"), st.sampled_from([0.0, 1.0, 2.0, math.nan])),
        max_size=12,
    )
)
def test_stops_ascend_and_end_at_the_segment_count(items: list[tuple[str, float]]) -> None:
    tp = _build(items)
    stops = layer_stops(tp)
    segments = int(tp.extruding.sum()) if len(tp) else 0
    assert segments == len(toolpath_segments(tp)[0]) // 2
    if segments == 0:
        assert len(stops) == 0
        return
    assert np.all(np.diff(stops) > 0)
    assert stops[0] >= 1
    assert stops[-1] == segments
