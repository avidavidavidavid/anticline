"""Fin supports v1 (ADR-0018): layout, solid, and the planner with waves from fin tops."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from anticline.io.importer import import_file
from anticline.machine.configfile import builtin_machine_configs
from anticline.model.body import body_from_mesh
from anticline.model.placement import drop_to_plate, set_position
from anticline.model.project import Plate
from anticline.sim.collision import check_print
from anticline.slicing.geometry import Region, Solid
from anticline.slicing.planner import SliceSettings, slice_plate
from anticline.slicing.support_solid import fin_lines, fin_support_solid
from anticline.toolpath.ir import Feature

MODELS = Path(__file__).resolve().parents[2] / "3d_models"


def _box(x0: float, y0: float, x1: float, y1: float) -> Region:
    return Region.from_polygons([np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], float)])


def test_fins_cover_the_overhang_within_half_the_spacing() -> None:
    overhang = _box(0, 10, 30, 40)
    lines = fin_lines(overhang, _box(0, 0, 30, 10), spacing_mm=8.0, width_mm=0.8)
    assert lines
    # Every point of the overhang is within half the spacing of a fin or the part.
    grid = np.stack(np.meshgrid(np.arange(0.5, 30, 1.0), np.arange(10.5, 40, 1.0)), -1)
    pts = grid.reshape(-1, 2)
    segs = np.array(lines)
    a, b = segs[:, 0][None], segs[:, 1][None]
    d = b - a
    t = np.clip(((pts[:, None] - a) * d).sum(-1) / (d * d).sum(-1), 0, 1)
    dist = np.linalg.norm(pts[:, None] - (a + t[..., None] * d), axis=-1).min(1)
    dist = np.minimum(dist, np.maximum(pts[:, 1] - 10.0, 0.0))
    assert dist.max() <= 4.0 + 0.5


def test_fins_within_reach_of_the_part_are_dropped() -> None:
    # A 3 mm overhang: the waves reach it from the part, so no fins are needed.
    assert fin_lines(_box(0, 10, 30, 13), _box(0, 0, 30, 10), spacing_mm=8.0, width_mm=0.8) == []


@pytest.mark.slow
@pytest.mark.parametrize("name", ["fin_support_suggested", "angled-30-deg-block"])
def test_coupon_slices_with_fins_and_waves_from_fin_tops(name: str) -> None:
    path = MODELS / f"{name}.STEP"
    if not path.exists():
        pytest.skip(f"{path.name} is not in this checkout")
    imported = import_file(path).bodies[0]
    body = body_from_mesh(name, name, imported.mesh, face_ids=imported.face_ids)
    body = drop_to_plate(set_position(body, 150.0, 150.0, 0.0))
    solid = Solid.from_bodies([body])
    fins = fin_support_solid(solid, 45.0, spacing_mm=8.0, width_mm=0.8)
    assert not fins.solid.is_empty
    assert fins.solid.intersection(solid).volume < 1e-6
    assert fins.solid.bounds()[0][2] <= 1e-3
    settings = SliceSettings(support_enabled=True, support_pattern="fin", support_z_gap_mm=0.0)
    result = slice_plate(Plate(bodies=(body,)), settings)
    feature = result.toolpath.feature
    assert (feature == Feature.SUPPORT_WALL).any()
    assert not (feature == Feature.SUPPORT).any()  # hollow: no grid inside a fin
    assert (feature == Feature.WAVE_OVERHANG).any()
    assert result.wave_fallback_mm2 < 10.0
    assert check_print(result.toolpath, builtin_machine_configs()["qidi_plus4"]).total == 0


def test_each_island_gets_fins_on_its_own_free_edge() -> None:
    """Two separate overhangs: each one's outermost fin sits on its own free edge."""
    overhang = Region(_box(0, 10, 30, 40).cross_section + _box(0, 70, 30, 100).cross_section)
    supported = Region(_box(0, 0, 30, 10).cross_section + _box(0, 60, 30, 70).cross_section)
    lines = fin_lines(overhang, supported, spacing_mm=8.0, width_mm=0.8)
    ys = np.array([seg[:, 1].mean() for seg in lines])
    xs = np.array([seg[:, 0].mean() for seg in lines])
    # Either direction is fine; whichever it is, each island has a fin near its far edge.
    near_edge_a = (np.abs(ys - 39.6) < 0.5).any() or (np.abs(xs - 29.6) < 0.5).any()
    near_edge_b = (np.abs(ys - 99.6) < 0.5).any() or (np.abs(xs - 29.6) < 0.5).any()
    assert near_edge_a
    assert near_edge_b


def _ramp_underside(slope: float) -> np.ndarray:
    """Two downward-facing triangles of the plane z = 5 + slope * x over a 10 x 10 square."""

    def z(x: float) -> float:
        return 5.0 + slope * x

    a, b, c, d = [0, 0, z(0)], [10, 0, z(10)], [10, 10, z(10)], [0, 10, z(0)]
    # Clockwise seen from above, so the normals point down.
    return np.array([[a, c, b], [a, d, c]], dtype=np.float64)


def test_fall_angle_of_a_ramp_runs_along_its_slope() -> None:
    from anticline.slicing.support_solid import fall_angle

    island = _box(0, 0, 10, 10)
    angle = fall_angle(_ramp_underside(0.577), island)  # about 30 degrees
    assert angle is not None
    assert abs(np.sin(angle)) < 1e-6  # along X, either sign
    assert fall_angle(_ramp_underside(0.0), island) is None  # flat: bridging layout


def test_sloped_island_gets_fins_along_the_fall_line() -> None:
    lines = fin_lines(
        _box(0, 0, 30, 30), Region.empty(), spacing_mm=8.0, width_mm=0.8, fall_angle=lambda _i: 0.0
    )
    assert lines
    for seg in lines:
        d = seg[1] - seg[0]
        assert abs(d[1]) < 1e-6 * max(1.0, abs(d[0]))  # every fin runs along X
