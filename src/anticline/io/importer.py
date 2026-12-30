"""Import CAD and mesh files through a contained worker process (S5 step 2).

Context:
    The only way a user-chosen file reaches OCCT or trimesh. ``import_file`` runs
    ``io.import_worker`` through ``io.worker_process.run_contained`` (isolated base
    interpreter, memory cap, tree kill, bounded output, timeout; SEC-013) and reads
    back what it wrote. That output came from a process that parsed untrusted data,
    so it is validated like untrusted input (SEC-014):

    - the manifest is size-capped, strict JSON with a checked ``schema_version``;
    - array files must be the worker's own plain names, regular files (no links)
      inside the temporary folder;
    - each ``.npy`` header is checked (dtype, shape, file size) **before** loading, so a
      lying header cannot trigger a huge allocation; arrays load without pickle;
    - vertices must be finite and face indices inside the vertex range;
    - body count and total triangles are capped here too, before the arrays load;
    - the arrays are read-only, since copies of a body share them;
    - names and messages are stripped of control characters and length-capped.

    The up-axis conversion (ADR-0004) happens in the worker; bodies come back Z-up.
"""

from __future__ import annotations

import os
import re
import stat
import threading
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

import msgspec
import numpy as np
from numpy.typing import NDArray

from anticline.core.jsonfile import JsonFileError, decode_json, read_bounded
from anticline.io.import_worker import (
    MANIFEST_SCHEMA_VERSION,
    MAX_TRIANGLES,
    MESH_SUFFIXES,
    ErrorReport,
    Manifest,
)
from anticline.io.step_mesh import CAD_SUFFIXES, TriMesh
from anticline.io.worker_process import (
    DEFAULT_MEMORY_LIMIT,
    WorkerCancelledError,
    WorkerTimeoutError,
    run_contained,
    worker_command,
    working_folder,
)

SUPPORTED_SUFFIXES: Final = tuple(CAD_SUFFIXES) + MESH_SUFFIXES
MAX_INPUT_BYTES: Final = 1 << 30
"""Largest file offered to the worker (1 GiB)."""
MAX_BODIES: Final = 10_000
MAX_NAME_CHARS: Final = 200
MAX_WARNINGS: Final = 20
DEFAULT_TIMEOUT_S: Final = 180.0
_ARRAY_NAME = re.compile(r"^body_\d{1,6}_(vertices|faces|face_ids)\.npy\Z")
_MANIFEST_DECODER: Final = msgspec.json.Decoder(Manifest)
_ERROR_DECODER: Final = msgspec.json.Decoder(ErrorReport)
_REPARSE_POINT: Final = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


class ModelImportError(Exception):
    """The file could not be imported; ``str()`` is a message safe to show the user."""


class ImportTimeoutError(ModelImportError):
    """The import took too long and was stopped."""


class ImportCancelledError(ModelImportError):
    """The import was stopped because ``cancel`` was set."""


@dataclass(frozen=True, slots=True)
class ImportedBody:
    """One body read from a file (Z-up, mm, in the file's own frame).

    Attributes:
        name: Suggested display name (sanitized).
        kind: "solid" or "surface" (open geometry, anchor candidates).
        mesh: Triangles.
        face_ids: Source B-rep face per triangle, int32 (m,); -1 for mesh files.
    """

    name: str
    kind: Literal["solid", "surface"]
    mesh: TriMesh
    face_ids: NDArray[np.int32]


@dataclass(frozen=True, slots=True)
class ImportResult:
    """Everything one import produced."""

    source: Path
    up_axis: Literal["Z", "Y"]
    bodies: tuple[ImportedBody, ...]
    warnings: tuple[str, ...] = ()


def clean_text(text: str, limit: int = MAX_NAME_CHARS) -> str:
    """Drop control and format characters (incl. bidi overrides) and cap the length."""
    kept = "".join(ch for ch in text if unicodedata.category(ch) not in {"Cc", "Cf"})
    return kept.strip()[:limit]


def _checked_array_path(folder: Path, name: str) -> Path:
    if not _ARRAY_NAME.match(name):
        raise ModelImportError(f"the import worker returned an unexpected file name {name[:60]!r}")
    path = folder / name
    try:
        info = os.lstat(path)
    except OSError as exc:
        raise ModelImportError(f"the import worker's output {name} is missing") from exc
    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & _REPARSE_POINT:
        raise ModelImportError(f"the import worker's output {name} is not a plain file")
    return path


def _load_array(
    folder: Path, name: str, dtype: np.dtype[np.generic], columns: int | None, max_rows: int
) -> NDArray[np.generic]:
    """Check the ``.npy`` header against expectations and the file size, then load it read-only."""
    path = _checked_array_path(folder, name)
    try:
        with path.open("rb") as f:
            version = np.lib.format.read_magic(f)
            if version == (1, 0):
                shape, fortran, header_dtype = np.lib.format.read_array_header_1_0(f)
            elif version == (2, 0):
                shape, fortran, header_dtype = np.lib.format.read_array_header_2_0(f)
            else:
                raise ModelImportError(
                    f"the import worker's output {name} has an unsupported format"
                )
            header_end = f.tell()
            size = f.seek(0, os.SEEK_END)
        if header_dtype != dtype or fortran:
            raise ModelImportError(f"the import worker's output {name} has the wrong data type")
        if (columns is None and len(shape) != 1) or (
            columns is not None and (len(shape) != 2 or shape[1] != columns)
        ):
            raise ModelImportError(f"the import worker's output {name} has the wrong shape {shape}")
        rows = int(shape[0])
        if rows > max_rows or size != header_end + rows * (columns or 1) * dtype.itemsize:
            raise ModelImportError(f"the import worker's output {name} is the wrong size")
        array = np.load(path, allow_pickle=False)
        array.setflags(write=False)
    except (ValueError, OSError, MemoryError) as exc:
        raise ModelImportError(f"the import worker's output {name} is unreadable: {exc}") from exc
    result: NDArray[np.generic] = array
    return result


def read_worker_output(
    folder: Path,
    source: Path,
    up_axis: Literal["Z", "Y"] = "Z",
    max_triangles: int | None = None,
) -> ImportResult:
    """Validate and load what the worker wrote into ``folder``.

    Args:
        folder: The worker's output folder.
        source: The imported file (for the result and messages).
        up_axis: The up axis the parent asked for (not trusted from the manifest).
        max_triangles: Most triangles to accept; None for ``MAX_TRIANGLES``.

    Raises:
        ModelImportError: If the manifest or any array is missing or malformed, or the
            import is larger than the caps.
    """
    try:
        manifest_path = checked_worker_file(folder, "manifest.json")
        data = read_bounded(manifest_path, max_bytes=1 << 20)
        manifest = decode_json(_MANIFEST_DECODER, data, source="import manifest", max_bytes=1 << 20)
    except JsonFileError as exc:
        raise ModelImportError(
            f"the import worker returned no usable result ({exc.message})"
        ) from exc
    most = MAX_TRIANGLES if max_triangles is None else max_triangles
    if manifest.schema_version != MANIFEST_SCHEMA_VERSION:
        raise ModelImportError("the import worker returned an unexpected result version")
    if not manifest.bodies or len(manifest.bodies) > MAX_BODIES:
        raise ModelImportError(
            f"the file has {len(manifest.bodies)} bodies (1 to {MAX_BODIES} supported)"
        )
    bodies = []
    triangles = 0
    for record in manifest.bodies:
        name = clean_text(record.name) or source.stem
        vertices = _load_array(folder, record.vertices, np.dtype(np.float64), 3, 3 * most)
        faces = _load_array(folder, record.faces, np.dtype(np.int32), 3, 3 * most)
        face_ids = _load_array(folder, record.face_ids, np.dtype(np.int32), None, 3 * most)
        triangles += len(faces)
        if triangles > most:
            raise ModelImportError(f"the file has more than {most} triangles")
        if len(faces) == 0 or len(face_ids) != len(faces):
            raise ModelImportError(f"body {name!r} has no triangles or mismatched face ids")
        if not np.all(np.isfinite(vertices)):
            raise ModelImportError(f"body {name!r} has non-finite coordinates")
        if int(faces.min()) < 0 or int(faces.max()) >= len(vertices) or int(face_ids.min()) < -1:
            raise ModelImportError(f"body {name!r} has out-of-range indices")
        mesh = TriMesh(vertices.astype(np.float64, copy=False), faces.astype(np.int32, copy=False))
        bodies.append(ImportedBody(name, record.kind, mesh, face_ids.astype(np.int32, copy=False)))
    warnings = tuple(clean_text(w, 300) for w in manifest.warnings[:MAX_WARNINGS])
    return ImportResult(source, up_axis, tuple(bodies), warnings)


def checked_worker_file(folder: Path, name: str) -> Path:
    """A file with a fixed name that a worker wrote; it must be a plain file, not a link.

    Raises:
        JsonFileError: If it is missing or not a plain file.
    """
    path = folder / name
    try:
        info = os.lstat(path)
    except OSError as exc:
        raise JsonFileError(str(path), "missing") from exc
    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & _REPARSE_POINT:
        raise JsonFileError(str(path), "not a plain file")
    return path


def worker_error(folder: Path) -> str | None:
    """Why a worker failed (its ``error.json``), safe to show, or None if it didn't say."""
    try:
        path = checked_worker_file(folder, "error.json")
        report = decode_json(
            _ERROR_DECODER, read_bounded(path, max_bytes=8192), source="error", max_bytes=8192
        )
    except JsonFileError:
        return None
    return clean_text(report.message, 500)


def import_file(
    path: Path,
    *,
    up_axis: Literal["Z", "Y"] = "Z",
    timeout_s: float = DEFAULT_TIMEOUT_S,
    memory_limit: int = DEFAULT_MEMORY_LIMIT,
    max_triangles: int | None = None,
    cancel: threading.Event | None = None,
) -> ImportResult:
    """Import a STEP, IGES, BREP, STL, OBJ or 3MF file.

    Args:
        path: The file to import (untrusted).
        up_axis: "Z" (default) or "Y" for Y-up exports (ADR-0004).
        timeout_s: Longest the worker may run.
        memory_limit: Most memory the worker may commit, bytes.
        max_triangles: Most triangles to accept; None for ``MAX_TRIANGLES``.
        cancel: Set it to stop the import early.

    Returns:
        The bodies, Z-up, in the file's own frame (placement is the caller's job).

    Raises:
        ModelImportError: If the file is unsupported, too large, the worker fails, runs
            out of memory or time (``ImportTimeoutError``) or is cancelled
            (``ImportCancelledError``), or its output is invalid. The message is safe
            to show the user.
    """
    label = clean_text(path.name, 120) or "file"
    if path.suffix.lower() not in SUPPORTED_SUFFIXES:
        raise ModelImportError(
            f"{label}: unsupported file type (use {', '.join(SUPPORTED_SUFFIXES)})"
        )
    try:
        source = path.resolve()
        size = source.stat().st_size
    except (OSError, ValueError) as exc:
        raise ModelImportError(f"{label}: cannot read the file") from exc
    if not source.is_file() or size > MAX_INPUT_BYTES:
        raise ModelImportError(
            f"{label}: not a regular file, or larger than {MAX_INPUT_BYTES >> 20} MiB"
        )
    with working_folder("anticline-import-") as folder:
        command = worker_command("anticline.io.import_worker", [str(source), str(folder), up_axis])
        try:
            result = run_contained(
                command,
                cwd=folder,
                timeout_s=timeout_s,
                memory_limit=memory_limit,
                cancel=cancel,
            )
        except WorkerCancelledError as exc:
            raise ImportCancelledError(f"{label}: the import was stopped") from exc
        except WorkerTimeoutError as exc:
            raise ImportTimeoutError(
                f"{label}: import took longer than {timeout_s:g} s and was stopped"
            ) from exc
        except (OSError, ValueError) as exc:
            raise ModelImportError(
                f"{label}: the import worker could not be started ({exc})"
            ) from exc
        if result.returncode != 0:
            message = worker_error(folder)
            if message:
                raise ModelImportError(f"{label}: {message}")
            tail = clean_text(
                result.stderr_tail.strip().splitlines()[-1]
                if result.stderr_tail.strip()
                else "no details",
                300,
            )
            code = result.returncode
            raise ModelImportError(
                f"{label}: the import worker stopped (code {code}, possibly out of memory): {tail}"
            )
        return read_worker_output(folder, source, up_axis, max_triangles)
