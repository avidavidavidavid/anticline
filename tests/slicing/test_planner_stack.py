"""Tests for stacked anchors in ``slice_plate`` (S16, ADR-0010 §4 and §8, ADR-0011)."""

from __future__ import annotations

import dataclasses
import functools
import itertools
from pathlib import Path

import manifold3d  # type: ignore[import-not-found]
import numpy as np
import pytest
from numpy.typing import NDArray

from anticline.io.importer import import_file
from anticline.io.step_mesh import TriMesh
from anticline.machine.config import MachineConfig
from anticline.machine.configfile import builtin_machine_configs
from anticline.model.anchors import set_anchor_mode, toggle_anchor_face
from anticline.model.body import AnchorMode, Body, BodyKind, Role, body_from_mesh
from anticline.model.project import Plate
from anticline.sim.collision import check_print
from anticline.slicing.planner import SliceError, SliceResult, SliceSettings, slice_plate
from anticline.toolpath.ir import Feature, Toolpath

MODELS = Path(__file__).resolve().parents[2] / "3d_models"
SLOPE_LIMIT_DEG = 11.5
H = 0.2
T_MIN = 0.12
TOL = 1e-6

F64 = NDArray[np.float64]

LOWER_MODES = [AnchorMode.BLEND_TO_FLAT, AnchorMode.NEXT_ANCHOR, AnchorMode.FADE_TO_TOP]
LAST_MODES = [AnchorMode.BLEND_TO_FLAT, AnchorMode.FADE_TO_TOP]
COMBOS = list(itertools.product(LOWER_MODES, LAST_MODES))


# --------------------------------------------------------- helpers


def _box(x0: float, y0: float, z0: float, sx: float, sy: float, sz: float, name: str) -> Body:
    """A closed box part with its lowest corner at (x0, y0, z0)."""
    lo = np.array([x0, y0, z0])
    corners = np.array(
        [[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], dtype=np.float64
    ) * np.array([sx, sy, sz])
    vertices = corners + lo
    # Index = x + 2y + 4z; outward counter-clockwise quads: -Z, +Z, -Y, +Y, -X, +X.
    quads = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))
    tris = [t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))]
    return body_from_mesh(name, name, TriMesh(vertices, np.array(tris, dtype=np.int32)))


def _pillar() -> Body:
    """The 18 x 18 x 24 mm pillar at (81, 81)."""
    return _box(81.0, 81.0, 0.0, 18.0, 18.0, 24.0, "pillar")


@functools.cache
def _surface(name: str, z: float, mode: AnchorMode) -> Body:
    """An imported test surface as a free anchor, centred at (90, 90) at height ``z``."""
    imported = import_file(MODELS / f"{name}.STEP").bodies[0]
    body = body_from_mesh(
        name,
        name,
        imported.mesh,
        kind=BodyKind.SURFACE,
        role=Role.ANCHOR,
        face_ids=imported.face_ids,
    )
    moved = body.with_transform(body.transform.translated((90.0, 90.0, z)))
    return set_anchor_mode(moved, mode)


def _quad(corners: list[tuple[float, float, float]], name: str = "quad") -> Body:
    """A free anchor surface: a quadrilateral through the given corners (counter-clockwise)."""
    vertices = np.array(corners, dtype=np.float64)
    faces = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int32)
    return body_from_mesh(
        name, name, TriMesh(vertices, faces), kind=BodyKind.SURFACE, role=Role.ANCHOR
    )


def _slice(*bodies: Body) -> SliceResult:
    return slice_plate(
        Plate(bodies=tuple(bodies)), SliceSettings(), slope_limit_deg=SLOPE_LIMIT_DEG
    )


def _printing(path: Toolpath) -> NDArray[np.intp]:
    """Indices of the rows that end an extruding move."""
    return np.flatnonzero(path.feature != Feature.TRAVEL)


@functools.cache
def _pillar_result(lower: AnchorMode, last: AnchorMode) -> SliceResult:
    """The pillar with angled_surface at 8 mm and wave_surface at 16 mm, sliced once."""
    return _slice(
        _pillar(), _surface("angled_surface", 8.0, lower), _surface("wave_surface", 16.0, last)
    )


@pytest.fixture(scope="module")
def a1_mini() -> MachineConfig:
    return builtin_machine_configs()["bambu_a1_mini"]


# --------------------------------------------------------- the pillar, six mode combinations


@pytest.mark.slow
@pytest.mark.parametrize(("lower", "last"), COMBOS)
def test_pillar_bead_heights_stay_between_tmin_and_h(lower: AnchorMode, last: AnchorMode) -> None:
    path = _pillar_result(lower, last).toolpath
    heights = path.height[_printing(path)].astype(np.float64)
    assert heights.min() >= T_MIN - TOL
    assert heights.max() <= H + TOL


@pytest.mark.slow
@pytest.mark.parametrize(("lower", "last"), COMBOS)
def test_pillar_deposited_volume_matches_the_part(lower: AnchorMode, last: AnchorMode) -> None:
    result = _pillar_result(lower, last)
    assert result.part_volume_mm3 == pytest.approx(18.0 * 18.0 * 24.0, rel=1e-6)
    assert result.toolpath.deposited_volume() == pytest.approx(result.part_volume_mm3, rel=0.05)


@pytest.mark.slow
@pytest.mark.parametrize(("lower", "last"), COMBOS)
def test_pillar_passes_the_export_gate(
    lower: AnchorMode, last: AnchorMode, a1_mini: MachineConfig
) -> None:
    report = check_print(_pillar_result(lower, last).toolpath, a1_mini)
    assert report.ok, report.violations[:3]


@pytest.mark.slow
@pytest.mark.parametrize(("lower", "last"), COMBOS)
def test_pillar_layer_labels_never_decrease(lower: AnchorMode, last: AnchorMode) -> None:
    result = _pillar_result(lower, last)
    labels = result.toolpath.layer
    assert not np.isnan(labels).any()
    assert (np.diff(labels) >= 0).all()
    assert labels.max() == result.layer_count - 1


@pytest.mark.slow
@pytest.mark.parametrize(("lower", "last"), COMBOS)
def test_pillar_reaches_its_top_and_lands_on_both_anchors(
    lower: AnchorMode, last: AnchorMode
) -> None:
    path = _pillar_result(lower, last).toolpath
    rows = _printing(path)
    z = path.pos[rows, 2]
    assert z.max() == pytest.approx(24.0, abs=1e-6)
    # Some layer's points lie on the angled anchor: 8 + 0.0875·(y - 90) (a 5 degree plane).
    xy = path.pos[rows, :2]
    on_lower = np.abs(z - (8.0 + np.tan(np.radians(5.0)) * (xy[:, 1] - 90.0))) < 1e-3
    assert on_lower.sum() > 100


@pytest.mark.slow
def test_fade_below_another_anchor_slices_like_next_anchor() -> None:
    fade = _pillar_result(AnchorMode.FADE_TO_TOP, AnchorMode.BLEND_TO_FLAT)
    nxt = _pillar_result(AnchorMode.NEXT_ANCHOR, AnchorMode.BLEND_TO_FLAT)
    assert fade.layer_count == nxt.layer_count
    assert np.array_equal(fade.toolpath.pos, nxt.toolpath.pos)


# --------------------------------------------------------- anchors too close


@pytest.mark.slow
def test_anchors_too_close_for_blend_to_flat_are_refused_with_the_fix() -> None:
    with pytest.raises(SliceError, match="Blend to next anchor"):
        _slice(
            _pillar(),
            _surface("angled_surface", 8.0, AnchorMode.BLEND_TO_FLAT),
            _surface("wave_surface", 10.0, AnchorMode.BLEND_TO_FLAT),
        )


@pytest.mark.slow
def test_anchors_with_a_gap_that_varies_too_much_are_refused_even_with_next_anchor() -> None:
    """angled at 8 and wave at 10: the gap runs 0.40..2.09 mm, over the h / t_min = 1.67 limit."""
    with pytest.raises(SliceError, match="too much for one blend"):
        _slice(
            _pillar(),
            _surface("angled_surface", 8.0, AnchorMode.NEXT_ANCHOR),
            _surface("wave_surface", 10.0, AnchorMode.BLEND_TO_FLAT),
        )


@pytest.mark.slow
def test_close_parallel_anchors_need_blend_to_next_anchor(a1_mini: MachineConfig) -> None:
    """Two copies of angled_surface 0.3 mm apart: refused with blend-to-flat, fine without."""
    low = _surface("angled_surface", 8.0, AnchorMode.BLEND_TO_FLAT)
    high = dataclasses.replace(
        low, id="angled-2", name="angled 2", transform=low.transform.translated((0.0, 0.0, 0.3))
    )
    with pytest.raises(SliceError, match="Blend to next anchor"):
        _slice(_pillar(), low, high)
    result = _slice(_pillar(), set_anchor_mode(low, AnchorMode.NEXT_ANCHOR), high)
    path = result.toolpath
    heights = path.height[_printing(path)].astype(np.float64)
    assert heights.min() >= T_MIN - TOL
    assert heights.max() <= H + TOL
    assert path.deposited_volume() == pytest.approx(result.part_volume_mm3, rel=0.05)
    assert check_print(path, a1_mini).ok


# --------------------------------------------------------- the piece rule (ADR-0010 §8)


def _towers() -> Body:
    """Two 15 x 10 x 20 mm towers on a shared 60 x 20 x 4 mm base (x 60..120, y 80..100)."""
    base = manifold3d.Manifold.cube((60.0, 20.0, 4.0)).translate((60.0, 80.0, 0.0))
    left = manifold3d.Manifold.cube((15.0, 10.0, 20.0)).translate((65.0, 85.0, 4.0))
    right = manifold3d.Manifold.cube((15.0, 10.0, 20.0)).translate((100.0, 85.0, 4.0))
    mesh = (base + left + right).to_mesh()
    vertices = np.asarray(mesh.vert_properties, dtype=np.float64)[:, :3]
    faces = np.asarray(mesh.tri_verts, dtype=np.int32)
    return body_from_mesh("towers", "towers", TriMesh(vertices, faces))


@pytest.fixture(scope="module")
def towers_result() -> SliceResult:
    """The towers with a tilted free quad through the left one only, sliced once."""
    # z = 12 + 0.04·(x - 60) over x 60..85: it never reaches the right tower (x 100..115).
    quad = _quad([(60.0, 78.0, 12.0), (85.0, 78.0, 13.0), (85.0, 102.0, 13.0), (60.0, 102.0, 12.0)])
    return _slice(_towers(), quad)


@pytest.mark.slow
def test_untouched_tower_keeps_flat_layers(towers_result: SliceResult) -> None:
    path = towers_result.toolpath
    rows = _printing(path)
    right = rows[path.pos[rows, 0] > 97.0]
    assert len(right) > 100
    labels = path.layer[right]
    for label in np.unique(labels):
        z = path.pos[right[labels == label], 2]
        assert np.ptp(z) < 1e-9, label
    grid = path.pos[right, 2] / H
    assert grid == pytest.approx(np.round(grid), abs=1e-4)
    assert path.pos[right, 2].max() == pytest.approx(24.0, abs=1e-6)


@pytest.mark.slow
def test_anchored_tower_is_curved(towers_result: SliceResult) -> None:
    path = towers_result.toolpath
    rows = _printing(path)
    left = rows[(path.pos[rows, 0] < 82.0) & (path.pos[rows, 2] > 4.5)]
    labels = path.layer[left]
    spans = [float(np.ptp(path.pos[left[labels == k], 2])) for k in np.unique(labels)]
    # The layer that lands on the quad is as tilted as the quad: 0.04 per mm over the tower.
    assert max(spans) == pytest.approx(0.04 * 15.0, abs=0.1)


@pytest.mark.slow
def test_towers_pass_the_export_gate_and_conserve_volume(
    towers_result: SliceResult, a1_mini: MachineConfig
) -> None:
    path = towers_result.toolpath
    assert path.deposited_volume() == pytest.approx(towers_result.part_volume_mm3, rel=0.05)
    heights = path.height[_printing(path)].astype(np.float64)
    assert heights.min() >= T_MIN - TOL
    assert heights.max() <= H + TOL
    report = check_print(path, a1_mini)
    assert report.ok, report.violations[:3]


# --------------------------------------------------------- a free anchor plus the part's own


@pytest.mark.slow
def test_free_anchor_and_the_cubes_own_top_anchor_slice_together(
    dev_bodies: tuple[Body, Body], a1_mini: MachineConfig
) -> None:
    """Two anchors in one part: a flat free quad at z = 3 and the cube's top face at z = 10."""
    cube = dev_bodies[0]
    top = toggle_anchor_face(cube, int(np.flatnonzero(cube.face_ids == 1)[0]))
    quad = _quad([(50.0, 80.0, 3.0), (70.0, 80.0, 3.0), (70.0, 100.0, 3.0), (50.0, 100.0, 3.0)])
    result = _slice(top, quad)
    path = result.toolpath
    rows = _printing(path)
    z = path.pos[rows, 2]
    assert np.isclose(z, 3.0, rtol=0.0, atol=1e-9).any()
    assert z.max() == pytest.approx(10.0, abs=1e-6)
    heights = path.height[rows].astype(np.float64)
    assert heights.min() >= T_MIN - TOL
    assert heights.max() <= H + TOL
    assert path.deposited_volume() == pytest.approx(result.part_volume_mm3, rel=0.05)
    assert check_print(path, a1_mini).ok


# --------------------------------------------------------- mode lives on the anchor body


def test_changing_the_anchor_mode_does_not_change_other_bodies() -> None:
    surface = _surface("angled_surface", 8.0, AnchorMode.BLEND_TO_FLAT)
    changed = set_anchor_mode(surface, AnchorMode.NEXT_ANCHOR)
    assert changed.anchor_mode is AnchorMode.NEXT_ANCHOR
    assert surface.anchor_mode is AnchorMode.BLEND_TO_FLAT
    assert dataclasses.replace(changed, anchor_mode=AnchorMode.BLEND_TO_FLAT) == surface
