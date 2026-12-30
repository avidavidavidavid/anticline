"""Write the parts on a plate to one STL or STEP file, placed as on the bed.

Context:
    "Export models" in the Export menu (owner, 2026-12-30), to take a plate's parts into
    CAD or another slicer.

    - **STL** holds the triangles Anticline slices, so every part can be exported.
    - **STEP** holds the exact CAD shapes. The part's original file is opened again for
      that, in a contained worker (``io.export_worker``). A part from a mesh file (STL,
      OBJ, 3MF) has no such shape; it is left out and named in the result.

    A placed copy of the same body is a part of its own in both.
"""

from __future__ import annotations

import struct
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import msgspec
import numpy as np
from numpy.typing import NDArray

from anticline import __version__
from anticline.core.jsonfile import JsonFileError, read_bounded, write_atomic
from anticline.io.export_worker import EXPORT_SCHEMA_VERSION, STEP_NAME, ExportJob, PartJob
from anticline.io.importer import checked_worker_file, clean_text, worker_error
from anticline.io.step_mesh import CAD_SUFFIXES
from anticline.io.worker_process import (
    DEFAULT_MEMORY_LIMIT,
    WorkerCancelledError,
    WorkerOutputError,
    WorkerTimeoutError,
    run_contained,
    worker_command,
    working_folder,
)
from anticline.model.body import Body

MODEL_SUFFIXES: Final = (".step", ".stp", ".stl")
MAX_STEP_BYTES: Final = 256 << 20
"""Largest STEP file (256 MiB). The worker is stopped when it writes more: a big CAD part
copied a thousand times would otherwise fill the disk (security review, 2026-12-30)."""
STL_CHUNK: Final = 1 << 20
"""Triangles turned into STL records at a time, to bound the memory."""
DEFAULT_TIMEOUT_S: Final = 180.0

_Y_UP: Final = np.array(
    [[1.0, 0.0, 0.0, 0.0], [0.0, 0.0, -1.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 0.0, 1.0]]
)
"""What the import did to a Y-up file: (x, y, z) -> (x, -z, y) (``y_up_to_z_up``)."""

_STL_TRIANGLE: Final = np.dtype(
    [("normal", "<f4", (3,)), ("corners", "<f4", (3, 3)), ("attribute", "<u2")]
)
"""One triangle of a binary STL file, 50 bytes."""


class ModelExportError(Exception):
    """The models could not be exported; ``str()`` is a message safe to show the user."""


@dataclass(frozen=True, slots=True)
class ModelExport:
    """What an export wrote.

    Attributes:
        parts: How many parts are in the file.
        left_out: Names of the parts that have no CAD shape (STEP only).
    """

    parts: int
    left_out: tuple[str, ...] = ()


def cad_source(body: Body, sources: Mapping[str, Path]) -> Path | None:
    """The CAD file ``body`` came from, or None if it has no exact shape."""
    if body.source is None:
        return None
    path = sources.get(body.source.file)
    return path if path is not None and path.suffix.lower() in CAD_SUFFIXES else None


def export_models(
    bodies: Sequence[Body],
    sources: Mapping[str, Path],
    path: Path,
    *,
    work_dir: Path | None = None,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    memory_limit: int = DEFAULT_MEMORY_LIMIT,
    cancel: threading.Event | None = None,
) -> ModelExport:
    """Write ``bodies`` to ``path``, as STEP or STL depending on its suffix.

    Args:
        bodies: The parts to write, in this order.
        sources: The files the parts came from, by ``SourceRef.file``.
        path: Destination; replaced if it exists, and left alone if anything fails.
        work_dir: Where the worker's temporary folder goes. The app gives its session
            folder, which is cleaned up at the next start even after a crash. None for
            the system's temporary folder.
        timeout_s: Longest the STEP worker may run.
        memory_limit: Most memory it may commit, bytes.
        cancel: Set it to stop the STEP worker early.

    Raises:
        ModelExportError: If there is nothing to write, or it can't be written.
    """
    if not bodies:
        raise ModelExportError("There are no parts on this plate.")
    suffix = path.suffix.lower()
    if suffix not in MODEL_SUFFIXES:
        raise ModelExportError(f"Unsupported file type (use {', '.join(MODEL_SUFFIXES)}).")
    left_out: tuple[str, ...] = ()
    if suffix == ".stl":
        data = stl_bytes(bodies)
    else:
        found = [(body, cad_source(body, sources)) for body in bodies]
        cad = [(body, source) for body, source in found if source is not None]
        left_out = tuple(body.name for body, source in found if source is None)
        if not cad:
            raise ModelExportError(
                "None of these parts came from a CAD file, so there is no exact shape to "
                "write. Export them as STL."
            )
        data = _step_bytes(cad, work_dir, timeout_s, memory_limit, cancel)
    try:
        write_atomic(path, data)
    except JsonFileError as exc:
        raise ModelExportError(f"The file could not be written: {exc.message}") from exc
    return ModelExport(len(bodies) - len(left_out), left_out)


def stl_bytes(bodies: Sequence[Body]) -> bytes:
    """The placed triangles of ``bodies`` as one binary STL file.

    Complexity:
        O(triangles), vectorized. A corner shared by several triangles is rounded to
        float32 the same way in each, so a closed part stays closed.
    """
    count = sum(len(body.mesh.faces) for body in bodies)
    # A reader takes a file that starts with "solid" for a text STL.
    header = f"Anticline {__version__}".encode("ascii", "replace")[:80].ljust(80, b"\0")
    out = bytearray(header + struct.pack("<I", count))
    for body in bodies:
        vertices = body.world_vertices()
        for k in range(0, len(body.mesh.faces), STL_CHUNK):
            out += _stl_records(vertices[body.mesh.faces[k : k + STL_CHUNK]])
    return bytes(out)


def _stl_records(corners: NDArray[np.float64]) -> bytes:
    """Triangles with the corners (n, 3, 3), mm, as binary STL records."""
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    lengths = np.linalg.norm(normals, axis=1, keepdims=True)
    records = np.zeros(len(corners), dtype=_STL_TRIANGLE)
    records["normal"] = np.divide(normals, lengths, out=np.zeros_like(normals), where=lengths > 0.0)
    records["corners"] = corners
    return records.tobytes()


def _step_bytes(
    parts: Sequence[tuple[Body, Path]],
    work_dir: Path | None,
    timeout_s: float,
    memory_limit: int,
    cancel: threading.Event | None,
) -> bytes:
    """The parts as a STEP file, written by the contained worker."""
    job = ExportJob(
        schema_version=EXPORT_SCHEMA_VERSION,
        parts=tuple(_part_job(body, source) for body, source in parts),
    )
    too_large = f"The STEP file would be larger than {MAX_STEP_BYTES >> 20} MiB. Use STL instead."
    with working_folder("anticline-export-", work_dir) as folder:
        job_path = folder / "job.json"
        try:
            job_path.write_bytes(msgspec.json.encode(job))
            result = run_contained(
                worker_command("anticline.io.export_worker", [str(job_path), str(folder)]),
                cwd=folder,
                timeout_s=timeout_s,
                memory_limit=memory_limit,
                cancel=cancel,
                max_folder_bytes=MAX_STEP_BYTES,
            )
        except WorkerCancelledError as exc:
            raise ModelExportError("The export was stopped.") from exc
        except WorkerOutputError as exc:
            raise ModelExportError(too_large) from exc
        except WorkerTimeoutError as exc:
            raise ModelExportError(
                f"The export took longer than {timeout_s:g} s and was stopped."
            ) from exc
        except (OSError, ValueError) as exc:
            raise ModelExportError(f"The export could not be started: {exc}") from exc
        if result.returncode != 0:
            reason = worker_error(folder) or f"the export worker stopped (code {result.returncode})"
            raise ModelExportError(f"The STEP file could not be made: {reason}")
        try:
            data = read_bounded(checked_worker_file(folder, STEP_NAME), max_bytes=MAX_STEP_BYTES)
        except JsonFileError as exc:
            raise ModelExportError(f"The STEP file could not be read back: {exc.message}") from exc
    if len(data) > MAX_STEP_BYTES:
        raise ModelExportError(too_large)
    return data


def _part_job(body: Body, source: Path) -> PartJob:
    """What the worker needs to know about one part."""
    if body.source is None:
        raise ValueError(f"{body.name} has no source file")
    matrix = body.transform.matrix
    if body.source.up_axis == "Y":
        matrix = matrix @ _Y_UP
    return PartJob(
        # A backslash starts a control sequence in a STEP text, and OpenCascade doesn't
        # escape all of them.
        name=clean_text(body.name).replace("\\", "/") or "part",
        source=str(source.resolve()),
        body_index=body.source.body_index,
        matrix=tuple(float(v) for v in matrix.ravel()),
    )
