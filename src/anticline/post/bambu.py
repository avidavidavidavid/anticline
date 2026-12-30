"""Bambu Lab (A1 mini) G-code: the toolpath IR to a plain ``.gcode`` file (S9).

Context:
    The last step of the fast path to the first print (PLAN, agreed 2026-12-05).
    ``generate_gcode`` turns a sliced ``Toolpath`` into G-code text for the
    "bambu_marlin" dialect; ``write_gcode_file`` saves it atomically. The MVP
    deliverable is a plain ``.gcode`` printed from the SD card (research
    bambu-a1-mini.md §6.3).

    What it does, in order:

    1. **Safety gate** (``toolpath.safety``): refuses any toolpath with a vertex off
       the bed or out of the build volume. Bambu's start G-code leaves the soft
       endstops off, so this is the only guard.
    2. **Feeds**: every move's feed is capped per axis (Z 30 mm/s on the A1 mini),
       and layers faster than ``slow_down_layer_time_s`` are slowed (down to
       ``slow_down_min_speed_mm_s``) so small parts can cool.
    3. **Extrusion**: E is derived here and only here (ADR-0005): segment volume
       (trapezoid rule, ``Toolpath.segment_volumes``) × flow ratio ÷ filament area,
       written as relative E (``M83``, set by the start template).
    4. **Retraction**: before a travel run at least ``retraction_min_travel_mm``
       long, and undone before the next extrusion. Z-hops are already in the IR. A
       hop the planner left inside the infill (``_infill_hops``) isn't retracted.
    5. **Layers**: per layer the Bambu comments (``; CHANGE_LAYER``, ``; Z_HEIGHT``,
       ``; LAYER_HEIGHT``), the ``layer_change`` template (``M73 L``, ``M991``),
       progress (``M73 P R``), part-cooling fan, second-layer temperatures and
       acceleration.
    6. **File layout**: HEADER, CONFIG and EXECUTABLE blocks with ``M73`` progress,
       as Bambu Studio writes them (research §6.4). Bambu's legal notice and any
       Bambu identifiers are deliberately not copied.

    The start/end templates are the trimmed A1 mini ones in ``post/builtin``.
"""

from __future__ import annotations

import dataclasses
import logging
import math
import re
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Final

import numpy as np
from numpy.typing import NDArray

from anticline import __version__
from anticline.core.jsonfile import JsonFileError, write_atomic
from anticline.machine.config import MachineConfig
from anticline.post.template import TemplateError, Value, format_value, render
from anticline.post.tune import DEFAULT_END_TUNE, TuneError, parse_tune, tune_gcode
from anticline.sim.collision import check_print
from anticline.toolpath.ir import Feature, Toolpath
from anticline.toolpath.safety import capped_feeds

log = logging.getLogger(__name__)

BUILTIN_DIR: Final = Path(__file__).resolve().parent / "builtin"
"""Built-in templates, one folder per machine id."""
BED_TYPE_NAMES: Final = {
    "textured_pei": "Textured PEI Plate",
    "smooth_pei": "High Temp Plate",  # Bambu's name for the smooth PEI plate (unverified)
}
"""Our plate names -> Bambu's ``curr_bed_type`` strings (the start template checks it)."""
FEATURE_NAMES: Final = {
    Feature.OUTER_WALL: "Outer wall",
    Feature.INNER_WALL: "Inner wall",
    Feature.SOLID_INFILL: "Internal solid infill",
    Feature.TOP_SURFACE: "Top surface",
    Feature.BOTTOM_SURFACE: "Bottom surface",
    Feature.SPARSE_INFILL: "Sparse infill",
    Feature.BRIDGE: "Bridge",
    Feature.WAVE_OVERHANG: "Wave overhang",
    Feature.SUPPORT: "Support",
    Feature.SUPPORT_INTERFACE: "Support interface",
    Feature.SUPPORT_WALL: "Support wall",
    Feature.BRIM: "Brim",
}
"""``; FEATURE:`` comment text per feature (Bambu's role names, for its G-code viewer)."""


class PostError(ValueError):
    """The toolpath can't be turned into G-code; ``str()`` says why, for the user."""


@dataclass(frozen=True, slots=True)
class PostSettings:
    """Settings the G-code writer uses (catalog keys; units in the names).

    Context:
        Built from resolved settings with ``from_values``; tests make one directly.
        Defaults are the A1 mini / Generic PLA values of the built-in catalog.
    """

    nozzle_temp_c: float = 220.0
    nozzle_temp_initial_layer_c: float = 220.0
    bed_temp_c: float = 65.0
    bed_temp_initial_layer_c: float = 65.0
    chamber_temp_c: float = 0.0
    flow_ratio: float = 0.98
    filament_diameter_mm: float = 1.75
    filament_density_g_cm3: float = 1.24
    max_volumetric_speed_mm3_s: float = 12.0
    retraction_length_mm: float = 0.8
    retraction_speed_mm_s: float = 30.0
    deretraction_speed_mm_s: float = 30.0
    retraction_min_travel_mm: float = 1.0
    reduce_infill_retraction: bool = True
    wipe_distance_mm: float = 2.0
    fan_min_speed_pct: float = 60.0
    fan_max_speed_pct: float = 80.0
    fan_off_first_layers: int = 1
    fan_cooling_layer_time_s: float = 80.0
    slow_down_layer_time_s: float = 8.0
    slow_down_min_speed_mm_s: float = 20.0
    default_acceleration_mm_s2: float = 6000.0
    initial_layer_acceleration_mm_s2: float = 500.0
    outer_wall_speed_mm_s: float = 200.0
    line_width_mm: float = 0.42
    layer_height_mm: float = 0.2
    filament_type: str = "PLA"
    end_tune: str = DEFAULT_END_TUNE
    machine_start_gcode: str = ""
    machine_end_gcode: str = ""
    machine_end_handshake_gcode: str = ""

    @staticmethod
    def from_values(values: dict[str, object] | object) -> PostSettings:
        """Pick the writer's settings out of resolved setting values.

        Args:
            values: Mapping of catalog key -> value (``ResolvedSettings.values``).
                Keys this class doesn't know are ignored; missing ones keep the
                default (so older presets still export).

        Raises:
            TypeError: If a value has the wrong type.
        """
        get = getattr(values, "get", None)
        if get is None:
            raise TypeError("values must be a mapping of setting key -> value")
        kwargs: dict[str, object] = {}
        for field in fields(PostSettings):
            if field.name == "filament_type":
                continue
            if field.name in TEXT_SETTINGS:
                text = get(field.name)
                if text is not None:
                    if not isinstance(text, str):
                        raise TypeError(f"setting {field.name} must be text, got {type(text)}")
                    kwargs[field.name] = text
                continue
            value = get(field.name)
            if value is None:
                continue
            if field.name == "reduce_infill_retraction":
                if not isinstance(value, bool):
                    raise TypeError(f"setting {field.name} must be true or false, got {value!r}")
                kwargs[field.name] = value
                continue
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise TypeError(f"setting {field.name} must be a number, got {value!r}")
            kwargs[field.name] = (
                int(value) if field.name == "fan_off_first_layers" else float(value)
            )
        return PostSettings(**kwargs)  # type: ignore[arg-type]  # names come from fields()

    @property
    def filament_area_mm2(self) -> float:
        """Cross-section of the filament, mm²."""
        return math.pi * (self.filament_diameter_mm / 2.0) ** 2


GCODE_TEXT_SETTINGS: Final = frozenset(
    {"machine_start_gcode", "machine_end_gcode", "machine_end_handshake_gcode"}
)
"""The printer's own start/end/handshake G-code (SEC-045); never echoed into the header."""
TEXT_SETTINGS: Final = GCODE_TEXT_SETTINGS | {"end_tune"}
"""PostSettings fields that hold text rather than numbers."""


@dataclass(frozen=True, slots=True)
class GcodeTemplates:
    """Start, end and layer-change G-code templates (``post.template`` syntax)."""

    start: str
    end: str
    layer_change: str

    @staticmethod
    def builtin(machine_id: str) -> GcodeTemplates:
        """The trimmed built-in templates for ``machine_id``.

        Raises:
            PostError: If there are none for that machine.
        """
        folder = BUILTIN_DIR / machine_id
        try:
            return GcodeTemplates(
                start=(folder / "start.gcode").read_text(encoding="utf-8"),
                end=(folder / "end.gcode").read_text(encoding="utf-8"),
                layer_change=(folder / "layer_change.gcode").read_text(encoding="utf-8"),
            )
        except OSError as exc:
            raise PostError(
                f"there is no start and end G-code for printer {machine_id!r} yet, so it can "
                "slice and preview but not export"
            ) from exc


@dataclass(frozen=True, slots=True)
class GcodeResult:
    """A generated G-code file and the numbers in its header.

    Attributes:
        text: The whole file, with newline (LF) line endings.
        layer_count: Layers that print something.
        filament_mm: Filament used, mm of 1.75 mm filament.
        filament_mm3: Filament used, mm³.
        filament_g: Filament used, g.
        estimated_time_s: Print time of the moves, s (no start/end, no acceleration).
        max_z_mm: Highest nozzle position while printing, mm.
    """

    text: str
    layer_count: int
    filament_mm: float
    filament_mm3: float
    filament_g: float
    estimated_time_s: float
    max_z_mm: float


@dataclass(frozen=True, slots=True)
class PrintEstimate:
    """How long a toolpath prints and how much filament it uses, as its G-code says.

    Attributes:
        time_s: Print time of the moves, s: lengths over the feeds the G-code will
            use (capped per axis, small layers slowed). No start/end G-code, no
            acceleration, so a real print takes longer.
        filament_mm3: Filament volume, mm³ (flow ratio applied).
        filament_mm: Filament length, mm of the configured filament diameter.
        filament_g: Filament weight, g (from the filament density).
    """

    time_s: float
    filament_mm3: float
    filament_mm: float
    filament_g: float


def format_duration(seconds: float) -> str:
    """A print time for people: ``1 h 23 min``, ``12 min 5 s`` or ``40 s``.

    Used by the viewport's estimate box and ``anticline slice``.

    Args:
        seconds: Duration, s (negative values count as 0).

    Returns:
        The duration rounded to whole seconds, largest two units; ``unknown`` for a
        NaN or infinite input.
    """
    if not math.isfinite(seconds):  # a broken estimate must not crash the summary
        return "unknown"
    total = max(0, round(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours} h {minutes} min"
    if minutes:
        return f"{minutes} min {secs} s"
    return f"{secs} s"


@dataclass(frozen=True, slots=True)
class _Motion:
    """Per-segment numbers shared by ``estimate_print`` and ``generate_gcode``.

    Attributes: lengths (mm), e_mm (filament per segment, mm), feeds (mm/s after
    the axis caps and small-layer slow-down), seconds per segment, and the layer
    label of each segment (NaN labels as -1).
    """

    lengths: NDArray[np.float64]
    e_mm: NDArray[np.float64]
    feeds: NDArray[np.float64]
    seconds: NDArray[np.float64]
    labels: NDArray[np.float64]


def _motion(toolpath: Toolpath, machine: MachineConfig, settings: PostSettings) -> _Motion:
    """Segment lengths, filament, feeds and times, exactly as the G-code writes them.

    One function for both the estimate and the file, so the viewport's estimate
    and the G-code header can't disagree.
    """
    lengths = toolpath.segment_lengths()
    e_mm = toolpath.segment_volumes() * settings.flow_ratio / settings.filament_area_mm2
    feeds = capped_feeds(toolpath, machine)[1:]
    labels = np.nan_to_num(toolpath.layer[1:].astype(np.float64), nan=-1.0)
    feeds = _slow_small_layers(feeds, lengths, toolpath.extruding, labels, settings)
    seconds = np.divide(lengths, feeds, out=np.zeros_like(lengths), where=feeds > 0)
    return _Motion(lengths, e_mm, feeds, seconds, labels)


def estimate_print(
    toolpath: Toolpath, machine: MachineConfig, settings: PostSettings
) -> PrintEstimate:
    """Estimate print time and filament without writing G-code.

    Context:
        Owner wishlist (2026-12-06): time and volume estimates in a box in the
        viewport after slicing. Uses the same per-segment numbers as
        ``generate_gcode`` (``_motion``), so the box matches the exported file's
        header. It runs no safety gate, so it also works for a toolpath that export
        would refuse.

    Args:
        toolpath: The sliced moves (bed coordinates, mm).
        machine: The target printer (its axis speed limits cap the feeds).
        settings: Flow ratio, filament diameter and density, small-layer slow-down.

    Returns:
        The estimate; all zeros for a toolpath with fewer than two rows.

    Complexity:
        O(moves), vectorised: about the cost of one pass of the G-code writer's
        set-up, without formatting any text.
    """
    if len(toolpath) < 2:
        return PrintEstimate(0.0, 0.0, 0.0, 0.0)
    motion = _motion(toolpath, machine, settings)
    filament_mm3 = float(motion.e_mm.sum()) * settings.filament_area_mm2
    return PrintEstimate(
        time_s=float(motion.seconds.sum()),
        filament_mm3=filament_mm3,
        filament_mm=filament_mm3 / settings.filament_area_mm2,
        filament_g=filament_mm3 / 1000.0 * settings.filament_density_g_cm3,
    )


def generate_gcode(
    toolpath: Toolpath,
    *,
    machine: MachineConfig,
    settings: PostSettings,
    plate_type: str,
    templates: GcodeTemplates | None = None,
    air_print_lift_mm: float | None = None,
) -> GcodeResult:
    """Turn a toolpath into G-code text.

    Args:
        toolpath: The sliced moves (machine coordinates, mm).
        machine: The target printer (limits, build volume, keep-outs, id).
        settings: Temperatures, flow, retraction, fan and acceleration values.
        plate_type: Our plate name (``"textured_pei"``...), for the start template.
        templates: Start/end/layer-change templates; the built-in ones for the
            machine if None.
        air_print_lift_mm: Make an **air-print test** instead (PLAN S11, the
            first thing to run on the printer): every printing move raised by this
            many mm, no extrusion and no retraction in the print, and the bed not
            heated. The start and end G-code run unchanged (run it with the
            filament unloaded), so homing, levelling, the purge path and the
            part's motion can be watched safely.

    Returns:
        The G-code and its statistics.

    Raises:
        PostError: If the toolpath fails the safety gate, has no extrusion, or a
            template can't be rendered.
    """
    air = air_print_lift_mm is not None
    if air_print_lift_mm is not None:
        if not 0.0 < air_print_lift_mm <= 50.0:
            raise PostError(f"the air-print lift must be 0-50 mm, got {air_print_lift_mm}")
        lifted = toolpath.pos.copy()
        lifted[:, 2] += air_print_lift_mm
        toolpath = dataclasses.replace(toolpath, pos=lifted)
        settings = dataclasses.replace(
            settings, bed_temp_c=0.0, bed_temp_initial_layer_c=0.0, retraction_length_mm=0.0
        )
    _check_machine_limits(settings, machine)
    report = check_print(toolpath, machine)  # bed bounds, then collisions (S10)
    if not report.ok:
        raise PostError("export blocked: " + report.summary())
    extruding = toolpath.extruding
    if len(toolpath) < 2 or not extruding.any():
        raise PostError("there is nothing to print in this toolpath")
    # A user's copy of a built-in machine uses that machine's templates.
    templates = templates or GcodeTemplates.builtin(machine.based_on or machine.id)

    motion = _motion(toolpath, machine, settings)  # shared with estimate_print
    feeds, seconds, labels = motion.feeds, motion.seconds, motion.labels
    e_mm = np.zeros_like(motion.e_mm) if air else motion.e_mm  # air print: move only
    layer_ids = sorted({float(v) for v in labels[extruding]})
    # Every move's time summed per label in one pass (S20: a mask per layer cost
    # O(layers x moves)).
    ids, inverse = np.unique(labels, return_inverse=True)
    sums = np.bincount(inverse, weights=seconds, minlength=len(ids))
    layer_time = {float(i): float(t) for i, t in zip(ids, sums, strict=True)}
    total_time = float(seconds.sum())
    max_z = float(toolpath.pos[1:][extruding, 2].max())

    variables = _template_variables(toolpath, settings, plate_type, max_z, len(layer_ids))
    try:
        # Only on machines where the tune is verified (review finding 4).
        tune = tune_gcode(parse_tune(settings.end_tune)) if machine.post_processor.end_tune else []
    except TuneError as exc:
        raise PostError(f"end-of-print tune: {exc}") from exc
    try:
        # The printer settings' own start/end G-code replaces the built-in
        # templates when set (owner, 2026-12-12; SEC-045); empty keeps them.
        own_start, own_end = settings.machine_start_gcode, settings.machine_end_gcode
        start = render(own_start if own_start.strip() else templates.start, variables)
        end = render(own_end if own_end.strip() else templates.end, variables)
        handshake = render(settings.machine_end_handshake_gcode, variables)
        body = _body(
            toolpath,
            settings,
            templates,
            variables,
            e_mm,
            feeds,
            seconds,
            layer_ids,
            layer_time,
            total_time,
            _approach_feed(toolpath, machine),
        )
    except (TemplateError, ArithmeticError, RecursionError, ValueError) as exc:
        # User start/end G-code (SEC-045) can be any template text: deep nesting
        # or huge numbers end in RecursionError/OverflowError/ValueError, not only
        # TemplateError. The message is shortened: it may quote 64 KiB of text.
        raise PostError(f"a G-code template failed: {comment_text(str(exc))}") from exc
    for name, own, rendered in (
        ("start G-code", own_start, start),
        ("end G-code", own_end, end),
        ("end handshake G-code", settings.machine_end_handshake_gcode, handshake),
    ):
        if own.strip():
            _check_custom_gcode(rendered, machine, name)

    filament_mm3 = float(e_mm.sum()) * settings.filament_area_mm2
    filament_mm = filament_mm3 / settings.filament_area_mm2
    filament_g = filament_mm3 / 1000.0 * settings.filament_density_g_cm3
    total_min = math.ceil(total_time / 60.0)
    header = [
        "; HEADER_BLOCK_START",
        f"; generated by Anticline {__version__}",
        *(
            [
                f"; AIR PRINT TEST: no extrusion, printing moves raised {air_print_lift_mm:g} mm,"
                " bed not heated. Unload the filament first."
            ]
            if air
            else []
        ),
        f"; total estimated time: {_duration(total_time)} (moves only)",
        f"; total layer number: {len(layer_ids)}",
        f"; total filament length [mm] : {filament_mm:.2f}",
        f"; total filament volume [cm^3] : {filament_mm3 / 1000.0:.2f}",
        f"; total filament weight [g] : {filament_g:.2f}",
        f"; filament_density: {format_value(settings.filament_density_g_cm3)}",
        f"; filament_diameter: {format_value(settings.filament_diameter_mm)}",
        f"; max_z_height: {max_z:.2f}",
        "; filament: 1",
        "; HEADER_BLOCK_END",
        "",
        "; CONFIG_BLOCK_START",
        f"; printer_model = {comment_text(machine.name)}",
        f"; curr_bed_type = {comment_text(str(variables['curr_bed_type']))}",
        *(
            f"; {f.name} = {comment_text(_setting_text(getattr(settings, f.name)))}"
            for f in fields(PostSettings)
            if f.name not in GCODE_TEXT_SETTINGS
        ),
        *(
            f"; {name} = "
            + (f"custom, {len(text.splitlines())} lines" if text.strip() else "built-in")
            for name, text in (
                ("machine_start_gcode", settings.machine_start_gcode),
                ("machine_end_gcode", settings.machine_end_gcode),
                ("machine_end_handshake_gcode", settings.machine_end_handshake_gcode),
            )
        ),
        "; CONFIG_BLOCK_END",
        "",
        "; EXECUTABLE_BLOCK_START",
        f"M73 P0 R{total_min}",
    ]
    lines = [
        *header,
        start.rstrip("\n"),
        "; MACHINE_START_GCODE_END",
        *body,
        "; MACHINE_END_GCODE_START",
        end.rstrip("\n"),
        *tune,
        *(
            ["; END_HANDSHAKE_START", handshake.rstrip("\n"), "; END_HANDSHAKE_END"]
            if handshake.strip()
            else []
        ),
        "M73 P100 R0",
        "; EXECUTABLE_BLOCK_END",
        "",
    ]
    if machine.post_processor.dialect == "klipper":
        # Klipper reports progress through SET_PRINT_STATS_INFO (in the Qidi
        # templates); the writer's own M73 lines are Bambu's progress protocol.
        lines = _without_m73(lines)
    text = "\n".join(lines)
    return GcodeResult(
        text, len(layer_ids), filament_mm, filament_mm3, filament_g, total_time, max_z
    )


def write_gcode_file(path: Path, result: GcodeResult) -> None:
    """Save G-code atomically (readers see the old file or the complete new one).

    Raises:
        PostError: If the file can't be written.
    """
    try:
        write_atomic(path, result.text.encode("ascii", errors="replace"))
    except JsonFileError as exc:
        raise PostError(f"{path.name}: cannot write the G-code ({exc.message})") from exc


# ---------------------------------------------------------------------------- internals

Z_APPROACH_MM_S: Final = 10.0
"""Speed of the first descent onto the print, mm/s (well under the 30 mm/s Z limit)."""
APPROACH_XY_MM_S: Final = 200.0
"""Speed of the first move across to the print, mm/s (used if no travel is planned)."""


def _check_machine_limits(settings: PostSettings, machine: MachineConfig) -> None:
    """Refuse settings beyond what the machine allows (security audit F4, SEC-029).

    Context:
        The catalog allows up to 350 °C nozzle and 120 °C bed (the most any
        supported printer takes), and presets are untrusted. The machine config
        knows the real limits: the first toolhead's ``max_nozzle_temp_c``, the
        bed's ``max_temp_c`` and the X/Y axes' ``max_accel_mm_s2``. A setting
        above them blocks the export with a message, rather than being clamped
        silently.

    Raises:
        PostError: Naming the first setting over its limit.
    """
    nozzle_max = machine.toolheads[0].max_nozzle_temp_c
    bed_max = machine.bed.max_temp_c
    accel_max = min(a.max_accel_mm_s2 for a in machine.axes if a.name in ("x", "y"))
    checks = (
        ("nozzle temperature", settings.nozzle_temp_c, nozzle_max, "°C"),
        ("first-layer nozzle temperature", settings.nozzle_temp_initial_layer_c, nozzle_max, "°C"),
        ("bed temperature", settings.bed_temp_c, bed_max, "°C"),
        ("first-layer bed temperature", settings.bed_temp_initial_layer_c, bed_max, "°C"),
        ("acceleration", settings.default_acceleration_mm_s2, accel_max, "mm/s²"),
        ("first-layer acceleration", settings.initial_layer_acceleration_mm_s2, accel_max, "mm/s²"),
    )
    for what, value, limit, unit in checks:
        if not value <= limit:  # also refuses NaN
            raise PostError(
                f"the {what} ({value:g} {unit}) is above what the {comment_text(machine.name)} "
                f"allows ({limit:g} {unit})"
            )


COMMENT_MAX_CHARS: Final = 200
"""Longest value written into a G-code comment."""
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


HEATER_RE: Final = re.compile(
    r"^[ \t]*(?:(?P<mcode>M10[49]|M1[49]0)\b[^;\n]*?\bS(?P<s>-?\d+(?:\.\d*)?)"
    r"|SET_HEATER_TEMPERATURE\b[^;\n]*?\bHEATER=(?P<heater>\w+)[^;\n]*?"
    r"\bTARGET=(?P<target>-?\d+(?:\.\d*)?))",
    re.IGNORECASE | re.MULTILINE,
)
"""Heater commands in custom G-code: M104/M109 (nozzle), M140/M190 (bed), and
Klipper's SET_HEATER_TEMPERATURE (extruder / heater_bed)."""
FIRMWARE_RE: Final = re.compile(
    r"^[ \t]*(M500|M502|M92|M201|M203|M204|M211|M851|M906)\b", re.IGNORECASE | re.MULTILINE
)
"""Commands that change or save firmware settings; custom G-code using them is logged."""


def _check_custom_gcode(text: str, machine: MachineConfig, name: str) -> None:
    """Refuse custom printer G-code that heats past the machine's limits.

    Args:
        text: The rendered custom start, end or handshake G-code.
        machine: The printer; its nozzle and bed maximums are the limits (SEC-029).
        name: What the text is, for messages ("start G-code").

    Raises:
        PostError: If a heater command asks for more than the machine allows.

    Context:
        SEC-045 (security review M1): the export gate checks the toolpath, not the
        start/end G-code. The built-in templates are reviewed; the user's own text
        is not, so its heater targets are checked here after rendering (so
        ``S[nozzle_temperature]`` is checked with its real value). Commands that
        change or save firmware settings (M500, M92, M211, ...) are only logged:
        a plate changer or a tuned printer may need them.
    """
    nozzle_max = machine.toolheads[0].max_nozzle_temp_c
    bed_max = machine.bed.max_temp_c
    for match in HEATER_RE.finditer(text):
        if match["mcode"]:
            code = match["mcode"].upper()
            value = float(match["s"])
            nozzle = code in ("M104", "M109")
        else:
            code = "SET_HEATER_TEMPERATURE"
            value = float(match["target"])
            heater = match["heater"].lower()
            if heater not in ("extruder", "heater_bed"):
                continue
            nozzle = heater == "extruder"
        limit = nozzle_max if nozzle else bed_max
        if value > limit:
            what = "nozzle" if nozzle else "bed"
            raise PostError(
                f"the custom {name} sets the {what} to {value:g} °C ({code}), above the "
                f"{comment_text(machine.name)}'s {limit:g} °C limit"
            )
    found = sorted({m.group(1).upper() for m in FIRMWARE_RE.finditer(text)})
    if found:
        log.warning(
            "custom %s changes firmware settings (%s); check it is meant to", name, ", ".join(found)
        )


def comment_text(text: str) -> str:
    """``text`` made safe to put after a ``;`` on one G-code line.

    Context:
        Security audit F1 (SEC-026): a newline in a value written into a comment
        (a user machine config's name, a preset's text) would end the comment and
        start a real G-code line before the start template, outside the export
        gate. Every control character becomes a space and the text is capped at
        ``COMMENT_MAX_CHARS``.
    """
    return _CONTROL.sub(" ", text)[:COMMENT_MAX_CHARS]


def _approach_feed(toolpath: Toolpath, machine: MachineConfig) -> float:
    """Speed of the first move across to the print, mm/s.

    The planned travel speed, but no faster than the slower of the X and Y axis
    limits, so that no axis is over its limit whatever the direction (the start
    position is the end of the purge line, not part of the toolpath).
    """
    travel = np.flatnonzero(toolpath.feature[1:] == Feature.TRAVEL)
    planned = float(toolpath.feed[travel[0] + 1]) if len(travel) else APPROACH_XY_MM_S
    limits = [a.max_speed_mm_s for a in machine.axes if a.name in ("x", "y")]
    return min([planned, *limits])


def _duration(seconds: float) -> str:
    minutes, secs = divmod(round(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes}m {secs}s" if hours else f"{minutes}m {secs}s"


def _template_variables(
    toolpath: Toolpath, settings: PostSettings, plate_type: str, max_z: float, layers: int
) -> dict[str, Value]:
    """The placeholders the A1 mini and P1S templates use (research §3.4), for one extruder.

    The bed-levelling box (``first_layer_print_min``/``size``) is the first layer's
    extrusion footprint, as Bambu Studio computes it.
    """
    extruding = np.concatenate([[False], toolpath.extruding])
    first_label = float(np.nanmin(toolpath.layer[extruding]))
    first = extruding & (toolpath.layer == first_label)
    xy = toolpath.pos[first, :2]
    lo, hi = xy.min(axis=0), xy.max(axis=0)
    centre = (lo + hi) / 2.0
    outer_wall_volumetric = min(
        settings.max_volumetric_speed_mm3_s,
        settings.outer_wall_speed_mm_s * settings.line_width_mm * settings.layer_height_mm,
    )
    return {
        "filament_type": (settings.filament_type,),
        "initial_extruder": 0,
        "initial_no_support_extruder": 0,
        "nozzle_diameter": (0.4,),
        "nozzle_temperature": (settings.nozzle_temp_c,),
        # Bambu Studio's name, used by purge lines in users' own start G-code
        # (the owner's SwapMod start G-code, 2026-12-12).
        "filament_max_volumetric_speed": (settings.max_volumetric_speed_mm3_s,),
        # Bambu heats to the top of the filament's range to wipe the nozzle. We
        # have no range setting, so it is the print temperature: never hotter
        # than the filament preset allows (and the machine-limit checks apply).
        "nozzle_temperature_range_high": (
            max(settings.nozzle_temp_c, settings.nozzle_temp_initial_layer_c),
        ),
        "nozzle_temperature_range_low": (
            min(settings.nozzle_temp_c, settings.nozzle_temp_initial_layer_c),
        ),
        "nozzle_temperature_initial_layer": (settings.nozzle_temp_initial_layer_c,),
        "bed_temperature_initial_layer_single": round(settings.bed_temp_initial_layer_c),
        "chamber_temperature": round(settings.chamber_temp_c),
        # The P1S start checks these (PLA anti-jam fan above a 45 °C bed).
        "bed_temperature": (round(settings.bed_temp_c),),
        "bed_temperature_initial_layer": (round(settings.bed_temp_initial_layer_c),),
        "first_layer_print_min": (float(lo[0]), float(lo[1])),
        "first_layer_print_size": (float(hi[0] - lo[0]), float(hi[1] - lo[1])),
        "first_layer_center_no_wipe_tower": (float(centre[0]), float(centre[1])),
        "curr_bed_type": BED_TYPE_NAMES.get(plate_type, "Textured PEI Plate"),
        "outer_wall_volumetric_speed": outer_wall_volumetric,
        "max_layer_z": max_z,
        "total_layer_count": layers,
        "layer_num": 0,
        "spiral_mode": False,
        "print_sequence": "by layer",
    }


def _slow_small_layers(
    feeds: NDArray[np.float64],
    lengths: NDArray[np.float64],
    extruding: NDArray[np.bool_],
    labels: NDArray[np.float64],
    settings: PostSettings,
) -> NDArray[np.float64]:
    """Slow down layers that would print faster than ``slow_down_layer_time_s``.

    Context:
        Small parts (the 10 mm test cube) print a layer in a couple of seconds, too
        fast for PLA to cool. As in Bambu Studio, such layers' extrusion moves are
        slowed proportionally, but never below ``slow_down_min_speed_mm_s`` (and
        never sped up). Travel moves keep their speed.

    Returns:
        A new feed array, mm/s (N-1,).
    """
    out = feeds.copy()
    target = settings.slow_down_layer_time_s
    if target <= 0 or not extruding.any():
        return out
    # Each layer's extrusion time in one grouped pass (S20: a mask per layer cost
    # O(layers x moves) on big prints).
    moves = np.flatnonzero(extruding)
    _, layer = np.unique(labels[moves], return_inverse=True)
    times = np.divide(lengths[moves], out[moves], out=np.zeros(len(moves)), where=out[moves] > 0)
    layer_time = np.bincount(layer, weights=times)[layer]
    slow = (layer_time > 0.0) & (layer_time < target)
    factor = layer_time[slow] / target
    chosen = moves[slow]
    slowed = np.maximum(out[chosen] * factor, settings.slow_down_min_speed_mm_s)
    out[chosen] = np.minimum(out[chosen], slowed)
    return out


def _fan_percent(layer_index: int, layer_time_s: float, settings: PostSettings) -> float:
    """Part-cooling fan for a layer, percent (Bambu's rule, simplified).

    Off for the first ``fan_off_first_layers`` layers; then ``fan_max`` when a layer
    takes ``slow_down_layer_time_s`` or less, ``fan_min`` from
    ``fan_cooling_layer_time_s`` on, and linear in between.
    """
    if layer_index < settings.fan_off_first_layers:
        return 0.0
    fast, slow = settings.slow_down_layer_time_s, settings.fan_cooling_layer_time_s
    if layer_time_s <= fast or slow <= fast:
        return settings.fan_max_speed_pct
    if layer_time_s >= slow:
        return settings.fan_min_speed_pct
    share = (layer_time_s - fast) / (slow - fast)
    return settings.fan_max_speed_pct + share * (
        settings.fan_min_speed_pct - settings.fan_max_speed_pct
    )


def _without_m73(lines: list[str]) -> list[str]:
    """Drop the writer's ``M73`` progress lines (the Klipper dialect).

    Only whole lines that start with ``M73 `` are removed, at top level or inside
    the body; a joined template block is left as written. The Qidi templates
    contain no ``M73``.
    """
    return [line for line in lines if not line.startswith("M73 ")]


def _body(
    toolpath: Toolpath,
    settings: PostSettings,
    templates: GcodeTemplates,
    variables: dict[str, Value],
    e_mm: NDArray[np.float64],
    feeds: NDArray[np.float64],
    seconds: NDArray[np.float64],
    layer_ids: list[float],
    layer_time: dict[float, float],
    total_time: float,
    approach_feed: float,
) -> list[str]:
    """The printing moves between the start and end templates, one line each.

    Context:
        Walks the moves in order (one Python step per move; text output can't be
        vectorized usefully). Coordinates are written with 3 decimals, E with 5,
        F in mm/min; unchanged axes and feeds are left out to keep files small.
    """
    pos = toolpath.pos
    n_moves = len(pos) - 1
    is_travel = toolpath.feature[1:] == Feature.TRAVEL
    run_len = _travel_runs(pos, is_travel)
    if settings.reduce_infill_retraction:
        run_len[_infill_hops(toolpath, is_travel)] = -1.0  # never long enough to retract for
    tops = _layer_tops(toolpath, is_travel)

    lines = [
        "; start printing",
        "M106 S0",
        f"M204 S{format_value(settings.initial_layer_acceleration_mm_s2)}",
        # Wait until the nozzle is at the first-layer temperature before printing.
        f"M109 S{format_value(settings.nozzle_temp_initial_layer_c)}",
        "G90",
        "M83",
    ]
    # Approach the first vertex from above: across at the height the start G-code
    # left the nozzle (Z5 after the purge line), then straight down. Otherwise the
    # first move would dive diagonally across the bed.
    x0, y0, z0 = (float(c) for c in pos[0])
    lines += [
        f"G1 X{x0:.3f} Y{y0:.3f} F{round(approach_feed * 60)}",
        f"G1 Z{z0:.3f} F{round(Z_APPROACH_MM_S * 60)}",
    ]
    layer_index = {lid: k for k, lid in enumerate(layer_ids)}
    # S20: the loop reads plain Python lists; indexing numpy arrays one element at
    # a time costs several times more per move. Values are identical (tolist()
    # converts exactly), so the text is too.
    xs, ys, zs = pos[:, 0].tolist(), pos[:, 1].tolist(), pos[:, 2].tolist()
    labels = toolpath.layer.tolist()
    features = toolpath.feature.tolist()
    widths = toolpath.width.tolist()
    travels = is_travel.tolist()
    runs = run_len.tolist()
    extrude = e_mm.tolist()
    feed_f = np.rint(feeds * 60.0).astype(np.int64).tolist()  # same as round(), half-even
    times = seconds.tolist()
    retract_at = settings.retraction_min_travel_mm
    retract = settings.retraction_length_mm > 0
    current_layer: float | None = None
    current_feature = -1
    current_width = -1.0
    current_fan = 0.0
    fan_boosted = False
    last_x, last_y, last_z = x0, y0, z0
    last_feed = -1
    retracted = False
    elapsed = 0.0
    previous_travel = True
    for k in range(n_moves):
        row = k + 1
        label = labels[row]
        if label != current_layer and not math.isnan(label) and label in layer_index:
            current_layer = label
            index = layer_index[label]
            top_z, layer_height = tops[label]
            lines += [
                "; CHANGE_LAYER",
                f"; Z_HEIGHT: {top_z:.3f}",
                f"; LAYER_HEIGHT: {layer_height:.3f}",
            ]
            layer_vars = {**variables, "layer_num": index, "layer_z": top_z}
            lines.append(render(templates.layer_change, layer_vars).rstrip("\n"))
            remaining = max(total_time - elapsed, 0.0)
            percent = int(100.0 * elapsed / total_time) if total_time > 0 else 0
            lines.append(f"M73 P{percent} R{math.ceil(remaining / 60.0)}")
            fan = _fan_percent(index, layer_time.get(label, 0.0), settings)
            current_fan = fan
            fan_boosted = False
            lines.append(f"M106 S{round(fan / 100.0 * 255)}" if fan > 0 else "M106 S0")
            if index == 1:
                lines += [
                    f"M104 S{format_value(settings.nozzle_temp_c)}",
                    f"M140 S{format_value(settings.bed_temp_c)}",
                    f"M204 S{format_value(settings.default_acceleration_mm_s2)}",
                ]
        # Fan per feature: wave overhangs need 100 % while they print (ADR-0014),
        # then the layer's normal fan comes back.
        want_wave = (not travels[k]) and features[row] == int(Feature.WAVE_OVERHANG)
        if want_wave and not fan_boosted:
            lines.append("M106 S255")
            fan_boosted = True
        elif not want_wave and fan_boosted:
            lines.append(
                f"M106 S{round(current_fan / 100.0 * 255)}" if current_fan > 0 else "M106 S0"
            )
            fan_boosted = False
        travel = travels[k]
        if travel:
            if not previous_travel and not retracted and retract and runs[k] >= retract_at:
                lines.append(
                    f"G1 E-{format_value(settings.retraction_length_mm)} "
                    f"F{round(settings.retraction_speed_mm_s * 60)}"
                )
                retracted = True
                last_feed = -1  # the retract changed the modal F: restate it next move
        else:
            if retracted:
                lines.append(
                    f"G1 E{format_value(settings.retraction_length_mm)} "
                    f"F{round(settings.deretraction_speed_mm_s * 60)}"
                )
                retracted = False
                last_feed = -1  # the deretract changed the modal F: restate it next move
            if features[row] != current_feature or widths[row] != current_width:
                current_feature, current_width = features[row], widths[row]
                name = FEATURE_NAMES.get(Feature(current_feature), "Extrusion")
                lines += [f"; FEATURE: {name}", f"; LINE_WIDTH: {current_width:.3f}"]
        previous_travel = travel
        parts = ["G1"]
        # Unchanged axes are left out (within half the last written digit).
        x = xs[row]
        if not math.isclose(x, last_x, abs_tol=5e-4):
            parts.append(f"X{x:.3f}")
            last_x = x
        y = ys[row]
        if not math.isclose(y, last_y, abs_tol=5e-4):
            parts.append(f"Y{y:.3f}")
            last_y = y
        z = zs[row]
        if not math.isclose(z, last_z, abs_tol=5e-4):
            parts.append(f"Z{z:.3f}")
            last_z = z
        if not travel and extrude[k] > 0:
            parts.append(f"E{extrude[k]:.5f}")
        feed = feed_f[k]
        if feed != last_feed:
            parts.append(f"F{feed}")
            last_feed = feed
        if len(parts) > 1:
            lines.append(" ".join(parts))
        elapsed += times[k]
    if retracted:
        lines.append("; end of printing (filament stays retracted)")
    elif retract and not previous_travel:
        lines += _end_retract_and_wipe(xs, ys, zs, travels, settings)
    return lines


END_WIPE_SPEED_MM_S: Final = 50.0
"""Speed of the end-of-print wipe, mm/s: slow enough to wipe, faster than the ooze."""


def _end_retract_and_wipe(
    xs: list[float],
    ys: list[float],
    zs: list[float],
    travels: list[bool],
    settings: PostSettings,
) -> list[str]:
    """Retract after the last extrusion, then wipe back along the last printed line.

    Context:
        Print-quality issue Q-04 (docs/test-prints/print-quality.md): the S17
        reprints each had a string from their last line. The print's last move was
        an extrusion and the end G-code (a slow Z move, then a fast move away)
        followed with the nozzle still under pressure, so it pulled a string off
        the part. The common slicers retract and wipe first; so do we.

    Args:
        xs: Toolpath X by row (mm); row 0 is the start point.
        ys: Toolpath Y by row (mm).
        zs: Toolpath Z by row (mm).
        travels: Per move k (from row k to row k + 1), True for a travel.
        settings: ``retraction_length_mm`` / ``retraction_speed_mm_s`` for the
            retraction and ``wipe_distance_mm`` for the wipe (0: no wipe).

    Returns:
        G-code lines: a comment, then ``; WIPE_START``, the retraction, the wipe
        moves and ``; WIPE_END``.

    Algorithm:
        Walk back from the last row over the trailing run of extrusion moves,
        summing XY length, until ``wipe_distance_mm`` is reached; the last step is
        cut short by linear interpolation, Z included. The wipe retraces the line
        just printed at its own height, so it adds no collision risk or bed-bounds
        risk that the export gate hasn't already checked for that line. A wipe
        shorter than the distance (a short last line) simply stops at its start.

    Complexity:
        O(rows walked back), at most the trailing extrusion run.
    """
    lines = [
        "; end of printing: retract and wipe so the nozzle leaves no string (Q-04)",
        # Bambu's markers for a wipe: G-code viewers and our reader (post.reader)
        # skip what's between them, so the wipe isn't read back as part of the print.
        "; WIPE_START",
        f"G1 E-{format_value(settings.retraction_length_mm)} "
        f"F{round(settings.retraction_speed_mm_s * 60)}",
    ]
    remaining = settings.wipe_distance_mm
    row = len(xs) - 1
    moves: list[tuple[float, float, float]] = []
    while remaining > 1e-6 and row > 0 and not travels[row - 1]:
        x1, y1, z1 = xs[row], ys[row], zs[row]
        x0, y0, z0 = xs[row - 1], ys[row - 1], zs[row - 1]
        step = math.hypot(x1 - x0, y1 - y0)
        if step >= remaining:
            share = remaining / step
            moves.append((x1 + (x0 - x1) * share, y1 + (y0 - y1) * share, z1 + (z0 - z1) * share))
            break
        moves.append((x0, y0, z0))
        remaining -= step
        row -= 1
    feed = round(END_WIPE_SPEED_MM_S * 60)
    for x, y, z in moves:
        lines.append(f"G1 X{x:.3f} Y{y:.3f} Z{z:.3f} F{feed}")
    lines.append("; WIPE_END")
    return lines


def _travel_runs(pos: NDArray[np.float64], is_travel: NDArray[np.bool_]) -> NDArray[np.float64]:
    """XY length of the run of travel moves each travel move belongs to, mm (N-1,).

    Context:
        Retraction depends on the whole travel (a Z-hop's lift, move and lower
        count together), not on one leg. Extrusion moves get 0.

    Algorithm:
        Number the runs (a run starts at a travel that follows a non-travel), sum
        each run's XY lengths with ``bincount`` and spread the sums back. Vectorised
        in S20; it was a Python loop over every move.
    """
    xy_len = np.linalg.norm(np.diff(pos[:, :2], axis=0), axis=1)
    if not is_travel.any():
        return np.zeros(len(is_travel))
    starts = is_travel & ~np.concatenate([[False], is_travel[:-1]])
    run = np.cumsum(starts) - 1
    sums = np.bincount(run[is_travel], weights=xy_len[is_travel])
    out: NDArray[np.float64] = np.where(is_travel, sums[np.maximum(run, 0)], 0.0)
    return out


def _setting_text(value: object) -> str:
    """A setting for the CONFIG block; switches as 1 and 0, as other slicers write them."""
    return str(int(value)) if isinstance(value, bool) else str(value)


def _infill_hops(toolpath: Toolpath, is_travel: NDArray[np.bool_]) -> NDArray[np.bool_]:
    """Travel moves that go straight from one line of sparse infill to the next (N-1,).

    Context:
        The planner makes such a single move only if the way stays inside the walls;
        otherwise it lifts, which takes three (``planner._travel``). So the writer doesn't
        have to know the walls.
    """
    sparse = toolpath.feature[1:] == Feature.SPARSE_INFILL
    layer = toolpath.layer[1:]
    out = np.zeros(len(is_travel), dtype=bool)
    out[1:-1] = is_travel[1:-1] & sparse[:-2] & sparse[2:] & (layer[:-2] == layer[2:])
    return out


def _layer_tops(
    toolpath: Toolpath, is_travel: NDArray[np.bool_]
) -> dict[float, tuple[float, float]]:
    """Per layer label: (highest printing Z, bead height of its first printing row).

    Context:
        The ``; Z_HEIGHT`` and ``; LAYER_HEIGHT`` comments at each layer change.
        Grouped in one pass (S20); a mask per layer cost O(layers x rows).

    Returns:
        Label -> (Z, height), mm, for every label of a printing row (rows ending an
        extrusion move); NaN labels are left out.
    """
    rows = np.flatnonzero(~is_travel) + 1
    labels = toolpath.layer[rows].astype(np.float64)
    keep = ~np.isnan(labels)
    rows, labels = rows[keep], labels[keep]
    if len(rows) == 0:
        return {}
    ids, first, inverse = np.unique(labels, return_index=True, return_inverse=True)
    top = np.full(len(ids), -np.inf)
    np.maximum.at(top, inverse, toolpath.pos[rows, 2])
    height = toolpath.height[rows[first]].astype(np.float64)
    return {float(i): (float(z), float(h)) for i, z, h in zip(ids, top, height, strict=True)}
