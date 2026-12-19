"""Read and write preset JSON files.

Context:
    Preset files are user-editable and may come from other people, so they are
    treated as untrusted input (docs/conventions/security.md): parsing is plain JSON
    through msgspec (no code execution), files are size-capped, unknown fields are
    rejected (except under ``extensions``), and every error names the file and the
    JSON path of the problem (ADR-0008). Writes are atomic so a crash never leaves a
    half-written preset.

Invariants:
    ``decode_preset(encode_preset(p), catalog) == validate_preset(p, catalog)`` for
    every valid preset ``p`` whose ``extensions`` hold only finite numbers (the round
    trip the S4 exit check requires; JSON has no infinity, so an out-of-range number in
    ``extensions`` comes back as null).
"""

from __future__ import annotations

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
from anticline.settings.presets import (
    PRESET_SCHEMA_VERSION,
    LayerKind,
    Preset,
    validate_preset,
    validate_values,
)
from anticline.settings.schema import SettingError

MAX_PRESET_BYTES: Final = 1 << 20
"""Largest preset file accepted (1 MiB). Real presets are a few KiB."""


class SettingsFileError(JsonFileError):
    """A settings file could not be read, parsed, validated or written.

    Attributes:
        source: The file path (or a label for in-memory data).
        message: What was wrong, including the JSON path where one applies.
    """


class _RawPreset(msgspec.Struct, kw_only=True, forbid_unknown_fields=True):
    """``Preset`` as read from disk: values are any JSON so type errors name their key."""

    schema_version: int
    name: str
    kind: LayerKind
    inherits: str | None = None
    values: dict[str, object] = msgspec.field(default_factory=dict)
    extensions: dict[str, object] = msgspec.field(default_factory=dict)


class _Header(msgspec.Struct):
    """Just the version field, decoded first so older or newer formats get a clear error."""

    schema_version: int


_HEADER_DECODER: Final = msgspec.json.Decoder(_Header)
# float_hook=float: untyped numbers (raw ``values``) that overflow, like 1e400, become
# inf instead of a msgspec "out of range" error, so coerce reports them by key.
_RAW_DECODER: Final = msgspec.json.Decoder(_RawPreset, float_hook=float)


def decode_preset(data: bytes, catalog: Catalog, *, source: str = "<memory>") -> Preset:
    """Parse and validate a preset from JSON bytes.

    Args:
        data: UTF-8 JSON text of one preset; a leading UTF-8 byte-order mark is ignored.
        catalog: The settings that exist.
        source: Label used in error messages, normally the file path.

    Returns:
        The validated, canonical preset (see ``validate_preset``).

    Algorithm:
        Size check and BOM strip, then ``schema_version`` alone (so a file from a newer
        Anticline gets a version message rather than an unknown-field error), then the
        full strict decode with ``values`` as raw JSON, then catalog validation (which
        reports wrong types as ``$.values.<key>``).

    Raises:
        SettingsFileError: If the data is too large, not JSON, has the wrong shape,
            has an unsupported ``schema_version``, or fails validation. The message
            carries the JSON path, e.g. ``$.values.wall_loops``.
    """
    header = decode_json(
        _HEADER_DECODER,
        data,
        source=source,
        max_bytes=MAX_PRESET_BYTES,
        error=SettingsFileError,
        what="not a preset file: ",
    )
    if header.schema_version > PRESET_SCHEMA_VERSION:
        raise SettingsFileError(
            source,
            f"schema_version {header.schema_version} is newer than this Anticline supports "
            f"({PRESET_SCHEMA_VERSION}); update Anticline to open it",
        )
    if header.schema_version < 1:
        raise SettingsFileError(source, f"invalid schema_version {header.schema_version}")
    # Version 1 is the first format, so there is nothing to migrate yet. Future
    # versions add migrations here, keyed by the version they upgrade from.
    raw = decode_json(
        _RAW_DECODER, data, source=source, max_bytes=MAX_PRESET_BYTES, error=SettingsFileError
    )
    try:
        preset = Preset(
            schema_version=raw.schema_version,
            name=raw.name,
            kind=raw.kind,
            inherits=raw.inherits,
            values=validate_values(raw.kind, raw.values, catalog),
            extensions=raw.extensions,
        )
        return validate_preset(preset, catalog)
    except SettingError as exc:
        raise SettingsFileError(source, str(exc)) from exc


def encode_preset(preset: Preset) -> bytes:
    """Serialize a preset as indented JSON with sorted keys and a trailing newline.

    Args:
        preset: The preset to write. Callers should validate it first.

    Returns:
        UTF-8 JSON bytes; struct fields stay in declaration order, dict keys are sorted
        so files diff cleanly.
    """
    return encode_pretty(preset)


def load_preset(path: Path, catalog: Catalog) -> Preset:
    """Read and validate one preset file.

    Args:
        path: The preset JSON file.
        catalog: The settings that exist.

    Returns:
        The validated preset.

    Raises:
        SettingsFileError: If the path is missing or not a regular file, unreadable,
            too large or invalid.

    Algorithm:
        Reject non-regular files (a FIFO or device could block or never end), then read
        at most ``MAX_PRESET_BYTES + 1`` bytes, so the cap holds even if the file grows
        after it was opened.
    """
    data = read_bounded(path, max_bytes=MAX_PRESET_BYTES, error=SettingsFileError)
    return decode_preset(data, catalog, source=str(path))


def save_preset(preset: Preset, path: Path, catalog: Catalog) -> None:
    """Validate a preset and write it atomically.

    Context:
        Writes to a temporary file in the target directory, flushes it to disk, then
        renames it over ``path``, so readers see either the old or the new file.
        On Windows the rename fails if another program holds the target open without
        delete sharing; the temporary file is then removed and the old file kept.
        Later, on POSIX: the new file gets the temp file's 0600 mode rather than the
        old file's, and the directory is not fsynced after the rename.

    Args:
        preset: The preset to save. ``schema_version`` is written as the current version.
        path: Destination file; its directory must exist.
        catalog: The settings that exist.

    Raises:
        SettingError: If the preset fails validation (nothing is written).
        SettingsFileError: If the file cannot be written.
    """
    clean = validate_preset(
        msgspec.structs.replace(preset, schema_version=PRESET_SCHEMA_VERSION), catalog
    )
    write_atomic(path, encode_preset(clean), error=SettingsFileError)
