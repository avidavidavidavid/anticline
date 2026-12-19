"""Smooth joins and rounded ends of Preview bead strips (owner, 2026-12-06)."""

from __future__ import annotations

import numpy as np

from anticline.toolpath.ir import Feature, Toolpath, ToolpathBuilder
from anticline.ui.viewport import (
    CAP_SEGMENTS,
    bead_caps,
    bead_mesh,
    segment_continues,
    segment_sizes,
    toolpath_segments,
)


def _path() -> Toolpath:
    """An L-shaped extrusion (2 segments), a travel, then a straight line (1 segment)."""
    b = ToolpathBuilder()
    b.extrude(
        [[0, 0, 0.2], [10, 0, 0.2], [10, 10, 0.2]], width=0.4, height=0.2, feed=50,
        feature=Feature.OUTER_WALL, layer=0,
    )  # fmt: skip
    b.extrude(
        [[20, 0, 0.2], [30, 0, 0.2]], width=0.4, height=0.2, feed=50,
        feature=Feature.SPARSE_INFILL, layer=0,
    )  # fmt: skip
    return b.build()


def test_segment_continues_marks_joints_only() -> None:
    assert segment_continues(_path()).tolist() == [False, True, False]


def test_joined_segments_share_their_corner() -> None:
    """At the L's corner the first segment's end corners are the second's start corners."""
    path = _path()
    positions, colors = toolpath_segments(path)
    widths, heights = segment_sizes(path)
    vertices, _c, _f = bead_mesh(
        positions, colors, widths, heights, continues=segment_continues(path)
    )
    first_end = vertices[4:8]
    second_start = vertices[8:12]
    np.testing.assert_allclose(first_end, second_start, atol=1e-5)
    # The mitred corner keeps the strip's width: it sits sqrt(2) half-widths out.
    half = 0.85 * 0.4 / 2.0
    corner = np.array([10.0, 0.0])
    distances = np.linalg.norm(first_end[:, :2] - corner, axis=1)
    np.testing.assert_allclose(distances, half * np.sqrt(2.0), rtol=1e-4)


def test_caps_at_each_run_end_in_segment_order() -> None:
    """Two runs give four caps: start and end of each, keyed by segment."""
    path = _path()
    positions, colors = toolpath_segments(path)
    widths, heights = segment_sizes(path)
    vertices, cap_colors, faces, keys = bead_caps(
        positions, colors, widths, heights, segment_continues(path)
    )
    assert keys.tolist() == [0, 1, 2, 2]
    assert len(faces) == 4 * 3 * CAP_SEGMENTS
    assert len(vertices) == 4 * (2 * CAP_SEGMENTS + 3)
    assert len(cap_colors) == len(vertices)
    assert faces.max() < len(vertices)
    # Every rim point of the first cap is half the drawn width from the run's start.
    rim = vertices[1 : CAP_SEGMENTS + 2, :2]
    np.testing.assert_allclose(np.linalg.norm(rim - [0.0, 0.0], axis=1), 0.85 * 0.2, rtol=1e-4)
    # The start cap bulges backwards (x <= 0), the end of the L's run upwards (y >= 10).
    assert (rim[:, 0] <= 1e-6).all()


def test_no_segments_no_caps() -> None:
    empty = np.zeros((0, 3), np.float32)
    result = bead_caps(
        empty, np.zeros((0, 4), np.float32), np.zeros((0, 2), np.float32),
        np.zeros((0, 2), np.float32), np.zeros(0, bool),
    )  # fmt: skip
    assert all(len(a) == 0 for a in result)
