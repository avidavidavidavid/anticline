"""Benchmark: a 40 mm cylinder sliced through two joined, generated curved anchors.

Context:
    Slicing through generated anchors of 20,000 triangles each used to take minutes,
    mostly laying out the blend layers (all edge pairs), lifting every infill line on
    its own, and cutting every curved layer from the whole part (2026-12-26). This times
    the whole ``slice_plate`` call on that case. Plain ``pytest`` runs it once, untimed.
    To time it and apply the 20% regression rule::

        uv run pytest <this file> --benchmark-enable --benchmark-autosave
        uv run pytest <this file> --benchmark-enable --benchmark-compare
            --benchmark-compare-fail=mean:20%
"""

from __future__ import annotations

import dataclasses
import math

import numpy as np
import pytest
from pytest_benchmark.fixture import BenchmarkFixture

from anticline.io.step_mesh import TriMesh
from anticline.model.body import AnchorMode, Body, body_from_mesh
from anticline.model.primitives import Shape, default_spec, surface_body
from anticline.model.project import Plate
from anticline.slicing.planner import SliceResult, SliceSettings, slice_plate
from anticline.toolpath.ir import Feature

SLOPE_LIMIT_DEG = 11.5
CENTRE = (90.0, 90.0)
DIAMETER_MM = 40.0
HEIGHT_MM = 24.0
ANCHOR_SIZE_MM = 50.0
ANCHORS_APART_MM = 12.0
FIRST_ANCHOR_Z_MM = 6.0


def _cylinder(sides: int = 96) -> Body:
    """A closed vertical cylinder of ``DIAMETER_MM`` and ``HEIGHT_MM`` centred on CENTRE."""
    angles = np.linspace(0.0, 2.0 * math.pi, sides, endpoint=False)
    ring = DIAMETER_MM / 2.0 * np.column_stack([np.cos(angles), np.sin(angles)]) + np.array(CENTRE)
    bottom = np.column_stack([ring, np.zeros(sides)])
    top = np.column_stack([ring, np.full(sides, HEIGHT_MM)])
    vertices = np.concatenate([bottom, top, [[*CENTRE, 0.0]], [[*CENTRE, HEIGHT_MM]]])
    low_centre, high_centre = 2 * sides, 2 * sides + 1
    faces: list[tuple[int, int, int]] = []
    for i in range(sides):
        j = (i + 1) % sides
        faces += [(i, j, sides + j), (i, sides + j, sides + i)]  # wall, outward
        faces.append((low_centre, j, i))  # bottom, facing down
        faces.append((high_centre, sides + i, sides + j))  # top, facing up
    mesh = TriMesh(vertices.astype(np.float64), np.array(faces, dtype=np.int32))
    return body_from_mesh("cylinder", "cylinder", mesh)


def _anchor(name: str, shape: Shape, z: float, mode: AnchorMode) -> Body:
    """A generated 50 x 50 mm anchor at its default mesh size, centred on the part at ``z``."""
    spec = default_spec(shape, ANCHOR_SIZE_MM, ANCHOR_SIZE_MM, SLOPE_LIMIT_DEG)
    body = surface_body(spec, name, name)
    moved = body.with_transform(body.transform.translated((*CENTRE, z)))
    return dataclasses.replace(moved, anchor_mode=mode)


def _slice_through_two_anchors() -> SliceResult:
    plate = Plate(
        bodies=(
            _cylinder(),
            _anchor("lower", Shape.WAVE, FIRST_ANCHOR_Z_MM, AnchorMode.NEXT_ANCHOR),
            _anchor(
                "upper", Shape.DOME, FIRST_ANCHOR_Z_MM + ANCHORS_APART_MM, AnchorMode.BLEND_TO_FLAT
            ),
        )
    )
    return slice_plate(plate, SliceSettings(), slope_limit_deg=SLOPE_LIMIT_DEG)


@pytest.mark.slow
def test_bench_slice_cylinder_through_two_joined_anchors(benchmark: BenchmarkFixture) -> None:
    result = benchmark.pedantic(  # type: ignore[no-untyped-call]
        _slice_through_two_anchors, rounds=1, iterations=1
    )
    path = result.toolpath
    rows = np.flatnonzero(path.feature != Feature.TRAVEL)
    labels, z = path.layer[rows], path.pos[rows, 2]
    curved = [v for v in np.unique(labels) if np.ptp(z[labels == v]) > 0.05]
    assert len(curved) >= 10, "the layers between the anchors should be curved"
    assert float(z.max()) == pytest.approx(HEIGHT_MM, abs=0.05)
