"""Load and validate machine configs and the system config (ADR-0008).

Context:
    Config files are untrusted, user-editable JSON (docs/conventions/security.md);
    reading goes through ``core.jsonfile`` (bounded, depth-safe, BOM-tolerant).
    msgspec enforces types, ranges and unknown keys with a JSON path; this module
    adds the cross-field and cross-file rules, also reported with a JSON path:

    - a machine has axes x, y, z and e exactly once; x/y/z have a travel range that
      contains the build volume, e has none;
    - toolhead, plate, keep-out and I/O names are unique; keep-out boxes are proper;
    - each toolhead's head parts have unique names and are solids (ADR-0023);
    - the layer-height range is ordered and its maximum is below the nozzle size;
    - a machine config file is named after its id (``machine_configs/<id>.json``);
    - system-config machine ids are unique and refer to known machine configs.

    Built-in configs ship in ``anticline/machine/builtin/``. User copies in
    ``<user data>/machine_configs/`` replace a built-in with the same id.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from importlib import resources
from pathlib import Path
from types import MappingProxyType
from typing import Final

import msgspec

from anticline.core.jsonfile import JsonFileError, decode_json, read_bounded, write_atomic
from anticline.machine.config import (
    MACHINE_CONFIG_SCHEMA_VERSION,
    SYSTEM_CONFIG_SCHEMA_VERSION,
    FileExportConnection,
    HeadPart,
    MachineConfig,
    MachineEntry,
    SystemConfig,
)
from anticline.machine.headshape import HeadShapeError, part_mesh

log = logging.getLogger(__name__)

MAX_CONFIG_BYTES: Final = 1 << 20
"""Largest config file accepted (1 MiB)."""

MAX_SHAPE_POINTS: Final = 2048
"""Most head-shape points in one machine config, over all toolheads: one full head (32
parts of 64 points). Each part's solid is worked out on load, so this bounds start-up."""

MAX_USER_CONFIGS: Final = 256
"""Most user machine-config files read from one folder."""

MAX_SCANNED_ENTRIES: Final = 4096
"""Most folder entries listed while looking for user machine configs."""

BUILTIN_SOURCE: Final = "built-in"
"""``MachineLibrary.sources`` value for configs shipped with Anticline."""


class ConfigFileError(JsonFileError):
    """A machine or system config could not be read, parsed or validated."""


class _Header(msgspec.Struct):
    schema_version: int


_HEADER_DECODER: Final = msgspec.json.Decoder(_Header)
_MACHINE_DECODER: Final = msgspec.json.Decoder(MachineConfig)
_SYSTEM_DECODER: Final = msgspec.json.Decoder(SystemConfig)


def _check_version(data: bytes, current: int, source: str) -> None:
    header = decode_json(
        _HEADER_DECODER,
        data,
        source=source,
        max_bytes=MAX_CONFIG_BYTES,
        error=ConfigFileError,
        what="not a config file: ",
    )
    if header.schema_version > current:
        raise ConfigFileError(
            source,
            f"schema_version {header.schema_version} is newer than this Anticline supports "
            f"({current}); update Anticline to open it",
        )
    if header.schema_version < 1:
        raise ConfigFileError(source, f"invalid schema_version {header.schema_version}")


def _unique(names: list[str], path: str, source: str) -> None:
    seen: set[str] = set()
    for i, name in enumerate(names):
        if name in seen:
            raise ConfigFileError(source, f"{path}[{i}].name: duplicate name {name!r}")
        seen.add(name)


def validate_machine_config(cfg: MachineConfig, *, source: str = "<memory>") -> None:
    """Apply the cross-field rules msgspec cannot express.

    Args:
        cfg: A decoded machine config.
        source: File path or label for error messages.

    Raises:
        ConfigFileError: On the first broken rule (see the module docstring), with the
            JSON path of the offending field.

    Invariants:
        Assumes msgspec already enforced the field constraints (types, ranges, id
        patterns), which happens on decode only. A config built in Python skips them;
        a future save or edit path must round-trip it through
        ``msgspec.convert(msgspec.to_builtins(cfg), MachineConfig)`` first.
    """
    names = [a.name for a in cfg.axes]
    for letter in ("x", "y", "z", "e"):
        if names.count(letter) != 1:
            raise ConfigFileError(source, f"$.axes: axis {letter!r} must appear exactly once")
    size = {"x": cfg.build_volume.x_mm, "y": cfg.build_volume.y_mm, "z": cfg.build_volume.z_mm}
    for i, axis in enumerate(cfg.axes):
        path = f"$.axes[{i}]"
        lo, hi = axis.travel_min_mm, axis.travel_max_mm
        if axis.name == "e":
            if lo is not None or hi is not None:
                raise ConfigFileError(source, f"{path}: the extruder axis has no travel range")
            continue
        if lo is None or hi is None:
            raise ConfigFileError(
                source, f"{path}: axis {axis.name} needs travel_min_mm and travel_max_mm"
            )
        if lo >= hi:
            raise ConfigFileError(
                source, f"{path}: travel_min_mm {lo} must be below travel_max_mm {hi}"
            )
        if lo > 0.0 or hi < size[axis.name]:
            raise ConfigFileError(
                source,
                f"$.build_volume.{axis.name}_mm: 0..{size[axis.name]} mm is outside the "
                f"{axis.name} travel {lo}..{hi} mm",
            )
    _unique([t.name for t in cfg.toolheads], "$.toolheads", source)
    shape_points = sum(len(part.points_mm) for head in cfg.toolheads for part in head.shape)
    if shape_points > MAX_SHAPE_POINTS:
        raise ConfigFileError(
            source,
            f"$.toolheads: the head shapes have {shape_points} points together, "
            f"more than the {MAX_SHAPE_POINTS} allowed",
        )
    for i, head in enumerate(cfg.toolheads):
        _unique([part.name for part in head.shape], f"$.toolheads[{i}].shape", source)
        for j, part in enumerate(head.shape):
            try:
                part_mesh(part)
            except HeadShapeError as exc:
                raise ConfigFileError(source, f"$.toolheads[{i}].shape[{j}]: {exc}") from exc
    _unique([p.name for p in cfg.plates], "$.plates", source)
    _unique([k.name for k in cfg.keepouts], "$.keepouts", source)
    _unique([p.name for p in cfg.io], "$.io", source)
    for i, box in enumerate(cfg.keepouts):
        if any(a >= b for a, b in zip(box.min_mm, box.max_mm, strict=True)):
            raise ConfigFileError(
                source, f"$.keepouts[{i}]: min_mm must be below max_mm on every axis"
            )
    lh = cfg.layer_height
    if lh.min_mm > lh.max_mm:
        raise ConfigFileError(
            source, f"$.layer_height: min_mm {lh.min_mm} is above max_mm {lh.max_mm}"
        )
    smallest = min(t.nozzle_diameter_mm for t in cfg.toolheads)
    if lh.max_mm >= smallest:
        raise ConfigFileError(
            source,
            f"$.layer_height.max_mm: {lh.max_mm} mm must be below the nozzle diameter "
            f"({smallest} mm)",
        )


def decode_machine_config(data: bytes, *, source: str = "<memory>") -> MachineConfig:
    """Parse and validate one machine config.

    Args:
        data: JSON bytes of ``machine_configs/<id>.json``.
        source: File path or label for error messages.

    Returns:
        The validated config.

    Raises:
        ConfigFileError: If the data is too large, malformed, from a newer Anticline,
            or breaks a schema or cross-field rule; the message carries the JSON path.
    """
    _check_version(data, MACHINE_CONFIG_SCHEMA_VERSION, source)
    cfg = decode_json(
        _MACHINE_DECODER, data, source=source, max_bytes=MAX_CONFIG_BYTES, error=ConfigFileError
    )
    validate_machine_config(cfg, source=source)
    return cfg


def load_machine_config(path: Path) -> MachineConfig:
    """Read one machine config file and check it is named after its id.

    Args:
        path: ``machine_configs/<id>.json``.

    Returns:
        The validated config.

    Raises:
        ConfigFileError: If the file can't be read or is invalid, or its id differs
            from its file name.
    """
    cfg = decode_machine_config(
        read_bounded(path, max_bytes=MAX_CONFIG_BYTES, error=ConfigFileError), source=str(path)
    )
    if cfg.id != path.stem:
        raise ConfigFileError(str(path), f"$.id: {cfg.id!r} must match the file name {path.stem!r}")
    return cfg


def builtin_machine_configs() -> dict[str, MachineConfig]:
    """Return the machine configs that ship with Anticline.

    Returns:
        A new dict of configs by id, read from ``anticline/machine/builtin/machine_configs``.

    Raises:
        ConfigFileError: If a bundled file is invalid or misnamed (a packaging bug).
    """
    folder = resources.files("anticline.machine") / "builtin" / "machine_configs"
    out: dict[str, MachineConfig] = {}
    for entry in sorted(folder.iterdir(), key=lambda e: e.name):
        if entry.name.endswith(".json"):
            cfg = decode_machine_config(entry.read_bytes(), source=f"built-in:{entry.name}")
            if f"{cfg.id}.json" != entry.name:
                raise ConfigFileError(
                    f"built-in:{entry.name}", f"$.id: {cfg.id!r} must match the file name"
                )
            out[cfg.id] = cfg
    return out


@dataclass(frozen=True, slots=True)
class MachineLibrary:
    """Every machine config available, with where each came from.

    Attributes:
        configs: Machine configs by id (read-only).
        sources: File path of each config, or ``BUILTIN_SOURCE``.
        errors: Problems with the user's folder or files; those files were skipped.
            The UI shows these; one bad file never hides the others.
    """

    configs: Mapping[str, MachineConfig]
    sources: Mapping[str, str]
    errors: tuple[ConfigFileError, ...]


def head_shape(machine: MachineConfig) -> tuple[HeadPart, ...]:
    """The measured parts of the active toolhead's shape, for the check and for Preview.

    Context:
        ADR-0023. A copy of a built-in printer that the user made before that printer
        had a shape has none itself, but it describes the same head. It gets the
        built-in's, here in one place, so that what Preview draws is always what the
        collision check tests.

    Args:
        machine: The active machine.

    Returns:
        The toolhead's own parts; without any, those of the built-in named by
        ``based_on``; empty if that has none either.
    """
    own = machine.toolheads[0].shape
    if own or machine.based_on is None:
        return own
    base = builtin_machine_configs().get(machine.based_on)
    return () if base is None else base.toolheads[0].shape


def _list_user_configs(folder: Path, errors: list[ConfigFileError]) -> list[Path]:
    """List ``*.json`` (any case) in ``folder``, bounded; problems go to ``errors``."""
    try:
        if not folder.is_dir():
            return []
        found: list[Path] = []
        for scanned, path in enumerate(folder.iterdir(), start=1):
            if scanned > MAX_SCANNED_ENTRIES:
                errors.append(
                    ConfigFileError(
                        str(folder), f"stopped listing after {MAX_SCANNED_ENTRIES} entries"
                    )
                )
                break
            if path.suffix.lower() == ".json":
                found.append(path)
    except OSError as exc:
        errors.append(ConfigFileError(str(folder), f"cannot list folder: {exc.strerror or exc}"))
        return []
    found.sort()
    if len(found) > MAX_USER_CONFIGS:
        errors.append(
            ConfigFileError(
                str(folder), f"only the first {MAX_USER_CONFIGS} of {len(found)} files were read"
            )
        )
    return found[:MAX_USER_CONFIGS]


def load_machine_library(user_dir: Path | None) -> MachineLibrary:
    """Combine the built-in machine configs with the user's copies.

    Args:
        user_dir: The per-user folder (``core.paths.user_data_dir()``); its
            ``machine_configs/*.json`` are read (extension in any case). None, a
            missing folder or an unreadable one means built-ins only.

    Returns:
        The library. A user config with a built-in's id never replaces it (a
        differing one is reported in ``errors``); other user configs are added.
        Folder and file problems are collected in ``errors``, never raised.

    Raises:
        ConfigFileError: Only if a built-in config is invalid.

    Complexity:
        At most ``MAX_SCANNED_ENTRIES`` folder entries are listed and
        ``MAX_USER_CONFIGS`` files read, each capped at ``MAX_CONFIG_BYTES``.
    """
    configs = builtin_machine_configs()
    builtins = dict(configs)
    sources = dict.fromkeys(configs, BUILTIN_SOURCE)
    errors: list[ConfigFileError] = []
    if user_dir is not None:
        for path in _list_user_configs(user_dir / "machine_configs", errors):
            try:
                cfg = load_machine_config(path)
            except ConfigFileError as exc:
                log.warning("skipping machine config: %s", exc)
                errors.append(exc)
                continue
            if cfg.id in builtins:
                # Built-ins are permanent (owner, 2026-12-06; security audit F3):
                # the file is the refreshed copy, and edits move to a new id at
                # start-up (refresh_builtin_copies). One that still differs (the
                # refresh failed) is ignored rather than trusted.
                if cfg != builtins[cfg.id]:
                    errors.append(
                        ConfigFileError(
                            str(path),
                            f"{cfg.id} is a built-in printer and can't be replaced; "
                            "save edits under a new id",
                        )
                    )
                continue
            configs[cfg.id] = cfg
            sources[cfg.id] = str(path)
    return MachineLibrary(
        configs=MappingProxyType(configs), sources=MappingProxyType(sources), errors=tuple(errors)
    )


USER_COPY_SUFFIX: Final = "_user"
"""Id suffix for a user's edited copy of a built-in config (``bambu_a1_mini_user``)."""
EDITED_BACKUP_SUFFIX: Final = ".bak"
"""Extension for edits that weren't a valid config (not read as a config)."""


def refresh_builtin_copies(user_dir: Path, *, now: datetime | None = None) -> list[str]:
    """Write the built-in machine configs into the user's folder, keeping any edits.

    Context:
        Owner decision (2026-12-06): built-in configs are permanent and refreshed
        at every start-up, so they are always the shipped values (security audit
        F3: a user file used to replace a built-in silently). They are written to
        ``machine_configs/`` so the user can see and copy them. If the user edited
        one there, the edits are kept as a second config before the refresh:
        ``<id>_user.json`` (``_user_2`` ... if taken), with its own id, " (my
        copy)" added to an unchanged name, and ``based_on`` naming the built-in
        (for its G-code templates). Edits that aren't a valid config are kept as
        ``<id>.edited-<time>.bak``.

    Args:
        user_dir: The per-user folder (``core.paths.user_data_dir()``).
        now: Time for backup names; defaults to now.

    Returns:
        Notes for the user: one per kept edit or problem (empty when nothing
        happened). Never raises for file problems.
    """
    folder = user_dir / "machine_configs"
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return [f"The machine config folder couldn't be made: {exc}"]
    builtins = builtin_machine_configs()
    notes: list[str] = []
    shipped = resources.files("anticline.machine") / "builtin" / "machine_configs"
    for config_id, builtin in sorted(builtins.items()):
        data = (shipped / f"{config_id}.json").read_bytes()
        target = folder / f"{config_id}.json"
        try:
            if target.is_symlink():
                notes.append(f"{target.name} is a link, so it wasn't refreshed")
                continue
            if target.exists():
                current = read_bounded(target, max_bytes=MAX_CONFIG_BYTES)
                if current != data and not _decodes_to(current, builtin):
                    notes.append(_keep_edits(folder, config_id, current, builtin, now))
            write_atomic(target, data)
        except (OSError, JsonFileError) as exc:
            notes.append(f"{target.name} couldn't be refreshed: {exc}")
    return notes


def _decodes_to(data: bytes, config: MachineConfig) -> bool:
    """True if ``data`` is ``config`` (only formatting differs)."""
    try:
        return decode_machine_config(data) == config
    except ConfigFileError:
        return False


def _keep_edits(
    folder: Path, config_id: str, data: bytes, builtin: MachineConfig, now: datetime | None
) -> str:
    """Save an edited copy of a built-in config before it is refreshed; say where."""
    try:
        edited = decode_machine_config(data, source=f"{config_id}.json")
    except ConfigFileError:
        stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
        backup = folder / f"{config_id}.edited-{stamp}{EDITED_BACKUP_SUFFIX}"
        write_atomic(backup, data)
        return (
            f"Your edits to {config_id}.json weren't a valid machine config, so they were "
            f"kept as {backup.name} and the built-in {builtin.name} was restored."
        )
    taken = {p.stem.lower() for p in folder.iterdir()}
    new_id = f"{config_id}{USER_COPY_SUFFIX}"
    count = 1
    while new_id in taken:
        count += 1
        new_id = f"{config_id}{USER_COPY_SUFFIX}_{count}"
    name = edited.name if edited.name != builtin.name else f"{builtin.name} (my copy)"
    copy = msgspec.structs.replace(
        edited, id=new_id, name=name[:120], based_on=edited.based_on or config_id
    )
    write_atomic(folder / f"{new_id}.json", msgspec.json.format(msgspec.json.encode(copy)))
    return (
        f'Your edits to the built-in {builtin.name} were saved as a new printer, "{name}" '
        f"({new_id}.json), and the built-in was restored."
    )


def _is_remote_path(text: str) -> bool:
    """True for UNC and device paths: two leading slashes or backslashes, in any mix."""
    return text[:2] in {"\\\\", "//", "\\/", "/\\"}


def validate_system_config(
    cfg: SystemConfig, machines: Mapping[str, MachineConfig], *, source: str = "<memory>"
) -> None:
    """Check machine ids are unique, every reference resolves and paths are local.

    Args:
        cfg: A decoded system config.
        machines: Available machine configs (``MachineLibrary.configs``).
        source: File path or label for error messages.

    Raises:
        ConfigFileError: With the JSON path of the bad id, reference or path. An
            export ``default_dir`` that is a UNC or device path is rejected (SEC-008).
    """
    seen: set[str] = set()
    for i, entry in enumerate(cfg.machines):
        if entry.id in seen:
            raise ConfigFileError(source, f"$.machines[{i}].id: duplicate machine id {entry.id!r}")
        seen.add(entry.id)
        default_dir = entry.connection.default_dir
        if default_dir is not None and _is_remote_path(default_dir):
            raise ConfigFileError(
                source,
                f"$.machines[{i}].connection.default_dir: must be a local folder, "
                "not a network (UNC) or device path",
            )
        if entry.machine_config not in machines:
            raise ConfigFileError(
                source,
                f"$.machines[{i}].machine_config: unknown machine config {entry.machine_config!r}",
            )
    if cfg.default_machine is not None and cfg.default_machine not in seen:
        raise ConfigFileError(
            source, f"$.default_machine: no machine has id {cfg.default_machine!r}"
        )


def decode_system_config(
    data: bytes, machines: Mapping[str, MachineConfig], *, source: str = "<memory>"
) -> SystemConfig:
    """Parse and validate ``anticline_config.json``.

    Args:
        data: JSON bytes.
        machines: Available machine configs (``MachineLibrary.configs``).
        source: File path or label for error messages.

    Returns:
        The validated system config.

    Raises:
        ConfigFileError: If the data is malformed, from a newer Anticline, or has a
            duplicate id or dangling reference.
    """
    _check_version(data, SYSTEM_CONFIG_SCHEMA_VERSION, source)
    cfg = decode_json(
        _SYSTEM_DECODER, data, source=source, max_bytes=MAX_CONFIG_BYTES, error=ConfigFileError
    )
    validate_system_config(cfg, machines, source=source)
    return cfg


def builtin_system_config(machines: Mapping[str, MachineConfig]) -> SystemConfig:
    """Return the system config that ships with Anticline (one A1 mini, file export).

    Args:
        machines: Available machine configs; must include the built-in A1 mini.

    Returns:
        The validated built-in system config.

    Raises:
        ConfigFileError: If the bundled file is invalid or ``machines`` lacks a machine
            it references.
    """
    data = (resources.files("anticline.machine") / "builtin" / "anticline_config.json").read_bytes()
    return decode_system_config(data, machines, source="built-in:anticline_config.json")


def load_system_config(
    user_dir: Path | None, machines: Mapping[str, MachineConfig]
) -> SystemConfig:
    """Load the user's ``anticline_config.json``, or the built-in one if there is none.

    Args:
        user_dir: The per-user folder, or None for the built-in config.
        machines: Available machine configs.

    Returns:
        The validated system config.

    Raises:
        ConfigFileError: If the user's file exists but is invalid. The caller decides
            whether to fall back to ``builtin_system_config`` and tell the user.
    """
    path = None if user_dir is None else user_dir / "anticline_config.json"
    if path is None or not path.exists():
        return builtin_system_config(machines)
    data = read_bounded(path, max_bytes=MAX_CONFIG_BYTES, error=ConfigFileError)
    return decode_system_config(data, machines, source=str(path))


def default_machine_id(system: SystemConfig) -> str:
    """Return the id of the machine selected at start-up.

    Args:
        system: A validated system config.

    Returns:
        ``default_machine`` if set, otherwise the first entry's id.
    """
    return system.default_machine or system.machines[0].id


def entry_for(system: SystemConfig, machine_id: str | None = None) -> MachineEntry:
    """Return a system-config machine entry (name and connection) by id.

    Args:
        system: A validated system config.
        machine_id: An entry id, or None for ``default_machine_id(system)``.

    Returns:
        The matching entry.

    Raises:
        KeyError: If ``machine_id`` is not in the system config.
    """
    wanted = default_machine_id(system) if machine_id is None else machine_id
    for entry in system.machines:
        if entry.id == wanted:
            return entry
    raise KeyError(f"no machine {wanted!r} in the system config")


def machine_for(
    system: SystemConfig, machine_id: str | None, machines: Mapping[str, MachineConfig]
) -> MachineConfig:
    """Return the machine config behind a system-config machine id.

    Args:
        system: A system config validated against ``machines``.
        machine_id: An entry id, or None for ``default_machine_id(system)``.
        machines: The machine configs ``system`` was validated against.

    Returns:
        The machine config the entry refers to.

    Raises:
        KeyError: If ``machine_id`` is not in the system config, or ``machines`` is not
            the mapping ``system`` was validated against and lacks the referenced id.
    """
    return machines[entry_for(system, machine_id).machine_config]


def with_unlisted_machines(
    system: SystemConfig, machines: Mapping[str, MachineConfig]
) -> SystemConfig:
    """``system`` with a file-export entry for every machine config it doesn't list.

    Context:
        A user's own configs (e.g. the copies ``refresh_builtin_copies`` makes of
        edited built-ins) are selectable without editing ``anticline_config.json``.
        In memory only: the file isn't changed. Moved here from ``ui.startup`` so the
        command line (``anticline slice``) sees the same printers as the app.
    """
    listed = {entry.machine_config for entry in system.machines}
    taken = {entry.id for entry in system.machines}
    extra = [
        MachineEntry(
            id=config_id, machine_config=config_id, name=cfg.name, connection=FileExportConnection()
        )
        for config_id, cfg in sorted(machines.items())
        if config_id not in listed and config_id not in taken
    ]
    if not extra:
        return system
    return msgspec.structs.replace(system, machines=(*system.machines, *extra))


def load_printers(user_dir: Path | None) -> tuple[MachineLibrary, SystemConfig, list[str]]:
    """Load every printer the app offers: machine configs plus the system config.

    Context:
        Shared by the app's start-up and the command line, so both offer the same
        printers. It only reads: refreshing the built-in copies in the user's folder
        (``refresh_builtin_copies``) is the app's start-up job.

    Args:
        user_dir: The per-user folder (``core.paths.user_data_dir()``), or None for
            the built-ins alone.

    Returns:
        (machine library, system config with every unlisted machine added, warnings
        for the user). A broken ``anticline_config.json`` falls back to the built-in
        printer list with a warning; it never raises for user-file problems.
    """
    library = load_machine_library(user_dir)
    warnings = [f"Skipped a machine config: {e}" for e in library.errors]
    try:
        system = load_system_config(user_dir, library.configs)
    except ConfigFileError as exc:
        warnings.append(
            f"Using the built-in printer list because anticline_config.json is invalid: {exc}"
        )
        system = builtin_system_config(library.configs)
    return library, with_unlisted_machines(system, library.configs), warnings
