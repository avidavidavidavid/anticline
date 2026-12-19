"""Test prints for the non-planar engine: slope ramps and thinning lines (S15 → S18).

Context:
    ADR-0010 leaves two questions that only a print can answer. The owner asked
    (2026-12-05) for both test prints once the engine produced a non-planar slice:

    - **Ramps** (ADR-0010 §3, §7): three blocks whose tops are anchors at 5°, 8°
      and 11.4° (just under the A1 mini's 11.5° limit, so float rounding can't push
      the steepest one over it). Each blends from flat into its own top. They show
      where the top finish degrades with slope, which sets ``top_skin_max_slope``
      later. One file runs the solid lines along the contours (the default);
      another runs them up the slope (``skin_direction`` "gradient"), to compare.
    - **Thinning lines** (ADR-0010 §6, research notes §4): single beads on a flat
      pad whose bead height changes along the line, 0.20 → 0.12 mm and back, plus
      constant-height references, each at two speeds. The extrusion follows the
      height segment by segment; measuring each bead's width near both ends shows
      whether the A1 mini's flow keeps up with an E rate that changes within a
      line. Its firmware behaviour is unverified, and the printer's own pressure
      advance (K) is left alone.

    S17 adds the two **test pieces** of PLAN §2.1 and §2.2 for print #2 (S18):

    - the 5° roof test piece, blending into its roof face;
    - an 18 × 18 × 20 mm pillar with ``angled_surface`` through its middle, and the
      same pillar with ``wave_surface``.

    Each one comes with its flow summary (``toolpath.flow``), so the thickness
    transitions can be reviewed before printing.

    All of them go through the normal export path: ``slice_plate`` (or a hand-built
    toolpath for the lines), the export gate ``check_print``, then
    ``generate_gcode``. The procedure and the results table are in
    ``docs/test-prints/s15-ramps-and-lines.md``.

Run:
    ``uv run python -m anticline.testprints --out out/test-prints`` (S15 prints),
    ``... --stage s17`` (the S17 test pieces and their flow summary).
"""

from __future__ import annotations

import argparse
import dataclasses
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import numpy as np
from numpy.typing import NDArray

from anticline.io.importer import import_file
from anticline.io.step_mesh import TriMesh
from anticline.machine.config import MachineConfig
from anticline.machine.configfile import builtin_machine_configs
from anticline.model.anchors import toggle_anchor_face
from anticline.model.body import Body, BodyKind, Role, body_from_mesh
from anticline.model.placement import centre_at, drop_to_plate
from anticline.model.project import Plate
from anticline.post.bambu import PostSettings, generate_gcode
from anticline.settings.catalog import BUILTIN_CATALOG
from anticline.sim.collision import check_print, machine_cone
from anticline.slicing.lift import densify
from anticline.slicing.planner import SliceSettings, slice_plate
from anticline.toolpath.flow import FlowSummary, flow_summary, summary_lines
from anticline.toolpath.ir import Feature, Toolpath, ToolpathBuilder

MACHINE_ID: Final = "bambu_a1_mini"
PLATE_TYPE: Final = "textured_pei"
RAMP_ANGLES_DEG: Final = (5.0, 8.0, 11.4)
"""Ramp slopes: two inside the limit and one just under it (11.5° on the A1 mini)."""
RAMP_WIDTH_MM: Final = 15.0
"""Ramp size across the slope (x), mm."""
RAMP_LENGTH_MM: Final = 10.0
"""Ramp size along the slope (y), mm."""
RAMP_LOW_MM: Final = 4.0
"""Height of each ramp's low edge, mm: tall enough for the 11.4° blend above the first layer."""
RAMP_GAP_MM: Final = 7.0
"""Space between ramps, mm."""
PLATE_CENTRE: Final = (90.0, 90.0)
"""Middle of the A1 mini's 180 × 180 mm bed, mm."""

PAD_SIZE_MM: Final = (50.0, 30.0)
"""The flat pad the test lines sit on (x, y), mm."""
PAD_HEIGHT_MM: Final = 0.4
"""Pad thickness: two 0.2 mm layers, mm."""
LINE_LENGTH_MM: Final = 40.0
"""Length of each test line, mm."""
LINE_PITCH_MM: Final = 4.0
"""Distance between test lines (wide enough to measure each bead alone), mm."""
LINE_WIDTH_MM: Final = 0.42
"""Bead width of the test lines, mm (the default line width)."""

MODELS_DIR: Final = Path(__file__).resolve().parents[2] / "3d_models"
"""The repo's test models."""
ROOF_FILE: Final = "Sloped_roof_test_piece.STEP"
"""The 5° roof test piece (PLAN §2.1)."""
ROOF_FACE: Final = 2
"""B-rep face id of the roof's sloped face."""
PILLAR_SIZE_MM: Final = (18.0, 18.0, 20.0)
"""The pillar test piece (PLAN §2.2): x, y, height, mm."""
PILLAR_ANCHOR_Z_MM: Final = 10.0
"""Height of the anchor surface's origin in the pillar, mm (the surfaces are centred
on their origin)."""
PILLAR_SURFACES: Final = ("angled_surface", "wave_surface")
"""The anchor surfaces the pillar is made with."""

WAVE_STRIP_FILE: Final = "5mm_wave_overhang_test.STEP"
"""The 5 mm wave-overhang strip (S24 spike)."""
WAVE_RING_SPACING_MM: Final = 0.35
"""Ring spacing: 0.4 mm nozzle minus 0.05 mm overlap, the paper's λ."""
WAVE_BEAD_WIDTH_MM: Final = 0.46
"""Wave bead width, mm."""
WAVE_BEAD_HEIGHT_MM: Final = 0.40
"""Wave bead height, mm. 0.46 × 0.40 is a 0.151 mm² stadium, the paper's 0.15 mm²."""
WAVE_SPEED_MM_S: Final = 2.0
"""Overhang print speed, mm/s (paper Table A.3)."""
WAVE_TRAVEL_MM_S: Final = 40.0
"""Travel speed, mm/s (paper Table A.3)."""
WAVE_BOUNDARY_OFFSET_MM: Final = 0.20
"""Offset from the free edge: half the 0.4 mm track (paper §2.3)."""
WAVE_NOZZLE_TEMPS_C: Final = (195.0, 205.0)
"""The two nozzle temperatures bracketing the paper's 200 °C."""
WAVE_BED_TEMP_C: Final = 60.0
"""Bed temperature (paper Table A.3)."""


@dataclass(frozen=True, slots=True)
class LineSpec:
    """One test bead: its bead height at the start and end, and its speed.

    Attributes:
        start_gap_mm: Bead height at the start (left end), mm.
        end_gap_mm: Bead height at the end (right end), mm.
        speed_mm_s: Print speed, mm/s.
    """

    start_gap_mm: float
    end_gap_mm: float
    speed_mm_s: float

    @property
    def label(self) -> str:
        """How the results table names this line, e.g. "0.20 → 0.12 @ 50"."""
        return f"{self.start_gap_mm:.2f} → {self.end_gap_mm:.2f} @ {self.speed_mm_s:g}"


LINES: Final = (
    LineSpec(0.20, 0.12, 50.0),
    LineSpec(0.20, 0.12, 150.0),
    LineSpec(0.12, 0.20, 50.0),
    LineSpec(0.12, 0.20, 150.0),
    LineSpec(0.20, 0.20, 50.0),
    LineSpec(0.12, 0.12, 50.0),
)
"""Front to back: thinning, thickening, then two constant references."""


@dataclass(frozen=True, slots=True)
class WaveLedge:
    """Where the 5 mm arm starts on the wave-overhang test model.

    Attributes:
        first_label: Layer index of the arm's first layer (the one in the air).
        second_label: The next layer index; the wave bead top sits at its Z.
        bead_z: Nozzle height for the wave layer, mm (the Z of ``second_label``).
        leg_ymax: Free edge of the supported leg below, machine y, mm.
        arm_ymax: Free edge of the overhanging arm, machine y, mm.
        x_min: Left end of the rings, machine x, mm.
        x_max: Right end of the rings, machine x, mm.
    """

    first_label: float
    second_label: float
    bead_z: float
    leg_ymax: float
    arm_ymax: float
    x_min: float
    x_max: float


class TestPrintError(RuntimeError):
    """A test print failed the export gate; ``str()`` names the first problem."""


def _subset(toolpath: Toolpath, mask: NDArray[np.bool_]) -> Toolpath:
    """The rows of ``toolpath`` where ``mask`` is True, every field kept in step."""
    return Toolpath(
        pos=toolpath.pos[mask],
        tool_axis=toolpath.tool_axis[mask],
        width=toolpath.width[mask],
        height=toolpath.height[mask],
        feed=toolpath.feed[mask],
        feature=toolpath.feature[mask],
        tool_id=toolpath.tool_id[mask],
        region_id=toolpath.region_id[mask],
        layer=toolpath.layer[mask],
    )


def wave_ledge(toolpath: Toolpath) -> WaveLedge:
    """Find the arm's first layer and the span of the 5 mm overhang.

    Algorithm:
        Group the rows by layer label, ascending, ignoring travel moves. For each
        label record its Z (the mean of the row heights), its maximum y and its x
        range. The first label whose maximum y exceeds the previous label's by
        more than 1 mm starts the arm; the label after it is the second. Everything
        is read from the slice, so a change to the model cannot silently give
        wrong numbers.

    Args:
        toolpath: The sliced wave-overhang strip.

    Returns:
        Where the arm starts and how far it reaches.

    Raises:
        TestPrintError: If no layer steps out over the previous one, or the arm
            has no layer above it.
    """
    labels = np.unique(toolpath.layer)
    labels = labels[~np.isnan(labels)]
    layers: list[tuple[float, float, float, float, float]] = []
    for label in labels:
        mask = (toolpath.layer == label) & (toolpath.feature != Feature.TRAVEL)
        if not mask.any():
            continue
        pos = toolpath.pos[mask]
        layers.append(
            (
                float(label),
                float(pos[:, 2].mean()),
                float(pos[:, 1].max()),
                float(pos[:, 0].min()),
                float(pos[:, 0].max()),
            )
        )

    for index in range(1, len(layers)):
        previous = layers[index - 1]
        current = layers[index]
        if current[2] - previous[2] <= 1.0:
            continue
        if index + 1 >= len(layers):
            raise TestPrintError(
                "wave strip: the arm has no layer above its first overhanging layer"
            )
        second = layers[index + 1]
        return WaveLedge(
            first_label=current[0],
            second_label=second[0],
            bead_z=second[1],
            leg_ymax=previous[2],
            arm_ymax=current[2],
            x_min=current[3],
            x_max=current[4],
        )

    raise TestPrintError("wave strip: no layer overhangs the one below by more than 1 mm")


def wave_strip_toolpath() -> Toolpath:
    """The leg of the 5 mm test piece, then one wave band across the overhang.

    The paper's validation is a monolayer: a wave band on its own, not a part on
    top of it. So the leg is sliced normally up to its top, and the band is built
    by hand on the next layer label, at the bead's own height. The 5 mm block
    above the band is left out on purpose: printing it would hide whether the
    rings carry the span, which is the question this spike asks.

    Algorithm:
        Slice the model and find the ledge (``wave_ledge``). Keep the layers below
        the arm, then lay rings from the leg's free edge to the arm's tip. The
        first ring is inset by ``WAVE_BOUNDARY_OFFSET_MM`` from the leg's edge, so
        it sits on solid material; the last stops short of the tip by the same
        offset. Each ring runs the full width, inset by the same offset, and the
        direction alternates so consecutive rings join at their ends.

    Returns:
        The leg's toolpath followed by the wave band.

    Raises:
        TestPrintError: If the model is not where or what the ledge expects.
    """
    # Ordinary bridging for the slice itself: since the planner learned wave bands
    # (bridge_method "wave_overhangs", now the default), slicing with the defaults
    # adds the planner's own band at the ledge, which shifts every label by one and
    # puts a second band under this spike's hand-built one. The spike is the
    # paper's monolayer, so its band must be the only one.
    settings = SliceSettings.from_values({**_defaults(), "bridge_method": "regular"})
    imported = import_file(MODELS_DIR / WAVE_STRIP_FILE).bodies[0]
    body = body_from_mesh("wave", "wave overhang test", imported.mesh, face_ids=imported.face_ids)
    body = drop_to_plate(centre_at(body, *PLATE_CENTRE))
    sliced = slice_plate(Plate(bodies=(body,), plate_type=PLATE_TYPE), settings).toolpath
    ledge = wave_ledge(sliced)

    supported = _subset(sliced, sliced.layer < ledge.first_label)
    builder = ToolpathBuilder()
    here = supported.pos[-1]
    hop = settings.z_hop_mm
    x0 = ledge.x_min + WAVE_BOUNDARY_OFFSET_MM
    x1 = ledge.x_max - WAVE_BOUNDARY_OFFSET_MM
    first_y = ledge.leg_ymax + WAVE_BOUNDARY_OFFSET_MM
    last_y = ledge.arm_ymax - WAVE_BOUNDARY_OFFSET_MM
    rings = math.floor((last_y - first_y) / WAVE_RING_SPACING_MM + 1e-9) + 1
    for index in range(rings):
        y = first_y + index * WAVE_RING_SPACING_MM
        xs = (x0, x1) if index % 2 == 0 else (x1, x0)
        points = np.array([[xs[0], y, ledge.bead_z], [xs[1], y, ledge.bead_z]], dtype=np.float64)
        safe = max(float(here[2]), ledge.bead_z) + hop
        builder.travel_to(
            [
                [here[0], here[1], safe],
                [points[0, 0], points[0, 1], safe],
                points[0],
            ],
            feed=WAVE_TRAVEL_MM_S,
            layer=ledge.second_label,
        )
        builder.extrude(
            points,
            width=WAVE_BEAD_WIDTH_MM,
            height=WAVE_BEAD_HEIGHT_MM,
            feed=WAVE_SPEED_MM_S,
            feature=Feature.BRIDGE,
            layer=ledge.second_label,
        )
        here = points[-1]
    return Toolpath.concat([supported, builder.build()])


def ramp_body(angle_deg: float, origin_xy: tuple[float, float], body_id: str) -> Body:
    """A ramp block whose sloped top is an anchor (marked as anchor triangles).

    Args:
        angle_deg: Slope of the top, rising towards +y, degrees.
        origin_xy: Front-left corner on the bed, mm.
        body_id: Body id (also used in the name).

    Returns:
        A closed box ``RAMP_WIDTH_MM`` × ``RAMP_LENGTH_MM`` on the bed (z = 0),
        ``RAMP_LOW_MM`` tall at the front and higher at the back, with its two top
        triangles marked as the anchor.
    """
    w, length, low = RAMP_WIDTH_MM, RAMP_LENGTH_MM, RAMP_LOW_MM
    high = low + length * math.tan(math.radians(angle_deg))
    x, y = origin_xy
    vertices = np.array(
        [
            [x, y, 0.0],
            [x + w, y, 0.0],
            [x + w, y + length, 0.0],
            [x, y + length, 0.0],
            [x, y, low],
            [x + w, y, low],
            [x + w, y + length, high],
            [x, y + length, high],
        ]
    )
    # Outward-facing (counter-clockwise seen from outside); triangles 2 and 3 are the top.
    faces = np.array(
        [
            [0, 2, 1], [0, 3, 2],  # bottom
            [4, 5, 6], [4, 6, 7],  # sloped top (the anchor)
            [0, 1, 5], [0, 5, 4],  # front
            [1, 2, 6], [1, 6, 5],  # right
            [2, 3, 7], [2, 7, 6],  # back
            [3, 0, 4], [3, 4, 7],  # left
        ],
        dtype=np.int32,
    )  # fmt: skip
    body = body_from_mesh(body_id, f"ramp {angle_deg:g} deg", TriMesh(vertices, faces))
    return dataclasses.replace(body, anchor_triangles=frozenset({2, 3}))


def ramp_plate(angles_deg: Sequence[float] = RAMP_ANGLES_DEG) -> Plate:
    """The ramps side by side, centred on the bed, slopes rising towards the back."""
    span = len(angles_deg) * RAMP_WIDTH_MM + (len(angles_deg) - 1) * RAMP_GAP_MM
    x0 = PLATE_CENTRE[0] - span / 2.0
    y0 = PLATE_CENTRE[1] - RAMP_LENGTH_MM / 2.0
    bodies = tuple(
        ramp_body(angle, (x0 + i * (RAMP_WIDTH_MM + RAMP_GAP_MM), y0), f"ramp-{i}")
        for i, angle in enumerate(angles_deg)
    )
    return Plate(bodies=bodies, plate_type=PLATE_TYPE)


def ramps_gcode(machine: MachineConfig, skin_direction: str) -> str:
    """Slice the ramp plate and turn it into G-code.

    Args:
        machine: The printer (the A1 mini).
        skin_direction: "contour" or "gradient" (see ``SliceSettings``).

    Raises:
        TestPrintError: If the export gate finds a problem.
    """
    values = _defaults()
    settings = SliceSettings.from_values(
        {**values, "skin_direction": skin_direction}
    ).with_machine_limits(machine.layer_height.min_mm)
    cone = machine_cone(machine)
    limit = cone.max_layer_slope_deg if cone is not None else None
    result = slice_plate(ramp_plate(), settings, slope_limit_deg=limit)
    return _export(result.toolpath, machine, PostSettings.from_values(dict(values)))


def thinning_lines_toolpath(lines: Sequence[LineSpec] = LINES) -> Toolpath:
    """A flat pad, then one bead per ``LineSpec`` on top of it, front to back.

    Returns:
        The pad (sliced normally: two flat layers) followed by the test lines on a
        third layer label. Each line runs along +x; its nozzle height is the pad top
        plus its bead height, which changes linearly from start to end. Segments
        are split at 1 mm and at 3% height changes (``slicing.lift.densify``), as
        on curved layers.

    Algorithm:
        The pad is a box body sliced with the catalog defaults. Lines are built
        with a ``ToolpathBuilder``: lift at the pad's last point, travel above,
        lower onto the line's start, extrude, then lift and move on.
    """
    settings = SliceSettings.from_values(_defaults())
    pad = _pad_body()
    pad_path = slice_plate(Plate(bodies=(pad,), plate_type=PLATE_TYPE), settings).toolpath
    builder = ToolpathBuilder()
    here = pad_path.pos[-1]
    hop = settings.z_hop_mm
    x0 = PLATE_CENTRE[0] - LINE_LENGTH_MM / 2.0
    y0 = PLATE_CENTRE[1] - (len(lines) - 1) * LINE_PITCH_MM / 2.0
    label = float(np.nanmax(pad_path.layer)) + 1.0
    for i, spec in enumerate(lines):
        xy = np.array([[x0, y0 + i * LINE_PITCH_MM], [x0 + LINE_LENGTH_MM, y0 + i * LINE_PITCH_MM]])
        gaps = np.array([spec.start_gap_mm, spec.end_gap_mm])
        points_xy = densify(xy, settings.chord_length_mm, gaps)
        t = np.linalg.norm(points_xy - xy[0], axis=1) / LINE_LENGTH_MM
        heights = spec.start_gap_mm + t * (spec.end_gap_mm - spec.start_gap_mm)
        points = np.column_stack([points_xy, PAD_HEIGHT_MM + heights])
        safe = max(float(here[2]), float(points[0, 2])) + hop
        builder.travel_to(
            [[here[0], here[1], safe], [points[0, 0], points[0, 1], safe], points[0]],
            feed=settings.travel_speed_mm_s,
            layer=label,
        )
        builder.extrude(
            points,
            width=LINE_WIDTH_MM,
            height=heights,
            feed=spec.speed_mm_s,
            feature=Feature.SOLID_INFILL,
            layer=label,
        )
        here = points[-1]
    return Toolpath.concat([pad_path, builder.build()])


def thinning_lines_gcode(machine: MachineConfig) -> str:
    """G-code for ``thinning_lines_toolpath``, with the layer-time slow-down off.

    The slow-down would scale every line's speed to make the short line layer last
    8 s, and the comparison is about speed.

    Raises:
        TestPrintError: If the export gate finds a problem.
    """
    post = dataclasses.replace(
        PostSettings.from_values(dict(_defaults())), slow_down_layer_time_s=0.0
    )
    return _export(thinning_lines_toolpath(), machine, post)


def write_all(folder: Path, machine: MachineConfig | None = None) -> list[Path]:
    """Write every test print's G-code into ``folder`` (created if needed).

    Returns:
        The files written: ramps with contour lines, ramps with up-slope lines, and
        the thinning lines.
    """
    machine = machine or builtin_machine_configs()[MACHINE_ID]
    folder.mkdir(parents=True, exist_ok=True)
    outputs = {
        "s15_ramps_contour.gcode": ramps_gcode(machine, "contour"),
        "s15_ramps_up_slope.gcode": ramps_gcode(machine, "gradient"),
        "s15_thinning_lines.gcode": thinning_lines_gcode(machine),
    }
    written = []
    for name, text in outputs.items():
        path = folder / name
        path.write_text(text, encoding="utf-8", newline="\n")
        written.append(path)
    return written


def roof_plate() -> Plate:
    """The roof test piece, centred on the bed, with its roof face as the anchor."""
    imported = import_file(MODELS_DIR / ROOF_FILE).bodies[0]
    body = body_from_mesh("roof", "roof test piece", imported.mesh, face_ids=imported.face_ids)
    body = drop_to_plate(centre_at(body, *PLATE_CENTRE))
    triangle = int(np.flatnonzero(body.face_ids == ROOF_FACE)[0])
    return Plate(bodies=(toggle_anchor_face(body, triangle),), plate_type=PLATE_TYPE)


def pillar_plate(surface: str) -> Plate:
    """The pillar test piece with ``surface`` (a free anchor) through its middle.

    Args:
        surface: File stem in ``MODELS_DIR``, e.g. ``"angled_surface"``.
    """
    sx, sy, sz = PILLAR_SIZE_MM
    pillar = _box_body(
        "pillar", "pillar", (PLATE_CENTRE[0] - sx / 2.0, PLATE_CENTRE[1] - sy / 2.0), (sx, sy, sz)
    )
    imported = import_file(MODELS_DIR / f"{surface}.STEP").bodies[0]
    anchor = body_from_mesh(
        surface,
        surface,
        imported.mesh,
        kind=BodyKind.SURFACE,
        role=Role.ANCHOR,
        face_ids=imported.face_ids,
    )
    place = (PLATE_CENTRE[0], PLATE_CENTRE[1], PILLAR_ANCHOR_Z_MM)
    anchor = anchor.with_transform(anchor.transform.with_translation(place))
    return Plate(bodies=(pillar, anchor), plate_type=PLATE_TYPE)


def piece_gcode(machine: MachineConfig, plate: Plate) -> tuple[str, int, FlowSummary | None]:
    """Slice a test piece with the catalog defaults and export it.

    Returns:
        (G-code, layer count, flow summary).

    Raises:
        TestPrintError: If the export gate finds a problem.
    """
    settings = SliceSettings.from_values(_defaults()).with_machine_limits(
        machine.layer_height.min_mm
    )
    cone = machine_cone(machine)
    limit = cone.max_layer_slope_deg if cone is not None else None
    result = slice_plate(plate, settings, slope_limit_deg=limit)
    text = _export(result.toolpath, machine, PostSettings.from_values(dict(_defaults())))
    return text, result.layer_count, flow_summary(result.toolpath)


def write_s17(folder: Path, machine: MachineConfig | None = None) -> list[Path]:
    """Write the S17 test pieces' G-code and ``s17_summary.txt`` into ``folder``.

    Returns:
        The files written: the roof, one pillar per surface, then the summary.
    """
    machine = machine or builtin_machine_configs()[MACHINE_ID]
    folder.mkdir(parents=True, exist_ok=True)
    plates = {"s17_roof": roof_plate()}
    plates.update({f"s17_pillar_{s.split('_')[0]}": pillar_plate(s) for s in PILLAR_SURFACES})
    written: list[Path] = []
    report: list[str] = []
    for name, plate in plates.items():
        text, layers, summary = piece_gcode(machine, plate)
        path = folder / f"{name}.gcode"
        path.write_text(text, encoding="utf-8", newline="\n")
        written.append(path)
        lines = summary_lines(summary) if summary is not None else ["(nothing extruded)"]
        report += [f"{name}: {layers} layers", *(f"  {line}" for line in lines)]
    summary_path = folder / "s17_summary.txt"
    summary_path.write_text("\n".join(report) + "\n", encoding="utf-8", newline="\n")
    written.append(summary_path)
    return written


def wave_strip_gcode(machine: MachineConfig, nozzle_temp_c: float) -> str:
    """Export the wave strip at ``nozzle_temp_c`` with the paper's cooling settings.

    The fan runs at 100 % and small layers are not slowed down, as in the paper:
    a 5 mm bead in air has to set before the next ring reaches it.

    Args:
        machine: The printer.
        nozzle_temp_c: Nozzle temperature, °C.

    Returns:
        The G-code.

    Raises:
        TestPrintError: If the export gate finds a problem.
    """
    post = dataclasses.replace(
        PostSettings.from_values(dict(_defaults())),
        nozzle_temp_c=nozzle_temp_c,
        nozzle_temp_initial_layer_c=nozzle_temp_c,
        bed_temp_c=WAVE_BED_TEMP_C,
        bed_temp_initial_layer_c=WAVE_BED_TEMP_C,
        fan_min_speed_pct=100.0,
        fan_max_speed_pct=100.0,
        slow_down_layer_time_s=0.0,
    )
    return _export(wave_strip_toolpath(), machine, post)


def write_s24(folder: Path, machine: MachineConfig | None = None) -> list[Path]:
    """Write the S24 wave-overhang spikes, one per nozzle temperature, into ``folder``.

    Returns:
        The files written: ``s24_wave_overhang_195.gcode`` and ``s24_wave_overhang_205.gcode``.
    """
    machine = machine or builtin_machine_configs()[MACHINE_ID]
    folder.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for temp in WAVE_NOZZLE_TEMPS_C:
        path = folder / f"s24_wave_overhang_{temp:.0f}.gcode"
        path.write_text(wave_strip_gcode(machine, temp), encoding="utf-8", newline="\n")
        written.append(path)
    return written


def _defaults() -> Mapping[str, object]:
    """The catalog's default settings (Generic PLA on the A1 mini)."""
    return BUILTIN_CATALOG.defaults()


def _pad_body() -> Body:
    """A flat box ``PAD_SIZE_MM`` × ``PAD_HEIGHT_MM``, centred on the bed."""
    sx, sy = PAD_SIZE_MM
    origin = (PLATE_CENTRE[0] - sx / 2.0, PLATE_CENTRE[1] - sy / 2.0)
    return _box_body("pad", "pad", origin, (sx, sy, PAD_HEIGHT_MM))


def _box_body(
    body_id: str, name: str, origin_xy: tuple[float, float], size: tuple[float, float, float]
) -> Body:
    """A closed box on the bed with its front-left corner at ``origin_xy``, mm."""
    box = ramp_body(0.0, (0.0, 0.0), "box")
    scale = np.array([size[0] / RAMP_WIDTH_MM, size[1] / RAMP_LENGTH_MM, size[2] / RAMP_LOW_MM])
    vertices: NDArray[np.float64] = box.mesh.vertices * scale + np.array([*origin_xy, 0.0])
    return body_from_mesh(body_id, name, TriMesh(vertices, box.mesh.faces))


def _export(toolpath: Toolpath, machine: MachineConfig, post: PostSettings) -> str:
    """Run the export gate, then the G-code writer (the same path as the app's export)."""
    report = check_print(toolpath, machine)
    if not report.ok:
        first = report.violations[0]
        raise TestPrintError(f"export gate: {first.reason} at {first.position}")
    return generate_gcode(toolpath, machine=machine, settings=post, plate_type=PLATE_TYPE).text


def main(argv: Sequence[str] | None = None) -> int:
    """Command line: write the test prints' G-code into ``--out``."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0] if __doc__ else None)
    parser.add_argument("--out", type=Path, default=Path("out/test-prints"))
    parser.add_argument(
        "--stage",
        choices=("s15", "s17", "s24"),
        default="s15",
        help="s15: ramps and thinning lines; s17: the roof and pillar test pieces; "
        "s24: the wave-overhang spikes at 195 °C and 205 °C",
    )
    args = parser.parse_args(argv)
    if args.stage == "s24":
        paths = write_s24(args.out)
    elif args.stage == "s17":
        paths = write_s17(args.out)
    else:
        paths = write_all(args.out)
    for path in paths:
        print(path)
    if args.stage == "s17":
        print(paths[-1].read_text(encoding="utf-8"), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
