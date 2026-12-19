"""Tests for ``anticline.ui.toolhead``: the print-head graphic helpers (no GPU)."""

from __future__ import annotations

from pathlib import Path

import msgspec
import numpy as np
import pytest

from anticline.io.step_mesh import TriMesh
from anticline.machine.config import MachineConfig
from anticline.machine.configfile import builtin_machine_configs
from anticline.ui.toolhead import (
    TOOLHEAD_MODEL,
    clearance_cone_mesh,
    load_toolhead_model,
    nozzle_tip,
    tip_local,
)


def _model() -> TriMesh:
    """A 10 mm box (z 5..15) above a 0.4 mm square nozzle flat at z = 2 centred at (3, -1)."""
    box = np.array(
        [[x, y, z] for x in (-5.0, 5.0) for y in (-5.0, 5.0) for z in (5.0, 15.0)],
        dtype=np.float64,
    )
    flat = np.array(
        [[x, y, 2.0] for x in (2.8, 3.2) for y in (-1.2, -0.8)],
        dtype=np.float64,
    )
    vertices = np.vstack([box, flat])
    faces = np.array([[0, 1, 2], [8, 9, 10], [9, 10, 11]], dtype=np.int32)
    return TriMesh(vertices, faces)


def _machine_with_relief(angle: float | None) -> MachineConfig:
    machine = builtin_machine_configs()["bambu_a1_mini"]
    head = machine.toolheads[0]
    head = msgspec.structs.replace(
        head, clearance=msgspec.structs.replace(head.clearance, relief_angle_deg=angle)
    )
    return msgspec.structs.replace(machine, toolheads=(head,))


def test_nozzle_tip_is_flat_centre_and_lowest_z() -> None:
    """The tip is the centre of the lowest flat, at the lowest z."""
    tip = nozzle_tip([_model()])
    assert tip == pytest.approx([3.0, -1.0, 2.0], abs=1e-9)


def test_nozzle_tip_spans_several_meshes() -> None:
    """The lowest point is found across all meshes."""
    full = _model()
    box = TriMesh(full.vertices[:8], full.faces[:1])
    flat = TriMesh(full.vertices[8:], full.faces[1:] - 8)
    assert nozzle_tip([box, flat]) == pytest.approx([3.0, -1.0, 2.0], abs=1e-9)


def test_nozzle_tip_no_vertices_raises() -> None:
    """An empty model has no tip."""
    with pytest.raises(ValueError, match="no vertices"):
        nozzle_tip([])
    empty = TriMesh(np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int32))
    with pytest.raises(ValueError, match="no vertices"):
        nozzle_tip([empty])


def test_tip_local_moves_tip_to_origin_and_keeps_faces() -> None:
    """After tip_local the tip is at the origin and the faces are unchanged."""
    model = _model()
    (local,) = tip_local([model])
    assert nozzle_tip([local]) == pytest.approx([0.0, 0.0, 0.0], abs=1e-9)
    assert np.array_equal(local.faces, model.faces)
    assert local.vertices.shape == model.vertices.shape


def test_load_toolhead_model_missing_path_returns_message(tmp_path: Path) -> None:
    """A missing model gives a message string, not an exception."""
    result = load_toolhead_model(tmp_path / "nope.step")
    assert isinstance(result, str)
    assert result


@pytest.mark.slow
def test_load_real_toolhead_model() -> None:
    """The owner's model gives 3 meshes with the nozzle tip at the origin."""
    if not TOOLHEAD_MODEL.is_file():
        pytest.skip("no print-head model in this checkout")
    result = load_toolhead_model()
    assert not isinstance(result, str), result
    assert len(result) == 3
    lowest = min(float(m.vertices[:, 2].min()) for m in result)
    assert lowest == pytest.approx(0.0, abs=0.01)
    tip = nozzle_tip(result)
    assert tip[0] == pytest.approx(0.0, abs=0.01)
    assert tip[1] == pytest.approx(0.0, abs=0.01)


def test_clearance_cone_mesh_for_a1_mini() -> None:
    """The built-in A1 mini gives a float32/int32 cone mesh."""
    mesh = clearance_cone_mesh(builtin_machine_configs()["bambu_a1_mini"])
    assert mesh is not None
    vertices, faces = mesh
    assert vertices.dtype == np.float32
    assert faces.dtype == np.int32
    assert faces.max() < len(vertices)


def test_clearance_cone_mesh_unmeasured_is_none() -> None:
    """A toolhead with no relief angle has no cone to draw."""
    assert clearance_cone_mesh(_machine_with_relief(None)) is None
