"""Tests for the Preview's pure bead-mesh and keep-out helpers (no GPU)."""

from __future__ import annotations

import msgspec
import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from numpy.typing import NDArray

from anticline.machine.configfile import builtin_machine_configs
from anticline.toolpath.ir import Feature, ToolpathBuilder
from anticline.ui.viewport import (
    KEEPOUT_BED_MM,
    bead_mesh,
    keepout_rectangles,
    segment_sizes,
    toolpath_segments,
)


def _f32(rows: list[list[float]]) -> NDArray[np.float32]:
    return np.array(rows, dtype=np.float32)


def _mesh(
    pos: list[list[float]],
    widths: list[list[float]],
    heights: list[list[float]],
    width_share: float = 0.85,
    height_share: float = 0.85,
) -> tuple[NDArray[np.float32], NDArray[np.float32], NDArray[np.int32]]:
    colors = np.tile(np.array([[1.0, 0.0, 0.0, 1.0]], np.float32), (len(pos), 1))
    return bead_mesh(
        _f32(pos),
        colors,
        _f32(widths),
        _f32(heights),
        width_share=width_share,
        height_share=height_share,
    )


class TestSegmentSizes:
    def test_empty(self) -> None:
        w, h = segment_sizes(ToolpathBuilder().build())
        assert w.shape == (0, 2)
        assert h.shape == (0, 2)

    def test_travel_only_is_empty(self) -> None:
        b = ToolpathBuilder()
        b.travel_to([[1.0, 2.0, 0.2]], feed=100)
        w, _ = segment_sizes(b.build())
        assert w.shape == (0, 2)

    def test_start_and_end_per_segment_in_drawing_order(self) -> None:
        b = ToolpathBuilder()
        b.extrude(
            [[0, 0, 0.2], [10, 0, 0.2], [20, 0, 0.2]],
            width=[0.4, 0.5, 0.6],
            height=[0.2, 0.25, 0.3],
            feed=50,
            feature=Feature.OUTER_WALL,
        )
        b.extrude(
            [[50, 50, 0.2], [60, 50, 0.2]],
            width=0.7,
            height=0.1,
            feed=50,
            feature=Feature.OUTER_WALL,
        )
        tp = b.build()
        w, h = segment_sizes(tp)
        positions, _ = toolpath_segments(tp)
        assert w.shape == h.shape == (len(positions) // 2, 2) == (3, 2)
        np.testing.assert_allclose(w, [[0.4, 0.5], [0.5, 0.6], [0.7, 0.7]], atol=1e-6)
        np.testing.assert_allclose(h, [[0.2, 0.25], [0.25, 0.3], [0.1, 0.1]], atol=1e-6)
        assert w.dtype == h.dtype == np.float32


class TestBeadMesh:
    def test_empty_input_gives_empty_arrays(self) -> None:
        v, c, f = bead_mesh(
            np.zeros((0, 3), np.float32),
            np.zeros((0, 4), np.float32),
            np.zeros((0, 2), np.float32),
            np.zeros((0, 2), np.float32),
        )
        assert v.shape == (0, 3)
        assert c.shape == (0, 4)
        assert f.shape == (0, 3)

    def test_counts_dtypes_and_face_ownership(self) -> None:
        pos: list[list[float]] = [
            [0, 0, 1],
            [10, 0, 1],
            [10, 5, 2],
            [0, 5, 2],
            [3, 3, 3],
            [4, 4, 3],
        ]
        v, c, f = _mesh(pos, [[0.4, 0.4]] * 3, [[0.2, 0.2]] * 3)
        assert v.shape == (24, 3)
        assert v.dtype == np.float32
        assert c.shape == (24, 4)
        assert c.dtype == np.float32
        assert f.shape == (18, 3)
        assert f.dtype == np.int32
        for i in range(3):
            owned = f[6 * i : 6 * i + 6]
            assert owned.min() >= 8 * i
            assert owned.max() <= 8 * i + 7

    def test_top_and_bottom_corners(self) -> None:
        # Segment along +X at y=2, z=1. Top corners at +-share*w/2 in Y, bottom share*h below.
        v, _, _ = _mesh(
            [[0, 2, 1], [10, 2, 1]],
            [[0.4, 0.6]],
            [[0.2, 0.3]],
            width_share=0.5,
            height_share=0.8,
        )
        start, end = v[:4], v[4:]
        # Start: half = 0.5 * 0.4 / 2 = 0.1; end: 0.5 * 0.6 / 2 = 0.15.
        assert sorted(start[:2, 1]) == pytest.approx([1.9, 2.1], abs=1e-6)
        assert sorted(end[:2, 1]) == pytest.approx([1.85, 2.15], abs=1e-6)
        np.testing.assert_allclose(start[:2, 2], 1.0, atol=1e-6)
        np.testing.assert_allclose(end[:2, 2], 1.0, atol=1e-6)
        np.testing.assert_allclose(start[2:, 2], 1.0 - 0.8 * 0.2, atol=1e-6)
        np.testing.assert_allclose(end[2:, 2], 1.0 - 0.8 * 0.3, atol=1e-6)
        np.testing.assert_allclose(start[:, 0], 0.0, atol=1e-6)
        np.testing.assert_allclose(end[:, 0], 10.0, atol=1e-6)

    def test_corners_are_horizontally_perpendicular_for_diagonal(self) -> None:
        v, _, _ = _mesh([[0, 0, 0], [3, 4, 0]], [[1.0, 1.0]], [[0.2, 0.2]])
        across = v[1, :2].astype(np.float64) - v[0, :2]
        along = np.array([3.0, 4.0]) / 5.0
        assert float(np.dot(across, along)) == pytest.approx(0.0, abs=1e-6)
        # Default share: full drawn width is share * 1.0.
        assert float(np.hypot(*across)) > 0.0

    def test_vertical_move_has_a_fallback_direction(self) -> None:
        v, _, f = _mesh([[5, 5, 0], [5, 5, 1]], [[0.4, 0.4]], [[0.2, 0.2]], width_share=1.0)
        assert np.all(np.isfinite(v))
        top = v[[0, 1]]
        assert float(np.hypot(*(top[0, :2] - top[1, :2]))) == pytest.approx(0.4, abs=1e-6)
        assert f.shape == (6, 3)

    def test_colours_repeat_per_end(self) -> None:
        colors = np.array([[1, 0, 0, 1], [0, 0, 1, 1]], np.float32)
        _, c, _ = bead_mesh(
            _f32([[0, 0, 0], [10, 0, 0]]), colors, _f32([[0.4, 0.4]]), _f32([[0.2, 0.2]])
        )
        np.testing.assert_array_equal(c[:4], np.tile(colors[0], (4, 1)))
        np.testing.assert_array_equal(c[4:], np.tile(colors[1], (4, 1)))

    @given(
        data=st.lists(
            st.tuples(
                st.lists(st.floats(0.0, 250.0), min_size=6, max_size=6),
                st.lists(st.floats(0.1, 1.2), min_size=2, max_size=2),
                st.lists(st.floats(0.05, 0.4), min_size=2, max_size=2),
            ),
            min_size=1,
            max_size=8,
        ),
        w_share=st.floats(0.3, 1.0),
        h_share=st.floats(0.3, 1.0),
    )
    def test_property_sizes_and_indices(
        self,
        data: list[tuple[list[float], list[float], list[float]]],
        w_share: float,
        h_share: float,
    ) -> None:
        k = len(data)
        pos = _f32([r for p, _, _ in data for r in (p[:3], p[3:])])
        widths = _f32([w for _, w, _ in data])
        heights = _f32([h for _, _, h in data])
        colors = np.zeros((2 * k, 4), np.float32)
        v, c, f = bead_mesh(pos, colors, widths, heights, width_share=w_share, height_share=h_share)
        assert v.shape == (8 * k, 3)
        assert c.shape == (8 * k, 4)
        assert f.shape == (6 * k, 3)
        assert f.min() >= 0
        assert f.max() < len(v)
        assert np.all(np.isfinite(v))
        verts = v.reshape(k, 2, 4, 3).astype(np.float64)
        for end in (0, 1):
            top = verts[:, end, :2]
            bottom = verts[:, end, 2:]
            drawn_w = np.linalg.norm(top[:, 0] - top[:, 1], axis=1)
            np.testing.assert_allclose(drawn_w, w_share * widths[:, end], atol=2e-3)
            drop = top[:, :, 2] - bottom[:, :, 2]
            np.testing.assert_allclose(
                drop, (h_share * heights[:, end])[:, None].repeat(2, axis=1), atol=2e-3
            )
        for i in range(k):
            assert f[6 * i : 6 * i + 6].min() >= 8 * i
            assert f[6 * i : 6 * i + 6].max() <= 8 * i + 7


class TestKeepoutRectangles:
    def test_a1_mini_has_none(self) -> None:
        assert keepout_rectangles(builtin_machine_configs()["bambu_a1_mini"]) == []

    def test_p1s_has_bed_exclude_area_and_load_line(self) -> None:
        rects = keepout_rectangles(builtin_machine_configs()["bambu_p1s"])
        by_name = {r[0]: r[1:] for r in rects}
        assert set(by_name) == {"bed_exclude_area", "load_line"}
        assert by_name["bed_exclude_area"] == pytest.approx((0.0, 0.0, 18.0, 28.0))
        assert by_name["load_line"] == pytest.approx((17.5, 0.0, 240.5, 12.0))

    def test_boxes_starting_above_the_bed_are_left_out(self) -> None:
        machine = builtin_machine_configs()["bambu_p1s"]
        high = msgspec.structs.replace(
            machine.keepouts[0],
            name="gantry",
            min_mm=(0.0, 0.0, KEEPOUT_BED_MM + 0.5),
            max_mm=(10.0, 10.0, 100.0),
        )
        edge = msgspec.structs.replace(
            machine.keepouts[0],
            name="edge",
            min_mm=(0.0, 0.0, KEEPOUT_BED_MM),
            max_mm=(10.0, 10.0, 100.0),
        )
        patched = msgspec.structs.replace(machine, keepouts=(high, edge))
        assert [r[0] for r in keepout_rectangles(patched)] == ["edge"]
