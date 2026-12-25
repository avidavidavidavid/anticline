"""Realistic print heads for Preview: coloured meshes packaged with the UI (ADR-0024).

Context:
    The parts in a printer's config (``HeadPart``) are plain solids made for the
    collision check. These meshes are what the head looks like: drawn from the owner's
    photos by ``tools/head_models`` and only ever drawn, never checked. They follow the
    measured undersides, so nothing drawn reaches lower, seen from the nozzle, than what
    is checked; ``tests/ui/test_head_look.py`` holds them to that.

File format:
    See ``tools/head_models/build.py``. The files are ours and packaged, not user input,
    but they are still read without pickle.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Final

import numpy as np
from numpy.typing import NDArray

from anticline.machine.config import MachineConfig
from anticline.machine.configfile import builtin_machine_configs, head_shape
from anticline.ui.assets import asset_bytes

HEAD_LOOKS: Final = frozenset({"bambu_p1s", "bambu_h2d"})
"""Built-in machines with a packaged head model, ``assets/heads/<id>.npz``."""
UNITS_PER_MM: Final = 200.0
"""Vertices are stored in steps of 1/200 mm."""


@dataclass(frozen=True, slots=True)
class HeadLook:
    """One coloured print head, nozzle tip at the origin.

    Attributes:
        vertices: Corner positions, float32 (n, 3), mm.
        normals: Unit normals for shading, float32 (n, 3).
        colors: sRGB colours, float32 (n, 3), 0 to 1.
        solid: Triangles of the opaque pieces, int32 (m, 3).
        glass: Triangles of see-through covers, int32 (k, 3); often none.
    """

    vertices: NDArray[np.float32]
    normals: NDArray[np.float32]
    colors: NDArray[np.float32]
    solid: NDArray[np.int32]
    glass: NDArray[np.int32]


def load_head_look(machine_id: str) -> HeadLook:
    """Read a packaged head model.

    Args:
        machine_id: One of ``HEAD_LOOKS``.

    Raises:
        FileNotFoundError: If there is no model for that machine.
    """
    with np.load(io.BytesIO(asset_bytes(f"heads/{machine_id}.npz")), allow_pickle=False) as data:
        faces = data["faces"].astype(np.int32)
        solid = len(faces) - int(data["glass"])
        normals = data["normals"].astype(np.float32)
        lengths = np.linalg.norm(normals, axis=1, keepdims=True)
        return HeadLook(
            vertices=data["vertices"].astype(np.float32) / np.float32(UNITS_PER_MM),
            normals=normals / np.maximum(lengths, np.float32(1.0)),
            colors=data["colors"].astype(np.float32) / np.float32(255.0),
            solid=faces[:solid],
            glass=faces[solid:],
        )


def head_look(machine: MachineConfig) -> HeadLook | None:
    """The realistic head for ``machine``, or None if there is none that fits.

    Context:
        A user's copy of a built-in printer shows the built-in's head. But if the copy
        has head parts of its own, its head is a different one, and drawing the
        standard head would show something else than what is checked.
    """
    machine_id = machine.based_on or machine.id
    if machine_id not in HEAD_LOOKS:
        return None
    if head_shape(machine) != builtin_machine_configs()[machine_id].toolheads[0].shape:
        return None
    return load_head_look(machine_id)
