"""Built-in setting definitions and the ``Catalog`` that indexes them.

Context:
    The single source of truth for which settings exist, their defaults, limits and
    help text (owner decision 2026-12-05: built-in settings are defined in Python).
    Presets store only values; the UI builds its panel from ``Catalog.groups()``.

    Defaults are Bambu Studio's system profiles for the A1 mini 0.4 nozzle with
    Generic PLA, resolved through their inheritance chains at tag v02.09.02.62:
    process ``0.20mm Standard @BBL A1M``, filament ``Generic PLA @BBL A1M``, machine
    ``Bambu Lab A1 mini 0.4 nozzle`` (research/bambu-a1-mini.md §1, §5; THIRD_PARTY.md).
    Non-planar settings are Anticline's own (PLAN §2.1, §4.3).

    Bounds are physical sanity limits, not machine limits. Machine-specific limits
    (for example the A1 mini's 0.08-0.28 mm layer height range) come from the machine
    config (ADR-0008) and are checked there.

Invariants:
    - Keys are unique, and every default passes its own ``SettingDef.coerce``.
    - Every group in ``Catalog.groups()`` is non-empty and in ``Group`` order.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from types import MappingProxyType
from typing import Final

from anticline.post.tune import DEFAULT_END_TUNE, TUNE_PATTERN
from anticline.settings.schema import Group, Scope, SettingDef, SettingValue

_P, _F, _M = Scope.PROCESS, Scope.FILAMENT, Scope.MACHINE

GCODE_TEXT_PATTERN: Final = (
    r"[^\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f"
    r"\u061c\u200b-\u200f\u2028-\u202e\u2066-\u2069\ufeff]*"
)
"""Machine G-code text: anything but control and invisible characters.

Tabs and line breaks are fine. Refused: C0 and C1 controls (ESC, and U+009B, the
8-bit CSI some terminals honour), the line and paragraph separators, bidi marks,
overrides and isolates, and zero-width characters (SEC-045 review L4), so a preset
can't smuggle escape sequences or hidden text into a log, a console or the file.
"""
MACHINE_GCODE_KEYS: Final = frozenset(
    {"machine_start_gcode", "machine_end_gcode", "machine_end_handshake_gcode"}
)
"""Settings that send the user's own G-code to the printer (SEC-045).

They come only from the user's printer settings and presets, never from a project
file: ``project_codec.apply_settings`` skips them and the window doesn't save them.
"""

BUILTIN_SETTINGS: tuple[SettingDef, ...] = (
    # Quality (process)
    SettingDef(
        key="layer_height_mm",
        label="Layer height (max)",
        group=Group.QUALITY,
        scope=_P,
        default=0.20,
        unit="mm",
        minimum=0.04,
        maximum=1.0,
        quick_access=True,
        help=(
            "The largest vertical gap between one layer and the next. Flat layers use exactly "
            "this; non-planar blend layers only get thinner, never thicker. Lower gives finer "
            "surfaces and longer prints. Bambu default for the A1 mini: 0.20 mm."
        ),
    ),
    SettingDef(
        key="initial_layer_height_mm",
        label="Initial layer height",
        group=Group.QUALITY,
        scope=_P,
        default=0.20,
        unit="mm",
        minimum=0.04,
        maximum=1.0,
        help=(
            "Thickness of the first layer on the plate. A slightly thicker first layer presses "
            "into the plate texture and forgives small levelling errors. Usually 0.20 mm for a "
            "0.4 mm nozzle."
        ),
    ),
    SettingDef(
        key="line_width_mm",
        label="Line width",
        group=Group.QUALITY,
        scope=_P,
        default=0.42,
        unit="mm",
        minimum=0.1,
        maximum=2.0,
        help=(
            "The default width of each extruded line. Wider lines are stronger and faster but "
            "lose fine detail; 100 to 120 % of the nozzle diameter works well. Bambu default: "
            "0.42 mm."
        ),
    ),
    SettingDef(
        key="initial_layer_line_width_mm",
        label="Initial layer line width",
        group=Group.QUALITY,
        scope=_P,
        default=0.50,
        unit="mm",
        minimum=0.1,
        maximum=2.0,
        help=(
            "Line width on the first layer. Wider first-layer lines grip the plate better. Bambu "
            "default: 0.50 mm."
        ),
    ),
    SettingDef(
        key="seam_position",
        label="Seam position",
        group=Group.QUALITY,
        scope=_P,
        default="aligned",
        choices=("aligned", "back", "nearest", "random"),
        choice_labels=("Aligned", "Back", "Nearest", "Random"),
        help=(
            "Where each wall loop starts and ends, which leaves a small mark. Aligned stacks the "
            "seams in one line, Back hides them on the rear, Nearest picks the closest point, "
            "Random scatters them."
        ),
    ),
    SettingDef(
        key="resolution_mm",
        label="Resolution",
        group=Group.QUALITY,
        scope=_P,
        default=0.012,
        unit="mm",
        minimum=0.001,
        maximum=1.0,
        help=(
            "How far outlines may be simplified. Smaller keeps more detail but creates more, "
            "shorter moves, which some printers cannot execute smoothly. Bambu default: 0.012 mm."
        ),
    ),
    # Strength (process)
    SettingDef(
        key="wall_loops",
        label="Wall loops",
        group=Group.STRENGTH,
        scope=_P,
        default=2,
        minimum=0,
        maximum=100,
        quick_access=True,
        help=(
            "The number of perimeters around each region. More walls make parts stronger and more"
            " watertight. Two is typical; three or four for functional parts."
        ),
    ),
    SettingDef(
        key="top_shell_layers",
        label="Top shell layers",
        group=Group.STRENGTH,
        scope=_P,
        default=5,
        minimum=0,
        maximum=1000,
        quick_access=True,
        help=(
            "Solid layers under every top surface, hiding the infill and giving a smooth top. "
            "Counted in layer-field layers, so they follow curved tops. Bambu default: 5."
        ),
    ),
    SettingDef(
        key="top_shell_thickness_mm",
        label="Top shell thickness",
        group=Group.STRENGTH,
        scope=_P,
        default=1.0,
        unit="mm",
        minimum=0.0,
        maximum=100.0,
        help=(
            "Add top shell layers until the solid shell under a top surface is at least this "
            "thick. Matters on thin blend layers, where the layer count alone gives a thin "
            "shell (ADR-0012). Bambu default: 1.0 mm."
        ),
    ),
    SettingDef(
        key="bottom_shell_layers",
        label="Bottom shell layers",
        group=Group.STRENGTH,
        scope=_P,
        default=3,
        minimum=0,
        maximum=1000,
        help=(
            "Solid layers above every bottom surface, closing the part on the plate side. Bambu "
            "default: 3."
        ),
    ),
    SettingDef(
        key="sparse_infill_density_pct",
        label="Sparse infill density",
        group=Group.STRENGTH,
        scope=_P,
        default=15.0,
        unit="%",
        minimum=0.0,
        maximum=100.0,
        quick_access=True,
        help=(
            "How much of the interior is filled. 10 to 20 % suits most prints; raise it for "
            "strength, or for parts that will be drilled or tapped. Bambu default: 15 %."
        ),
    ),
    SettingDef(
        key="sparse_infill_pattern",
        label="Sparse infill pattern",
        group=Group.STRENGTH,
        scope=_P,
        default="cubic",
        choices=("cubic", "grid", "rectilinear", "gyroid"),
        choice_labels=("Cubic", "Grid", "Rectilinear", "Gyroid"),
        help=(
            "The shape of the interior fill. Cubic is strong in every direction, and its lines "
            "cross in a different place on every layer; grid is fast and strong in X and Y; "
            "rectilinear has one direction per layer; gyroid is strong in every direction and "
            "quiet to print, but slower."
        ),
    ),
    # Support (process)
    SettingDef(
        key="bridge_method",
        label="Bridge method",
        group=Group.SUPPORT,
        scope=_P,
        default="wave_overhangs",
        choices=("wave_overhangs", "regular"),
        choice_labels=("Wave overhangs", "Regular"),
        help=(
            "How unsupported spans are printed. Wave overhangs lay rings outward from the "
            "supported edge, so horizontal overhangs print without supports; Regular uses "
            "ordinary bridge lines. Wave overhangs fall back to Regular where a span is too "
            "wide (ADR-0014)."
        ),
    ),
    SettingDef(
        key="support_enabled",
        label="Enable supports",
        group=Group.SUPPORT,
        scope=_P,
        default=False,
        help=(
            "Generate support material under overhangs. v1 is bed-only: a column rises from "
            "the plate, and an overhang whose projection hits the part below is reported "
            "instead of supported."
        ),
    ),
    SettingDef(
        key="support_threshold_angle_deg",
        label="Support threshold angle",
        group=Group.SUPPORT,
        scope=_P,
        default=45.0,
        unit="°",
        minimum=0.0,
        maximum=90.0,
        help=(
            "The steepest overhang (from horizontal) that prints without support. Shallower "
            "surfaces get support. 45° is the usual default; 90° supports everything, 0° "
            "nothing."
        ),
    ),
    SettingDef(
        key="support_pattern",
        label="Support pattern",
        group=Group.SUPPORT,
        scope=_P,
        default="grid",
        choices=("grid", "tree", "fin"),
        choice_labels=("Grid", "Tree", "Fin"),
        help=(
            "How support is built. Grid keeps straight columns with a dense top interface; "
            "tree drops round branches that merge into trunks on the way down (ADR-0017); "
            "fin stands thin walls under the overhang and bridges between them with wave "
            "overhangs (ADR-0018)."
        ),
    ),
    SettingDef(
        key="fin_foot_mm",
        label="Fin foot",
        group=Group.SUPPORT,
        scope=_P,
        default=2.0,
        unit="mm",
        minimum=0.0,
        maximum=10.0,
        help=(
            "How far each fin's first layer is widened on the bed, into a solid foot, so "
            "thin fins don't tip or peel (as OrcaSlicer widens support bases). 0 for none. "
            "Fin supports only."
        ),
    ),
    # Adhesion (process; owner, 2026-12-12: a general brim, after OrcaSlicer)
    SettingDef(
        key="brim_type",
        label="Brim type",
        group=Group.ADHESION,
        scope=_P,
        default="none",
        choices=("none", "outer", "ears"),
        choice_labels=("None", "Outer brim", "Mouse ears"),
        help=(
            "Loops around the first layer that hold the part on the bed. Outer brim goes all "
            "the way round; mouse ears only at sharp corners, which is easier to clean off. "
            "The brim never crosses other parts or supports."
        ),
    ),
    SettingDef(
        key="brim_width_mm",
        label="Brim width",
        group=Group.ADHESION,
        scope=_P,
        default=5.0,
        unit="mm",
        minimum=0.5,
        maximum=30.0,
        help="How far the brim reaches out from the part. OrcaSlicer default: 5 mm.",
    ),
    SettingDef(
        key="brim_object_gap_mm",
        label="Brim-object gap",
        group=Group.ADHESION,
        scope=_P,
        default=0.1,
        unit="mm",
        minimum=0.0,
        maximum=2.0,
        help=(
            "Gap between the part and the first brim loop, so the brim peels off cleanly. "
            "OrcaSlicer default: 0.1 mm."
        ),
    ),
    SettingDef(
        key="fin_spacing_mm",
        label="Fin spacing",
        group=Group.SUPPORT,
        scope=_P,
        default=8.0,
        unit="mm",
        minimum=2.0,
        maximum=20.0,
        help=(
            "Greatest distance between neighbouring fins. Wave overhangs bridge the gap from "
            "both fins, so up to about twice the wave reach (about 5 mm) minus a margin; "
            "8 mm leaves about 28 % slack. Fin supports only."
        ),
    ),
    SettingDef(
        key="fin_width_mm",
        label="Fin width",
        group=Group.SUPPORT,
        scope=_P,
        default=0.8,
        unit="mm",
        minimum=0.8,
        maximum=2.0,
        help=(
            "Thickness of each fin. 0.8 mm prints as one closed loop of two beads; thicker "
            "fins are stiffer but harder to break off. Fin supports only."
        ),
    ),
    SettingDef(
        key="tree_branch_radius_mm",
        label="Tree branch radius",
        group=Group.SUPPORT,
        scope=_P,
        default=0.8,
        unit="mm",
        minimum=0.3,
        maximum=5.0,
        help=(
            "Radius of one branch where it meets the overhang. Thicker branches are stronger "
            "and need fewer seeds; thinner ones fit under narrow overhangs. Tree supports only."
        ),
    ),
    SettingDef(
        key="tree_branch_max_radius_mm",
        label="Tree branch max radius",
        group=Group.SUPPORT,
        scope=_P,
        default=2.0,
        unit="mm",
        minimum=0.5,
        maximum=10.0,
        help=(
            "Largest radius a trunk may reach as branches merge on the way down. A lower cap "
            "keeps trunks slim; a higher cap makes a stronger trunk but uses more material. "
            "Tree supports only."
        ),
    ),
    SettingDef(
        key="tree_merge_distance_mm",
        label="Tree merge distance",
        group=Group.SUPPORT,
        scope=_P,
        default=1.2,
        unit="mm",
        minimum=0.0,
        maximum=10.0,
        help=(
            "Branches whose centres come closer than this pull together and merge into one "
            "trunk. A larger distance gives fewer, thicker trunks; 0 keeps every branch "
            "separate. Tree supports only."
        ),
    ),
    SettingDef(
        key="tree_branch_angle_deg",
        label="Tree branch angle",
        group=Group.SUPPORT,
        scope=_P,
        default=45.0,
        unit="°",
        minimum=10.0,
        maximum=80.0,
        help=(
            "Steepest branch slope, measured from vertical. A shallower angle cantilevers less "
            "per layer, so branches stay near their seeds; a steeper angle lets them merge "
            "faster. Tree supports only."
        ),
    ),
    SettingDef(
        key="tree_seed_spacing_mm",
        label="Tree seed spacing",
        group=Group.SUPPORT,
        scope=_P,
        default=1.0,
        unit="mm",
        minimum=0.3,
        maximum=5.0,
        help=(
            "Spacing of the branch seeds under an overhang. Denser seeds hold the overhang's "
            "edge more evenly; wider spacing uses fewer branches. Tree supports only."
        ),
    ),
    SettingDef(
        key="support_density_pct",
        label="Support density",
        group=Group.SUPPORT,
        scope=_P,
        default=15.0,
        unit="%",
        minimum=1.0,
        maximum=100.0,
        help="How densely the support grid is filled. The interface above it is always dense.",
    ),
    SettingDef(
        key="support_z_gap_mm",
        label="Support interface Z distance",
        group=Group.SUPPORT,
        scope=_P,
        default=0.2,
        unit="mm",
        minimum=0.0,
        maximum=2.0,
        help=(
            "Vertical gap between the top of the support interface and the part above it, so "
            "the part does not fuse to the support (OrcaSlicer calls it top Z distance). "
            "Larger gaps break away more easily but leave a rougher underside."
        ),
    ),
    SettingDef(
        key="support_xy_distance_mm",
        label="Support XY distance",
        group=Group.SUPPORT,
        scope=_P,
        default=0.35,
        unit="mm",
        minimum=0.0,
        maximum=2.0,
        help=(
            "Horizontal gap between support and the part on the same layer, so the "
            "support breaks away cleanly. 0 lets support touch the part."
        ),
    ),
    SettingDef(
        key="support_interface_layers",
        label="Support interface layers",
        group=Group.SUPPORT,
        scope=_P,
        default=2,
        minimum=0,
        maximum=20,
        help=(
            "How many of the support's top layers print dense as the interface. The interface is "
            "stubbed in v1 (same PLA); its tuning is Q-10 in the print-quality tracker."
        ),
    ),
    SettingDef(
        key="support_wall_loops",
        label="Support wall loops",
        group=Group.SUPPORT,
        scope=_P,
        default=1,
        minimum=0,
        maximum=3,
        help=(
            "Number of closed wall loops around each support island. The walls contain the grid "
            "and the dense interface, so the support holds together and reaches the overhang's "
            "edge. 0 prints no wall (the old behaviour)."
        ),
    ),
    SettingDef(
        key="support_wall_offset_mm",
        label="Support wall offset",
        group=Group.SUPPORT,
        scope=_P,
        default=0.4,
        unit="mm",
        minimum=0.0,
        maximum=2.0,
        help=(
            "How far the wall's outer edge lies outside the overhang's footprint. ADR-0015 uses "
            "one nozzle diameter (0.4 mm on the A1 mini), so the wall contains the support right "
            "up to the overhang's edge."
        ),
    ),
    SettingDef(
        key="support_speed_mm_s",
        label="Support speed",
        group=Group.SUPPORT,
        scope=_P,
        default=150.0,
        unit="mm/s",
        minimum=1.0,
        maximum=1000.0,
        help="Print speed of the support grid.",
    ),
    SettingDef(
        key="support_interface_speed_mm_s",
        label="Support interface speed",
        group=Group.SUPPORT,
        scope=_P,
        default=80.0,
        unit="mm/s",
        minimum=1.0,
        maximum=1000.0,
        help="Print speed of the dense interface layers.",
    ),
    # Speed (process)
    SettingDef(
        key="outer_wall_speed_mm_s",
        label="Outer wall speed",
        group=Group.SPEED,
        scope=_P,
        default=200.0,
        unit="mm/s",
        minimum=1.0,
        maximum=1000.0,
        quick_access=True,
        help=(
            "Speed of the visible outer perimeter. Slower gives a cleaner surface. Bambu default "
            "for the A1 mini: 200 mm/s."
        ),
    ),
    SettingDef(
        key="inner_wall_speed_mm_s",
        label="Inner wall speed",
        group=Group.SPEED,
        scope=_P,
        default=300.0,
        unit="mm/s",
        minimum=1.0,
        maximum=1000.0,
        help=(
            "Speed of the hidden inner perimeters. It can be faster than the outer wall because "
            "it is never seen. Bambu default: 300 mm/s."
        ),
    ),
    SettingDef(
        key="sparse_infill_speed_mm_s",
        label="Sparse infill speed",
        group=Group.SPEED,
        scope=_P,
        default=270.0,
        unit="mm/s",
        minimum=1.0,
        maximum=1000.0,
        help=(
            "Speed of the sparse interior fill. Limited in practice by the filament's maximum "
            "volumetric speed. Bambu default: 270 mm/s."
        ),
    ),
    SettingDef(
        key="internal_solid_infill_speed_mm_s",
        label="Internal solid infill speed",
        group=Group.SPEED,
        scope=_P,
        default=250.0,
        unit="mm/s",
        minimum=1.0,
        maximum=1000.0,
        help=(
            "Speed of solid fill that is not on a visible top or bottom surface. Bambu default: "
            "250 mm/s."
        ),
    ),
    SettingDef(
        key="internal_bridge_speed_mm_s",
        label="Internal bridge speed",
        group=Group.SPEED,
        scope=_P,
        default=50.0,
        unit="mm/s",
        minimum=1.0,
        maximum=1000.0,
        help=(
            "Speed of solid infill laid over sparse infill (the first solid layer above it), so "
            "the strands span the gaps instead of sagging and curling (ADR-0012)."
        ),
    ),
    SettingDef(
        key="top_surface_speed_mm_s",
        label="Top surface speed",
        group=Group.SPEED,
        scope=_P,
        default=200.0,
        unit="mm/s",
        minimum=1.0,
        maximum=1000.0,
        help=(
            "Speed of the visible top skin, including anchor surfaces. Slower gives a smoother "
            "top. Bambu default: 200 mm/s."
        ),
    ),
    SettingDef(
        key="initial_layer_speed_mm_s",
        label="Initial layer speed",
        group=Group.SPEED,
        scope=_P,
        default=50.0,
        unit="mm/s",
        minimum=1.0,
        maximum=1000.0,
        help=(
            "Speed of the first layer's walls. Slow first layers stick better. Bambu default: 50 "
            "mm/s."
        ),
    ),
    SettingDef(
        key="travel_speed_mm_s",
        label="Travel speed",
        group=Group.SPEED,
        scope=_P,
        default=700.0,
        unit="mm/s",
        minimum=1.0,
        maximum=2000.0,
        help=(
            "Speed of moves that do not extrude. On sloped non-planar layers Anticline caps it so"
            " the Z axis never exceeds its limit (30 mm/s on the A1 mini). Bambu default: 700 "
            "mm/s."
        ),
    ),
    SettingDef(
        key="default_acceleration_mm_s2",
        label="Default acceleration",
        group=Group.SPEED,
        scope=_P,
        default=6000.0,
        unit="mm/s²",
        minimum=1.0,
        maximum=100000.0,
        help=(
            "Acceleration used where no feature-specific value applies. Higher is faster but can "
            "cause ringing. Bambu default for the A1 mini: 6000 mm/s²."
        ),
    ),
    SettingDef(
        key="initial_layer_acceleration_mm_s2",
        label="Initial layer acceleration",
        group=Group.SPEED,
        scope=_P,
        default=500.0,
        unit="mm/s²",
        minimum=1.0,
        maximum=100000.0,
        help=(
            "Acceleration on the first layer, kept low so lines are not dragged off the plate. "
            "Bambu default: 500 mm/s²."
        ),
    ),
    # Non-planar (process, Anticline's own)
    SettingDef(
        key="end_tune",
        label="End-of-print tune",
        group=Group.COOLING,
        scope=_M,
        default=DEFAULT_END_TUNE,
        pattern=TUNE_PATTERN,
        help=(
            "Played on the printer's buzzer when a print finishes. Steps separated by "
            "spaces, each notes/duration: notes are Bambu note numbers (37 to 49 is a "
            "typical range, a semitone apart; 0 rests), up to three joined by + to play "
            "together; durations are Bambu units (10 is short). Empty for silence."
        ),
    ),
    # Machine G-code (owner, 2026-12-12): editable start, end and end-handshake G-code.
    SettingDef(
        key="machine_start_gcode",
        label="Start G-code",
        group=Group.MACHINE_GCODE,
        scope=_M,
        default="",
        pattern=GCODE_TEXT_PATTERN,
        multiline=True,
        help=(
            "G-code run before the print: homing, levelling, heating, purge. Empty uses the "
            "printer's built-in start G-code; Edit starts from it. Placeholders such as "
            "[nozzle_temperature_initial_layer] and {if ...} blocks work as in the built-in "
            "text. Sent to the printer as written: only use G-code you trust. Never loaded "
            "from project files."
        ),
    ),
    SettingDef(
        key="machine_end_gcode",
        label="End G-code",
        group=Group.MACHINE_GCODE,
        scope=_M,
        default="",
        pattern=GCODE_TEXT_PATTERN,
        multiline=True,
        help=(
            "G-code run after the print: lift, park, heaters off, and for a plate changer "
            "(SwapMod) the eject sequence. Empty uses the printer's built-in end G-code; "
            "Edit starts from it. The end-of-print tune stays a separate setting. Sent to "
            "the printer as written: only use G-code you trust. Never loaded from project "
            "files."
        ),
    ),
    SettingDef(
        key="machine_end_handshake_gcode",
        label="End handshake G-code",
        group=Group.MACHINE_GCODE,
        scope=_M,
        default="",
        pattern=GCODE_TEXT_PATTERN,
        multiline=True,
        help=(
            "G-code run last, after the end G-code and the tune, to tell outside hardware "
            "(a plate changer, for example) that the print is finished: a Klipper "
            "macro, an output pin, a marker line. Empty for none. Sent to the printer as "
            "written. Never loaded from project files."
        ),
    ),
    SettingDef(
        key="min_layer_ratio",
        label="Min layer ratio",
        group=Group.NON_PLANAR,
        scope=_P,
        default=0.60,
        unit="× h",
        minimum=0.3,
        maximum=0.95,  # 1.0 would make the blend-layer count N = ceil(dT / (h - t_min)) divide by 0
        quick_access=True,
        help=(
            "The thinnest a blend layer may get, as a fraction of the layer height (0.60 × 0.20 "
            "mm = 0.12 mm). Lower allows steeper blends in fewer layers; too low risks "
            "under-extrusion."
        ),
    ),
    SettingDef(
        key="min_blend_height_mm",
        label="Min blend height",
        group=Group.NON_PLANAR,
        scope=_P,
        default=0.0,
        unit="mm",
        minimum=0.0,
        maximum=100.0,
        help=(
            "Stretch each blend from flat to an anchor over at least this height, for a gentler "
            "transition with more even layers. 0 uses the fewest layers that keep every layer "
            "between the min layer ratio and the layer height."
        ),
    ),
    SettingDef(
        key="skin_direction",
        label="Curved-layer line direction",
        group=Group.NON_PLANAR,
        scope=_P,
        default="alternate",
        choices=("alternate", "contour", "gradient"),
        choice_labels=("Alternate", "Along contours", "Up the slope"),
        help=(
            "Which way solid lines run on curved layers. Alternate (ADR-0012) runs along the "
            "contours on even layers and across them on odd ones, so layers cross like the "
            "±45° of flat layers. Along contours keeps every line at a constant thickness; "
            "Up the slope makes every line thin or thicken along its length (comparison prints)."
        ),
    ),
    SettingDef(
        key="chord_length_mm",
        label="Chord length (curved)",
        group=Group.NON_PLANAR,
        scope=_P,
        default=1.0,
        unit="mm",
        minimum=0.05,
        maximum=10.0,
        help=(
            "The longest straight segment allowed on a curved layer. Shorter segments follow the "
            "surface more closely, at the cost of more G-code lines."
        ),
    ),
    # Temperature (filament)
    SettingDef(
        key="nozzle_temp_c",
        label="Nozzle temperature",
        group=Group.TEMPERATURE,
        scope=_F,
        default=220.0,
        unit="°C",
        minimum=150.0,
        maximum=350.0,
        help=(
            "Hot-end temperature after the first layer. Generic PLA prints between 190 and 240 "
            "°C. Bambu default: 220 °C."
        ),
    ),
    SettingDef(
        key="nozzle_temp_initial_layer_c",
        label="Nozzle temperature, first layer",
        group=Group.TEMPERATURE,
        scope=_F,
        default=220.0,
        unit="°C",
        minimum=150.0,
        maximum=350.0,
        help="Hot-end temperature for the first layer. Bambu default for Generic PLA: 220 °C.",
    ),
    SettingDef(
        key="bed_temp_c",
        label="Bed temperature",
        group=Group.TEMPERATURE,
        scope=_F,
        default=65.0,
        unit="°C",
        minimum=0.0,
        maximum=120.0,
        help=(
            "Plate temperature after the first layer, for the Textured PEI plate. Bambu default "
            "for Generic PLA: 65 °C."
        ),
    ),
    SettingDef(
        key="bed_temp_initial_layer_c",
        label="Bed temperature, first layer",
        group=Group.TEMPERATURE,
        scope=_F,
        default=65.0,
        unit="°C",
        minimum=0.0,
        maximum=120.0,
        help=(
            "Plate temperature for the first layer, for the Textured PEI plate. Bambu default: 65"
            " °C."
        ),
    ),
    SettingDef(
        key="chamber_temp_c",
        label="Chamber temperature",
        group=Group.TEMPERATURE,
        scope=_F,
        default=0.0,
        unit="°C",
        minimum=0.0,
        maximum=65.0,
        help=(
            "Chamber heater target. 0 turns it off (PLA). Used by printers with a chamber"
            " heater (Qidi Plus 4, through PRINT_START and M141); ASA and ABS want about 55 °C."
        ),
    ),
    # Material (filament)
    SettingDef(
        key="flow_ratio",
        label="Flow ratio",
        group=Group.MATERIAL,
        scope=_F,
        default=0.98,
        minimum=0.5,
        maximum=1.5,
        help=(
            "Multiplier on the computed extrusion. Lower it if top surfaces look over-stuffed, "
            "raise it if there are gaps. Bambu default for Generic PLA: 0.98."
        ),
    ),
    SettingDef(
        key="max_volumetric_speed_mm3_s",
        label="Max volumetric speed",
        group=Group.MATERIAL,
        scope=_F,
        default=12.0,
        unit="mm³/s",
        minimum=0.5,
        maximum=100.0,
        help=(
            "The most plastic the hot end can melt per second. Every feature speed is capped so "
            "this is never exceeded. Bambu default for Generic PLA: 12 mm³/s."
        ),
    ),
    SettingDef(
        key="filament_diameter_mm",
        label="Filament diameter",
        group=Group.MATERIAL,
        scope=_F,
        default=1.75,
        unit="mm",
        minimum=1.0,
        maximum=3.5,
        help=(
            "Diameter of the filament, used to convert extruded volume into E. 1.75 mm for Bambu "
            "printers."
        ),
    ),
    SettingDef(
        key="filament_density_g_cm3",
        label="Filament density",
        group=Group.MATERIAL,
        scope=_F,
        default=1.24,
        unit="g/cm³",
        minimum=0.5,
        maximum=5.0,
        help="Density of the material, used only for the weight estimate. PLA: 1.24 g/cm³.",
    ),
    # Cooling (filament)
    SettingDef(
        key="fan_min_speed_pct",
        label="Fan minimum speed",
        group=Group.COOLING,
        scope=_F,
        default=60.0,
        unit="%",
        minimum=0.0,
        maximum=100.0,
        help=(
            "Part-cooling fan speed on layers that take longer than the cooling threshold. Bambu "
            "default for Generic PLA on the A1 mini: 60 %."
        ),
    ),
    SettingDef(
        key="fan_max_speed_pct",
        label="Fan maximum speed",
        group=Group.COOLING,
        scope=_F,
        default=80.0,
        unit="%",
        minimum=0.0,
        maximum=100.0,
        help=(
            "Part-cooling fan speed on the shortest layers, which need the most cooling. Bambu "
            "default: 80 %."
        ),
    ),
    SettingDef(
        key="fan_off_first_layers",
        label="No cooling for the first",
        group=Group.COOLING,
        scope=_F,
        default=1,
        unit="layers",
        minimum=0,
        maximum=1000,
        help=(
            "Number of layers printed with the fan off, so the first layer stays warm and sticks."
            " Bambu default: 1."
        ),
    ),
    SettingDef(
        key="fan_cooling_layer_time_s",
        label="Full fan below layer time",
        group=Group.COOLING,
        scope=_F,
        default=80.0,
        unit="s",
        minimum=0.0,
        maximum=10000.0,
        help=(
            "Layers that print faster than this get more fan, up to the maximum speed. Bambu "
            "default: 80 s."
        ),
    ),
    SettingDef(
        key="slow_down_layer_time_s",
        label="Slow down below layer time",
        group=Group.COOLING,
        scope=_F,
        default=8.0,
        unit="s",
        minimum=0.0,
        maximum=1000.0,
        help=(
            "Layers that would print faster than this are slowed down so each layer can cool. "
            "Bambu default: 8 s."
        ),
    ),
    SettingDef(
        key="slow_down_min_speed_mm_s",
        label="Minimum print speed",
        group=Group.COOLING,
        scope=_F,
        default=20.0,
        unit="mm/s",
        minimum=1.0,
        maximum=1000.0,
        help="The slowest the cooling slowdown may go. Bambu default: 20 mm/s.",
    ),
    # Retraction (machine preset)
    SettingDef(
        key="retraction_length_mm",
        label="Retraction length",
        group=Group.RETRACTION,
        scope=_M,
        default=0.8,
        unit="mm",
        minimum=0.0,
        maximum=20.0,
        help=(
            "How far the filament is pulled back before a travel move, to stop oozing. "
            "Direct-drive extruders need little. Bambu default for the A1 mini: 0.8 mm."
        ),
    ),
    SettingDef(
        key="retraction_speed_mm_s",
        label="Retraction speed",
        group=Group.RETRACTION,
        scope=_M,
        default=30.0,
        unit="mm/s",
        minimum=1.0,
        maximum=200.0,
        help="Speed of the retraction. Bambu default: 30 mm/s.",
    ),
    SettingDef(
        key="deretraction_speed_mm_s",
        label="Deretraction speed",
        group=Group.RETRACTION,
        scope=_M,
        default=30.0,
        unit="mm/s",
        minimum=1.0,
        maximum=200.0,
        help="Speed of pushing the filament back after a travel move. Bambu default: 30 mm/s.",
    ),
    SettingDef(
        key="retraction_min_travel_mm",
        label="Retract only above travel",
        group=Group.RETRACTION,
        scope=_M,
        default=1.0,
        unit="mm",
        minimum=0.0,
        maximum=1000.0,
        help="Travel moves shorter than this skip retraction. Bambu default: 1 mm.",
    ),
    SettingDef(
        key="reduce_infill_retraction",
        label="Skip retraction inside infill",
        group=Group.RETRACTION,
        scope=_F,
        default=True,
        help=(
            "Between two lines of sparse infill, the nozzle goes straight to the next line, "
            "without retracting or lifting, as long as it doesn't leave the area inside the "
            "walls. A little ooze there stays hidden, and parts with infill print faster. "
            "Turn it off for filaments that ooze a lot or stick to the nozzle, such as PETG. "
            "Bambu Studio does the same for PLA."
        ),
    ),
    SettingDef(
        key="z_hop_mm",
        label="Z hop",
        group=Group.RETRACTION,
        scope=_M,
        default=0.4,
        unit="mm",
        minimum=0.0,
        maximum=20.0,
        help=(
            "How far the nozzle lifts during travel so it does not drag across the print. On "
            "non-planar layers the hop is measured from the local layer surface. Bambu default: "
            "0.4 mm."
        ),
    ),
    SettingDef(
        key="wipe",
        label="Wipe while retracting",
        group=Group.RETRACTION,
        scope=_M,
        default=True,
        help=(
            "Moves the nozzle along the last line while retracting, which cleans off ooze. Bambu "
            "default: on."
        ),
    ),
    SettingDef(
        key="wipe_distance_mm",
        label="Wipe distance",
        group=Group.RETRACTION,
        scope=_M,
        default=2.0,
        unit="mm",
        minimum=0.0,
        maximum=50.0,
        help="Length of the wipe move. At the end of the print the nozzle retracts, then "
        "moves back along the last printed line this far before the end G-code takes it "
        "away, so it doesn't pull a string off the part (print-quality issue Q-04). 0 "
        "turns the wipe off (the retraction stays). Not used on travels yet. Bambu "
        "default: 2 mm.",
    ),
)


class Catalog(Mapping[str, SettingDef]):
    """Read-only index of setting definitions by key, in definition order.

    Context:
        ``BUILTIN_CATALOG`` is the app's catalog. Tests and later plugins can build
        their own from any iterable of ``SettingDef``.

    Args:
        defs: Setting definitions; their order is the display order within a group.

    Raises:
        ValueError: If two definitions share a key.

    Complexity:
        Construction O(n); lookups O(1).
    """

    __slots__ = ("_defs",)

    def __init__(self, defs: Iterable[SettingDef]) -> None:
        index: dict[str, SettingDef] = {}
        for d in defs:
            if d.key in index:
                raise ValueError(f"duplicate setting key {d.key!r}")
            index[d.key] = d
        self._defs: Mapping[str, SettingDef] = MappingProxyType(index)

    def __getitem__(self, key: str) -> SettingDef:
        return self._defs[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._defs)

    def __len__(self) -> int:
        return len(self._defs)

    def in_scope(self, scope: Scope) -> tuple[SettingDef, ...]:
        """Return the definitions owned by one preset scope, in definition order."""
        return tuple(d for d in self._defs.values() if d.scope is scope)

    def groups(
        self, keys: Iterable[str] | None = None
    ) -> tuple[tuple[Group, tuple[SettingDef, ...]], ...]:
        """Group definitions for display.

        Args:
            keys: Restrict to these keys (e.g. search hits or Quick Access pins).
                Unknown keys are ignored. None means every setting.

        Returns:
            ``(group, definitions)`` pairs in ``Group`` order, skipping empty groups.
            Definitions keep catalog order, not the order of ``keys``.
        """
        wanted = None if keys is None else frozenset(keys)
        chosen = [d for d in self._defs.values() if wanted is None or d.key in wanted]
        out = []
        for group in Group:
            members = tuple(d for d in chosen if d.group is group)
            if members:
                out.append((group, members))
        return tuple(out)

    def defaults(self) -> Mapping[str, SettingValue]:
        """Return every setting's built-in default, keyed by setting key (read-only)."""
        return MappingProxyType({k: d.default for k, d in self._defs.items()})

    def default_pins(self) -> frozenset[str]:
        """Return the keys pinned to Quick Access by default (owner feedback, ui-spec)."""
        return frozenset(k for k, d in self._defs.items() if d.quick_access)

    def search(self, query: str) -> tuple[SettingDef, ...]:
        """Find settings whose label or key contains ``query``, ignoring case.

        Args:
            query: Free text from the panel's search field. Surrounding whitespace is
                ignored; an empty query matches nothing.

        Returns:
            Matching definitions in catalog order.
        """
        q = query.strip().casefold()
        if not q:
            return ()
        return tuple(d for d in self._defs.values() if q in d.label.casefold() or q in d.key)


BUILTIN_CATALOG = Catalog(BUILTIN_SETTINGS)
"""The app's built-in settings."""
