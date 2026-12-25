"""Machine and system configuration schemas (ADR-0008, MVP subset).

Context:
    Two levels of typed JSON configuration (ADR-0008):

    - ``SystemConfig`` (``anticline_config.json``): every machine Anticline knows and
      how to reach it. The printer dropdown reads it. MVP: one A1 mini reached by
      G-code file export.
    - ``MachineConfig`` (``machine_configs/<id>.json``): what one machine physically
      is: kinematics, axes, build volume, toolheads, plates, keep-outs and the G-code
      dialect. Process and material settings are NOT here; they are presets
      (``anticline.settings``).

    Validation that msgspec can express (types, ranges, id patterns, unknown keys)
    lives in the annotations; cross-field rules live in ``machine.configfile``.

    Every list in a file is a tuple here, so a loaded config can't be changed in
    place by one consumer behind another's back, and configs are hashable.

    Format choices within ADR-0008 (recorded in its implementation notes):
    - a tagged union carries its ``type`` beside its fields, e.g.
      ``{"type": "extruder", "nozzle_diameter_mm": 0.4}``;
    - named items are lists with a ``name``/``id`` field rather than dicts, because
      msgspec reports list indices in error paths but hides dict keys.

Invariants:
    Every struct is frozen and rejects unknown fields; free-form data goes under
    ``extensions`` (preserved, ignored). Units are in field names (ADR-0008).
"""

from __future__ import annotations

import enum
from typing import Annotated, Final, Literal

import msgspec

MACHINE_CONFIG_SCHEMA_VERSION: Final = 1
"""Current machine-config format version."""

SYSTEM_CONFIG_SCHEMA_VERSION: Final = 1
"""Current system-config format version."""

type Id = Annotated[str, msgspec.Meta(pattern=r"^[a-z][a-z0-9_]{0,63}\Z")]
"""Stable snake_case identifier used for cross-references between files."""

type DisplayName = Annotated[
    str, msgspec.Meta(min_length=1, max_length=120, pattern=r"^[^\x00-\x1f\x7f]+\Z")
]
"""A name shown to the user and written into G-code comments: no control characters,
so a newline can't start a G-code line (security audit F1, SEC-026)."""
type PositiveMm = Annotated[float, msgspec.Meta(gt=0.0, le=100_000.0)]
type NonNegativeMm = Annotated[float, msgspec.Meta(ge=0.0, le=100_000.0)]
type Coordinate = Annotated[float, msgspec.Meta(ge=-100_000.0, le=100_000.0)]
type HeadOffset = Annotated[float, msgspec.Meta(ge=-250.0, le=250.0)]
"""Sideways distance from the nozzle axis on a print head, mm. Bounded because the
collision check looks at the bed area under each part (configs are untrusted)."""
type HeadHeight = Annotated[float, msgspec.Meta(gt=0.0, le=500.0)]
"""Height above the nozzle tip on a print head, mm (nothing else is as low as the tip)."""
type PositiveRate = Annotated[float, msgspec.Meta(gt=0.0, le=10_000_000.0)]
type TemperatureC = Annotated[float, msgspec.Meta(gt=0.0, le=1000.0)]


class Kinematics(enum.StrEnum):
    """Machine motion layout (frames per ADR-0004)."""

    BED_SLINGER = "bed_slinger"
    """Bed moves in Y, toolhead in X and Z (Bambu A1, A1 mini)."""
    COREXY = "corexy"
    """Toolhead moves in X and Y, bed in Z (Bambu X1/P1, Qidi Plus 4)."""
    CARTESIAN = "cartesian"


class Axis(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """Limits of one machine axis.

    Attributes:
        name: Axis letter, lower case (G-code writes it upper case).
        travel_min_mm: Lowest reachable position (None for the extruder axis).
        travel_max_mm: Highest reachable position (None for the extruder axis).
        max_speed_mm_s: Firmware/planner speed limit, normal mode.
        max_accel_mm_s2: Acceleration limit, normal mode.
        max_jerk_mm_s: Jerk limit, normal mode.
    """

    name: Literal["x", "y", "z", "e"]
    travel_min_mm: Coordinate | None = None
    travel_max_mm: Coordinate | None = None
    max_speed_mm_s: PositiveRate
    max_accel_mm_s2: PositiveRate
    max_jerk_mm_s: PositiveRate


class HeatedBed(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """The heated bed's limits.

    Attributes:
        max_temp_c: Highest bed temperature the machine allows (A1 mini: 80 °C).
    """

    max_temp_c: TemperatureC


class BuildVolume(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """Printable box, origin at the bed's front-left corner (ADR-0004)."""

    x_mm: PositiveMm
    y_mm: PositiveMm
    z_mm: PositiveMm


class Clearance(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """Toolhead clearance: the profile's envelope plus the measured cone (S6).

    Context:
        Owner decision (2026-12-05): **caliper measurements are the final truth.**
        The toolhead is modelled as everything above a cone that opens upwards from
        the nozzle tip: at horizontal distance r from the tip axis, the toolhead's
        underside is ``(r - cone_start_radius_mm) * tan(relief_angle_deg)`` above
        the tip. CAD models of the print head are for graphics only.
        ``machine.clearance`` turns this into heights, maps and the slope limit.

    Attributes:
        radius_mm: Radius around the nozzle that must stay clear of printed parts
            (profile value, for sequential printing).
        height_to_rod_mm: Nozzle tip to the lowest part of the X gantry.
        dist_to_rod_mm: Horizontal nozzle tip to the gantry's far edge.
        relief_angle_deg: Angle of the clearance cone above the bed plane, degrees
            (0-90, exclusive). None until measured; non-planar slopes are then
            refused.
        relief_margin_deg: Safety margin subtracted from the relief angle to get
            the steepest layer allowed, degrees.
        cone_start_radius_mm: Where the cone starts, measured from the nozzle axis
            (the edge of the nozzle tip), mm. None means half the nozzle bore.
        measured: False when the cone values are assumed placeholders, not
            caliper measurements (the P1S until the owner measures it). Slicing
            and the preview use them, but the export gate doesn't trust them, so
            only flat extrusion can be exported (review finding 3, SEC-038).
    """

    radius_mm: PositiveMm
    height_to_rod_mm: PositiveMm
    dist_to_rod_mm: PositiveMm
    relief_angle_deg: Annotated[float, msgspec.Meta(gt=0.0, lt=90.0)] | None = None
    relief_margin_deg: Annotated[float, msgspec.Meta(ge=0.0, lt=45.0)] = 0.5
    cone_start_radius_mm: NonNegativeMm | None = None
    measured: bool = True


class HeadPart(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """One convex solid of a print head (ADR-0023), e.g. a fan duct.

    Context:
        ``machine.headshape`` draws these in Preview and tests them against printed
        material. Points, not boxes, so that chamfered ducts keep their shape. The
        nozzle itself isn't a part: the clearance cone starts at its tip, and a part
        there would "hit" every layer that rises next to it.

    Attributes:
        name: What it is, shown when it would hit something ("right_fan_duct").
        points_mm: Its corners (x, y, z) relative to the nozzle tip, +X right, +Y to
            the back, +Z up. The part is their convex hull.
    """

    name: Id
    points_mm: Annotated[
        tuple[tuple[HeadOffset, HeadOffset, HeadHeight], ...],
        msgspec.Meta(min_length=4, max_length=64),
    ]


class ExtruderToolhead(
    msgspec.Struct,
    tag_field="type",
    tag="extruder",
    frozen=True,
    kw_only=True,
    forbid_unknown_fields=True,
):
    """An FFF hot end.

    Context:
        The first member of the toolhead tagged union (``spindle``, ``laser`` and
        ``camera`` are reserved, ADR-0008). While it is the only member, msgspec
        accepts a missing ``type``; files written by Anticline always include it.

    Attributes:
        name: Toolhead name, e.g. "T0".
        nozzle_diameter_mm: Nozzle bore.
        nozzle_height_mm: Nozzle tip below the heater block.
        max_nozzle_temp_c: Highest hot-end temperature the toolhead allows.
        clearance: Simplified collision envelope.
        offset_mm: Mount offset from the machine's tool reference point (x, y, z).
        shape: The head's measured shape as convex parts (ADR-0023), or empty if it
            hasn't been measured. Drawn in Preview, and tested by the collision check
            in addition to the clearance cone; it never relaxes the cone.
    """

    name: Annotated[str, msgspec.Meta(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,15}\Z")]
    nozzle_diameter_mm: Annotated[float, msgspec.Meta(gt=0.0, le=5.0)]
    nozzle_height_mm: NonNegativeMm
    max_nozzle_temp_c: TemperatureC
    clearance: Clearance
    offset_mm: tuple[Coordinate, Coordinate, Coordinate] = (0.0, 0.0, 0.0)
    shape: Annotated[tuple[HeadPart, ...], msgspec.Meta(max_length=32)] = ()


type Toolhead = ExtruderToolhead
"""Toolhead tagged union; becomes ``ExtruderToolhead | SpindleToolhead | ...`` later.

Adding a second member makes ``type`` mandatory when decoding, so hand-written files
that omit it would stop loading: bump ``MACHINE_CONFIG_SCHEMA_VERSION`` and add a
migration that inserts ``"type": "extruder"`` in the same change.
"""


class LayerHeightLimits(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """The machine's usable layer-height range for its nozzle."""

    min_mm: PositiveMm
    max_mm: PositiveMm


class Plate(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """A build plate the machine supports. The first one is the default."""

    name: Id
    label: DisplayName


class KeepOut(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """An axis-aligned box in machine coordinates that no move may enter."""

    name: Id
    min_mm: tuple[Coordinate, Coordinate, Coordinate]
    max_mm: tuple[Coordinate, Coordinate, Coordinate]


class IoPoint(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """A declared input/output (MVP: description only, no behaviour)."""

    name: Id
    kind: Literal["limit_switch", "endstop", "probe", "digital_in", "digital_out"]
    axis: Literal["x", "y", "z"] | None = None


class PostProcessorSpec(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """How toolpaths become machine code (templates arrive with S9).

    Attributes:
        dialect: The G-code flavour. ``bambu_marlin``: Bambu's Marlin firmware
            (``M73`` progress, Bambu templates). ``klipper``: Klipper with
            Qidi-style macros (``PRINT_START``/``PRINT_END``); progress goes
            through ``SET_PRINT_STATS_INFO`` in the templates, and the writer
            emits no ``M73`` (Qidi Plus 4, owner 2026-12-11).
        end_tune: The end-of-print tune (``post.tune``) is verified on this machine
            and may be appended. Off by default: the A1 mini plays ``M1006`` notes
            through its stepper motors, and the wrapper is tested there only
            (review finding 4).
    """

    dialect: Literal["bambu_marlin", "klipper"]
    end_tune: bool = False


class MachineConfig(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """What one machine physically is (``machine_configs/<id>.json``).

    Attributes:
        schema_version: File format version.
        id: Stable identifier; the file name and system-config references use it.
        name: Display name ("Bambu Lab A1 mini").
        kinematics: Motion layout.
        build_volume: Printable box.
        bed: Heated-bed limits.
        axes: Limits for x, y, z and e (each exactly once).
        toolheads: At least one toolhead; names unique.
        layer_height: Usable layer-height range.
        plates: Supported build plates, default first; names unique.
        keepouts: Forbidden boxes; names unique.
        io: Declared inputs and outputs.
        post_processor: Output dialect.
        based_on: The built-in config this one was copied from (a user's edited
            copy, owner 2026-12-06): its G-code templates and print-head graphic
            are used. None for the built-ins and configs written from scratch.
        extensions: Preserved, ignored data.
    """

    schema_version: int
    id: Id
    name: DisplayName
    kinematics: Kinematics
    build_volume: BuildVolume
    bed: HeatedBed
    axes: Annotated[tuple[Axis, ...], msgspec.Meta(min_length=4, max_length=4)]
    toolheads: Annotated[tuple[Toolhead, ...], msgspec.Meta(min_length=1, max_length=16)]
    layer_height: LayerHeightLimits
    plates: Annotated[tuple[Plate, ...], msgspec.Meta(min_length=1, max_length=32)]
    keepouts: Annotated[tuple[KeepOut, ...], msgspec.Meta(max_length=256)] = ()
    io: Annotated[tuple[IoPoint, ...], msgspec.Meta(max_length=256)] = ()
    post_processor: PostProcessorSpec
    based_on: Id | None = None
    extensions: dict[str, object] = msgspec.field(default_factory=dict)


class FileExportConnection(
    msgspec.Struct,
    tag_field="type",
    tag="file_export",
    frozen=True,
    kw_only=True,
    forbid_unknown_fields=True,
):
    """Output is a G-code file the user saves or copies to an SD card.

    Context:
        First member of the connection tagged union. Network connections (Bambu LAN,
        Moonraker; phase 5) will carry a ``credential`` *reference* into the OS
        credential store, never a secret (docs/conventions/security.md).

    Attributes:
        default_dir: Local folder the export dialog opens in, or None for the last used.
            UNC and device paths are rejected at load (SEC-008): opening a dialog on a
            network share would contact that host and could leak the user's NTLM hash.
    """

    default_dir: Annotated[str, msgspec.Meta(max_length=4096)] | None = None


type Connection = FileExportConnection
"""Connection tagged union; network connections join it in phase 5.

As with ``Toolhead``: adding a member makes ``type`` mandatory, so bump
``SYSTEM_CONFIG_SCHEMA_VERSION`` and migrate files that omit it.
"""


class MachineEntry(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """One machine instance in the system config.

    Attributes:
        id: Unique within the system config (two identical printers get two ids).
        machine_config: The ``MachineConfig.id`` this machine is.
        name: Display name in the printer dropdown.
        connection: How Anticline delivers output to it.
    """

    id: Id
    machine_config: Id
    name: DisplayName
    connection: Connection


class SystemConfig(msgspec.Struct, frozen=True, kw_only=True, forbid_unknown_fields=True):
    """Every machine Anticline knows (``anticline_config.json``).

    Attributes:
        schema_version: File format version.
        machines: Machine instances; ids unique.
        default_machine: Id of the machine selected at start-up, or None for the first.
        extensions: Preserved, ignored data (reserved for later sections).
    """

    schema_version: int
    machines: Annotated[tuple[MachineEntry, ...], msgspec.Meta(min_length=1, max_length=256)]
    default_machine: Id | None = None
    extensions: dict[str, object] = msgspec.field(default_factory=dict)
