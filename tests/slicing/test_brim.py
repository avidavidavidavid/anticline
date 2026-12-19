"""Brim (owner, 2026-12-12, after OrcaSlicer): loops, ears, avoidance, planner."""

from __future__ import annotations

import numpy as np

from anticline.model.project import Plate
from anticline.slicing.brim import brim_lines
from anticline.slicing.geometry import Region
from anticline.slicing.planner import SliceSettings, slice_plate
from anticline.toolpath.ir import Feature
from anticline.ui.startup import load_dev_models


def _box(x0: float, y0: float, x1: float, y1: float) -> Region:
    return Region.from_polygons([np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], float)])


def test_loops_go_outermost_first_and_keep_the_gap() -> None:
    part = _box(0, 0, 10, 10)
    lines = brim_lines(part, part.offset(0.1), width_mm=2.0, gap_mm=0.1, line_mm=0.5)
    assert len(lines) == 4
    extents = [float(line.points[:, 0].max()) for line in lines]
    assert extents == sorted(extents, reverse=True)
    points = np.concatenate([line.points for line in lines])
    assert not part.offset(0.1 - 1e-6).contains(points).any()


def test_brim_never_enters_another_part_or_its_gap() -> None:
    a, b = _box(0, 0, 10, 10), _box(12, 0, 22, 10)  # 2 mm apart: brims would overlap b
    avoid = Region(a.cross_section + b.cross_section).offset(0.1)
    lines = brim_lines(a, avoid, width_mm=5.0, gap_mm=0.1, line_mm=0.5)
    points = np.concatenate([line.points for line in lines])
    assert not avoid.offset(-1e-6).contains(points).any()
    assert any(not line.closed for line in lines)  # loops were cut around b


def test_ears_stay_near_the_corners() -> None:
    part = _box(0, 0, 20, 20)
    lines = brim_lines(part, part.offset(0.1), width_mm=4.0, gap_mm=0.1, line_mm=0.5, ears=True)
    points = np.concatenate([line.points for line in lines])
    corners = np.array([[0, 0], [20, 0], [20, 20], [0, 20]], float)
    nearest = np.linalg.norm(points[:, None] - corners[None], axis=-1).min(axis=1)
    assert nearest.max() <= 4.0 + 1e-6
    # The middle of each side has no brim.
    assert not (np.linalg.norm(points - [10.0, -1.0], axis=1) < 1.0).any()


def test_brim_is_clipped_to_the_bed() -> None:
    part = _box(1, 1, 11, 11)
    bed = _box(0.5, 0.5, 100, 100)
    lines = brim_lines(part, part.offset(0.1), width_mm=5.0, gap_mm=0.1, line_mm=0.5, bed=bed)
    points = np.concatenate([line.points for line in lines])
    assert bed.offset(1e-6).contains(points).all()


def test_planner_prints_the_brim_first_on_the_first_layer_only() -> None:
    cube = load_dev_models()[0][0]
    result = slice_plate(Plate(bodies=(cube,)), SliceSettings(brim_type="outer"))
    feature = result.toolpath.feature
    brim = np.flatnonzero(feature == Feature.BRIM)
    assert len(brim)
    first_move = int(np.flatnonzero(result.toolpath.extruding)[0])
    assert feature[first_move + 1] == Feature.BRIM  # the feature of the move ending there
    assert np.unique(result.toolpath.layer[brim]).size == 1
    assert not (
        slice_plate(Plate(bodies=(cube,)), SliceSettings()).toolpath.feature == Feature.BRIM
    ).any()


def test_ears_are_concentric_rings_around_each_corner() -> None:
    """Owner (2026-12-12): ears are circles centred on the corner, not a cut brim."""
    part = _box(0, 0, 20, 20)
    lines = brim_lines(part, part.offset(0.1), width_mm=2.0, gap_mm=0.1, line_mm=0.5, ears=True)
    corners = np.array([[0, 0], [20, 0], [20, 20], [0, 20]], float)
    radii = 0.1 + (np.arange(4) + 0.5) * 0.5
    for line in lines:
        d = np.linalg.norm(line.points[:, None] - corners[None], axis=-1).min(axis=1)
        # Every point of a ring piece is (near) one radius from one corner.
        assert np.abs(d[:, None] - radii[None]).min(axis=1).max() < 0.05
