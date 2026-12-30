"""The ``.anticline`` project file: a zip with ``project.json`` and the source CAD files.

Context:
    Owner decision (S5): a project embeds copies of its source files, so it travels
    intact (like a 3MF). Layout:

    - ``project.json``: ``ProjectDoc`` (strict msgspec, ``schema_version``);
    - ``sources/<n><suffix>``: the original STEP/IGES/BREP/STL/OBJ bytes.

    Opening re-imports each embedded source through the contained import worker
    (``io.importer``) and re-applies the saved placements, so CAD fidelity is kept and
    there is only one geometry parsing path.

    Project files are untrusted input (docs/conventions/security.md). Reading never
    extracts the archive wholesale: only ``project.json`` and the sources it lists are
    read, by exact name; entry count, sizes and compression ratio are capped and
    enforced while streaming; each source's SHA-256 is checked; sources are written to
    our own folder under our own names. Project files never trigger commands.
"""

from __future__ import annotations

import hashlib
import os
import re
import struct
import tempfile
import zipfile
import zlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, BinaryIO, Final, Literal

import msgspec

from anticline.core.jsonfile import JsonFileError, decode_json, encode_pretty
from anticline.io.importer import clean_text
from anticline.io.project_balance import BalanceDoc
from anticline.model.project import MAX_PLATES

PROJECT_SCHEMA_VERSION: Final = 4
"""Newest version read. 4 (2026-12-30, ADR-0030): balanced parts."""
PLATES_SCHEMA_VERSION: Final = 3
"""Written for several plates without a balanced part. 3 (2026-12-28, ADR-0027)."""
ONE_PLATE_SCHEMA_VERSION: Final = 2
"""Written while a project has one unnamed plate, so versions up to 0.1.0b5 can open it.
2 (2026-12-19, ADR-0021): bodies may be generated surfaces instead of coming from a source."""
PROJECT_SUFFIX: Final = ".anticline"
MAX_PROJECT_BYTES: Final = 2 << 30
"""Largest project file opened (2 GiB)."""
MAX_ENTRIES: Final = 1000
MAX_DIRECTORY_BYTES: Final = 1 << 20
"""Largest zip central directory read (checked before ``zipfile`` parses it; SEC-017)."""
MAX_MANIFEST_BYTES: Final = 4 << 20
MAX_SOURCE_BYTES: Final = 1 << 30
MAX_TOTAL_BYTES: Final = 2 << 30
MAX_SOURCES: Final = 64
"""Each source is re-imported on open, so their number is kept modest (SEC-019)."""
MAX_BODIES: Final = 1000
MAX_ANCHOR_IDS: Final = 1_000_000
"""Most anchor face or triangle ids one body may list (S12)."""
MAX_RATIO: Final = 200
"""Largest uncompressed/compressed size ratio accepted for an entry (zip bombs)."""
_SOURCE_MEMBER = re.compile(r"^sources/\d{1,6}\.(step|stp|iges|igs|brep|brp|stl|obj)\Z")
_HEX64 = re.compile(r"^[0-9a-f]{64}\Z")
_ID = re.compile(r"^[A-Za-z0-9_.-]{1,64}\Z")
"""Body and source ids, machine ids and plate types: short, plain identifiers.

``\\Z`` rather than ``$``, which would also accept a line break at the end.
"""
_COMPRESSION: Final = frozenset({zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED})
_EOCD: Final = struct.Struct("<4s4H2LH")
"""End of central directory record (22 bytes, then the archive comment)."""
_EOCD_SIG: Final = b"PK\x05\x06"
_ZIP64_LOCATOR_SIG: Final = b"PK\x06\x07"


class ProjectFileError(Exception):
    """A project file could not be read or written; ``str()`` is safe to show."""


class GeneratedDoc(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """A generated surface's shape and parameters (ADR-0021).

    Every number is range-checked here (the file is untrusted) and again by
    ``model.primitives.SurfaceSpec`` when the body is rebuilt; the mesh size is
    capped there, so a file can't ask for a huge mesh.
    """

    shape: Literal["plane", "wave", "dome", "barrel", "saddle", "ripple"]
    width_mm: Annotated[float, msgspec.Meta(ge=1.0, le=1000.0)]
    depth_mm: Annotated[float, msgspec.Meta(ge=1.0, le=1000.0)]
    slope_deg: Annotated[float, msgspec.Meta(ge=-60.0, le=60.0)] = 0.0
    amplitude_mm: Annotated[float, msgspec.Meta(ge=-100.0, le=100.0)] = 0.0
    wavelength_mm: Annotated[float, msgspec.Meta(ge=1.0, le=2000.0)] = 20.0
    height_mm: Annotated[float, msgspec.Meta(ge=-100.0, le=100.0)] = 0.0
    direction_deg: Annotated[float, msgspec.Meta(ge=-3600.0, le=3600.0)] = 0.0


class BodyDoc(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """One body: where it came from (a source file or a generated shape) and where it sits."""

    id: str
    name: str
    kind: Literal["solid", "surface"]
    role: Literal["part", "anchor", "modifier", "keepout"]
    source: str | None = None
    """``SourceDoc.id`` of the file the body came from; None for a generated surface."""
    body_index: int = 0
    up_axis: Literal["Z", "Y"] = "Z"
    matrix: tuple[float, ...]
    """The 4x4 placement, row-major (16 numbers)."""
    visible: bool = True
    anchor_faces: tuple[int, ...] = ()
    """B-rep face ids marked as anchors (S12); optional, so older files still load."""
    anchor_triangles: tuple[int, ...] = ()
    """Triangle indices marked as anchors on meshes without B-rep faces (S12)."""
    anchor_mode: Literal[
        "blend_to_flat", "fade_to_top", "blend_to_next_anchor", "continue_to_top"
    ] = "blend_to_flat"
    """What the layers do above this body's anchor (S16); optional, so older files load."""
    anchor_before_mode: Literal[
        "blend_from_flat", "fade_from_bottom", "blend_from_last_anchor", "continue_from_bottom"
    ] = "blend_from_flat"
    """What the layers do below it (ADR-0013); optional, so older files load."""
    infill_density_pct: Annotated[float, msgspec.Meta(ge=0.0, le=100.0)] | None = None
    """A modifier's sparse infill density inside it, percent (S19); None keeps the plate's."""
    infill_pattern: Literal["cubic", "grid", "rectilinear", "gyroid"] | None = None
    """A modifier's sparse infill pattern inside it (S19); None keeps the plate's."""
    wall_loops: Annotated[int, msgspec.Meta(ge=0, le=100)] | None = None
    """A modifier's wall count inside it (S19); None keeps the plate's."""
    generated: GeneratedDoc | None = None
    """A generated surface's shape (ADR-0021, schema 2); exactly one of this and ``source``."""
    plate: int | msgspec.UnsetType = msgspec.UNSET
    """Index in ``ProjectDoc.plates`` of the plate it is on (schema 3; left out before)."""
    balance: int | msgspec.UnsetType = msgspec.UNSET
    """Index in ``ProjectDoc.balances`` if the part is balanced (schema 4)."""


class PlateDoc(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """One build plate (ADR-0027, schema 3)."""

    plate_type: str
    name: str = ""
    """What the user called it (display only); empty shows its number."""


class SourceDoc(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """One embedded source file."""

    id: str
    name: str
    """The original file name (display only; never used as a path)."""
    member: str
    """Archive member, ``sources/<n><suffix>``."""
    size: int
    sha256: str


class SettingsDoc(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """Selected presets and unsaved setting edits, by preset kind."""

    presets: dict[str, str] = msgspec.field(default_factory=dict)
    edits: dict[str, dict[str, bool | int | float | str]] = msgspec.field(default_factory=dict)


class ProjectDoc(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """``project.json``."""

    schema_version: int
    machine_id: str
    plate_type: str | msgspec.UnsetType = msgspec.UNSET
    """The only plate's type, up to schema 2; ``plates`` replaces it."""
    plates: tuple[PlateDoc, ...] | msgspec.UnsetType = msgspec.UNSET
    """The build plates in order (schema 3; left out before)."""
    active_plate: int | msgspec.UnsetType = msgspec.UNSET
    """Index of the plate that was active when it was saved (schema 3; left out before)."""
    bodies: tuple[BodyDoc, ...]
    balances: tuple[BalanceDoc, ...] | msgspec.UnsetType = msgspec.UNSET
    """How parts are balanced; copies of a part share an entry (schema 4)."""
    sources: tuple[SourceDoc, ...]
    settings: SettingsDoc = msgspec.field(default_factory=SettingsDoc)
    extensions: dict[str, object] = msgspec.field(default_factory=dict)


_DECODER: Final = msgspec.json.Decoder(ProjectDoc)


class _Header(msgspec.Struct):
    """The version alone, read first (other fields are ignored)."""

    schema_version: int


_HEADER_DECODER: Final = msgspec.json.Decoder(_Header)


@dataclass(frozen=True, slots=True)
class LoadedProject:
    """What ``read_project`` hands back.

    Attributes:
        doc: The validated ``project.json``.
        sources: Source id -> extracted file in ``folder`` (named by us).
    """

    doc: ProjectDoc
    sources: Mapping[str, Path]


def write_project(path: Path, doc: ProjectDoc, sources: Mapping[str, Path]) -> None:
    """Write a project file atomically.

    Args:
        path: Destination ``.anticline`` file.
        doc: The project; its ``sources`` give member names (``sources/<n><suffix>``).
        sources: Source id -> the file on disk to embed.

    Raises:
        ProjectFileError: If a source is missing, ``project.json`` would be too large to
            open again, or the file cannot be written.
    """
    tmp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "wb", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False
        ) as tmp:
            tmp_name = tmp.name
            with zipfile.ZipFile(
                tmp, "w", compression=zipfile.ZIP_DEFLATED, strict_timestamps=False
            ) as archive:
                manifest = encode_pretty(doc)
                if len(manifest) > MAX_MANIFEST_BYTES:
                    # Reading refuses it, so say so while the project is still open.
                    raise ProjectFileError(
                        f"{path.name}: the project is too large to save (too many marked "
                        "faces or balanced parts)"
                    )
                archive.writestr("project.json", manifest)
                for source in doc.sources:
                    if not _SOURCE_MEMBER.match(source.member):
                        raise ProjectFileError(f"bad source member name {source.member!r}")
                    file = sources.get(source.id)
                    if file is None or not file.is_file():
                        raise ProjectFileError(f"the source file for {source.name!r} is missing")
                    archive.write(file, source.member)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp_name, path)
        tmp_name = None
    except OSError as exc:
        raise ProjectFileError(
            f"{path.name}: cannot write the project ({exc.strerror or exc})"
        ) from exc
    except (ValueError, zipfile.LargeZipFile) as exc:
        raise ProjectFileError(f"{path.name}: cannot write the project ({exc})") from exc
    finally:
        if tmp_name is not None:
            Path(tmp_name).unlink(missing_ok=True)


def source_doc(source_id: str, index: int, file: Path, name: str | None = None) -> SourceDoc:
    """Describe a file to embed (computes its size and SHA-256).

    Args:
        source_id: Id the bodies use for it.
        index: Its number in the archive (``sources/<index><suffix>``).
        file: The file on disk.
        name: Display name to record; defaults to the file's own name.
    """
    digest = hashlib.sha256()
    with file.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    suffix = file.suffix.lower()
    return SourceDoc(
        id=source_id,
        name=name if name is not None else file.name,
        member=f"sources/{index}{suffix}",
        size=file.stat().st_size,
        sha256=digest.hexdigest(),
    )


def _check_entry(info: zipfile.ZipInfo, limit: int) -> None:
    if info.file_size > limit:
        raise ProjectFileError(f"{info.filename} is larger than allowed")
    if info.file_size > MAX_RATIO * info.compress_size:
        raise ProjectFileError(f"{info.filename} is compressed suspiciously well (zip bomb?)")
    if info.flag_bits & 0x1:
        raise ProjectFileError(f"{info.filename} is encrypted")
    if info.compress_type not in _COMPRESSION:
        raise ProjectFileError(f"{info.filename} uses an unsupported compression method")


def _check_directory(f: BinaryIO, size: int) -> None:
    """Refuse archives whose central directory is too big to parse safely (SEC-017).

    ``zipfile`` builds a ``ZipInfo`` for every central-directory record before we can
    count them, so a ZIP64 archive could hold tens of millions of records. This reads
    the end-of-directory record the way ``zipfile`` finds it and checks the declared
    sizes first. ZIP64 is refused: our own files never need it (sources are capped
    well below its thresholds).
    """
    tail_len = min(size, _EOCD.size + 0xFFFF + 20)
    f.seek(size - tail_len)
    tail = f.read(tail_len)
    if tail[-_EOCD.size : -_EOCD.size + 4] == _EOCD_SIG and tail[-2:] == b"\x00\x00":
        pos = len(tail) - _EOCD.size  # no archive comment: zipfile's first guess
    else:
        pos = tail.rfind(_EOCD_SIG)
    if pos < 0 or pos + _EOCD.size > len(tail):
        raise ProjectFileError("not a zip archive")
    _sig, _disk, _cd_disk, n_disk, n_total, cd_size, _cd_offset, _comment = _EOCD.unpack_from(
        tail, pos
    )
    if pos >= 20 and tail[pos - 20 : pos - 16] == _ZIP64_LOCATOR_SIG:
        raise ProjectFileError("ZIP64 archives are not supported")
    if max(n_disk, n_total) > MAX_ENTRIES:
        raise ProjectFileError(f"too many entries ({max(n_disk, n_total)})")
    if cd_size > MAX_DIRECTORY_BYTES:
        raise ProjectFileError("the archive directory is larger than allowed")
    f.seek(0)


def _copy_bounded(archive: zipfile.ZipFile, info: zipfile.ZipInfo, dest: Path, limit: int) -> str:
    """Stream one entry to ``dest``, enforcing ``limit`` on the bytes actually read."""
    digest = hashlib.sha256()
    written = 0
    with archive.open(info) as src, dest.open("wb") as out:
        while chunk := src.read(1 << 20):
            written += len(chunk)
            if written > limit:
                raise ProjectFileError(f"{info.filename} is larger than its header says")
            digest.update(chunk)
            out.write(chunk)
    return digest.hexdigest()


def read_project(path: Path, folder: Path) -> LoadedProject:
    """Read and validate a project file, extracting its sources into ``folder``.

    Args:
        path: The ``.anticline`` file (untrusted).
        folder: An empty folder we own; sources are written there as ``<n><suffix>``.

    Returns:
        The validated document and the extracted sources.

    Raises:
        ProjectFileError: If the file is too large, not a valid archive, breaks a cap,
            or its ``project.json`` or sources are missing, malformed or don't match.
    """
    extracted: dict[str, Path] = {}
    try:
        with path.open("rb") as handle:
            size = os.fstat(handle.fileno()).st_size
            if size > MAX_PROJECT_BYTES:
                raise ProjectFileError("the file is larger than allowed")
            _check_directory(handle, size)
            with zipfile.ZipFile(handle) as archive:
                doc = _read_archive(archive, folder, extracted)
    except (ProjectFileError, JsonFileError) as exc:
        _remove(extracted.values())
        raise ProjectFileError(f"{path.name}: {exc}") from exc
    except (
        zipfile.BadZipFile,
        zlib.error,
        OSError,
        ValueError,
        EOFError,
        NotImplementedError,
        RuntimeError,
        MemoryError,
    ) as exc:
        _remove(extracted.values())
        reason = exc.strerror if isinstance(exc, OSError) and exc.strerror else exc
        raise ProjectFileError(f"{path.name}: not a readable project file ({reason})") from exc
    return LoadedProject(doc, extracted)


def _remove(files: Iterable[Path]) -> None:
    """Delete extracted files after a failed read (best effort)."""
    for file in list(files):
        file.unlink(missing_ok=True)


def _read_archive(archive: zipfile.ZipFile, folder: Path, extracted: dict[str, Path]) -> ProjectDoc:
    """The body of ``read_project``; fills ``extracted`` as it goes (for clean-up)."""
    infos = archive.infolist()
    if len(infos) > MAX_ENTRIES:
        raise ProjectFileError(f"too many entries ({len(infos)})")
    by_name = {i.filename: i for i in infos}
    if len(by_name) != len(infos):
        raise ProjectFileError("duplicate entries in the archive")
    manifest = by_name.get("project.json")
    if manifest is None:
        raise ProjectFileError("project.json is missing")
    _check_entry(manifest, MAX_MANIFEST_BYTES)
    with archive.open(manifest) as f:
        data = f.read(MAX_MANIFEST_BYTES + 1)
    # The version comes first: a newer file has fields this version doesn't know, and
    # "update to open it" helps more than the name of the first unknown field.
    header = decode_json(_HEADER_DECODER, data, source="project.json", max_bytes=MAX_MANIFEST_BYTES)
    _check_version(header.schema_version)
    doc = decode_json(_DECODER, data, source="project.json", max_bytes=MAX_MANIFEST_BYTES)
    _validate(doc)
    total = 0
    for index, source in enumerate(doc.sources):
        shown = clean_text(source.name, 60)
        info = by_name.get(source.member)
        if info is None:
            raise ProjectFileError(f"the source {shown!r} is missing from the project")
        _check_entry(info, MAX_SOURCE_BYTES)
        if info.file_size != source.size:
            raise ProjectFileError(f"the source {shown!r} is damaged (size mismatch)")
        total += info.file_size
        if total > MAX_TOTAL_BYTES:
            raise ProjectFileError("the project's sources are larger than allowed")
        dest = folder / f"{index}{Path(source.member).suffix}"
        extracted[source.id] = dest  # listed first, so a partial file is removed too
        digest = _copy_bounded(archive, info, dest, source.size)
        if digest != source.sha256:
            raise ProjectFileError(f"the source {shown!r} is damaged (checksum mismatch)")
    return doc


def _validate_plates(doc: ProjectDoc) -> None:
    """Check the plates and each body's plate number against the schema version.

    Context:
        Up to schema 2 a project has one plate, given by ``plate_type``; from 3 on
        ``plates`` lists them (ADR-0027). A file must use the fields of its own version
        only, so it can't say two different things.
    """
    if doc.schema_version < 3:
        if not isinstance(doc.plate_type, str):
            raise ProjectFileError("project.json has no plate type")
        if (
            doc.plates is not msgspec.UNSET
            or doc.active_plate is not msgspec.UNSET
            or any(body.plate is not msgspec.UNSET for body in doc.bodies)
        ):
            raise ProjectFileError("project.json: several plates need schema 3")
        types = [doc.plate_type]
    else:
        if doc.plate_type is not msgspec.UNSET:
            raise ProjectFileError("project.json has both plates and a single plate type")
        if not isinstance(doc.plates, tuple) or not isinstance(doc.active_plate, int):
            raise ProjectFileError("project.json doesn't list its plates")
        count = len(doc.plates)
        if not 1 <= count <= MAX_PLATES:
            raise ProjectFileError(f"a project has 1 to {MAX_PLATES} plates, not {count}")
        if not 0 <= doc.active_plate < count:
            raise ProjectFileError("project.json has a malformed active plate")
        for body in doc.bodies:
            if not isinstance(body.plate, int) or not 0 <= body.plate < count:
                raise ProjectFileError(
                    f"body {clean_text(body.id, 40)!r} is on a plate that doesn't exist"
                )
        types = [plate.plate_type for plate in doc.plates]
    if not all(_ID.match(name) for name in types):
        raise ProjectFileError("project.json has a malformed plate type")


def _validate_balances(doc: ProjectDoc) -> None:
    """Check that only a schema 4 file has balanced parts, and each refers to an entry."""
    listed = doc.balances if isinstance(doc.balances, tuple) else ()
    if doc.schema_version < 4 and doc.balances is not msgspec.UNSET:
        raise ProjectFileError("project.json: balanced parts need schema 4")
    if len(listed) > MAX_BODIES:
        raise ProjectFileError("the project has too many balanced parts")
    for body in doc.bodies:
        if body.balance is msgspec.UNSET:
            continue
        if not isinstance(body.balance, int) or not 0 <= body.balance < len(listed):
            raise ProjectFileError(
                f"body {clean_text(body.id, 40)!r} has a balance that doesn't exist"
            )


def plates_of(doc: ProjectDoc) -> tuple[PlateDoc, ...]:
    """The plates of a validated document, whichever version it was written as."""
    if isinstance(doc.plates, tuple):
        return doc.plates
    return (PlateDoc(plate_type=doc.plate_type if isinstance(doc.plate_type, str) else ""),)


def _check_version(version: int) -> None:
    """Refuse a file of a schema version that this Anticline can't read."""
    if version > PROJECT_SCHEMA_VERSION:
        raise ProjectFileError("this project was saved by a newer Anticline; update to open it")
    if version < 1:
        raise ProjectFileError(f"invalid schema_version {version}")


def _validate(doc: ProjectDoc) -> None:
    if len(doc.sources) > MAX_SOURCES or len(doc.bodies) > MAX_BODIES:
        raise ProjectFileError("the project has too many sources or bodies")
    if not _ID.match(doc.machine_id):
        raise ProjectFileError("project.json has a malformed machine id")
    _validate_plates(doc)
    _validate_balances(doc)
    ids = [s.id for s in doc.sources]
    if len(set(ids)) != len(ids) or len({s.member for s in doc.sources}) != len(ids):
        raise ProjectFileError("duplicate sources in project.json")
    for source in doc.sources:
        if (
            not _ID.match(source.id)
            or not _SOURCE_MEMBER.match(source.member)
            or not _HEX64.match(source.sha256)
            or source.size < 0
        ):
            raise ProjectFileError(f"bad source entry {clean_text(source.member, 60)!r}")
    known = set(ids)
    body_ids = [b.id for b in doc.bodies]
    if len(set(body_ids)) != len(body_ids):
        raise ProjectFileError("duplicate body ids in project.json")
    for body in doc.bodies:
        if not _ID.match(body.id):
            raise ProjectFileError(f"malformed body id {clean_text(body.id, 40)!r}")
        if body.generated is None:
            if body.source not in known:
                raise ProjectFileError(f"body {body.id!r} refers to an unknown source")
        elif doc.schema_version < 2:
            raise ProjectFileError(f"body {body.id!r}: generated surfaces need schema 2")
        elif body.source is not None or body.kind != "surface" or body.role != "anchor":
            raise ProjectFileError(
                f"body {body.id!r}: a generated surface has no source and is an anchor surface"
            )
        if len(body.matrix) != 16 or body.body_index < 0:
            raise ProjectFileError(f"body {body.id!r} has a malformed placement")
        if (
            len(body.anchor_faces) > MAX_ANCHOR_IDS
            or len(body.anchor_triangles) > MAX_ANCHOR_IDS
            or any(i < 0 for i in (*body.anchor_faces, *body.anchor_triangles))
        ):
            raise ProjectFileError(f"body {body.id!r} has malformed anchors")
