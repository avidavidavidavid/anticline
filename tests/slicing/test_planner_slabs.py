"""Slicing through curved anchors from slabs of the part gives the same toolpath (2026-12-26).

Context:
    Curved layers are cut from a slab of the part (``planner._sources``) instead of
    the whole solid, and a stack is sized once when the walls are upright. Both are
    speed-ups that must not change a single number of the result, so each test slices
    the same plate twice, with the speed-up and with it switched off, and compares
    every array of the toolpaths exactly.
"""

from __future__ import annotations

import dataclasses
import math

import numpy as np
import pytest

from anticline.io.step_mesh import TriMesh
from anticline.model.body import AnchorMode, Body, body_from_mesh
from anticline.model.primitives import Shape, default_spec, surface_body
from anticline.model.project import Plate
from anticline.slicing import planner
from anticline.slicing.blend import CURVED_REFINE_MM
from anticline.slicing.geometry import Region, Solid
from anticline.slicing.planner import (
    SLAB_LAYERS,
    SLAB_MARGIN_MM,
    SLAB_MIN_TRIANGLES,
    SliceResult,
    SliceSettings,
    slice_plate,
)
from anticline.toolpath.ir import Feature, Toolpath

CENTRE = (90.0, 90.0)
SLOPE_LIMIT_DEG = 11.5


def _tube(
    radius: float, height: float, hole: float | None = None, sides: int = 48, name: str = "tube"
) -> Body:
    """A vertical cylinder (with a coaxial hole if ``hole`` is given), centred on CENTRE."""
    angles = np.linspace(0.0, 2.0 * math.pi, sides, endpoint=False)
    ring = np.column_stack([np.cos(angles), np.sin(angles)])
    rings = [radius * ring]
    if hole is not None:
        rings.append(hole * ring)
    vertices = np.concatenate(
        [
            np.column_stack([r + np.array(CENTRE), np.full(sides, z)])
            for z in (0.0, height)
            for r in rings
        ]
    )
    n = len(rings)

    def v(level: int, which: int, i: int) -> int:
        return (level * n + which) * sides + i % sides

    faces: list[tuple[int, int, int]] = []
    for i in range(sides):
        # Outer wall, outward normals (counter-clockwise seen from outside).
        faces += [
            (v(0, 0, i), v(0, 0, i + 1), v(1, 0, i + 1)),
            (v(0, 0, i), v(1, 0, i + 1), v(1, 0, i)),
        ]
        if hole is None:
            continue
        # Hole wall, normals pointing into the hole (towards the axis).
        faces += [
            (v(0, 1, i), v(1, 1, i + 1), v(0, 1, i + 1)),
            (v(0, 1, i), v(1, 1, i), v(1, 1, i + 1)),
        ]
        # Bottom and top rings between the outer and the hole circle.
        faces += [
            (v(0, 0, i), v(0, 1, i + 1), v(0, 0, i + 1)),
            (v(0, 0, i), v(0, 1, i), v(0, 1, i + 1)),
        ]
        faces += [
            (v(1, 0, i), v(1, 0, i + 1), v(1, 1, i + 1)),
            (v(1, 0, i), v(1, 1, i + 1), v(1, 1, i)),
        ]
    if hole is None:
        # A fan to a centre vertex on each cap.
        base = len(vertices)
        vertices = np.concatenate([vertices, [[*CENTRE, 0.0], [*CENTRE, height]]])
        for i in range(sides):
            faces.append((base, v(0, 0, i + 1), v(0, 0, i)))
            faces.append((base + 1, v(1, 0, i), v(1, 0, i + 1)))
    mesh = TriMesh(vertices.astype(np.float64), np.array(faces, dtype=np.int32))
    return body_from_mesh(name, name, mesh)


def _anchor(shape: Shape, z: float, mode: AnchorMode, size: float = 24.0) -> Body:
    """A generated anchor ``size`` mm square, centred on CENTRE at height ``z``."""
    spec = default_spec(shape, size, size, SLOPE_LIMIT_DEG)
    body = surface_body(spec, "anchor")
    moved = body.with_transform(body.transform.translated((*CENTRE, z)))
    return dataclasses.replace(moved, anchor_mode=mode)


def _slice(*bodies: Body) -> SliceResult:
    return slice_plate(
        Plate(bodies=tuple(bodies)), SliceSettings(), slope_limit_deg=SLOPE_LIMIT_DEG
    )


def _same(a: Toolpath, b: Toolpath) -> None:
    """Every array of the two toolpaths is identical, bit for bit."""
    for field in dataclasses.fields(a):
        x, y = getattr(a, field.name), getattr(b, field.name)
        if isinstance(x, np.ndarray):
            assert np.array_equal(x, y, equal_nan=x.dtype.kind == "f"), field.name


def _slabs_used(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Count (in the returned one-item list) the jobs cut from a slab, not their own solid."""
    count = [0]
    original = planner._sources

    def counting(jobs: list[planner._Job]) -> object:
        for job, source in original(jobs):
            count[0] += int(source is not job.solid)
            yield job, source

    monkeypatch.setattr(planner, "_sources", counting)
    return count


def _both_ways(monkeypatch: pytest.MonkeyPatch, *bodies: Body) -> tuple[SliceResult, SliceResult]:
    """(with slabs, without): the second run has SLAB_MIN_TRIANGLES out of reach."""
    used = _slabs_used(monkeypatch)
    with_slabs = _slice(*bodies)
    assert used[0] > 0, "the plate never used a slab, so the comparison proves nothing"
    used[0] = 0
    monkeypatch.setattr(planner, "SLAB_MIN_TRIANGLES", 10**12)
    without = _slice(*bodies)
    assert used[0] == 0
    return with_slabs, without


def _curved_layers(path: Toolpath) -> int:
    """How many layer labels have beads at more than one height."""
    rows = np.flatnonzero(path.feature != Feature.TRAVEL)
    labels, z = path.layer[rows], path.pos[rows, 2]
    return sum(1 for v in np.unique(labels) if np.ptp(z[labels == v]) > 0.01)


def test_the_part_is_big_enough_for_slabs() -> None:
    refined = Solid.from_bodies([_tube(8.0, 12.0)]).refined(CURVED_REFINE_MM)
    assert refined.triangle_count >= SLAB_MIN_TRIANGLES
    assert SLAB_LAYERS >= 1
    assert SLAB_MARGIN_MM > CURVED_REFINE_MM


@pytest.mark.parametrize("shape", [Shape.WAVE, Shape.DOME])
def test_slabs_give_the_same_toolpath_through_a_curved_anchor(
    monkeypatch: pytest.MonkeyPatch, shape: Shape
) -> None:
    part = _tube(8.0, 12.0)
    fast, plain = _both_ways(monkeypatch, part, _anchor(shape, 6.0, AnchorMode.BLEND_TO_FLAT))
    assert _curved_layers(fast.toolpath) > 3
    assert fast.layer_count == plain.layer_count
    _same(fast.toolpath, plain.toolpath)


@pytest.mark.slow
def test_slabs_give_the_same_toolpath_for_a_part_with_a_hole(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    part = _tube(8.0, 12.0, hole=3.0)
    fast, plain = _both_ways(monkeypatch, part, _anchor(Shape.WAVE, 6.0, AnchorMode.BLEND_TO_FLAT))
    assert _curved_layers(fast.toolpath) > 3
    _same(fast.toolpath, plain.toolpath)


@pytest.mark.slow
def test_slabs_give_the_same_toolpath_when_layers_continue_to_the_top(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Continuing layers keep the anchor's shape up and out of the part at its top.
    part = _tube(8.0, 12.0)
    fast, plain = _both_ways(
        monkeypatch, part, _anchor(Shape.WAVE, 5.0, AnchorMode.CONTINUE_TO_TOP)
    )
    assert _curved_layers(fast.toolpath) > 10
    assert fast.layer_count == plain.layer_count
    _same(fast.toolpath, plain.toolpath)


@pytest.mark.slow
def test_slabs_give_the_same_toolpath_with_a_tiny_slab_batch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Many small slabs, so every batch boundary is exercised.
    monkeypatch.setattr(planner, "SLAB_LAYERS", 3)
    part = _tube(8.0, 12.0, hole=3.0)
    fast, plain = _both_ways(monkeypatch, part, _anchor(Shape.DOME, 6.0, AnchorMode.BLEND_TO_FLAT))
    _same(fast.toolpath, plain.toolpath)


def test_a_small_part_is_cut_from_its_own_solid(monkeypatch: pytest.MonkeyPatch) -> None:
    used = _slabs_used(monkeypatch)
    _slice(_tube(2.0, 3.0), _anchor(Shape.DOME, 1.5, AnchorMode.BLEND_TO_FLAT, size=8.0))
    assert used[0] == 0


# ------------------------------------------------------------------ Region.same_outline


def _square(x0: float, size: float = 10.0) -> np.ndarray:
    return np.array([[x0, 0.0], [x0 + size, 0.0], [x0 + size, size], [x0, size]])


def test_same_outline_equal_regions() -> None:
    assert Region.from_polygons([_square(0.0)]).same_outline(Region.from_polygons([_square(0.0)]))


def test_same_outline_different_polygon_count() -> None:
    one = Region.from_polygons([_square(0.0)])
    two = Region.from_polygons([_square(0.0), _square(20.0)])
    assert not one.same_outline(two)
    assert not two.same_outline(one)


def test_same_outline_different_points() -> None:
    a = Region.from_polygons([_square(0.0)])
    assert not a.same_outline(Region.from_polygons([_square(0.0, 10.5)]))
    assert not a.same_outline(Region.from_polygons([_square(1e-3)]))


def test_same_outline_both_empty() -> None:
    assert Region.from_polygons([]).same_outline(Region.from_polygons([]))


def test_same_outline_empty_against_something() -> None:
    assert not Region.from_polygons([]).same_outline(Region.from_polygons([_square(0.0)]))


# ------------------------------------------------------------------ sizing the stack once


@pytest.mark.slow
@pytest.mark.parametrize("shape", [Shape.WAVE, Shape.DOME])
def test_sizing_once_for_upright_walls_matches_sizing_twice(
    monkeypatch: pytest.MonkeyPatch, shape: Shape
) -> None:
    part = _tube(8.0, 12.0, hole=3.0)
    anchor = _anchor(shape, 6.0, AnchorMode.BLEND_TO_FLAT)
    once = _slice(part, anchor)
    monkeypatch.setattr(Region, "same_outline", lambda self, other: False)
    twice = _slice(part, anchor)
    _same(once.toolpath, twice.toolpath)
