"""Tests for ``anticline.toolpath.ir``: bead area, Toolpath validation, the builder, volumes."""

from __future__ import annotations

import dataclasses
import math

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from numpy.typing import ArrayLike, NDArray

from anticline.toolpath.ir import Feature, Toolpath, ToolpathBuilder, bead_area

LOSS = 1.0 - math.pi / 4.0


def _valid_fields(n: int = 3) -> dict[str, NDArray[np.generic]]:
    """Valid constructor arrays for an n-row Toolpath."""
    return {
        "pos": np.zeros((n, 3), dtype=np.float64),
        "tool_axis": np.zeros((n, 3), dtype=np.float32),
        "width": np.zeros(n, dtype=np.float32),
        "height": np.zeros(n, dtype=np.float32),
        "feed": np.zeros(n, dtype=np.float32),
        "feature": np.zeros(n, dtype=np.uint8),
        "tool_id": np.zeros(n, dtype=np.uint8),
        "region_id": np.zeros(n, dtype=np.int32),
        "layer": np.zeros(n, dtype=np.float32),
    }


# --- bead_area ------------------------------------------------------------------------


def test_bead_area_known_value() -> None:
    """bead_area(0.42, 0.2) matches the stadium formula."""
    assert float(bead_area(0.42, 0.2)) == pytest.approx(0.2 * (0.42 - 0.2 * LOSS), abs=1e-12)


def test_bead_area_broadcasts() -> None:
    """Width (3,) against a scalar height gives a (3,) result."""
    out = bead_area([0.4, 0.42, 0.5], 0.2)
    assert out.shape == (3,)
    assert out.dtype == np.float64
    assert out[1] == pytest.approx(0.2 * (0.42 - 0.2 * LOSS), abs=1e-12)
    grid = bead_area(np.array([[0.4], [0.5]]), np.array([0.1, 0.2, 0.3]))
    assert grid.shape == (2, 3)


def test_bead_area_clipped_at_zero() -> None:
    """A bead much taller than wide has area 0, never negative."""
    assert float(bead_area(0.1, 5.0)) == 0.0


@given(
    h=st.floats(min_value=0.05, max_value=1.0),
    extra=st.floats(min_value=0.0, max_value=2.0),
)
def test_bead_area_bounds(h: float, extra: float) -> None:
    """For w >= h > 0, h*h*pi/4 <= area <= w*h."""
    w = h + extra
    area = float(bead_area(w, h))
    assert area <= w * h + 1e-12
    assert area >= h * h * math.pi / 4.0 - 1e-12


# --- Toolpath validation --------------------------------------------------------------


def test_toolpath_valid_construction_is_read_only() -> None:
    """Arrays are read-only after construction and len() is the row count."""
    tp = Toolpath(**_valid_fields(4))  # type: ignore[arg-type]
    assert len(tp) == 4
    for f in dataclasses.fields(tp):
        assert not getattr(tp, f.name).flags.writeable


@pytest.mark.parametrize(
    ("name", "bad"),
    [
        ("pos", np.zeros((3, 3), dtype=np.float32)),
        ("tool_axis", np.zeros((3, 3), dtype=np.float64)),
        ("width", np.zeros(3, dtype=np.float64)),
        ("height", np.zeros(3, dtype=np.int32)),
        ("feed", np.zeros(3, dtype=np.float64)),
        ("feature", np.zeros(3, dtype=np.int64)),
        ("tool_id", np.zeros(3, dtype=np.int32)),
        ("region_id", np.zeros(3, dtype=np.int64)),
        ("layer", np.zeros(3, dtype=np.float64)),
    ],
)
def test_toolpath_wrong_dtype_names_field(name: str, bad: NDArray[np.generic]) -> None:
    """A wrong dtype raises ValueError naming the field."""
    fields = _valid_fields()
    fields[name] = bad
    with pytest.raises(ValueError, match=name):
        Toolpath(**fields)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("name", "bad"),
    [
        ("tool_axis", np.zeros((3, 2), dtype=np.float32)),
        ("width", np.zeros(2, dtype=np.float32)),
        ("height", np.zeros((3, 1), dtype=np.float32)),
        ("feed", np.zeros(4, dtype=np.float32)),
        ("feature", np.zeros(2, dtype=np.uint8)),
        ("tool_id", np.zeros(4, dtype=np.uint8)),
        ("region_id", np.zeros(0, dtype=np.int32)),
        ("layer", np.zeros(2, dtype=np.float32)),
    ],
)
def test_toolpath_wrong_shape_names_field(name: str, bad: NDArray[np.generic]) -> None:
    """A wrong shape raises ValueError naming the field."""
    fields = _valid_fields()
    fields[name] = bad
    with pytest.raises(ValueError, match=name):
        Toolpath(**fields)  # type: ignore[arg-type]


def test_toolpath_pos_wrong_shape() -> None:
    """A pos with the wrong number of columns raises naming pos."""
    fields = _valid_fields()
    fields["pos"] = np.zeros((3, 2), dtype=np.float64)
    with pytest.raises(ValueError, match="pos"):
        Toolpath(**fields)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad", [np.nan, np.inf, -np.inf])
def test_toolpath_non_finite_pos(bad: float) -> None:
    """A non-finite position raises ValueError naming pos."""
    fields = _valid_fields()
    fields["pos"][1, 2] = bad
    with pytest.raises(ValueError, match="pos"):
        Toolpath(**fields)  # type: ignore[arg-type]


def test_toolpath_empty() -> None:
    """Toolpath.empty() has no rows, no volumes and zero deposited volume."""
    tp = Toolpath.empty()
    assert len(tp) == 0
    assert tp.segment_volumes().shape == (0,)
    assert tp.deposited_volume() == 0.0


# --- ToolpathBuilder ------------------------------------------------------------------


def _line(b: ToolpathBuilder, a: list[float], c: list[float], **kw: float | Feature) -> None:
    """Extrude a straight 0.42 x 0.2 line from a to c."""
    args: dict[str, float | Feature] = {
        "width": 0.42,
        "height": 0.2,
        "feed": 50.0,
        "feature": Feature.OUTER_WALL,
    }
    args.update(kw)
    b.extrude([a, c], **args)  # type: ignore[arg-type]


def test_builder_docstring_example() -> None:
    """The docstring example gives 2 rows and volume 0.7542."""
    b = ToolpathBuilder()
    b.extrude(
        [[0, 0, 0.2], [10, 0, 0.2]],
        width=0.42,
        height=0.2,
        feed=50,
        feature=Feature.OUTER_WALL,
        layer=0,
    )
    path = b.build()
    assert len(path) == 2
    assert round(path.deposited_volume(), 4) == 0.7542


def test_builder_row_zero_is_travel() -> None:
    """Row 0 is TRAVEL even when the first call is an extrusion."""
    b = ToolpathBuilder()
    _line(b, [0, 0, 0], [5, 0, 0])
    path = b.build()
    assert path.feature[0] == Feature.TRAVEL
    assert path.feature[1] == Feature.OUTER_WALL


def test_builder_inserts_travel_with_extrusion_feed() -> None:
    """A gap before an extrusion adds a travel row at the extrusion feed by default."""
    b = ToolpathBuilder()
    _line(b, [0, 0, 0], [5, 0, 0], feed=40.0)
    _line(b, [20, 0, 0], [25, 0, 0], feed=40.0)
    path = b.build()
    assert len(path) == 4
    assert path.feature.tolist() == [0, 1, 0, 1]
    assert path.feed[2] == pytest.approx(40.0)
    np.testing.assert_allclose(path.pos[2], [20, 0, 0], atol=1e-9)


def test_builder_inserts_travel_with_travel_feed() -> None:
    """travel_feed overrides the feed of the inserted travel only."""
    b = ToolpathBuilder()
    _line(b, [0, 0, 0], [5, 0, 0], feed=40.0)
    _line(b, [20, 0, 0], [25, 0, 0], feed=40.0, travel_feed=150.0)
    path = b.build()
    assert path.feed[2] == pytest.approx(150.0)
    assert path.feed[3] == pytest.approx(40.0)


def test_builder_no_travel_when_already_there() -> None:
    """Starting within SAME_POINT_MM of the position adds no travel row."""
    b = ToolpathBuilder()
    _line(b, [0, 0, 0], [5, 0, 0])
    _line(b, [5 + ToolpathBuilder.SAME_POINT_MM / 2, 0, 0], [10, 0, 0])
    path = b.build()
    assert len(path) == 3
    assert path.feature.tolist() == [0, 1, 1]


def test_builder_travel_just_beyond_tolerance() -> None:
    """Starting clearly farther than SAME_POINT_MM does add a travel row."""
    b = ToolpathBuilder()
    _line(b, [0, 0, 0], [5, 0, 0])
    _line(b, [5 + 1e-3, 0, 0], [10, 0, 0])
    assert len(b.build()) == 4


def test_builder_travel_end_vertex_carries_start_size() -> None:
    """The travel's end vertex has the extrusion's starting width and height."""
    b = ToolpathBuilder()
    b.extrude(
        [[0, 0, 0], [5, 0, 0]],
        width=[0.5, 0.4],
        height=[0.3, 0.2],
        feed=30,
        feature=Feature.INNER_WALL,
    )
    path = b.build()
    assert path.width[0] == pytest.approx(0.5)
    assert path.height[0] == pytest.approx(0.3)
    assert path.width[1] == pytest.approx(0.4)
    assert path.height[1] == pytest.approx(0.2)


def test_extrude_rejects_travel_feature() -> None:
    """extrude with Feature.TRAVEL raises ValueError."""
    b = ToolpathBuilder()
    with pytest.raises(ValueError, match="travel"):
        b.extrude([[0, 0, 0], [1, 0, 0]], width=0.4, height=0.2, feed=10, feature=Feature.TRAVEL)


@pytest.mark.parametrize("pts", [[[0, 0, 0]], np.zeros((0, 3))])
def test_extrude_rejects_too_few_points(pts: ArrayLike) -> None:
    """extrude with fewer than 2 points raises ValueError."""
    b = ToolpathBuilder()
    with pytest.raises(ValueError, match="2 points"):
        b.extrude(pts, width=0.4, height=0.2, feed=10, feature=Feature.OUTER_WALL)


def test_travel_to_multi_leg() -> None:
    """travel_to with several points makes one TRAVEL row per point, with its feed."""
    b = ToolpathBuilder()
    b.travel_to([[0, 0, 0], [0, 0, 1], [5, 0, 1], [5, 0, 0]], feed=120.0)
    path = b.build()
    assert len(path) == 4
    assert set(path.feature.tolist()) == {0}
    assert np.all(path.feed == np.float32(120.0))
    assert np.all(path.width == 0)
    assert np.all(path.height == 0)
    assert path.deposited_volume() == 0.0
    np.testing.assert_allclose(path.pos[3], [5, 0, 0])


def test_extrude_after_travel_at_same_point_adds_no_row() -> None:
    """Extruding from where a travel ended adds no extra travel and sets the start size."""
    b = ToolpathBuilder()
    b.travel_to([[0, 0, 0]], feed=100.0)
    _line(b, [0, 0, 0], [5, 0, 0])
    path = b.build()
    assert len(path) == 2
    assert path.width[0] == pytest.approx(0.42)
    assert path.height[0] == pytest.approx(0.2)


def test_builder_per_vertex_arrays_accepted() -> None:
    """Per-vertex width and height arrays are stored per vertex."""
    b = ToolpathBuilder()
    b.extrude(
        [[0, 0, 0], [1, 0, 0], [2, 0, 0]],
        width=np.array([0.4, 0.45, 0.5]),
        height=np.array([0.2, 0.15, 0.1]),
        feed=20,
        feature=Feature.SOLID_INFILL,
    )
    path = b.build()
    np.testing.assert_allclose(path.width, [0.4, 0.45, 0.5], atol=1e-6)
    np.testing.assert_allclose(path.height, [0.2, 0.15, 0.1], atol=1e-6)


def test_builder_position_tracks_and_copies() -> None:
    """position is None at first, the last point later, and a copy."""
    b = ToolpathBuilder()
    before = b.position
    assert before is None
    _line(b, [0, 0, 0], [5, 1, 2])
    pos = b.position
    assert pos is not None
    np.testing.assert_allclose(pos, [5, 1, 2])
    pos[:] = 99.0
    again = b.position
    assert again is not None
    np.testing.assert_allclose(again, [5, 1, 2])
    b.travel_to([[7, 7, 7]], feed=100.0)
    last = b.position
    assert last is not None
    np.testing.assert_allclose(last, [7, 7, 7])


def test_builder_does_not_alias_input_points() -> None:
    """Mutating the caller's points after extrude does not change the path."""
    pts = np.array([[0.0, 0, 0], [1.0, 0, 0]])
    b = ToolpathBuilder()
    b.extrude(pts, width=0.4, height=0.2, feed=10, feature=Feature.OUTER_WALL)
    pts[:] = 50.0
    np.testing.assert_allclose(b.build().pos[1], [1, 0, 0])


def test_builder_tool_axis_is_z() -> None:
    """tool_axis is (0, 0, 1) on every row."""
    b = ToolpathBuilder()
    _line(b, [0, 0, 0], [5, 0, 0])
    _line(b, [9, 9, 1], [9, 5, 1])
    path = b.build()
    assert np.all(path.tool_axis == np.array([0, 0, 1], dtype=np.float32))


def test_builder_tool_and_region_defaults() -> None:
    """tool_id is 0 everywhere; region_id defaults to 0 and is stored when given."""
    b = ToolpathBuilder()
    _line(b, [0, 0, 0], [5, 0, 0])
    _line(b, [9, 0, 0], [12, 0, 0], region_id=3)
    path = b.build()
    assert np.all(path.tool_id == 0)
    assert path.region_id[1] == 0
    assert path.region_id[3] == 3


def test_builder_layer_labels() -> None:
    """Layer labels are stored per row; NaN when none is given."""
    b = ToolpathBuilder()
    _line(b, [0, 0, 0], [5, 0, 0], layer=2.5)
    _line(b, [9, 0, 0], [12, 0, 0])
    path = b.build()
    assert path.layer[1] == pytest.approx(2.5)
    assert np.isnan(path.layer[3])


def test_builder_empty_build() -> None:
    """A builder with nothing added builds an empty toolpath."""
    assert len(ToolpathBuilder().build()) == 0


def test_builder_rejects_non_finite_points() -> None:
    """Non-finite points are rejected with ValueError."""
    b = ToolpathBuilder()
    with pytest.raises(ValueError, match="finite"):
        b.travel_to([[0, 0, np.nan]], feed=10.0)


# --- Volumes --------------------------------------------------------------------------


def test_segment_volumes_zero_for_travel() -> None:
    """Travel moves deposit nothing, even between rows that carry a bead size."""
    b = ToolpathBuilder()
    _line(b, [0, 0, 0], [5, 0, 0])
    _line(b, [20, 0, 0], [25, 0, 0])
    vols = b.build().segment_volumes()
    assert vols.shape == (3,)
    assert vols[1] == 0.0
    assert vols[0] > 0.0
    assert vols[2] > 0.0


def test_segment_volumes_use_3d_length() -> None:
    """A sloped segment uses its 3D length."""
    b = ToolpathBuilder()
    _line(b, [0, 0, 0], [3, 0, 4])
    area = float(bead_area(np.float32(0.42), np.float32(0.2)))
    assert b.build().deposited_volume() == pytest.approx(5.0 * area, abs=1e-6)
    assert b.build().segment_lengths()[0] == pytest.approx(5.0, abs=1e-9)


def test_segment_volumes_trapezoid_rule() -> None:
    """Varying width and height integrate by the trapezoid rule."""
    pts = np.array([[0.0, 0, 0], [2, 0, 0], [2, 4, 0]])
    w = np.array([0.4, 0.5, 0.6], dtype=np.float32)
    h = np.array([0.2, 0.25, 0.1], dtype=np.float32)
    b = ToolpathBuilder()
    b.extrude(pts, width=w, height=h, feed=30, feature=Feature.SOLID_INFILL)
    path = b.build()
    a = [
        float(bead_area(float(wi), float(hi)))
        for wi, hi in zip(w.astype(np.float64), h.astype(np.float64), strict=True)
    ]
    expected = 2.0 * (a[0] + a[1]) / 2.0 + 4.0 * (a[1] + a[2]) / 2.0
    assert path.deposited_volume() == pytest.approx(expected, abs=1e-5)
    vols = path.segment_volumes()
    assert vols[0] == pytest.approx(2.0 * (a[0] + a[1]) / 2.0, abs=1e-5)
    assert vols[1] == pytest.approx(4.0 * (a[1] + a[2]) / 2.0, abs=1e-5)


_coord = st.floats(min_value=-100.0, max_value=100.0)


@given(
    pts=st.lists(st.tuples(_coord, _coord, _coord), min_size=2, max_size=12),
    w=st.floats(min_value=0.3, max_value=0.8),
    h=st.floats(min_value=0.05, max_value=0.3),
)
def test_constant_bead_volume_is_area_times_length(
    pts: list[tuple[float, float, float]], w: float, h: float
) -> None:
    """With constant w and h, deposited volume is bead_area times total length."""
    arr = np.array(pts, dtype=np.float64)
    b = ToolpathBuilder()
    b.extrude(arr, width=w, height=h, feed=30, feature=Feature.OUTER_WALL)
    path = b.build()
    area = float(bead_area(np.float64(np.float32(w)), np.float64(np.float32(h))))
    total = float(np.linalg.norm(np.diff(arr, axis=0), axis=1).sum())
    assert path.deposited_volume() == pytest.approx(area * total, rel=1e-6, abs=1e-6)


# --- concat ---------------------------------------------------------------------------


def _small(x0: float, layer: float) -> Toolpath:
    """A two-row extrusion path starting at x0."""
    b = ToolpathBuilder()
    _line(b, [x0, 0, 0], [x0 + 1, 0, 0], layer=layer)
    return b.build()


def test_concat_adds_lengths_and_keeps_order() -> None:
    """concat sums row counts and keeps the part order."""
    a, b, c = _small(0, 0), _small(10, 1), _small(20, 2)
    joined = Toolpath.concat([a, b, c])
    assert len(joined) == len(a) + len(b) + len(c)
    assert joined.pos[:, 0].tolist() == [0, 1, 10, 11, 20, 21]
    assert joined.layer[[0, 2, 4]].tolist() == [0.0, 1.0, 2.0]
    assert joined.deposited_volume() == pytest.approx(
        a.deposited_volume() + b.deposited_volume() + c.deposited_volume(), abs=1e-6
    )
    assert not joined.pos.flags.writeable


def test_concat_empty_list() -> None:
    """concat of no parts is an empty toolpath."""
    assert len(Toolpath.concat([])) == 0


def test_resized_continuation_keeps_the_earlier_end_size() -> None:
    """Two extrusions meeting with different bead sizes: the first keeps its volume."""
    b = ToolpathBuilder()
    b.extrude(
        [[0, 0, 0.2], [10, 0, 0.2]], width=0.42, height=0.2, feed=50, feature=Feature.OUTER_WALL
    )
    b.extrude(
        [[10, 0, 0.2], [10, 10, 0.2]], width=0.6, height=0.2, feed=50, feature=Feature.INNER_WALL
    )
    path = b.build()
    volumes = path.segment_volumes()
    assert volumes[0] == pytest.approx(10 * float(bead_area(0.42, 0.2)), rel=1e-6)
    assert volumes[1] == 0.0  # the zero-length row that carries the new size
    assert volumes[2] == pytest.approx(10 * float(bead_area(0.6, 0.2)), rel=1e-6)


def test_same_size_continuation_adds_no_row() -> None:
    """Continuing with the same bead size needs no extra row."""
    b = ToolpathBuilder()
    b.extrude(
        [[0, 0, 0.2], [10, 0, 0.2]], width=0.42, height=0.2, feed=50, feature=Feature.OUTER_WALL
    )
    b.extrude(
        [[10, 0, 0.2], [10, 10, 0.2]], width=0.42, height=0.2, feed=50, feature=Feature.OUTER_WALL
    )
    assert len(b.build()) == 3
