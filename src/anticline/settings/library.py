"""The preset library: built-in presets plus the user's saved ones.

Context:
    Built-in presets ship in ``anticline/settings/builtin/presets/<kind>/``; user
    presets live in ``<user data>/presets/<kind>/`` (ADR-0008). One preset per kind
    is built in for the MVP (A1 mini 0.4, Generic PLA, 0.20mm Standard); their values
    are empty because the catalog defaults already are those presets. Users save
    their own as children of a built-in (``inherits``) holding only what changed.

    Preset files are untrusted input: they go through ``settings.files`` (bounded,
    depth-safe, strict). A bad user file is skipped and reported, never fatal.
"""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Mapping
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from types import MappingProxyType
from typing import Final

from anticline.settings.catalog import Catalog
from anticline.settings.files import SettingsFileError, decode_preset, load_preset, save_preset
from anticline.settings.presets import LayerKind, Preset, flatten

PRESET_KINDS: Final = (LayerKind.MACHINE, LayerKind.FILAMENT, LayerKind.PROCESS)
"""The kinds that have named presets (project and object layers live in projects)."""

BUILTIN_SOURCE: Final = "built-in"
MAX_USER_PRESETS: Final = 512
"""Most user preset files read per kind."""
MAX_SCANNED_ENTRIES: Final = 4096
"""Most folder entries listed per kind while looking for presets."""
_REPARSE_POINT: Final = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)

_UNSAFE = re.compile(r"[^A-Za-z0-9 ._@()+-]")
_RESERVED = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)


@dataclass(frozen=True, slots=True)
class PresetEntry:
    """One preset and where it came from.

    Attributes:
        preset: The validated preset (``inherits`` not yet expanded).
        source: File path, or ``BUILTIN_SOURCE``.
    """

    preset: Preset
    source: str

    @property
    def builtin(self) -> bool:
        """True for presets that ship with Anticline (read-only)."""
        return self.source == BUILTIN_SOURCE


@dataclass(frozen=True, slots=True)
class PresetLibrary:
    """A snapshot of every preset available; reload it after saving.

    Attributes:
        entries: Presets by kind, then name (built-ins first, then user presets A-Z).
        errors: User files that were skipped, for the UI to report.
    """

    entries: Mapping[LayerKind, Mapping[str, PresetEntry]]
    errors: tuple[SettingsFileError, ...]

    def names(self, kind: LayerKind) -> tuple[str, ...]:
        """Preset names of one kind, in display order."""
        return tuple(self.entries.get(kind, {}))

    def entry(self, kind: LayerKind, name: str) -> PresetEntry:
        """Look up a preset.

        Raises:
            KeyError: If there is no such preset.
        """
        return self.entries[kind][name]

    def flattened(self, kind: LayerKind, name: str) -> Preset:
        """Return the preset with its ``inherits`` chain expanded (``presets.flatten``).

        Raises:
            KeyError: If there is no such preset.
            SettingError: If the chain is broken (missing parent, loop, too deep).
        """
        family = {n: e.preset for n, e in self.entries[kind].items()}
        return flatten(family[name], family)


def safe_filename(name: str) -> str:
    """Turn a preset name into a safe file name (no path, no reserved device names).

    Returns:
        A stem plus ``.json``: unsafe characters become ``_``, at most 100 characters,
        and Windows device names (``CON``, ``NUL``, ...) get a leading ``_``.
    """
    stem = _UNSAFE.sub("_", name).strip(" .")[:100].rstrip(" .") or "preset"
    if stem.split(".")[0].rstrip(" ").upper() in _RESERVED:
        stem = "_" + stem
    return f"{stem}.json"


def _builtin_presets(catalog: Catalog) -> dict[LayerKind, dict[str, PresetEntry]]:
    root = resources.files("anticline.settings") / "builtin" / "presets"
    out: dict[LayerKind, dict[str, PresetEntry]] = {kind: {} for kind in PRESET_KINDS}
    for kind in PRESET_KINDS:
        folder = root / kind.value
        for item in sorted(folder.iterdir(), key=lambda e: e.name):
            if item.name.endswith(".json"):
                preset = decode_preset(item.read_bytes(), catalog, source=f"built-in:{item.name}")
                if preset.kind is not kind:
                    raise SettingsFileError(f"built-in:{item.name}", f"$.kind must be {kind}")
                out[kind][preset.name] = PresetEntry(preset, BUILTIN_SOURCE)
    return out


def _is_link(path: Path) -> bool:
    """True for symlinks and Windows reparse points (junctions, app links)."""
    try:
        info = path.lstat()
    except OSError:
        return True
    attributes = getattr(info, "st_file_attributes", 0)
    return stat.S_ISLNK(info.st_mode) or bool(attributes & _REPARSE_POINT)


def _list_preset_files(folder: Path, errors: list[SettingsFileError]) -> list[Path]:
    """Regular ``*.json`` files in ``folder``, bounded; links are skipped (SEC-012)."""
    found: list[Path] = []
    try:
        if not folder.is_dir():
            return []
        with os.scandir(folder) as entries:
            for scanned, entry in enumerate(entries, start=1):
                if scanned > MAX_SCANNED_ENTRIES:
                    message = f"stopped listing after {MAX_SCANNED_ENTRIES} entries"
                    errors.append(SettingsFileError(str(folder), message))
                    break
                path = Path(entry.path)
                if path.suffix.lower() != ".json":
                    continue
                if _is_link(path):
                    errors.append(SettingsFileError(str(path), "skipped: links are not followed"))
                    continue
                found.append(path)
    except OSError as exc:
        errors.append(SettingsFileError(str(folder), f"cannot list folder: {exc.strerror or exc}"))
        return []
    found.sort()
    if len(found) > MAX_USER_PRESETS:
        message = f"only the first {MAX_USER_PRESETS} of {len(found)} presets were read"
        errors.append(SettingsFileError(str(folder), message))
    return found[:MAX_USER_PRESETS]


def _free_path(folder: Path, name: str) -> Path:
    """A file name for a new preset that no existing file uses, ignoring case (SEC-010)."""
    taken = {p.name.casefold() for p in folder.iterdir()} if folder.is_dir() else set()
    first = folder / safe_filename(name)
    if first.name.casefold() not in taken:
        return first
    for n in range(2, 1000):
        candidate = folder / f"{first.stem} ({n}).json"
        if candidate.name.casefold() not in taken:
            return candidate
    raise SettingsFileError(str(folder), f"no free file name for {name!r}")


def load_preset_library(catalog: Catalog, user_dir: Path | None) -> PresetLibrary:
    """Load built-in presets and the user's presets.

    Args:
        catalog: The settings that exist.
        user_dir: The per-user folder; ``presets/<kind>/*.json`` are read. None means
            built-ins only.

    Returns:
        The library. User presets whose name matches a built-in, whose kind doesn't
        match their folder, or that are invalid, are skipped and listed in ``errors``.

    Raises:
        SettingsFileError: Only if a built-in preset is invalid (a packaging bug).
    """
    entries = _builtin_presets(catalog)
    errors: list[SettingsFileError] = []
    for kind in PRESET_KINDS:
        folder = None if user_dir is None else user_dir / "presets" / kind.value
        if folder is None:
            continue
        files = _list_preset_files(folder, errors)
        user: dict[str, PresetEntry] = {}
        for path in files:
            try:
                preset = load_preset(path, catalog)
            except SettingsFileError as exc:
                errors.append(exc)
                continue
            if preset.kind is not kind:
                errors.append(
                    SettingsFileError(
                        str(path), f"$.kind: a {preset.kind} preset in the {kind} folder"
                    )
                )
            elif preset.name in entries[kind] or preset.name in user:
                errors.append(
                    SettingsFileError(str(path), f"$.name: {preset.name!r} is already used")
                )
            else:
                user[preset.name] = PresetEntry(preset, str(path))
        entries[kind].update(sorted(user.items(), key=lambda item: item[0].casefold()))
    frozen = {kind: MappingProxyType(found) for kind, found in entries.items()}
    return PresetLibrary(MappingProxyType(frozen), tuple(errors))


def save_user_preset(
    preset: Preset, user_dir: Path, catalog: Catalog, library: PresetLibrary
) -> Path:
    """Write a user preset to ``<user_dir>/presets/<kind>/<safe name>.json``.

    Args:
        preset: The preset (normally ``SettingsSession.as_preset``).
        user_dir: The per-user folder; created if missing.
        catalog: The settings that exist.
        library: The current library, to refuse names of built-in presets.

    Returns:
        The file written. An existing user preset with the same name is replaced in
        place; a new name gets a file name no other file uses (``name (2).json``, ...).

    Raises:
        ValueError: If the name belongs to a built-in preset or the kind has no presets.
        SettingError: If the preset is invalid (nothing is written).
        SettingsFileError: If the file cannot be written.
    """
    if preset.kind not in PRESET_KINDS:
        raise ValueError(f"{preset.kind} layers are not saved as presets")
    existing = library.entries.get(preset.kind, {}).get(preset.name)
    if existing is not None and existing.builtin:
        raise ValueError(f"{preset.name!r} is a built-in preset; choose another name")
    folder = user_dir / "presets" / preset.kind.value
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise SettingsFileError(
            str(folder), f"cannot create folder: {exc.strerror or exc}"
        ) from exc
    # A new preset never takes over another file, even one whose name differs only in
    # case or maps to the same safe file name (SEC-010).
    path = Path(existing.source) if existing is not None else _free_path(folder, preset.name)
    save_preset(preset, path, catalog)
    return path
