"""Read G-code back into a toolpath (S9; the simulator's input later).

Context:
    PLAN S9 asks for a G-code reader so that

    - our own files can be **round-trip tested**: IR -> G-code -> reader -> IR must
      give the same moves and the same material (PLAN §6.5), and
    - other slicers' files (Orca's, Bambu Studio's) can be loaded as a **reference
      oracle** and, from S8 on, simulated like our own.

    It understands the Marlin-style subset these slicers write: ``G0``/``G1``
    moves, ``G2``/``G3`` arcs in the XY plane (I/J form), ``G90``/``G91``,
    ``M82``/``M83``, ``G92`` and ``G28``, plus the Bambu/Orca comments
    ``; FEATURE:``, ``; LINE_WIDTH:``, ``; LAYER_HEIGHT:`` and ``; CHANGE_LAYER``.
    Moves between ``; WIPE_START`` and ``; WIPE_END`` (a wipe, as Bambu Studio
    marks it) keep positions right but are not recorded as part of the print.
    Everything else (temperatures, fans, Bambu M-codes) is skipped.

    G-code files can come from anywhere, so this is a careful text parser: size and
    line-length caps, finite numbers only, no evaluation of anything. It runs
    in-process because it only reads text (listed for the combined audit, SEC-024).

Conventions of the result:
    The ``Toolpath`` follows the IR rules (``toolpath.ir``): one row per vertex,
    ``feature``/``feed`` describe the move ending at the row, ``width``/``height``
    are bead sizes (an extrusion's start vertex carries its size). The extrusion
    each move made is returned separately as ``e_mm`` (filament mm), because the IR
    never stores E.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import numpy as np
from numpy.typing import NDArray

from anticline.toolpath.ir import Feature, Toolpath

MAX_GCODE_BYTES: Final = 1 << 30
"""Largest G-code file read (1 GiB)."""
MAX_LINE_CHARS: Final = 4096
"""Longer lines are refused (no real G-code line is anywhere near this)."""
ARC_CHORD_MM: Final = 0.05
"""Arcs are split into segments whose chord sag is at most this, mm."""
MAX_ARC_SEGMENTS: Final = 720
"""Upper bound on segments per arc (a full circle of tiny chords)."""

FEATURE_BY_NAME: Final = {
    "outer wall": Feature.OUTER_WALL,
    "inner wall": Feature.INNER_WALL,
    "internal solid infill": Feature.SOLID_INFILL,
    "solid infill": Feature.SOLID_INFILL,
    "top surface": Feature.TOP_SURFACE,
    "bottom surface": Feature.BOTTOM_SURFACE,
    "sparse infill": Feature.SPARSE_INFILL,
    "bridge": Feature.BRIDGE,
    "wave overhang": Feature.WAVE_OVERHANG,
    "support": Feature.SUPPORT,
    "support interface": Feature.SUPPORT_INTERFACE,
    "support wall": Feature.SUPPORT_WALL,
    "brim": Feature.BRIM,
}
"""``; FEATURE:`` names (Bambu/Orca role names, lower case) -> our features."""

_WORD = re.compile(r"([A-Za-z])\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)")


class GcodeReadError(ValueError):
    """The G-code can't be read; ``str()`` says where and why."""


@dataclass(frozen=True, slots=True)
class ReadResult:
    """What ``read_gcode`` found.

    Attributes:
        toolpath: The moves, in order (IR conventions; see the module docstring).
        e_mm: Filament pushed by each move, mm (N-1,); negative for retractions
            combined with a move. Pure E moves (retract/unretract without motion)
            are counted in ``retract_count`` instead.
        retract_count: How many pure E-only moves had a negative E.
        warnings: Things the reader skipped or guessed (unknown features, ...).
    """

    toolpath: Toolpath
    e_mm: NDArray[np.float64]
    retract_count: int
    warnings: tuple[str, ...]


@dataclass
class _State:
    """The machine state while reading (positions in mm, feed in mm/s)."""

    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    e: float = 0.0
    feed: float = 0.0
    absolute_xyz: bool = True
    absolute_e: bool = True
    feature: Feature = Feature.SOLID_INFILL
    width: float = 0.0
    height: float = 0.0
    layer: float = math.nan


def read_gcode_file(path: Path, *, body_only: bool = True) -> ReadResult:
    """Read a ``.gcode`` file (bounded); see ``read_gcode``.

    Raises:
        GcodeReadError: If the file is too large, unreadable or malformed.
    """
    try:
        with path.open("rb") as handle:
            data = handle.read(MAX_GCODE_BYTES + 1)
    except OSError as exc:
        raise GcodeReadError(f"{path.name}: cannot read ({exc.strerror or exc})") from exc
    if len(data) > MAX_GCODE_BYTES:
        raise GcodeReadError(f"{path.name}: larger than {MAX_GCODE_BYTES >> 20} MiB")
    return read_gcode(data.decode("utf-8", errors="replace").splitlines(), body_only=body_only)


def read_gcode(lines: Iterable[str], *, body_only: bool = True) -> ReadResult:
    """Parse G-code lines into a toolpath plus per-move extrusion.

    Args:
        lines: The file's lines (no line endings needed).
        body_only: Record only the moves between ``; MACHINE_START_GCODE_END`` and
            ``; MACHINE_END_GCODE_START`` (the print itself) when both markers are
            present; the start and end G-code are still parsed to keep positions
            right. With no markers, everything is recorded.

    Returns:
        The moves, their extrusion and any warnings.

    Raises:
        GcodeReadError: For an over-long line, a non-finite number, or an arc
            that can't be followed. Messages name the line number.

    Algorithm:
        One pass over the lines with a small state machine (``_State``). Every
        ``G0``/``G1`` that changes X, Y or Z adds a row; ``G2``/``G3`` add one row
        per arc segment, with the arc's E shared out by length. A move with E > 0
        is an extrusion of the current ``; FEATURE:``; otherwise it is travel.
        Finally, the vertex where each extrusion starts gets that extrusion's bead
        size (IR convention).
    """
    source = list(lines)
    has_markers = any(ln.startswith("; MACHINE_START_GCODE_END") for ln in source) and any(
        ln.startswith("; MACHINE_END_GCODE_START") for ln in source
    )
    recording = not (body_only and has_markers)
    state = _State()
    rows: list[tuple[float, float, float, float, int, float, float, float]] = []
    e_moves: list[float] = []
    retracts = 0
    warnings: list[str] = []
    unknown_features: set[str] = set()
    layer = -1
    in_wipe = False  # between ; WIPE_START and ; WIPE_END (not part of the print)

    def add_row(x: float, y: float, z: float, e: float) -> None:
        extruding = e > 1e-12
        feature = int(state.feature) if extruding else int(Feature.TRAVEL)
        width = state.width if extruding else 0.0
        height = state.height if extruding else 0.0
        if not rows:
            # The first recorded vertex is where the nozzle was (reached by travel).
            rows.append(
                (state.x, state.y, state.z, state.feed, int(Feature.TRAVEL), 0.0, 0.0, state.layer)
            )
        rows.append((x, y, z, state.feed, feature, width, height, state.layer))
        e_moves.append(e)

    for number, raw in enumerate(source, start=1):
        if len(raw) > MAX_LINE_CHARS:
            raise GcodeReadError(f"line {number}: longer than {MAX_LINE_CHARS} characters")
        line = raw.strip()
        if not line:
            continue
        if line.startswith(";"):
            comment = line[1:].strip()
            if comment.startswith("MACHINE_START_GCODE_END") and body_only and has_markers:
                recording = True
            elif comment.startswith("MACHINE_END_GCODE_START") and body_only and has_markers:
                recording = False
            elif comment.startswith("FEATURE:"):
                name = comment[len("FEATURE:") :].strip().lower()
                feature = FEATURE_BY_NAME.get(name)
                if feature is None:
                    unknown_features.add(name)
                    feature = Feature.SOLID_INFILL
                state.feature = feature
            elif comment.startswith("LINE_WIDTH:"):
                state.width = _number(comment[len("LINE_WIDTH:") :], number)
            elif comment.startswith("LAYER_HEIGHT:"):
                state.height = _number(comment[len("LAYER_HEIGHT:") :], number)
            elif comment.startswith("CHANGE_LAYER"):
                layer += 1
                state.layer = float(layer)
            elif comment.startswith("WIPE_START"):
                in_wipe = True
            elif comment.startswith("WIPE_END"):
                in_wipe = False
            continue
        code = line.split(";", 1)[0]
        words = {letter.upper(): _number(value, number) for letter, value in _WORD.findall(code)}
        command = code.split(None, 1)[0].upper() if code.split() else ""
        if "F" in words and command in ("G0", "G1", "G2", "G3"):
            if words["F"] <= 0:
                raise GcodeReadError(f"line {number}: feed must be positive")
            state.feed = words["F"] / 60.0
        if command in ("G0", "G1"):
            x, y, z = _target(state, words)
            e = _extrusion(state, words)
            moved = (x, y, z) != (state.x, state.y, state.z)
            if moved and recording and not in_wipe:
                add_row(x, y, z, e)
            elif not moved and e < 0 and recording and not in_wipe:
                retracts += 1
            state.x, state.y, state.z = x, y, z
        elif command in ("G2", "G3"):
            x, y, z = _target(state, words)
            e = _extrusion(state, words)
            for px, py, pz, pe in _arc(
                state, x, y, z, e, words, clockwise=command == "G2", line=number
            ):
                if recording and not in_wipe:
                    add_row(px, py, pz, pe)
                state.x, state.y, state.z = px, py, pz
        elif command == "G90":
            state.absolute_xyz = True
        elif command == "G91":
            state.absolute_xyz = False
        elif command == "M82":
            state.absolute_e = True
        elif command == "M83":
            state.absolute_e = False
        elif command == "G92":
            for axis in ("X", "Y", "Z", "E"):
                if axis in words:
                    setattr(state, axis.lower(), words[axis])
        elif command == "G28":
            axes = [a for a in ("X", "Y", "Z") if a in code.upper().split(None, 1)[-1]]
            for axis in axes or ["X", "Y", "Z"]:
                setattr(state, axis.lower(), 0.0)
    if unknown_features:
        warnings.append(
            "unknown features read as solid infill: " + ", ".join(sorted(unknown_features))
        )
    return ReadResult(
        _to_toolpath(rows), np.array(e_moves, dtype=np.float64), retracts, tuple(warnings)
    )


def _number(text: str, line: int) -> float:
    try:
        value = float(text.strip())
    except ValueError as exc:
        raise GcodeReadError(f"line {line}: {text.strip()[:20]!r} is not a number") from exc
    if not math.isfinite(value):
        raise GcodeReadError(f"line {line}: numbers must be finite")
    return value


def _target(state: _State, words: dict[str, float]) -> tuple[float, float, float]:
    """Where a move goes, in absolute mm (``G91`` moves are relative)."""
    if state.absolute_xyz:
        return words.get("X", state.x), words.get("Y", state.y), words.get("Z", state.z)
    return (
        state.x + words.get("X", 0.0),
        state.y + words.get("Y", 0.0),
        state.z + words.get("Z", 0.0),
    )


def _extrusion(state: _State, words: dict[str, float]) -> float:
    """Filament pushed by a move, mm (``M82`` absolute E is turned into a delta)."""
    if "E" not in words:
        return 0.0
    if state.absolute_e:
        delta = words["E"] - state.e
        state.e = words["E"]
        return delta
    state.e += words["E"]
    return words["E"]


def _arc(
    state: _State,
    x: float,
    y: float,
    z: float,
    e: float,
    words: dict[str, float],
    *,
    clockwise: bool,
    line: int,
) -> list[tuple[float, float, float, float]]:
    """Split a ``G2``/``G3`` arc (centre given by I/J) into straight segments.

    Returns:
        The segment end points (x, y, z, e share), ending exactly at the target.

    Raises:
        GcodeReadError: For the R form or a degenerate centre.
    """
    if "R" in words or ("I" not in words and "J" not in words):
        raise GcodeReadError(f"line {line}: only I/J arcs are supported")
    cx, cy = state.x + words.get("I", 0.0), state.y + words.get("J", 0.0)
    radius = math.hypot(state.x - cx, state.y - cy)
    if radius < 1e-9:
        raise GcodeReadError(f"line {line}: arc with zero radius")
    start = math.atan2(state.y - cy, state.x - cx)
    end = math.atan2(y - cy, x - cx)
    sweep = end - start
    if clockwise and sweep >= 0:
        sweep -= 2 * math.pi
    elif not clockwise and sweep <= 0:
        sweep += 2 * math.pi
    # Chord sag s = r(1 - cos(θ/2)) <= ARC_CHORD_MM gives the segment angle.
    step = (
        2 * math.acos(max(-1.0, 1.0 - ARC_CHORD_MM / radius))
        if radius > ARC_CHORD_MM
        else math.pi / 4
    )
    count = min(MAX_ARC_SEGMENTS, max(1, math.ceil(abs(sweep) / step)))
    points: list[tuple[float, float, float, float]] = []
    z0 = state.z
    for k in range(1, count + 1):
        t = k / count
        if k == count:
            px, py = x, y
        else:
            angle = start + sweep * t
            px, py = cx + radius * math.cos(angle), cy + radius * math.sin(angle)
        points.append((px, py, z0 + (z - z0) * t, e / count))
    return points


def _to_toolpath(
    rows: list[tuple[float, float, float, float, int, float, float, float]],
) -> Toolpath:
    """Rows -> ``Toolpath``, giving each extrusion's start vertex its bead size."""
    if not rows:
        return Toolpath.empty()
    table = np.array(rows, dtype=np.float64)
    n = len(table)
    feature = table[:, 4].astype(np.uint8)
    width = table[:, 5].astype(np.float32)
    height = table[:, 6].astype(np.float32)
    starts = np.flatnonzero((feature[1:] != Feature.TRAVEL) & (feature[:-1] == Feature.TRAVEL))
    width[starts] = width[starts + 1]
    height[starts] = height[starts + 1]
    axis = np.zeros((n, 3), dtype=np.float32)
    axis[:, 2] = 1.0
    return Toolpath(
        pos=table[:, :3].copy(),
        tool_axis=axis,
        width=width,
        height=height,
        feed=table[:, 3].astype(np.float32),
        feature=feature,
        tool_id=np.zeros(n, dtype=np.uint8),
        region_id=np.zeros(n, dtype=np.int32),
        layer=table[:, 7].astype(np.float32),
    )
