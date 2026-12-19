"""Import worker: opens one untrusted CAD or mesh file in a separate process.

Context:
    docs/conventions/security.md: untrusted CAD is parsed in a worker process with a
    timeout, so a crash, hang or exploit in OCCT or trimesh cannot take down the UI.
    ``io.importer`` starts this module as ``python -I -m anticline.io.import_worker
    <input> <out_dir> <up_axis>`` (no shell). It writes, into ``out_dir``:

    - ``body_<i>_vertices.npy`` float64 (n, 3), ``body_<i>_faces.npy`` int32 (m, 3),
      ``body_<i>_face_ids.npy`` int32 (m,) per body (``np.save``, never pickle);
    - ``manifest.json`` describing the bodies, or ``error.json`` and exit code 2.

    The parent treats everything here as untrusted output and validates it.
    Packaging note (S20): a frozen exe needs its own worker entry instead of ``-m``.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Final, Literal

import msgspec
import numpy as np
from numpy.typing import NDArray

MESH_SUFFIXES: Final = (".stl", ".obj", ".3mf")
MAX_TRIANGLES: Final = 20_000_000
"""Total triangles a single import may produce."""
MANIFEST_SCHEMA_VERSION: Final = 1

type UpAxis = Literal["Z", "Y"]


class BodyRecord(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    """One body in the manifest (array files live next to it)."""

    name: str
    kind: Literal["solid", "surface"]
    vertices: str
    faces: str
    face_ids: str


class Manifest(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    """What the worker produced."""

    schema_version: int
    source: str
    up_axis: Literal["Z", "Y"]
    bodies: tuple[BodyRecord, ...]
    warnings: tuple[str, ...] = ()


class ErrorReport(msgspec.Struct, frozen=True):
    """Why the import failed (written as error.json)."""

    message: str


def y_up_to_z_up(vertices: NDArray[np.float64]) -> NDArray[np.float64]:
    """Rotate +90° about X so a Y-up file stands upright: (x, y, z) -> (x, -z, y)."""
    out = np.empty_like(vertices)
    out[:, 0] = vertices[:, 0]
    out[:, 1] = -vertices[:, 2]
    out[:, 2] = vertices[:, 1]
    return out


def _cad_bodies(
    path: Path,
) -> list[
    tuple[
        str, Literal["solid", "surface"], NDArray[np.float64], NDArray[np.int32], NDArray[np.int32]
    ]
]:
    from anticline.io.step_mesh import read_cad_shape, split_bodies, tessellate_shape

    shape = read_cad_shape(path)
    parts = split_bodies(shape)
    out = []
    for i, (kind, body) in enumerate(parts):
        mesh, face_ids = tessellate_shape(body)
        name = path.stem if len(parts) == 1 else f"{path.stem} {kind} {i + 1}"
        out.append((name, kind, mesh.vertices, mesh.faces, face_ids))
    return out


def _mesh_bodies(
    path: Path,
) -> list[
    tuple[
        str, Literal["solid", "surface"], NDArray[np.float64], NDArray[np.int32], NDArray[np.int32]
    ]
]:
    import trimesh
    from trimesh.resolvers import Resolver

    class _NoReferences(Resolver):
        """Refuse every file a model references (MTL, textures): geometry only.

        trimesh would otherwise resolve referenced names relative to the model; a UNC
        name (a network share path) makes Windows contact that host and can leak the
        user's NTLM hash (SEC-015).
        """

        def __init__(self) -> None:
            pass

        def get(self, key: str) -> bytes:
            raise FileNotFoundError(f"referenced files are not loaded: {key!r}")

        def write(self, name: str, data: object) -> None:
            raise PermissionError("the import worker never writes through a resolver")

        def namespaced(self, namespace: str) -> Resolver:
            return self

        def keys(self) -> list[str]:
            return []

    loaded = trimesh.load(str(path), force="scene", resolver=_NoReferences())
    if isinstance(loaded, trimesh.Scene):
        meshes = [g for g in loaded.dump() if isinstance(g, trimesh.Trimesh)]
    else:
        meshes = [loaded] if isinstance(loaded, trimesh.Trimesh) else []
    out = []
    for i, mesh in enumerate(meshes):
        vertices = np.asarray(mesh.vertices, dtype=np.float64)
        faces = np.asarray(mesh.faces, dtype=np.int32)
        kind: Literal["solid", "surface"] = "solid" if _is_closed(faces) else "surface"
        name = path.stem if len(meshes) == 1 else f"{path.stem} {i + 1}"
        out.append((name, kind, vertices, faces, np.full(len(faces), -1, dtype=np.int32)))
    return out


def _is_closed(faces: NDArray[np.int32]) -> bool:
    """True if every edge is shared by an even number of triangles (no open edges).

    Context:
        S20 test models: trimesh's ``is_watertight`` also demands that every edge has exactly
        two triangles, so a closed model whose shells touch along an edge (3DBenchy
        has a few hundred such edges, a large mesh two) was read as an open surface.
        Closed is what matters for a solid; ``slicing.geometry`` splits touching
        shells before handing them to manifold3d.
    """
    if len(faces) == 0:
        return False
    edges = np.sort(faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1)
    _unique, counts = np.unique(edges, axis=0, return_counts=True)
    return bool(np.all(counts % 2 == 0))


def run(source: Path, out_dir: Path, up_axis: UpAxis) -> Manifest:
    """Read ``source`` and write the bodies' arrays into ``out_dir``.

    Raises:
        ValueError: If the format is unsupported, nothing could be read, or the file
            has more than ``MAX_TRIANGLES`` triangles.
    """
    suffix = source.suffix.lower()
    bodies = _mesh_bodies(source) if suffix in MESH_SUFFIXES else _cad_bodies(source)
    if not bodies:
        raise ValueError("the file contains no bodies")
    total = sum(len(f) for _n, _k, _v, f, _i in bodies)
    if total > MAX_TRIANGLES:
        raise ValueError(f"the file has {total} triangles; the limit is {MAX_TRIANGLES}")
    records = []
    for i, (name, kind, vertices, faces, face_ids) in enumerate(bodies):
        v = y_up_to_z_up(vertices) if up_axis == "Y" else vertices
        names = {part: f"body_{i}_{part}.npy" for part in ("vertices", "faces", "face_ids")}
        np.save(
            out_dir / names["vertices"],
            np.ascontiguousarray(v, dtype=np.float64),
            allow_pickle=False,
        )
        np.save(
            out_dir / names["faces"],
            np.ascontiguousarray(faces, dtype=np.int32),
            allow_pickle=False,
        )
        np.save(
            out_dir / names["face_ids"],
            np.ascontiguousarray(face_ids, dtype=np.int32),
            allow_pickle=False,
        )
        records.append(BodyRecord(name=name[:200], kind=kind, **names))
    return Manifest(
        schema_version=MANIFEST_SCHEMA_VERSION,
        source=source.name,
        up_axis=up_axis,
        bodies=tuple(records),
    )


def main(argv: list[str]) -> int:
    """Entry point: ``<input> <out_dir> <Z|Y>``; returns the exit code."""
    if len(argv) != 3 or argv[2] not in ("Z", "Y"):
        if sys.stderr is not None:  # None under pythonw-like launches
            sys.stderr.write(
                "usage: python -m anticline.io.import_worker <input> <out_dir> <Z|Y>\n"
            )
        return 64
    source, out_dir = Path(argv[0]), Path(argv[1])
    up_axis: UpAxis = "Y" if argv[2] == "Y" else "Z"
    try:
        manifest = run(source, out_dir, up_axis)
    except Exception as exc:  # process boundary: report any failure to the parent
        message = f"{type(exc).__name__}: {exc}"[:2000]
        (out_dir / "error.json").write_bytes(msgspec.json.encode(ErrorReport(message)))
        return 2
    (out_dir / "manifest.json").write_bytes(msgspec.json.encode(manifest))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
