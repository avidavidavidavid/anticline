"""``anticline slice``: slice a project file to G-code from the command line.

Context:
    Owner request (2026-12-06): the first job of the alpha phase. Planned for S20 to
    drive batch tests and benchmarks without the UI. It is headless (no Qt), and
    takes a project through the same steps as the app, using the same functions:

    1. printers and presets from the user's folder (``load_printers``,
       ``load_preset_library``), read-only;
    2. open the ``.anticline`` file (``open_project_file``: every embedded source
       is re-imported in the contained worker process, so untrusted geometry never
       loads in this process);
    3. the project's presets and edits (``apply_settings``), then any ``--set``
       overrides, all validated by the settings catalog;
    4. slice and run the export gate (``pipeline.slice_and_check``);
    5. G-code, written atomically (``pipeline.export_gcode_file``, which refuses
       unsafe toolpaths).

    A file sliced here matches the one the app exports for the same project. Of a
    project with several plates (ADR-0027), one plate is sliced, or all of them into
    one file each.

Usage:
    ``anticline slice PROJECT.anticline [-o OUT.gcode] [--machine ID]
    [--plate N | --all-plates] [--plate-type NAME] [--set KEY=VALUE ...]
    [--builtin-only] [--json] [--quiet]``

Exit codes:
    0 the G-code was written; 1 the project couldn't be opened, sliced or exported;
    2 bad command-line options; 130 interrupted (Ctrl+C); 141 the reader of
    ``-o -`` closed the pipe early.

Security:
    The project file is untrusted. It is parsed by ``io.project_file`` (bounded
    archive reads) and its sources in the import worker. Nothing in it can run a
    command or choose where files are written. The only output is the path the
    user gave (or the project's name with ``.gcode``). Every message that can
    quote file content is passed through ``clean_text``, so a crafted name can't
    put terminal escape sequences on the console.
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import difflib
import json
import logging
import os
import sys
import tempfile
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Final, TextIO

from anticline import __version__
from anticline.core.debuglog import SafeFormatter
from anticline.core.paths import user_data_dir
from anticline.io.importer import clean_text
from anticline.io.project_codec import apply_settings, open_project_file
from anticline.io.project_file import MAX_PROJECT_BYTES, ProjectFileError
from anticline.machine.config import MachineConfig
from anticline.machine.configfile import load_printers, machine_for
from anticline.model.project import Project
from anticline.pipeline import (
    build_gcode,
    export_gcode_file,
    plate_gcode_path,
    skipped_parts_message,
    slice_and_check,
)
from anticline.post.bambu import GcodeResult, PostError, PostSettings, format_duration
from anticline.settings.catalog import BUILTIN_CATALOG
from anticline.settings.library import load_preset_library
from anticline.settings.schema import SettingDef, SettingError, SettingValue
from anticline.settings.session import SettingsSession
from anticline.slicing.planner import SliceError, SliceSettings

EXIT_OK: Final = 0
"""The G-code was written."""
EXIT_FAILED: Final = 1
"""The project couldn't be opened, sliced or exported."""
EXIT_USAGE: Final = 2
"""Bad command-line options (argparse uses 2 as well)."""
EXIT_INTERRUPTED: Final = 130
"""Stopped with Ctrl+C (the shell convention, 128 + SIGINT)."""
EXIT_PIPE_CLOSED: Final = 141
"""The reader of ``-o -`` closed the pipe early (the shell convention, 128 + SIGPIPE)."""

MESSAGE_CHARS: Final = 2000
"""Longest message printed for one error or warning (after cleaning)."""

_TRUE: Final = frozenset({"true", "yes", "on", "1"})
_FALSE: Final = frozenset({"false", "no", "off", "0"})
"""Spellings accepted for on/off settings in ``--set`` (case-insensitive)."""

log = logging.getLogger(__name__)


class CliError(Exception):
    """A failure to report and exit with.

    Args:
        message: What went wrong, for the user (cleaned before printing).
        code: The exit code (``EXIT_FAILED`` or ``EXIT_USAGE``).
    """

    def __init__(self, message: str, code: int = EXIT_FAILED) -> None:
        super().__init__(message)
        self.code = code


STDIO: Final = "-"
"""The path that means stdin (for the project) or stdout (for ``-o``)."""

LOGO: Final = r"""
        /\
       /  `-.                  A N T I C L I N E
      / /\   `-._              non-planar slicer
     / /  `-.    `-.______
    / / /\   `-._              anticline slice:
   / / /  `-.    `-.______     project file -> G-code, no UI
  / / /      `-._
 / / /           `-.______
/ / /
"""
"""The help screen's title: the Anticline mark (three stacked anticline stripes) in
plain 7-bit ASCII, so it shows the same in every terminal and code page."""

EXAMPLES: Final = """\
examples:
  anticline slice part.anticline
      Slice with the printer, plate and settings saved in the project.
      Writes part.gcode next to it.

  anticline slice part.anticline -o out/part.gcode --set layer_height_mm=0.16
      Override one setting for this run (repeat --set for more).
      List every key with: anticline slice --list-settings

  anticline slice part.anticline --machine p1s --plate-type textured_pei
      Slice for another printer or plate type than the one saved in the project.

  anticline slice part.anticline --all-plates
      Slice every plate that has something on it, one file each:
      part-plate-1.gcode, part-plate-2.gcode ... (--plate 2 slices only that one).

  anticline slice part.anticline --builtin-only --json
      Reproducible run (built-in printers and presets only) with a
      machine-readable summary: layers, moves, time, filament, warnings.

piping:
  anticline slice part.anticline --json | jq .estimated_time_s
      The JSON summary is one line on stdout; warnings go to stderr.
  anticline slice part.anticline -o - > part.gcode
      "-o -" writes the G-code to stdout (the summary moves to stderr).
  type part.anticline | anticline slice - -o part.gcode       (Windows cmd)
  cat part.anticline | anticline slice - -o part.gcode        (POSIX shells)
      "-" as the project reads it from stdin; -o is then required.

exit codes:
  0 written   1 could not open, slice or export   2 bad options
  130 stopped with Ctrl+C   141 the reader of -o - closed the pipe early
"""
"""The help screen's closing section: worked examples, piping and exit codes."""


def build_parser() -> argparse.ArgumentParser:
    """The ``anticline slice`` argument parser.

    Context:
        Owner request (2026-12-07): ``-h``, ``--help`` and ``-help`` show a title
        with the ASCII logo, a descriptive entry for every option, and worked
        examples (``EXAMPLES``), including piping. ``--h`` also works (argparse
        accepts unambiguous abbreviations of long options).

    Returns:
        A parser whose namespace has ``project`` (a path, ``-`` for stdin, or None
        with ``--list-settings``), ``output`` (``-`` for stdout), ``machine``,
        ``plate`` (counted from 1, or None), ``all_plates``, ``plate_type``,
        ``overrides`` (list of ``KEY=VALUE``), ``builtin_only``, ``list_settings``,
        ``json`` and ``quiet``.
    """
    parser = argparse.ArgumentParser(
        prog="anticline slice",
        description=LOGO + "\nSlice an Anticline project (.anticline) to G-code without the UI, "
        "the same way\nthe app's Export G-code does (same printers, presets, safety checks).",
        epilog=EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        add_help=False,
    )
    parser.add_argument(
        "-h", "--help", "-help", action="help", help="show this help (with examples) and exit"
    )
    parser.add_argument(
        "--version", action="version", version=f"Anticline {__version__}", help="show the version"
    )
    parser.add_argument(
        "project",
        type=Path,
        nargs="?",
        help="the .anticline project to slice, as saved by the app (File > Save). "
        "Use - to read it from stdin.",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        metavar="FILE",
        help="where to write the G-code. Default: the project's name with .gcode, next to "
        "it, and with -plate-N if the project has several plates. Use - for stdout. An "
        "existing file is replaced only once the new one is complete.",
    )
    parser.add_argument(
        "--machine",
        metavar="ID",
        help="printer to slice for, by id (for example a1_mini or p1s). Default: the "
        "printer saved in the project. An unknown id lists the ones available.",
    )
    which = parser.add_mutually_exclusive_group()
    which.add_argument(
        "--plate",
        type=int,
        metavar="N",
        help="which plate to slice, counted from 1, for a project with several plates. "
        "Default: the one that was selected when the project was saved.",
    )
    which.add_argument(
        "--all-plates",
        action="store_true",
        help="slice every plate that has something on it, into one file each. The files "
        "are named after -o (or the project) with -plate-1, -plate-2 ... added.",
    )
    parser.add_argument(
        "--plate-type",
        metavar="NAME",
        help="build plate type, named in the start G-code, where the printer's "
        "start-up routine checks it (for example textured_pei). Bed temperatures come "
        "from the filament settings. Default: the plate saved in the project.",
    )
    parser.add_argument(
        "--set",
        dest="overrides",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="override one setting on top of the project's presets and edits, for this "
        "run only; repeatable. Values are checked like the app's settings panel "
        "(type, range, choices). Example: --set layer_height_mm=0.16 --set wall_loops=3",
    )
    parser.add_argument(
        "--list-settings",
        action="store_true",
        help="list every setting key --set accepts, with its type, default and allowed "
        "range, then exit (no project needed)",
    )
    parser.add_argument(
        "--builtin-only",
        action="store_true",
        help="use only the built-in printers and presets, ignoring the ones in your user "
        "folder: the same result on every machine (batch tests, bug reports)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print a one-line JSON summary on stdout instead of text (layers, moves, "
        "time, filament, warnings), for scripts",
    )
    parser.add_argument(
        "-q", "--quiet", action="store_true", help="print errors only (no summary, no warnings)"
    )
    return parser


def settings_listing() -> str:
    """The ``--list-settings`` text: every ``--set`` key with its type, default and range.

    Returns:
        One line per setting of the built-in catalog, sorted by key, for example
        ``layer_height_mm  number  default 0.2  0.04..1.0  Layer height (max)``.
    """
    rows: list[tuple[str, str, str, str, str]] = []
    for key in sorted(BUILTIN_CATALOG):
        definition = BUILTIN_CATALOG[key]
        kind = definition.value_type
        type_name = {bool: "on/off", int: "whole", float: "number"}.get(kind, "text")
        if definition.choices:
            allowed = "|".join(definition.choices)
        elif definition.minimum is not None or definition.maximum is not None:
            low = "" if definition.minimum is None else f"{definition.minimum:g}"
            high = "" if definition.maximum is None else f"{definition.maximum:g}"
            allowed = f"{low}..{high}"
        else:
            allowed = ""
        rows.append((key, type_name, f"default {definition.default}", allowed, definition.label))
    widths = [max(len(row[i]) for row in rows) for i in range(4)]
    lines = [
        "  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row[:4])) + "  " + row[4]
        for row in rows
    ]
    return "\n".join(lines) + "\n"


def split_override(text: str) -> tuple[str, str]:
    """Split one ``--set`` argument into (key, raw value).

    Args:
        text: ``KEY=VALUE``; the value may itself contain ``=``.

    Returns:
        The key (surrounding spaces removed) and the value text.

    Raises:
        CliError: (usage) If there is no ``=`` or the key is empty.
    """
    key, sep, value = text.partition("=")
    key = key.strip()
    if not sep or not key:
        raise CliError(f"--set needs KEY=VALUE, got {clean_text(text, 80)!r}", EXIT_USAGE)
    return key, value.strip()


def typed_value(definition: SettingDef, raw: str) -> SettingValue:
    """Convert command-line text to the type a setting holds.

    Context:
        ``SettingDef.coerce`` checks types strictly (numbers must be numbers), as
        values normally come from JSON. This turns the text into the setting's type
        first; the range and choice checks still happen in ``SettingsSession.set_value``.

    Args:
        definition: The setting being overridden.
        raw: The text after ``=``.

    Returns:
        A bool, int, float or str to pass to ``set_value``.

    Raises:
        CliError: (usage) If the text isn't a value of that type.
    """
    kind = definition.value_type
    if kind is bool:
        lowered = raw.lower()
        if lowered in _TRUE:
            return True
        if lowered in _FALSE:
            return False
        raise CliError(
            f"{definition.key} must be true or false, got {clean_text(raw, 40)!r}", EXIT_USAGE
        )
    if kind is int:
        try:
            return int(raw)
        except ValueError:
            raise CliError(
                f"{definition.key} must be a whole number, got {clean_text(raw, 40)!r}", EXIT_USAGE
            ) from None
    if kind is float:
        try:
            return float(raw)
        except ValueError:
            raise CliError(
                f"{definition.key} must be a number, got {clean_text(raw, 40)!r}", EXIT_USAGE
            ) from None
    return raw


def apply_overrides(session: SettingsSession, overrides: Sequence[str]) -> None:
    """Apply ``--set KEY=VALUE`` overrides on top of the project's settings.

    Args:
        session: The session after the project's presets and edits.
        overrides: The raw ``--set`` arguments, applied in order.

    Raises:
        CliError: (usage) For an unknown key or an invalid value; nothing after it
            is applied.
    """
    for text in overrides:
        key, raw = split_override(text)
        if key not in BUILTIN_CATALOG:
            close = difflib.get_close_matches(key, list(BUILTIN_CATALOG), n=3)
            hint = f" (did you mean {', '.join(close)}?)" if close else ""
            raise CliError(
                f"--set: there is no setting called {clean_text(key, 60)!r}{hint}", EXIT_USAGE
            )
        try:
            session.set_value(key, typed_value(BUILTIN_CATALOG[key], raw))
        except SettingError as exc:
            raise CliError(f"--set {clean_text(key, 60)}: {exc}", EXIT_USAGE) from None


def clean_lines(text: str, limit: int = MESSAGE_CHARS) -> str:
    """A message safe to print on a terminal, keeping its line breaks.

    Context:
        ``clean_text`` drops every control character, newlines included, which runs
        a multi-line message (the export gate's list of unsafe moves) into one line.
        Here each line is cleaned on its own (so no escape sequence or bidi override
        survives) and the lines are joined again, indented under the first.

    Args:
        text: The message; may quote untrusted file content.
        limit: Most characters kept, counted over the cleaned lines.

    Returns:
        The cleaned message; blank lines are dropped.
    """
    lines = [clean_text(line, limit) for line in text.splitlines()]
    return "\n  ".join(line for line in lines if line)[:limit]


def read_stdin_project(stdin: BinaryIO, folder: Path) -> Path:
    """Copy a project piped in on stdin to a file, so it opens like any other.

    Context:
        ``anticline slice - -o out.gcode`` (owner, 2026-12-07: piping). The bytes
        are untrusted like any project file; they only land in our own temp folder
        and are then read by ``open_project_file`` with its usual limits. The copy
        stops at ``MAX_PROJECT_BYTES``, the same cap as for a project on disk.

    Args:
        stdin: The binary stdin stream.
        folder: An empty folder we own (removed by the caller).

    Returns:
        The path of the copy.

    Raises:
        CliError: If stdin is a terminal (nothing piped in), empty, or too large.
    """
    if stdin.isatty():
        raise CliError("'-' reads the project from stdin, but nothing was piped in", EXIT_USAGE)
    target = folder / "stdin.anticline"
    total = 0
    with target.open("wb") as copy:
        while chunk := stdin.read(1 << 20):
            total += len(chunk)
            if total > MAX_PROJECT_BYTES:
                raise CliError(f"the project on stdin is larger than {MAX_PROJECT_BYTES} bytes")
            copy.write(chunk)
    if total == 0:
        raise CliError("the project on stdin is empty")
    return target


def plates_to_slice(project: Project, number: int | None, every: bool) -> list[int]:
    """Which plates of a project to slice, as indices from 0.

    Args:
        project: The opened project.
        number: ``--plate``, counted from 1, or None.
        every: ``--all-plates``: every plate that isn't empty.

    Returns:
        The plates in order, at least one, none of them empty.

    Raises:
        CliError: If there is no such plate (usage), or nothing to slice.
    """
    count = len(project.plates)
    if every:
        filled = [i for i, plate in enumerate(project.plates) if plate.bodies]
        if not filled:
            raise CliError("the project has nothing on its plates")
        return filled
    if number is not None and not 1 <= number <= count:
        has = "1 plate" if count == 1 else f"{count} plates"
        raise CliError(f"there is no plate {number}: the project has {has}", EXIT_USAGE)
    index = project.active if number is None else number - 1
    if not project.plates[index].bodies:
        if count == 1:
            raise CliError("the project has nothing on its plate")
        raise CliError(
            f"plate {index + 1} of {count} has nothing on it; choose another one with "
            "--plate, or slice them all with --all-plates"
        )
    return [index]


def offered_plate_type(
    machine: MachineConfig, asked: str | None, saved: str, warnings: list[str]
) -> str:
    """The plate type to slice for: the one asked for, the saved one, or the default.

    Args:
        machine: The target printer.
        asked: ``--plate-type``, or None.
        saved: The plate type in the project.
        warnings: Gets a message if the saved type isn't offered by this printer.

    Raises:
        CliError: (usage) If the printer doesn't offer the type that was asked for.
    """
    offered = [plate.name for plate in machine.plates]
    wanted = asked or saved
    if wanted in offered:
        return wanted
    if asked:
        raise CliError(
            f"{machine.name} has no plate {clean_text(asked, 60)!r} "
            f"(available: {', '.join(offered)})",
            EXIT_USAGE,
        )
    message = (
        f"Plate {clean_text(saved, 60)!r} is not offered by {machine.name}; using {offered[0]}"
    )
    if message not in warnings:  # once, also if several plates have that type
        warnings.append(message)
    return offered[0]


@dataclass(frozen=True, slots=True)
class PlateOutcome:
    """One sliced and written plate, for the summary.

    Attributes:
        index: The plate's index, from 0.
        output: Where its G-code went (``-`` for stdout).
        plate_type: The build plate type it was made for.
        moves: Vertices in the toolpath.
        unsafe_moves: What the export gate found (0, or the export is refused).
        gcode: The header numbers; its text is dropped, so the G-code of many plates
            doesn't pile up in memory.
        slice_s: Seconds until it was sliced (for the first plate, since the start of
            the run, so with opening the project).
        skipped_parts: Names of the parts left out because they are off the bed.
    """

    index: int
    output: Path
    plate_type: str
    moves: int
    unsafe_moves: int
    gcode: GcodeResult
    slice_s: float
    skipped_parts: tuple[str, ...]

    def as_json(self) -> dict[str, object]:
        """The plate's part of the ``--json`` summary."""
        return {
            "plate": self.index + 1,
            "output": str(self.output),
            "plate_type": self.plate_type,
            "layers": self.gcode.layer_count,
            "moves": self.moves,
            "unsafe_moves": self.unsafe_moves,
            "estimated_time_s": round(self.gcode.estimated_time_s, 1),
            "filament_g": round(self.gcode.filament_g, 2),
            "filament_mm": round(self.gcode.filament_mm, 1),
            "filament_mm3": round(self.gcode.filament_mm3, 1),
            "max_z_mm": round(self.gcode.max_z_mm, 3),
            "slice_s": round(self.slice_s, 2),
            "skipped_parts": [clean_text(n, MESSAGE_CHARS) for n in self.skipped_parts],
        }


def run_slice(
    args: argparse.Namespace,
    out: TextIO,
    err: TextIO,
    stdin: BinaryIO | None = None,
    gcode_out: BinaryIO | None = None,
) -> int:
    """Slice ``args.project`` to G-code (the body of ``anticline slice``).

    Args:
        args: Parsed by ``build_parser``.
        out: Where the summary goes (text, or JSON with ``--json``). With ``-o -``
            the stdout is the G-code, so a text summary goes to ``err`` instead.
        err: Where warnings go.
        stdin: The binary stream read for project ``-`` (default ``sys.stdin.buffer``).
        gcode_out: The binary stream written for ``-o -`` (default
            ``sys.stdout.buffer``); the G-code goes there as ASCII with LF endings,
            exactly the bytes a file would hold.

    Returns:
        ``EXIT_OK`` once the G-code is written.

    Raises:
        CliError: For every failure, with its exit code.
    """
    started = time.perf_counter()
    if args.list_settings:
        out.write(settings_listing())
        return EXIT_OK
    if args.project is None:
        raise CliError("give a project to slice (or - for stdin); see --help", EXIT_USAGE)
    from_stdin = str(args.project) == STDIO
    to_stdout = args.output is not None and str(args.output) == STDIO
    if from_stdin and args.output is None:
        raise CliError("with the project on stdin, say where to write: -o FILE or -o -", EXIT_USAGE)
    if to_stdout and args.json:
        raise CliError("--json and -o - both use stdout; write the G-code to a file", EXIT_USAGE)
    if to_stdout and args.all_plates:
        raise CliError("--all-plates writes one file per plate, so -o can't be -", EXIT_USAGE)
    project_path: Path = args.project
    shown_name = "stdin" if from_stdin else clean_text(project_path.name, 200)
    output: Path = args.output or project_path.with_suffix(".gcode")
    if not output.name:  # such as -o . or -o C:\
        raise CliError("-o needs a file name, not a folder", EXIT_USAGE)

    def keep_project(target: Path) -> None:
        """Refuse to write over the project itself."""
        if (
            not from_stdin
            and not to_stdout
            and target.exists()
            and args.project.exists()
            and target.resolve() == args.project.resolve()
        ):
            raise CliError("the output would overwrite the project file", EXIT_USAGE)

    keep_project(output)
    warnings: list[str] = []
    user_dir = None if args.builtin_only else user_data_dir()
    library, system, printer_warnings = load_printers(user_dir)
    warnings += printer_warnings
    presets = load_preset_library(BUILTIN_CATALOG, user_dir)
    warnings += [f"Skipped a preset: {e}" for e in presets.errors]

    with tempfile.TemporaryDirectory(prefix="anticline-cli-", ignore_cleanup_errors=True) as tmp:
        sources = Path(tmp) / "sources"
        sources.mkdir()
        if from_stdin:
            piped = Path(tmp) / "piped"
            piped.mkdir()
            project_path = read_stdin_project(stdin or sys.stdin.buffer, piped)
        try:
            opened = open_project_file(project_path, sources)
        except ProjectFileError as exc:
            raise CliError(str(exc)) from None
        except (ValueError, OSError, MemoryError) as exc:
            raise CliError(f"{shown_name}: could not be opened ({exc})") from None
    # The bodies hold their meshes in memory; the extracted sources aren't needed.
    warnings += opened.warnings
    project = opened.project
    count = len(project.plates)
    try:
        indices = plates_to_slice(project, args.plate, args.all_plates)
    except CliError as exc:
        raise CliError(f"{shown_name}: {exc}", exc.code) from None
    if count > 1 and args.plate is None and not args.all_plates:
        warnings.append(
            f"This project has {count} plates; slicing plate {indices[0] + 1} only "
            "(choose with --plate N or --all-plates)"
        )
    # A file name the user chose is kept as it is when only one plate is written.
    numbered = args.all_plates or args.output is None
    targets = [
        plate_gcode_path(output, i, count) if numbered and not to_stdout else output
        for i in indices
    ]
    for target in targets:
        keep_project(target)

    machine_id = args.machine or project.machine_id
    try:
        machine = machine_for(system, machine_id, library.configs)
    except KeyError:
        known = ", ".join(entry.id for entry in system.machines)
        raise CliError(
            f"printer {clean_text(machine_id, 60)!r} is not set up here "
            f"(available: {known}); choose one with --machine",
            EXIT_USAGE if args.machine else EXIT_FAILED,
        ) from None
    plate_types = [
        offered_plate_type(machine, args.plate_type, project.plates[i].plate_type, warnings)
        for i in indices
    ]

    session = SettingsSession(BUILTIN_CATALOG, presets)
    warnings += apply_settings(session, opened.settings)
    apply_overrides(session, args.overrides)
    values = session.resolved().values
    try:
        slice_settings = SliceSettings.from_values(values)
        post_settings = PostSettings.from_values(values)
    except (KeyError, TypeError, ValueError) as exc:
        raise CliError(f"the settings can't be used: {exc}") from None

    for message in warnings:
        if not args.quiet:
            err.write(f"warning: {clean_lines(message)}\n")

    outcomes: list[PlateOutcome] = []
    for index, target, plate_type in zip(indices, targets, plate_types, strict=True):
        # Name the plate in messages only where there is a choice of plates.
        where = f"plate {index + 1}: " if count > 1 else ""
        plate_started = time.perf_counter() if outcomes else started
        try:
            sliced, report = slice_and_check(project.plates[index], slice_settings, machine)
        except SliceError as exc:
            raise CliError(f"{where}slicing failed: {exc}") from None
        sliced_s = time.perf_counter() - plate_started
        skipped = skipped_parts_message(sliced.skipped_parts)
        if skipped:
            warnings.append(where + skipped)
            if not args.quiet:
                err.write(f"warning: {clean_lines(where + skipped)}\n")
        try:
            if to_stdout:
                gcode = build_gcode(sliced.toolpath, machine, post_settings, plate_type)
                stream = gcode_out or sys.stdout.buffer
                stream.write(gcode.text.encode("ascii", errors="replace"))
                stream.flush()
            else:
                gcode = export_gcode_file(
                    sliced.toolpath, machine, post_settings, plate_type, target
                )
        except PostError as exc:
            raise CliError(f"{where}export refused: {exc}") from None
        outcome = PlateOutcome(
            index=index,
            output=target,
            plate_type=plate_type,
            moves=len(sliced.toolpath),
            unsafe_moves=report.total,
            gcode=dataclasses.replace(gcode, text=""),
            slice_s=sliced_s,
            skipped_parts=tuple(sliced.skipped_parts),
        )
        outcomes.append(outcome)
        if not args.quiet and not args.json:
            # With -o - the stdout carries the G-code, so the summary goes to stderr.
            of_plate = f" (plate {index + 1} of {count})" if count > 1 else ""
            (err if to_stdout else out).write(
                f"Sliced {shown_name}{of_plate} for {machine.name}: "
                f"{gcode.layer_count} layers, {outcome.moves} moves in {sliced_s:.1f} s\n"
                f"Wrote {'stdout' if to_stdout else target}: "
                f"about {format_duration(gcode.estimated_time_s)} of moves, "
                f"{gcode.filament_g:.1f} g ({gcode.filament_mm / 1000:.2f} m) of filament\n"
            )

    if args.json:
        summary: dict[str, object] = {"project": shown_name, "printer": machine.id}
        if args.all_plates:
            summary["plates"] = [outcome.as_json() for outcome in outcomes]
        else:
            summary |= outcomes[0].as_json()
        summary["total_s"] = round(time.perf_counter() - started, 2)
        summary["warnings"] = [clean_text(w, MESSAGE_CHARS) for w in warnings]
        out.write(json.dumps(summary, allow_nan=False) + "\n")
    return EXIT_OK


def _setup_console_logging() -> None:
    """Send warnings from the slicer's modules to stderr, escaped (SEC-035).

    ``basicConfig`` does nothing if the root logger already has handlers (for
    example under pytest), so repeated calls are harmless.
    """
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(SafeFormatter("%(levelname)s: %(message)s"))
    logging.basicConfig(level=logging.WARNING, handlers=[handler])


def main(
    argv: Sequence[str] | None = None,
    out: TextIO | None = None,
    stdin: BinaryIO | None = None,
    gcode_out: BinaryIO | None = None,
) -> int:
    """Run ``anticline slice``.

    Args:
        argv: The arguments after ``slice``; defaults to ``sys.argv[2:]``.
        out: Where the summary goes (default stdout). Errors and warnings always go
            to stderr.
        stdin: Read for project ``-`` (default ``sys.stdin.buffer``); for tests.
        gcode_out: Written for ``-o -`` (default ``sys.stdout.buffer``); for tests.

    Returns:
        The exit code (see the module docstring).
    """
    args = build_parser().parse_args(sys.argv[2:] if argv is None else argv)
    _setup_console_logging()
    err = sys.stderr
    try:
        return run_slice(args, out or sys.stdout, err, stdin, gcode_out)
    except CliError as exc:
        err.write(f"anticline slice: error: {clean_lines(str(exc))}\n")
        return exc.code
    except KeyboardInterrupt:
        err.write("anticline slice: stopped\n")
        return EXIT_INTERRUPTED
    except BrokenPipeError:
        # The reader closed the pipe early (``... -o - | head``): not an error. Point
        # stdout at the null device so Python's exit-time flush can't raise again,
        # and leave quietly, as Unix tools do on SIGPIPE.
        with contextlib.suppress(OSError, ValueError):
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, sys.stdout.fileno())
        return EXIT_PIPE_CLOSED
    except Exception as exc:  # the CLI's job boundary, like the app's
        # SEC-039: a slicer bug or a crafted mesh must not print a raw traceback
        # whose text could carry control characters. The console gets one cleaned
        # line; the traceback is logged at DEBUG only (escaped by SafeFormatter, SEC-042),
        # so it shows only where someone turned debug logging on.
        log.debug("anticline slice failed unexpectedly", exc_info=True)
        detail = clean_lines(f"{type(exc).__name__}: {exc}")
        err.write(f"anticline slice: error: unexpected failure: {detail}\n")
        return EXIT_FAILED
