"""The plate-to-G-code pipeline, shared by the app and the command line.

Context:
    The window (``ui.window``) and ``anticline slice`` (``anticline.cli``) must turn a
    plate into the same G-code. Both take the machine-dependent inputs to slicing
    from ``machine_limits`` here, so a file sliced on the command line matches the
    one the app exports. Errors propagate as exceptions; the window turns them into
    messages and the CLI into exit codes.

    The steps, all headless:
    1. ``machine_limits``: the slope limit from the toolhead's cone (S6/S15), the
       build volume (bed bounds before slicing), and the printer's thinnest layer
       (t_min = max(printer minimum, r·h), PLAN §2.1).
    2. ``slice_and_check``: ``slice_plate``, then the export gate ``check_print``
       (bed bounds, keep-outs and collisions, S10).
    3. ``export_gcode_file``: ``generate_gcode`` (which refuses unsafe toolpaths),
       then an atomic write.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from anticline.balance.part import out_of_date
from anticline.machine.config import MachineConfig
from anticline.model.project import Plate
from anticline.post.bambu import GcodeResult, PostSettings, generate_gcode, write_gcode_file
from anticline.sim.collision import check_print, machine_cone
from anticline.slicing.planner import (
    SliceCancelled,
    SliceResult,
    SliceSettings,
    printable_bodies,
    slice_plate,
)
from anticline.toolpath.ir import Toolpath
from anticline.toolpath.safety import SafetyReport


@dataclass(frozen=True, slots=True)
class MachineLimits:
    """What a printer imposes on slicing.

    Attributes:
        slope_limit_deg: The steepest layer slope the toolhead allows, degrees, or None
            if the machine has no clearance cone (anchors are then not slope-checked).
        bed_mm: Build volume (x, y, z), mm. Parts beside the bed are left out of the
            slice; a part that is too tall is refused.
        min_layer_mm: The printer's thinnest layer, mm (the floor of t_min).
    """

    slope_limit_deg: float | None
    bed_mm: tuple[float, float, float]
    min_layer_mm: float


def machine_limits(machine: MachineConfig) -> MachineLimits:
    """Read the slicing limits out of a machine config.

    Args:
        machine: The target printer.

    Returns:
        Its slope limit (from the first toolhead's cone; assumed cones count, as they
        do in the app), build volume and minimum layer height.
    """
    cone = machine_cone(machine)
    volume = machine.build_volume
    return MachineLimits(
        slope_limit_deg=cone.max_layer_slope_deg if cone is not None else None,
        bed_mm=(volume.x_mm, volume.y_mm, volume.z_mm),
        min_layer_mm=machine.layer_height.min_mm,
    )


def slice_and_check(
    plate: Plate,
    settings: SliceSettings,
    machine: MachineConfig,
    cancel: Callable[[], bool] | None = None,
) -> tuple[SliceResult, SafetyReport]:
    """Slice a plate for a machine, then run the export gate on the result.

    Args:
        plate: The bodies to print (parts, anchors, modifiers), placed in bed
            coordinates (mm).
        settings: Slice settings from the resolved presets; the machine's minimum
            layer height is applied on top (``SliceSettings.with_machine_limits``).
        machine: The target printer.
        cancel: Polled between parts and layers; returning True stops the slice.

    Returns:
        (the slice, the gate's report). A report with violations means export will
        refuse the toolpath; it is returned rather than raised so callers can show
        where the problems are.

    Raises:
        SliceError: If the plate can't be sliced (nothing to print on the bed, a
            too-steep anchor, invalid settings ...).
        SliceCancelled: If ``cancel`` returned True, including after the last layer
            (the gate is skipped then).
    """
    limits = machine_limits(machine)
    settings = settings.with_machine_limits(limits.min_layer_mm)
    result = slice_plate(
        plate,
        settings,
        slope_limit_deg=limits.slope_limit_deg,
        bed_mm=limits.bed_mm,
        cancel=cancel,
    )
    if cancel is not None and cancel():
        raise SliceCancelled
    old = []
    for body in printable_bodies(plate):
        if cancel is not None and cancel():
            raise SliceCancelled
        if body.name in result.skipped_parts or body.name in result.lost_balance:
            continue
        if out_of_date(plate, body, settings):
            old.append(body.name)
    result = dataclasses.replace(result, old_balance=tuple(old))
    return result, check_print(result.toolpath, machine)


MAX_NAMED_PARTS: Final = 5
"""How many parts a warning names before it only counts the rest."""


def skipped_parts_message(names: Sequence[str]) -> str:
    """The warning for parts that were left out because they are off the bed.

    Context:
        Issue #2 (owner, 2026-12-28): leaving parts out is fine as long as nobody
        finds one missing after the print, so the app and the command line both say
        it, in the same words.

    Args:
        names: ``SliceResult.skipped_parts``. The names come from files: show the
            message as plain text and clean it for the console.

    Returns:
        One sentence, or "" if no part was left out.
    """
    if not names:
        return ""
    count = "1 part is" if len(names) == 1 else f"{len(names)} parts are"
    return f"{count} not fully on the bed and won't be printed: {_named(names)}"


def balance_message(result: SliceResult) -> str:
    """The warning for balanced parts that may not be balanced any more (ADR-0030).

    Context:
        A balance is never worked out again without being asked, because that changes the
        part. So the app and the command line both say when one is out of date. The names
        come from files, as in ``skipped_parts_message``.

    Returns:
        One or two sentences, or "" if there is nothing to say.
    """
    lines = []
    if result.lost_balance:
        lines.append(
            "Tilted, scaled or lifted after balancing, so not balanced any more: "
            f"{_named(result.lost_balance)}."
        )
    if result.old_balance:
        lines.append(
            "Balanced with other settings or another shape, so balance it again: "
            f"{_named(result.old_balance)}."
        )
    return " ".join(lines)


def slice_warnings(result: SliceResult) -> list[str]:
    """Everything a slice has to tell the user, one message each; empty if all is well."""
    return [m for m in (skipped_parts_message(result.skipped_parts), balance_message(result)) if m]


def _named(names: Sequence[str]) -> str:
    """The first ``MAX_NAMED_PARTS`` names and how many more there are."""
    named = ", ".join(names[:MAX_NAMED_PARTS])
    if len(names) > MAX_NAMED_PARTS:
        named += f" and {len(names) - MAX_NAMED_PARTS} more"
    return named


def plate_gcode_path(path: Path, index: int, count: int) -> Path:
    """The G-code file for one plate of a project (ADR-0027).

    Context:
        The app and the command line write one file per plate, numbered so that a
        plate's file never replaces another plate's.

    Args:
        path: The file for the whole job, e.g. ``out/part.gcode``.
        index: The plate's index, from 0.
        count: How many plates the project has.

    Returns:
        ``path`` itself for a project with one plate, else e.g.
        ``out/part-plate-2.gcode`` for index 1.
    """
    return path if count == 1 else path.with_stem(f"{path.stem}-plate-{index + 1}")


def export_gcode_file(
    toolpath: Toolpath,
    machine: MachineConfig,
    settings: PostSettings,
    plate_type: str,
    path: Path,
    air_lift_mm: float | None = None,
) -> GcodeResult:
    """Generate G-code for a toolpath and write it atomically.

    Args:
        toolpath: The sliced moves (bed coordinates, mm).
        machine: The target printer.
        settings: Temperatures, flow, retraction, fan and acceleration values.
        plate_type: The build plate's name in ``machine.plates`` (sets the bed
            temperature).
        path: Where to write; an existing file is replaced only once the new one is
            complete.
        air_lift_mm: Make the S11 air-print test instead (print raised by this much,
            nothing extruded, bed unheated).

    Returns:
        The written file's text and header numbers (layers, filament, time).

    Raises:
        PostError: If the toolpath fails the export gate, a value is outside the
            machine's limits, or the file can't be written.
    """
    result = build_gcode(toolpath, machine, settings, plate_type, air_lift_mm)
    write_gcode_file(path, result)
    return result


def build_gcode(
    toolpath: Toolpath,
    machine: MachineConfig,
    settings: PostSettings,
    plate_type: str,
    air_lift_mm: float | None = None,
) -> GcodeResult:
    """Generate G-code for a toolpath without writing it (``anticline slice -o -``).

    Args:
        toolpath: The sliced moves (bed coordinates, mm).
        machine: The target printer.
        settings: Temperatures, flow, retraction, fan and acceleration values.
        plate_type: The build plate's name in ``machine.plates``.
        air_lift_mm: Make the S11 air-print test instead.

    Returns:
        The file's text (LF line endings) and header numbers.

    Raises:
        PostError: If the toolpath fails the export gate or a value is outside the
            machine's limits.
    """
    return generate_gcode(
        toolpath,
        machine=machine,
        settings=settings,
        plate_type=plate_type,
        air_print_lift_mm=air_lift_mm,
    )
