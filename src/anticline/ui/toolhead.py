"""The print-head graphic for Preview: the owner's CAD model plus the clearance cone (S6).

Context:
    Owner decision (PLAN S6, 2026-12-05): the CAD print head is **for graphics
    only**; the measured cone (``machine.clearance``) is the clearance truth. This
    module prepares both for drawing: the model is imported through the contained
    worker like any other CAD file and moved so that its nozzle tip sits at the
    origin, and the cone comes from the machine config. The viewport then places
    the group at the "Show up to" point in Preview.

    The model is the owner's heavily modified A1 mini print head in ``3d_models/``,
    which only exists in a source checkout; without it only the cone is drawn.

    Other printers are drawn from the parts in their config (``HeadPart``, ADR-0023):
    unlike the CAD model, those are also what the collision check tests. A printer
    with neither gets a flat stand-in.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Final

import numpy as np
from numpy.typing import NDArray

from anticline.io.importer import ImportResult, ModelImportError, import_file
from anticline.io.step_mesh import TriMesh
from anticline.machine.clearance import ClearanceCone, ClearanceError
from anticline.machine.config import ExtruderToolhead, MachineConfig
from anticline.machine.configfile import builtin_machine_configs
from anticline.machine.headshape import part_mesh
from anticline.ui.startup import DEV_MODELS_DIR

TOOLHEAD_MODEL: Final = DEV_MODELS_DIR / "Bambu Labs A1 Mini printhead.STEP"
"""The owner's print-head model (graphics only; Z up as exported)."""
HEAD_MODEL_MACHINES: Final = frozenset({"bambu_a1_mini"})
"""Machines whose print head ``TOOLHEAD_MODEL`` is; others: ``head_meshes``."""
NOZZLE_FLANK: Final = 0.7
"""How fast the drawn nozzle widens upwards, mm per mm (about 35 degrees each side)."""
PLACEHOLDER_THICKNESS_MM: Final = 0.6
"""Thickness of the stand-in head's flat plates."""
TIP_BAND_MM: Final = 0.05
"""Vertices this close to the lowest point make up the nozzle tip's flat."""
CONE_DRAW_HEIGHT_MM: Final = 3.0
"""How tall the drawn clearance cone is: enough to see it next to the nozzle."""


def nozzle_tip(meshes: Sequence[TriMesh]) -> NDArray[np.float64]:
    """Where the nozzle tip is in a print-head model, mm (3,).

    Context:
        The tip is the lowest point of the model (Z up). Its flat end shows up as
        several vertices at the same height, so the tip is the centre of the
        bounding box of every vertex within ``TIP_BAND_MM`` of the minimum.

    Raises:
        ValueError: If there are no vertices.
    """
    vertices = [m.vertices for m in meshes if len(m.vertices)]
    if not vertices:
        raise ValueError("the print-head model has no vertices")
    v = np.vstack(vertices)
    z_min = float(v[:, 2].min())
    flat = v[v[:, 2] <= z_min + TIP_BAND_MM]
    centre = (flat[:, :2].min(axis=0) + flat[:, :2].max(axis=0)) / 2.0
    return np.array([centre[0], centre[1], z_min], dtype=np.float64)


def tip_local(meshes: Sequence[TriMesh]) -> list[TriMesh]:
    """The meshes moved so that the nozzle tip is at the origin."""
    tip = nozzle_tip(meshes)
    return [TriMesh(m.vertices - tip, m.faces) for m in meshes]


def _disc(
    radius: float, z: float, thickness: float, segments: int = 48, top_radius: float | None = None
) -> TriMesh:
    """A closed disc (a short cylinder) of ``radius`` whose underside is at ``z``, mm.

    With ``top_radius`` the upper face has that radius instead (a cone's frustum).
    """
    angles = np.linspace(0.0, 2.0 * np.pi, segments, endpoint=False)
    ring = np.stack([np.cos(angles), np.sin(angles)], axis=1)
    bottom = np.column_stack([ring * radius, np.full(segments, z)])
    top = np.column_stack(
        [ring * (radius if top_radius is None else top_radius), np.full(segments, z + thickness)]
    )
    centres = np.array([[0.0, 0.0, z], [0.0, 0.0, z + thickness]])
    vertices = np.vstack([bottom, top, centres])
    i = np.arange(segments)
    j = (i + 1) % segments
    lo, hi = 2 * segments, 2 * segments + 1
    faces = np.vstack(
        [
            np.column_stack([np.full(segments, lo), j, i]),  # underside
            np.column_stack([np.full(segments, hi), segments + i, segments + j]),  # top
            np.column_stack([i, j, segments + j]),  # side
            np.column_stack([i, segments + j, segments + i]),
        ]
    ).astype(np.int32)
    return TriMesh(vertices.astype(np.float64), faces)


def placeholder_head(machine: MachineConfig) -> list[TriMesh]:
    """A flat stand-in print head for a machine with no CAD model, tip at the origin.

    Context:
        Owner (2026-12-06), for a printer whose head isn't measured: show the clearance
        characteristics "offset but flat" on the 3D toolhead, so it's visible that
        the machine's values are used. Two flat plates: the heater block's
        underside at ``nozzle_height_mm`` above the tip, as wide as the clearance
        cone is there, and the gantry rod's underside at ``height_to_rod_mm``,
        ``dist_to_rod_mm`` in radius. The clearance cone is drawn under them as
        usual (``clearance_cone_mesh``).

    Returns:
        The plates as meshes (graphics only), or an empty list if the toolhead's
        cone isn't usable.
    """
    toolhead = machine.toolheads[0]
    try:
        cone = ClearanceCone.of(toolhead)
    except ClearanceError:
        return []
    clearance = toolhead.clearance
    block_z = toolhead.nozzle_height_mm
    block_radius = cone.radius_at(block_z)
    return [
        _disc(block_radius, block_z, PLACEHOLDER_THICKNESS_MM),
        _disc(clearance.dist_to_rod_mm, clearance.height_to_rod_mm, PLACEHOLDER_THICKNESS_MM),
    ]


def shaped_head(toolhead: ExtruderToolhead) -> list[TriMesh]:
    """The head parts of a toolhead's config as meshes, plus its nozzle; tip at the origin.

    Context:
        ADR-0023. What is drawn is exactly what the collision check tests, except the
        nozzle: the config has no part for it, so it is drawn from the cone's start
        radius (the tip's flat) up to the heater block.

    Returns:
        The nozzle first, then the parts in config order; empty without parts.
    """
    if not toolhead.shape:
        return []
    start = toolhead.clearance.cone_start_radius_mm
    radius = toolhead.nozzle_diameter_mm / 2.0 if start is None else start
    height = max(toolhead.nozzle_height_mm, PLACEHOLDER_THICKNESS_MM)
    nozzle = _disc(radius, 0.0, height, top_radius=radius + NOZZLE_FLANK * height)
    return [nozzle, *(TriMesh(*part_mesh(part)) for part in toolhead.shape)]


def head_meshes(machine: MachineConfig, model: Sequence[TriMesh]) -> list[TriMesh]:
    """The head graphic for ``machine``, tip at the origin.

    Returns:
        The CAD ``model`` if it is that machine's head; otherwise the head parts from
        its config (a user's copy made before the built-in had parts shows the
        built-in's); otherwise the flat stand-in.
    """
    if (machine.based_on or machine.id) in HEAD_MODEL_MACHINES:
        return list(model)
    toolhead = machine.toolheads[0]
    if not toolhead.shape and machine.based_on is not None:
        base = builtin_machine_configs().get(machine.based_on)
        toolhead = toolhead if base is None else base.toolheads[0]
    return shaped_head(toolhead) or placeholder_head(machine)


def load_toolhead_model(path: Path = TOOLHEAD_MODEL) -> list[TriMesh] | str:
    """Import the print-head model (in the worker) and centre it on its tip.

    Returns:
        The tip-local meshes, or a short message if there is no model or it can't
        be read (the cone is still drawn without it).
    """
    if not path.is_file():
        return "no print-head model in this installation; showing the clearance cone only"
    try:
        result: ImportResult = import_file(path, up_axis="Z")
    except ModelImportError as exc:
        return f"the print-head model couldn't be loaded ({exc}); showing the cone only"
    return tip_local([body.mesh for body in result.bodies])


def clearance_cone_mesh(
    machine: MachineConfig,
) -> tuple[NDArray[np.float32], NDArray[np.int32]] | None:
    """The first toolhead's clearance cone as a mesh, or None if it isn't measured."""
    try:
        cone = ClearanceCone.of(machine.toolheads[0])
    except ClearanceError:
        return None
    return cone.cone_mesh(CONE_DRAW_HEIGHT_MM)
