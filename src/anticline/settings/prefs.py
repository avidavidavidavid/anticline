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
from typing import Any, Final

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


ANCHOR_EXPAND_KEY: Final = "anchor_expand_selection"
"""``extensions`` key: grow anchor-face picks on meshes (bool, default True)."""
ANCHOR_SLOPE_KEY: Final = "anchor_slope_limit_deg"
"""``extensions`` key: the user's slope limit for grown picks, degrees, or null."""


class AnchorSelectionPrefs(msgspec.Struct, frozen=True, kw_only=True):
    """How the anchor-face tool picks on meshes without CAD faces (owner, 2026-12-20).

    Context:
        A selection preference, not a slicing setting, so it lives in the user's
        preferences (``UserPrefs.extensions``; no schema change), not in presets
        or projects.

    Attributes:
        expand: Grow a pick across gently turning edges (else the exact flat region).
        slope_limit_deg: Steepest slope a grown pick may include, degrees from
            the bed plane; None uses the printer's layer-slope limit.
    """

    expand: bool = True
    slope_limit_deg: float | None = None


def anchor_selection_prefs(prefs: UserPrefs) -> AnchorSelectionPrefs:
    """Read the anchor selection preferences, ignoring values of the wrong type.

    The file is user-editable, so anything other than a bool for the toggle or a
    number in (0, 90] for the limit falls back to the default.
    """
    expand = prefs.extensions.get(ANCHOR_EXPAND_KEY, True)
    stored = prefs.extensions.get(ANCHOR_SLOPE_KEY)
    limit: float | None = None
    if isinstance(stored, int | float) and not isinstance(stored, bool):
        value = float(stored)
        if 0.0 < value <= 90.0:  # also rejects NaN
            limit = value
    return AnchorSelectionPrefs(
        expand=expand if isinstance(expand, bool) else True, slope_limit_deg=limit
    )


def with_anchor_selection(prefs: UserPrefs, selection: AnchorSelectionPrefs) -> UserPrefs:
    """Return ``prefs`` with ``selection`` stored in its extensions (others kept)."""
    limit = selection.slope_limit_deg
    extensions = {
        **prefs.extensions,
        ANCHOR_EXPAND_KEY: selection.expand,
        ANCHOR_SLOPE_KEY: limit if limit is not None and 0.0 < limit <= 90.0 else None,
    }
    return msgspec.structs.replace(prefs, extensions=extensions)


UPDATES_KEY: Final = "updates"
"""``extensions`` key: the update check's switch and what it remembers (ADR-0028)."""
MAX_UPDATE_VALUE_CHARS: Final = 32
"""Longest day or version read back; ours are far shorter."""


class UpdatePrefs(msgspec.Struct, frozen=True, kw_only=True):
    """What the update check remembers from one start to the next (ADR-0028).

    Context:
        Stored in ``UserPrefs.extensions``, so older versions keep it untouched. Days are
        ISO dates of the user's own calendar, versions are texts such as "0.1.0b5"; both
        are only compared or parsed (``anticline.updates``), never shown as they are.

    Attributes:
        at_startup: Ask GitHub for the newest version when the app starts.
        checked_on: The day GitHub last answered, or "".
        found: The newest version it named then, or "" if there was none.
        quiet_on: The day the user pressed "Not today", or "".
        ignored: The version the user doesn't want to hear about, or "".
    """

    at_startup: bool = True
    checked_on: str = ""
    found: str = ""
    quiet_on: str = ""
    ignored: str = ""


def update_prefs(prefs: UserPrefs) -> UpdatePrefs:
    """Read what the update check remembers; anything malformed counts as not there."""
    stored = prefs.extensions.get(UPDATES_KEY)
    if not isinstance(stored, dict):
        return UpdatePrefs()
    kept: dict[str, Any] = {}
    for field in msgspec.structs.fields(UpdatePrefs):
        value = stored.get(field.name)
        if type(value) is type(field.default) and len(str(value)) <= MAX_UPDATE_VALUE_CHARS:
            kept[field.name] = value
    return UpdatePrefs(**kept)


def with_update_prefs(prefs: UserPrefs, updates: UpdatePrefs) -> UserPrefs:
    """Return ``prefs`` with ``updates`` stored in its extensions (others kept)."""
    extensions = {**prefs.extensions, UPDATES_KEY: msgspec.structs.asdict(updates)}
    return msgspec.structs.replace(prefs, extensions=extensions)
