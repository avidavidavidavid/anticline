"""Save a ``Project`` to a ``.anticline`` file and open one again (S5 step 5).

Context:
    ``project_file`` handles the archive and its validation; this module maps between
    the in-memory ``Project`` and ``ProjectDoc``. Opening re-imports every embedded
    source through the contained worker (``io.importer``) and re-applies the saved
    placements, so all geometry still enters through one checked path. It is headless
    and can run on a background thread.

    A body remembers its source by ``SourceRef.file`` (a source id) and
    ``body_index`` (which body of that file); the caller keeps the id -> file map.
    Saving renumbers the sources ``src-0``, ``src-1``... in the file, so in-memory ids
    (which may be file names) never reach it; opening returns the file's ids.

    A project with one unnamed plate is written the way it was before there were several
    plates, so older versions of the app can still open it (ADR-0027). The same goes for
    balanced parts: only a project that has one gets the newest version (ADR-0030).
"""

from __future__ import annotations

import os
import threading
import time
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, Literal

import msgspec
import numpy as np

from anticline.io.importer import (
    ImportCancelledError,
    ImportResult,
    ImportTimeoutError,
    ModelImportError,
    clean_text,
    import_file,
)
from anticline.io.project_balance import BalanceDoc, read_balance, write_balance
from anticline.io.project_file import (
    ONE_PLATE_SCHEMA_VERSION,
    PLATES_SCHEMA_VERSION,
    PROJECT_SCHEMA_VERSION,
    BodyDoc,
    GeneratedDoc,
    PlateDoc,
    ProjectDoc,
    ProjectFileError,
    SettingsDoc,
    plates_of,
    read_project,
    source_doc,
    write_project,
)
from anticline.io.worker_process import DEFAULT_MEMORY_LIMIT, POLL_S
from anticline.model.balance import Balance
from anticline.model.body import AnchorBeforeMode, AnchorMode, Body, BodyKind, Role, SourceRef
from anticline.model.primitives import Shape, SurfaceSpec, surface_mesh, surface_triangle_count
from anticline.model.project import Plate, Project
from anticline.model.transform import Transform
from anticline.settings.catalog import MACHINE_GCODE_KEYS
from anticline.settings.library import PRESET_KINDS
from anticline.settings.presets import LayerKind
from anticline.settings.schema import SettingError
from anticline.settings.session import SettingsSession

MAX_PROJECT_TRIANGLES: Final = 20_000_000
"""Triangles kept across all sources of an opened project (SEC-019)."""
MAX_GENERATED_BODIES: Final = 64
"""Generated surfaces restored from one project at most (a real plate needs a few)."""
PARALLEL_IMPORTS: Final = 4
"""Small sources re-imported side by side at most. They share what one alone may use."""
SMALL_SOURCE_BYTES: Final = 4 << 20
"""Larger sources are imported alone, with the whole memory cap (4 MiB)."""
MAX_OFFSET_MM: Final = 1e6
SCALE_RANGE: Final = (1e-3, 1e3)
"""Placements outside these bounds are refused on open (SEC-023)."""


@dataclass(frozen=True, slots=True)
class OpenedProject:
    """A project read back from disk.

    Attributes:
        project: The document (bodies placed as saved).
        sources: Source id -> extracted source file (inside the caller's folder).
        settings: Saved preset selection and unsaved edits.
        warnings: Bodies or sources that could not be restored, for the user.
        source_names: Source id -> original file name (cleaned; display only).
    """

    project: Project
    sources: Mapping[str, Path]
    settings: SettingsDoc
    warnings: tuple[str, ...] = field(default_factory=tuple)
    source_names: Mapping[str, str] = field(default_factory=dict)


def save_project_file(
    path: Path,
    project: Project,
    sources: Mapping[str, Path],
    settings: SettingsDoc,
    names: Mapping[str, str] | None = None,
) -> list[str]:
    """Write ``project`` with its source files embedded.

    Args:
        path: Destination file.
        project: The document (its ``machine_id``, plates and active plate are saved too).
        sources: Source id -> file on disk, for every id the bodies refer to.
        settings: Preset selection and edits to store.
        names: Source id -> original file name, where it differs from the file on disk
            (sources extracted from an opened project are named ``<n><suffix>``).

    Returns:
        Warnings for bodies that could not be saved (no known source).

    Raises:
        ProjectFileError: If a source file is missing or the file cannot be written.
    """
    warnings: list[str] = []
    file_ids: dict[str, str] = {}  # in-memory source id -> id in the file
    bodies: list[BodyDoc] = []
    balances: list[Balance] = []
    balanced = any(body.balance is not None for plate in project.plates for body in plate.bodies)
    several = balanced or len(project.plates) > 1 or bool(project.plates[0].name)
    numbered = [(i, body) for i, plate in enumerate(project.plates) for body in plate.bodies]
    for index, body in numbered:
        plate: int | msgspec.UnsetType = index if several else msgspec.UNSET
        if body.generated is not None:
            bodies.append(_generated_doc(body, body.generated, plate))
            continue
        ref = body.source
        if ref is None or ref.file not in sources:
            warnings.append(f"{body.name}: its source file is unknown, so it was not saved")
            continue
        file_id = file_ids.setdefault(ref.file, f"src-{len(file_ids)}")
        balance: int | msgspec.UnsetType = msgspec.UNSET
        if body.balance is not None:
            if body.balance not in balances:
                balances.append(body.balance)
            balance = balances.index(body.balance)
        bodies.append(
            BodyDoc(
                id=body.id,
                name=body.name,
                kind=body.kind.value,
                role=body.role.value,
                source=file_id,
                body_index=ref.body_index,
                up_axis=ref.up_axis,
                matrix=tuple(float(v) for v in body.transform.matrix.ravel()),
                visible=body.visible,
                anchor_faces=tuple(sorted(body.anchor_faces)),
                anchor_triangles=tuple(sorted(body.anchor_triangles)),
                anchor_mode=body.anchor_mode.value,
                anchor_before_mode=body.anchor_before_mode.value,
                infill_density_pct=body.infill_density_pct,
                infill_pattern=body.infill_pattern,  # type: ignore[arg-type]  # checked on load
                wall_loops=body.wall_loops,
                plate=plate,
                balance=balance,
            )
        )
    try:
        docs = tuple(
            source_doc(fid, i, sources[sid], (names or {}).get(sid))
            for i, (sid, fid) in enumerate(file_ids.items())
        )
    except OSError as exc:
        raise ProjectFileError(f"a source file could not be read ({exc.strerror or exc})") from exc
    version = PLATES_SCHEMA_VERSION if several else ONE_PLATE_SCHEMA_VERSION
    doc = ProjectDoc(
        schema_version=PROJECT_SCHEMA_VERSION if balances else version,
        machine_id=project.machine_id,
        plate_type=msgspec.UNSET if several else project.plate.plate_type,
        plates=(
            tuple(PlateDoc(plate_type=p.plate_type, name=p.name) for p in project.plates)
            if several
            else msgspec.UNSET
        ),
        active_plate=project.active if several else msgspec.UNSET,
        bodies=tuple(bodies),
        balances=tuple(write_balance(b) for b in balances) if balances else msgspec.UNSET,
        sources=docs,
        settings=settings,
    )
    write_project(path, doc, {fid: sources[sid] for sid, fid in file_ids.items()})
    return warnings


def _generated_doc(body: Body, spec: SurfaceSpec, plate: int | msgspec.UnsetType) -> BodyDoc:
    """The file entry for a generated surface: its shape instead of a source (ADR-0021)."""
    return BodyDoc(
        id=body.id,
        name=body.name,
        kind=body.kind.value,
        role=body.role.value,
        matrix=tuple(float(v) for v in body.transform.matrix.ravel()),
        visible=body.visible,
        anchor_mode=body.anchor_mode.value,
        anchor_before_mode=body.anchor_before_mode.value,
        generated=GeneratedDoc(
            shape=spec.shape.value,
            width_mm=spec.width_mm,
            depth_mm=spec.depth_mm,
            slope_deg=spec.slope_deg,
            amplitude_mm=spec.amplitude_mm,
            wavelength_mm=spec.wavelength_mm,
            height_mm=spec.height_mm,
            direction_deg=spec.direction_deg,
        ),
        plate=plate,
    )


def _generated_spec(
    entry: BodyDoc, gen: GeneratedDoc, warnings: list[str]
) -> tuple[SurfaceSpec, Transform] | None:
    """A generated surface's shape and placement from its file entry, or None (with a warning).

    The entry is untrusted: ``SurfaceSpec`` re-checks every value, and the caller
    checks the mesh size (``surface_triangle_count``) before building anything.
    """
    try:
        spec = SurfaceSpec(
            Shape(gen.shape),
            gen.width_mm,
            gen.depth_mm,
            slope_deg=gen.slope_deg,
            amplitude_mm=gen.amplitude_mm,
            wavelength_mm=gen.wavelength_mm,
            height_mm=gen.height_mm,
            direction_deg=gen.direction_deg,
        )
        return spec, _placement(entry.matrix)
    except ValueError as exc:
        warnings.append(f"{clean_text(entry.name) or 'surface'}: not restored ({exc})")
        return None


def _generated_body(entry: BodyDoc, spec: SurfaceSpec, transform: Transform) -> Body:
    """Build a generated surface body from its checked shape and placement."""
    mesh = surface_mesh(spec)
    return Body(
        id=entry.id,
        name=clean_text(entry.name) or "surface",
        kind=BodyKind(entry.kind),
        role=Role(entry.role),
        mesh=mesh,
        face_ids=np.zeros(len(mesh.faces), dtype=np.int32),
        transform=transform,
        visible=entry.visible,
        anchor_mode=AnchorMode(entry.anchor_mode),
        anchor_before_mode=AnchorBeforeMode(entry.anchor_before_mode),
        generated=spec,
    )


@dataclass(frozen=True, slots=True)
class _Source:
    """One import to do. Copies of a file read the same way share one.

    Attributes:
        sha256: The file's checksum, which ``read_project`` verified while extracting it.
        size: Its size as the project states it, bytes (at least the real one).
        suffix: File type, which decides how it is read.
        up_axis: "Z" or "Y".
    """

    sha256: str
    size: int
    suffix: str
    up_axis: Literal["Z", "Y"]


type _Imported = ImportResult | ModelImportError | None
"""An import's bodies, why it failed, or None if the project's time was up."""


def _next_batch(waiting: Mapping[_Source, Path]) -> dict[_Source, Path]:
    """The files to import next, side by side: the first small ones, or one large one alone.

    Only on Windows. Elsewhere the memory cap (``RLIMIT_AS``) also counts memory that is
    merely reserved, so a share of it would stop healthy workers.
    """
    first = next(iter(waiting))
    if os.name != "nt" or first.size > SMALL_SOURCE_BYTES:
        return {first: waiting[first]}
    small = [source for source in waiting if source.size <= SMALL_SOURCE_BYTES]
    return {source: waiting[source] for source in small[:PARALLEL_IMPORTS]}


def _import_batch(
    batch: Mapping[_Source, Path],
    *,
    timeout_s: float,
    remaining_s: Callable[[], float],
    triangles_left: int,
    cancel: threading.Event | None,
) -> dict[_Source, _Imported]:
    """Import a few files side by side, each in its own contained worker.

    Args:
        batch: The files (untrusted), from ``_next_batch``.
        timeout_s: Longest one import may take.
        remaining_s: Time left for the whole project, seconds.
        triangles_left: Triangles the project may still add (SEC-019).
        cancel: Set it to stop the imports.

    Context:
        Most of a small file's second is its worker starting up, so a plate of nine
        small parts took eight seconds to open one at a time (2026-12-26).

        The threads are daemons, so closing the app never waits for them (SEC-019). A
        ``ThreadPoolExecutor`` would: Python joins its threads at exit.

    Invariants:
        The imports running at one time get no more memory and triangles together than
        one alone. So a file that fails with its share is tried again by itself with the
        whole allowance (whatever the reason given: OCCT can report running out of memory
        as a file it can't read). One that ran out of time isn't.
    """

    def run(source: _Source, share: int) -> _Imported:
        if cancel is not None and cancel.is_set():
            return ImportCancelledError("the import was stopped")
        limit = min(timeout_s, remaining_s())
        if limit <= 0:
            return None
        try:
            return import_file(
                batch[source],
                up_axis=source.up_axis,
                timeout_s=limit,
                memory_limit=DEFAULT_MEMORY_LIMIT // share,
                max_triangles=None if share == 1 else triangles_left // share,
                cancel=cancel,
            )
        except ModelImportError as exc:
            return exc

    share = len(batch)
    if share == 1:
        return {source: run(source, 1) for source in batch}
    results: dict[_Source, _Imported] = {}
    unexpected: list[BaseException] = []

    def work(source: _Source) -> None:
        try:
            results[source] = run(source, share)
        except BaseException as exc:  # raised again below, on the caller's thread
            unexpected.append(exc)

    threads = [threading.Thread(target=work, args=(s,), name="import", daemon=True) for s in batch]
    for thread in threads:
        thread.start()
    for thread in threads:
        while thread.is_alive():
            thread.join(POLL_S)  # in steps, so Ctrl+C gets through on Windows
    if unexpected:
        raise unexpected[0]
    for source in batch:
        first = results[source]
        if isinstance(first, ModelImportError) and not isinstance(
            first, ImportTimeoutError | ImportCancelledError
        ):
            results[source] = run(source, 1) or first
    return results


def open_project_file(
    path: Path,
    folder: Path,
    *,
    timeout_s: float = 180.0,
    deadline_s: float = 600.0,
    cancel: threading.Event | None = None,
) -> OpenedProject:
    """Read a project, re-import its sources and rebuild the bodies.

    Args:
        path: The ``.anticline`` file (untrusted).
        folder: An empty folder we own for the extracted sources.
        timeout_s: Import timeout per source.
        deadline_s: Time allowed for all imports together; sources not reached in
            time are reported in ``warnings``.
        cancel: Set it to stop, also during an import (e.g. when the window closes).

    Returns:
        The rebuilt project; anything that could not be restored is listed in
        ``warnings`` (the rest still opens).

    Raises:
        ProjectFileError: If the file itself is unreadable or invalid, or ``cancel``
            was set.

    Algorithm:
        Small sources are re-imported a few at a time and large ones alone
        (``_import_batch``), each file content once. An import is dropped once its
        bodies are built, so peak memory is one batch plus the kept meshes.
    """
    started = time.monotonic()
    loaded = read_project(path, folder)
    doc = loaded.doc
    names = {s.id: clean_text(s.name) or s.id for s in doc.sources}
    warnings: list[str] = []
    built: dict[int, Body] = {}  # doc position -> body, to keep the saved order
    balances = _balances(doc)
    unbalanced: list[tuple[str, str]] = []  # part names whose balance is unusable, and why
    triangles = 0
    groups: dict[tuple[str, str], list[int]] = {}
    generated = 0
    for position, entry in enumerate(doc.bodies):
        if entry.generated is not None:
            # Security review (2026-12-19): the budget, deadline and cancel apply
            # here too, checked before any mesh is built.
            if cancel is not None and cancel.is_set():
                raise ProjectFileError(f"{path.name}: opening was cancelled")
            name = clean_text(entry.name) or "surface"
            if time.monotonic() - started > deadline_s:
                warnings.append(f"{name}: not restored (the project took too long)")
                continue
            placed = _generated_spec(entry, entry.generated, warnings)
            if placed is None:
                continue
            cost = surface_triangle_count(placed[0])
            generated += 1
            if generated > MAX_GENERATED_BODIES or triangles + cost > MAX_PROJECT_TRIANGLES:
                warnings.append(f"{name}: not restored (the project is too large)")
                continue
            built[position] = _generated_body(entry, *placed)
            triangles += cost
            continue
        if entry.source is not None:
            groups.setdefault((entry.source, entry.up_axis), []).append(position)
    listed = {s.id: s for s in doc.sources}
    sources = {
        (name, axis): _Source(
            listed[name].sha256,
            listed[name].size,
            loaded.sources[name].suffix.lower(),
            "Y" if axis == "Y" else "Z",
        )
        for name, axis in groups
    }
    waiting: dict[_Source, Path] = {}  # not imported yet, in order of first use
    for (source_id, _axis), source in sources.items():
        waiting.setdefault(source, loaded.sources[source_id])
    uses = Counter(sources.values())
    ready: dict[_Source, _Imported] = {}
    for (source_id, up_axis), positions in groups.items():
        if cancel is not None and cancel.is_set():
            raise ProjectFileError(f"{path.name}: opening was cancelled")
        remaining = deadline_s - (time.monotonic() - started)
        if remaining <= 0 or triangles > MAX_PROJECT_TRIANGLES:
            reason = "took too long" if remaining <= 0 else "is too large"
            warnings.append(f"{names[source_id]}: not opened (the project {reason})")
            ready.clear()  # nothing after this one is opened either
            continue
        source = sources[source_id, up_axis]
        if source not in ready:
            batch = _next_batch(waiting)
            ready |= _import_batch(
                batch,
                timeout_s=timeout_s,
                remaining_s=lambda: deadline_s - (time.monotonic() - started),
                triangles_left=MAX_PROJECT_TRIANGLES - triangles,
                cancel=cancel,
            )
            if cancel is not None and cancel.is_set():
                raise ProjectFileError(f"{path.name}: opening was cancelled")
            for done in batch:
                del waiting[done]
        result = ready[source]
        uses[source] -= 1
        if uses[source] == 0:
            del ready[source]
        if result is None:
            warnings.append(f"{names[source_id]}: not opened (the project took too long)")
            continue
        if isinstance(result, ModelImportError):
            warnings.append(f"{names[source_id]}: could not be re-imported ({result})")
            continue
        triangles += sum(len(b.mesh.faces) for b in result.bodies)
        for position in positions:
            entry = doc.bodies[position]
            name = clean_text(entry.name) or "part"
            if entry.body_index >= len(result.bodies):
                warnings.append(f"{name}: its source no longer has body {entry.body_index + 1}")
                continue
            try:
                transform = _placement(entry.matrix)
            except ValueError as exc:
                warnings.append(f"{name}: invalid placement ({exc})")
                continue
            balance = balances[entry.balance] if isinstance(entry.balance, int) else None
            if isinstance(balance, str):
                unbalanced.append((name, balance))
                balance = None
            imported = result.bodies[entry.body_index]
            anchor_tris = frozenset(
                i for i in entry.anchor_triangles if i < len(imported.mesh.faces)
            )
            if len(anchor_tris) != len(set(entry.anchor_triangles)):
                warnings.append(f"{name}: some anchor faces no longer match its source")
            built[position] = Body(
                id=entry.id,
                name=name,
                kind=BodyKind(entry.kind),
                role=Role(entry.role),
                mesh=imported.mesh,
                face_ids=imported.face_ids,
                transform=transform,
                source=SourceRef(source_id, entry.body_index, entry.up_axis),
                visible=entry.visible,
                anchor_faces=frozenset(entry.anchor_faces),
                anchor_triangles=anchor_tris,
                anchor_mode=AnchorMode(entry.anchor_mode),
                anchor_before_mode=AnchorBeforeMode(entry.anchor_before_mode),
                infill_density_pct=entry.infill_density_pct,
                infill_pattern=entry.infill_pattern,
                wall_loops=entry.wall_loops,
                balance=balance,
            )
        del result
    if unbalanced:
        warnings.append(_unbalanced_message(unbalanced))
    on_plate: list[list[Body]] = [[] for _ in plates_of(doc)]
    for position in sorted(built):
        number = doc.bodies[position].plate
        on_plate[number if isinstance(number, int) else 0].append(built[position])
    project = Project(
        plates=tuple(
            Plate(bodies=tuple(bodies), plate_type=plate.plate_type, name=clean_text(plate.name))
            for bodies, plate in zip(on_plate, plates_of(doc), strict=True)
        ),
        machine_id=doc.machine_id,
        active=doc.active_plate if isinstance(doc.active_plate, int) else 0,
    )
    return OpenedProject(project, dict(loaded.sources), doc.settings, tuple(warnings), names)


def apply_settings(session: SettingsSession, settings: SettingsDoc) -> list[str]:
    """Apply a project's saved presets and edits to a settings session.

    Context:
        Opening a project in the app and slicing one with ``anticline slice`` both
        use this, so a project resolves to the same settings either way. The
        project file is untrusted: preset names and setting keys are only looked up,
        values go through the catalog's validation (``SettingsSession.set_value``),
        and names quoted in messages are cleaned.

    Args:
        session: The session to change. Its current edits are dropped first, so the
            result is the project's selection plus the project's edits.
        settings: The project's ``SettingsDoc`` (preset name per kind, edits per kind).

    Returns:
        Messages for anything that couldn't be applied: a preset that isn't
        installed (the current one is kept), an unknown setting or an invalid value
        (skipped). Empty if everything applied.
    """
    problems: list[str] = []
    for kind in PRESET_KINDS:
        for key in list(session.edits(kind)):
            session.reset(key)
    for kind_name, preset_name in settings.presets.items():
        shown = clean_text(preset_name, 60)
        try:
            session.select(LayerKind(kind_name), preset_name)
        except (KeyError, ValueError):
            problems.append(f"Preset {shown!r} is not installed; kept the current one")
    for edits in settings.edits.values():
        for key, value in edits.items():
            shown = clean_text(key, 60)
            if key in MACHINE_GCODE_KEYS:
                # SEC-045: G-code sent to the printer only comes from the user's own
                # printer settings, never from a project someone else may have made.
                problems.append(
                    f"Setting {shown!r} in the project was not loaded: printer G-code "
                    "only comes from your own printer settings"
                )
                continue
            try:
                session.set_value(key, value)
            except KeyError:
                problems.append(f"Setting {shown!r} is not known here; skipped")
            except SettingError as exc:
                problems.append(f"Setting {shown!r} was not restored: {clean_text(str(exc))}")
    return problems


def _balances(doc: ProjectDoc) -> list[Balance | str]:
    """Every saved balance, or why it can't be used. Copies of a part share one object."""

    def read(entry: BalanceDoc) -> Balance | str:
        try:
            return read_balance(entry, _placement(entry.home))
        except ValueError as exc:
            return str(exc)

    return [read(entry) for entry in doc.balances] if isinstance(doc.balances, tuple) else []


MAX_NAMED_PARTS: Final = 5
"""How many parts one warning names before it only counts the rest."""


def _unbalanced_message(parts: list[tuple[str, str]]) -> str:
    """One warning for all parts whose balance is unusable: (name, reason) of each."""
    (name, reason), count = parts[0], len(parts)
    if count == 1:
        return f"{name}: its balance was not restored ({reason}); balance it again"
    named = ", ".join(name for name, _reason in parts[:MAX_NAMED_PARTS])
    if count > MAX_NAMED_PARTS:
        named += f" and {count - MAX_NAMED_PARTS} more"
    return f"{named}: their balances were not restored ({reason}); balance them again"


def _placement(matrix: tuple[float, ...]) -> Transform:
    """A saved placement as a ``Transform``, refusing absurd sizes (SEC-023).

    Raises:
        ValueError: If it is not a valid transform, moves a body more than
            ``MAX_OFFSET_MM`` or scales an axis outside ``SCALE_RANGE``.
    """
    m = np.asarray(matrix, dtype=np.float64).reshape(4, 4)
    # Bound the raw numbers first, so nothing below can overflow.
    if not np.all(np.isfinite(m)) or not np.all(np.abs(m) <= MAX_OFFSET_MM):
        raise ValueError("its numbers are out of range")
    scales = np.linalg.norm(m[:3, :3], axis=0)
    if not np.all((scales >= SCALE_RANGE[0]) & (scales <= SCALE_RANGE[1])):
        raise ValueError("its scale is out of range")
    return Transform(m)
