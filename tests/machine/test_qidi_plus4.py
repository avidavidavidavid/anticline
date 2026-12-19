"""The built-in Qidi Plus 4 machine config: geometry, keep-outs, dialect and the export gate."""

from __future__ import annotations

import numpy as np
import pytest

from anticline.io.step_mesh import TriMesh
from anticline.machine.config import MachineConfig
from anticline.machine.configfile import builtin_machine_configs
from anticline.model.body import body_from_mesh
from anticline.model.placement import set_position
from anticline.model.project import Plate
from anticline.sim.collision import check_print
from anticline.slicing.planner import SliceSettings, slice_plate

_QUADS = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))


def _box(x: float, y: float, size: float = 10.0) -> Plate:
    corners = np.array([[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], np.float64)
    tris = [t for a, b, c, d in _QUADS for t in ((a, b, c), (a, c, d))]
    mesh = TriMesh(vertices=corners * size, faces=np.array(tris, dtype=np.int32))
    return Plate(bodies=(set_position(body_from_mesh("box", "box", mesh), x, y, 0.0),))


@pytest.fixture(scope="module")
def qidi() -> MachineConfig:
    return builtin_machine_configs()["qidi_plus4"]


def test_is_a_builtin() -> None:
    assert "qidi_plus4" in builtin_machine_configs()


def test_identity_and_volume(qidi: MachineConfig) -> None:
    assert qidi.id == "qidi_plus4"
    assert qidi.name == "Qidi Plus 4"
    assert qidi.kinematics == "corexy"
    vol = qidi.build_volume
    assert (vol.x_mm, vol.y_mm, vol.z_mm) == (305.0, 305.0, 280.0)


def test_dialect_is_klipper(qidi: MachineConfig) -> None:
    assert qidi.post_processor.dialect == "klipper"


def test_keepouts(qidi: MachineConfig) -> None:
    assert [k.name for k in qidi.keepouts] == [
        "rear_left_exclude",
        "front_right_exclude",
        "purge_line",
    ]
    boxes = {k.name: k for k in qidi.keepouts}
    purge = boxes["purge_line"]
    assert tuple(purge.min_mm) == pytest.approx((10.0, 0.0, 0.0), abs=1e-9)
    assert tuple(purge.max_mm) == pytest.approx((295.0, 8.0, 1.0), abs=1e-9)


def test_clearance_is_not_measured(qidi: MachineConfig) -> None:
    clearance = qidi.toolheads[0].clearance
    assert clearance.measured is False
    assert clearance.relief_angle_deg == pytest.approx(17.0, abs=1e-9)


def test_part_over_the_purge_line_is_blocked(qidi: MachineConfig) -> None:
    # A 10 mm box centred at Y=12 covers Y 7..17: its first layer reaches into the purge strip.
    toolpath = slice_plate(_box(150.0, 12.0), SliceSettings()).toolpath
    report = check_print(toolpath, qidi)
    assert not report.ok
    assert any("purge_line" in v.reason for v in report.violations)


def test_part_clear_of_keepouts_has_no_keepout_violation(qidi: MachineConfig) -> None:
    toolpath = slice_plate(_box(150.0, 150.0), SliceSettings()).toolpath
    report = check_print(toolpath, qidi)
    assert not any("purge_line" in v.reason for v in report.violations)
