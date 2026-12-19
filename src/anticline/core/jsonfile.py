"""Safe reading and writing of user-editable JSON files (presets, configs, preferences).

Context:
    Every JSON file Anticline reads may come from someone else, so it is untrusted
    input (docs/conventions/security.md). The rules learned in S4 review (SEC-006,
    SEC-007) live here once, for every file type:

    - reads accept regular files only and are bounded to the size cap, so a FIFO,
      device or growing file can't block or exhaust memory;
    - a leading UTF-8 byte-order mark is ignored (Windows editors write one);
    - every parse failure, including ``RecursionError`` from absurdly deep nesting,
      becomes a ``JsonFileError`` that names the file;
    - writes are atomic: temp file in the same directory, fsync, rename.

    Callers own their schemas; this module only moves bytes and maps errors.
"""

from __future__ import annotations

import codecs
import os
import tempfile
from pathlib import Path

import msgspec


class JsonFileError(ValueError):
    """A JSON file could not be read, parsed, validated or written.

    Attributes:
        source: The file path, or a label for in-memory data.
        message: What was wrong, including the JSON path where one applies.
    """

    def __init__(self, source: str, message: str) -> None:
        super().__init__(f"{source}: {message}")
        self.source = source
        self.message = message

    def __reduce__(self) -> tuple[type[JsonFileError], tuple[str, str]]:
        # Rebuild from both arguments so copy/pickle work (errors may cross a
        # worker-process boundary).
        return (type(self), (self.source, self.message))


def decode_json[T](
    decoder: msgspec.json.Decoder[T],
    data: bytes,
    *,
    source: str,
    max_bytes: int,
    error: type[JsonFileError] = JsonFileError,
    what: str = "",
) -> T:
    """Decode untrusted JSON bytes, mapping every failure to ``error``.

    Args:
        decoder: A msgspec decoder for the target type (strictness is its concern).
        data: Raw file content.
        source: File path or label for error messages.
        max_bytes: Largest accepted input.
        error: ``JsonFileError`` subclass to raise.
        what: Prefix for parse-error messages, e.g. "not a preset file: ".

    Returns:
        The decoded object.

    Raises:
        JsonFileError: (as ``error``) if ``data`` is over ``max_bytes``, not JSON, the
            wrong shape (msgspec's message carries the JSON path) or nested so deeply
            that decoding raises ``RecursionError``.
    """
    if len(data) > max_bytes:
        raise error(source, f"file is {len(data)} bytes; files are limited to {max_bytes}")
    data = data.removeprefix(codecs.BOM_UTF8)
    try:
        return decoder.decode(data)
    except msgspec.DecodeError as exc:
        raise error(source, f"{what}{exc}") from exc
    except RecursionError as exc:
        raise error(source, f"{what}JSON is nested too deeply") from exc


def read_bounded(
    path: Path, *, max_bytes: int, error: type[JsonFileError] = JsonFileError
) -> bytes:
    """Read a regular file, at most ``max_bytes + 1`` bytes.

    Context:
        The extra byte lets ``decode_json`` report an oversize file without the read
        ever exceeding the cap, even if the file grows after it was opened.

    Args:
        path: The file to read.
        max_bytes: The caller's size cap.
        error: ``JsonFileError`` subclass to raise.

    Returns:
        The file's bytes (possibly ``max_bytes + 1`` long, which the decoder rejects).

    Raises:
        JsonFileError: (as ``error``) if the path is missing, not a regular file, or
            cannot be read.
    """
    try:
        if not path.exists():
            raise error(str(path), "file not found")
        if not path.is_file():
            raise error(str(path), "not a regular file")
        with path.open("rb") as f:
            return f.read(max_bytes + 1)
    except OSError as exc:
        raise error(str(path), f"cannot read file: {exc.strerror or exc}") from exc


def write_atomic(path: Path, data: bytes, *, error: type[JsonFileError] = JsonFileError) -> None:
    """Write ``data`` to ``path`` so readers see either the old file or the new one.

    Context:
        Temp file in the target directory, flush and fsync, then ``os.replace``. On
        Windows the rename fails if another program holds the target open without
        delete sharing; the temp file is then removed and the old file kept.
        Later, on POSIX: the new file gets the temp file's 0600 mode rather than the
        old file's, and the directory is not fsynced after the rename.

    Args:
        path: Destination file; its directory must exist.
        data: The complete new content.
        error: ``JsonFileError`` subclass to raise.

    Raises:
        JsonFileError: (as ``error``) if the file cannot be written.
    """
    tmp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "wb", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False
        ) as tmp:
            tmp_name = tmp.name
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp_name, path)
        tmp_name = None
    except OSError as exc:
        raise error(str(path), f"cannot write file: {exc.strerror or exc}") from exc
    finally:
        if tmp_name is not None:
            Path(tmp_name).unlink(missing_ok=True)


def encode_pretty(obj: object) -> bytes:
    """Encode as indented JSON with sorted dict keys and a trailing newline.

    Args:
        obj: A msgspec-encodable object (Structs keep their field order).

    Returns:
        UTF-8 JSON bytes that diff cleanly.
    """
    return msgspec.json.format(msgspec.json.encode(obj, order="deterministic"), indent=2) + b"\n"
