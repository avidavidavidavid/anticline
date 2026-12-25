"""Tests for the stand-in print head and the head-model choice in ``anticline.ui.toolhead``."""

from __future__ import annotations

from collections import Counter

import msgspec
import numpy as np
import pytest

from anticline.io.step_mesh import TriMesh
from anticline.machine.clearance import ClearanceCone
from anticline.machine.config import MachineConfig
from anticline.machine.configfile import builtin_machine_configs
from anticline.ui.toolhead import head_meshes, placeholder_head


def _p1s() -> MachineConfig:
    return builtin_machine_configs()["bambu_p1s"]


def _a1() -> MachineConfig:
    return builtin_machine_configs()["bambu_a1_mini"]


def _is_closed(mesh: TriMesh) -> bool:
    """Every undirected edge is used by exactly two faces."""
    f = mesh.faces
    edges = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    counts = Counter(map(tuple, edges.tolist()))
    return all(n == 2 for n in counts.values())


def test_p1s_placeholder_is_two_closed_discs() -> None:
    machine = _p1s()
    meshes = placeholder_head(machine)
    assert len(meshes) == 2
    assert all(_is_closed(m) for m in meshes)
    assert all(m.faces.min() >= 0 and m.faces.max() < len(m.vertices) for m in meshes)


def test_placeholder_discs_sit_at_the_clearance_heights_and_radii() -> None:
    machine = _p1s()
    toolhead = machine.toolheads[0]
    cone = ClearanceCone.of(toolhead)
    block, rod = placeholder_head(machine)
    # The disc's underside is the lowest z; its radius is the largest horizontal reach.
    assert block.vertices[:, 2].min() == pytest.approx(toolhead.nozzle_height_mm, abs=1e-6)
    assert rod.vertices[:, 2].min() == pytest.approx(toolhead.clearance.height_to_rod_mm, abs=1e-6)
    block_r = np.hypot(block.vertices[:, 0], block.vertices[:, 1]).max()
    rod_r = np.hypot(rod.vertices[:, 0], rod.vertices[:, 1]).max()
    assert block_r == pytest.approx(cone.radius_at(toolhead.nozzle_height_mm), abs=1e-6)
    assert rod_r == pytest.approx(toolhead.clearance.dist_to_rod_mm, abs=1e-6)
    # Centred on the nozzle axis (the tip is the origin).
    for m in (block, rod):
        assert m.vertices[:, :2].mean(axis=0) == pytest.approx([0.0, 0.0], abs=1e-6)


def test_unusable_cone_gives_no_placeholder() -> None:
    machine = _p1s()
    head = machine.toolheads[0]
    head = msgspec.structs.replace(
        head, clearance=msgspec.structs.replace(head.clearance, relief_angle_deg=None)
    )
    assert placeholder_head(msgspec.structs.replace(machine, toolheads=(head,))) == []


def test_head_meshes_gives_the_model_for_the_a1_mini() -> None:
    model = [TriMesh(np.zeros((3, 3)), np.array([[0, 1, 2]], np.int32))]
    assert head_meshes(_a1(), model) == model


def test_head_meshes_gives_the_placeholder_for_a_head_without_parts() -> None:
    qidi = builtin_machine_configs()["qidi_plus4"]
    assert qidi.toolheads[0].shape == ()
    model = [TriMesh(np.zeros((3, 3)), np.array([[0, 1, 2]], np.int32))]
    out = head_meshes(qidi, model)
    assert len(out) == 2
    assert all(m is not model[0] for m in out)
    # With no CAD meshes at all it still gets its stand-in.
    assert len(head_meshes(qidi, [])) == 2
