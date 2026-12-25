"""``head_meshes`` with measured head shapes: nozzle plus one mesh per part (ADR-0023)."""

from __future__ import annotations

import msgspec
import numpy as np
import pytest

from anticline.io.step_mesh import TriMesh
from anticline.machine.config import MachineConfig
from anticline.machine.configfile import builtin_machine_configs, head_shape
from anticline.machine.headshape import part_mesh
from anticline.ui.toolhead import head_meshes, placeholder_head

CAD = [TriMesh(np.zeros((3, 3)), np.array([[0, 1, 2]], np.int32))]
"""A stand-in for the A1 mini's CAD model."""


def _machine(machine_id: str) -> MachineConfig:
    return builtin_machine_configs()[machine_id]


def _copy(source: str, *, based_on: str | None) -> MachineConfig:
    """A user's copy of ``source``: its own id, ``based_on``, and no shape of its own."""
    original = _machine(source)
    head = msgspec.structs.replace(original.toolheads[0], shape=())
    return msgspec.structs.replace(original, id="my_copy", based_on=based_on, toolheads=(head,))


def _same(a: TriMesh, b: TriMesh) -> bool:
    return bool(np.array_equal(a.vertices, b.vertices) and np.array_equal(a.faces, b.faces))


@pytest.mark.parametrize("machine_id", ["bambu_p1s", "bambu_h2d"])
def test_a_measured_head_gives_a_nozzle_and_one_mesh_per_part(machine_id: str) -> None:
    """The nozzle comes first, then every part in config order, drawn from its own points."""
    machine = _machine(machine_id)
    shape = machine.toolheads[0].shape
    meshes = head_meshes(machine, CAD)
    assert len(meshes) == 1 + len(shape) > 1
    assert all(m is not CAD[0] for m in meshes)
    for mesh, part in zip(meshes[1:], shape, strict=True):
        vertices, faces = part_mesh(part)
        assert np.allclose(mesh.vertices, vertices)
        assert np.array_equal(mesh.faces, faces)


@pytest.mark.parametrize("machine_id", ["bambu_p1s", "bambu_h2d"])
def test_the_nozzle_starts_at_the_tip_with_the_cones_start_radius(machine_id: str) -> None:
    """The nozzle mesh's lowest point is z = 0 and its flat has the cone's start radius."""
    machine = _machine(machine_id)
    nozzle = head_meshes(machine, [])[0]
    start = machine.toolheads[0].clearance.cone_start_radius_mm
    assert start is not None
    assert nozzle.vertices[:, 2].min() == pytest.approx(0.0, abs=1e-9)
    tip = nozzle.vertices[nozzle.vertices[:, 2] < 1e-9]
    assert np.hypot(tip[:, 0], tip[:, 1]).max() == pytest.approx(start, abs=1e-6)
    assert nozzle.vertices[:, 2].max() >= machine.toolheads[0].nozzle_height_mm - 1e-9
    assert nozzle.vertices[:, :2].mean(axis=0) == pytest.approx([0.0, 0.0], abs=1e-6)


@pytest.mark.parametrize("machine_id", ["bambu_p1s", "bambu_h2d"])
def test_the_parts_are_drawn_above_the_tip(machine_id: str) -> None:
    """No part reaches below the tip, and the meshes are valid index sets."""
    for mesh in head_meshes(_machine(machine_id), [])[1:]:
        assert mesh.vertices[:, 2].min() > 0.0
        assert mesh.faces.min() >= 0
        assert mesh.faces.max() < len(mesh.vertices)


@pytest.mark.parametrize("machine_id", ["bambu_p1s", "bambu_h2d"])
def test_a_user_copy_without_a_shape_gets_the_built_ins_meshes(machine_id: str) -> None:
    """``based_on`` and no shape: the same drawing as the built-in printer."""
    original = head_meshes(_machine(machine_id), CAD)
    copy = head_meshes(_copy(machine_id, based_on=machine_id), CAD)
    assert len(copy) == len(original)
    assert all(_same(a, b) for a, b in zip(copy, original, strict=True))


def test_what_is_drawn_is_what_is_checked() -> None:
    """A copy's drawing has as many parts as ``head_shape`` gives the collision check."""
    copy = _copy("bambu_p1s", based_on="bambu_p1s")
    assert len(head_meshes(copy, CAD)) == 1 + len(head_shape(copy))


def test_a_config_without_shape_or_base_falls_back_to_the_stand_in() -> None:
    """Neither parts nor a built-in to borrow them from: the flat two-plate stand-in."""
    scratch = _copy("bambu_p1s", based_on=None)
    out = head_meshes(scratch, CAD)
    stand_in = placeholder_head(scratch)
    assert len(out) == 2 == len(stand_in)
    assert all(_same(a, b) for a, b in zip(out, stand_in, strict=True))


def test_a_copy_of_an_unknown_base_falls_back_to_the_stand_in() -> None:
    """A ``based_on`` that isn't a built-in printer gives no parts, so the stand-in."""
    assert len(head_meshes(_copy("bambu_p1s", based_on="no_such_printer"), CAD)) == 2


def test_the_a1_mini_gets_the_cad_model_passed_in() -> None:
    """The A1 mini (and a copy of it) is drawn from its CAD model, not from parts."""
    assert head_meshes(_machine("bambu_a1_mini"), CAD) == CAD
    assert head_meshes(_copy("bambu_a1_mini", based_on="bambu_a1_mini"), CAD) == CAD


def test_the_a1_mini_gets_no_parts_even_if_its_config_had_some() -> None:
    """The CAD model wins on the A1 mini: it is graphics only, never shape parts."""
    a1 = _machine("bambu_a1_mini")
    part = head_shape(_machine("bambu_p1s"))[0]
    head = msgspec.structs.replace(a1.toolheads[0], shape=(part,))
    with_parts = msgspec.structs.replace(a1, toolheads=(head,))
    assert head_meshes(with_parts, CAD) == CAD
