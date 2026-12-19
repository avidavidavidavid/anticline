r"""Per-user preferences: Quick Access pins, the Advanced toggle, selected presets.

Context:
    Owner decision (2026-12-05): pins live in one per-user preferences JSON file in
    ``%APPDATA%\Anticline`` (``core.paths.user_data_dir()``), never in presets or
    projects. The file is user-editable, so it is read like every other JSON file
    (``core.jsonfile``: bounded, depth-safe, strict); a broken file never stops the
    app: ``load_prefs`` falls back to defaults and reports why.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Final

import msgspec

from anticline.core.jsonfile import (
    JsonFileError,
    decode_json,
    encode_pretty,
    read_bounded,
    write_atomic,
)
from anticline.settings.catalog import Catalog

PREFS_SCHEMA_VERSION: Final = 1
PREFS_FILE: Final = "prefs.json"
MAX_PREFS_BYTES: Final = 256 * 1024


class PrefsFileError(JsonFileError):
    """The preferences file could not be read, parsed or written."""


class UserPrefs(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """What the user chose, independent of any preset or project.

    Attributes:
        schema_version: File format version.
        pinned: Setting keys pinned to Quick Access, or None for the catalog's defaults.
        advanced: Whether the panel shows every setting (Advanced on).
        presets: Selected preset name per preset kind ("machine", "filament", "process").
        extensions: Preserved, ignored data.
    """

    schema_version: int = PREFS_SCHEMA_VERSION
    pinned: tuple[str, ...] | None = None
    advanced: bool = False
    presets: dict[str, str] = msgspec.field(default_factory=dict)
    extensions: dict[str, object] = msgspec.field(default_factory=dict)


_DECODER: Final = msgspec.json.Decoder(UserPrefs)


def pinned_keys(prefs: UserPrefs, catalog: Catalog) -> frozenset[str]:
    """Return the Quick Access keys: the user's pins, or the defaults if never changed.

    Unknown keys (a setting removed in a later version) are dropped silently.
    """
    if prefs.pinned is None:
        return catalog.default_pins()
    return frozenset(k for k in prefs.pinned if k in catalog)


def with_pins(prefs: UserPrefs, pins: frozenset[str]) -> UserPrefs:
    """Return ``prefs`` with ``pins`` stored (sorted, so the file diffs cleanly)."""
    return msgspec.structs.replace(prefs, pinned=tuple(sorted(pins)))


def decode_prefs(data: bytes, *, source: str = "<memory>") -> UserPrefs:
    """Parse preferences JSON.

    Raises:
        PrefsFileError: If the data is too large, malformed, or from a newer Anticline.
    """
    prefs = decode_json(
        _DECODER, data, source=source, max_bytes=MAX_PREFS_BYTES, error=PrefsFileError
    )
    if prefs.schema_version > PREFS_SCHEMA_VERSION or prefs.schema_version < 1:
        raise PrefsFileError(source, f"unsupported schema_version {prefs.schema_version}")
    return prefs


def load_prefs(user_dir: Path | None) -> tuple[UserPrefs, tuple[str, ...]]:
    """Read ``<user_dir>/prefs.json``, falling back to defaults.

    Args:
        user_dir: The per-user folder, or None for defaults.

    Returns:
        (prefs, warnings). A missing file gives defaults and no warning; an invalid
        one gives defaults and one warning, and is renamed to ``prefs.json.bad`` so
        the next save cannot overwrite it.
    """
    if user_dir is None:
        return UserPrefs(), ()
    path = user_dir / PREFS_FILE
    if not path.exists():
        return UserPrefs(), ()
    try:
        data = read_bounded(path, max_bytes=MAX_PREFS_BYTES, error=PrefsFileError)
        return decode_prefs(data, source=str(path)), ()
    except PrefsFileError as exc:
        # Keep the user's file: the next save would otherwise overwrite it (SEC-012).
        backup = path.with_name(PREFS_FILE + ".bad")
        try:
            os.replace(path, backup)
            kept = f"; the old file was kept as {backup.name}"
        except OSError:
            kept = ""
        return UserPrefs(), (f"Using default preferences: {exc}{kept}",)


def save_prefs(prefs: UserPrefs, user_dir: Path) -> Path:
    """Write ``<user_dir>/prefs.json`` atomically, creating the folder if needed.

    Raises:
        PrefsFileError: If the folder or file cannot be written.
    """
    try:
        user_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise PrefsFileError(str(user_dir), f"cannot create folder: {exc.strerror or exc}") from exc
    path = user_dir / PREFS_FILE
    clean = msgspec.structs.replace(prefs, schema_version=PREFS_SCHEMA_VERSION)
    write_atomic(path, encode_pretty(clean), error=PrefsFileError)
    return path


def selected_presets(prefs: UserPrefs) -> Mapping[str, str]:
    """The remembered preset name per kind (read-only view)."""
    return dict(prefs.presets)
