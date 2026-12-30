"""Plan a plate's toolpath: from placed parts to one ordered ``Toolpath`` (S7).

Context:
    This is the slicer's top level for planar and blended (non-planar) printing
    (PLAN S7, fast path agreed 2026-12-05). ``slice_plate`` takes the plate as
    placed plus the resolved settings, lays out the layers with a ``LayerField``
    (``PlanarField``), cuts the
    parts at each layer, plans walls and fill per island (``slicing.paths``) and
    joins everything into one ``Toolpath`` with travel moves between.

    It is headless and pure: no Qt, no files. The UI runs it on a background thread;
    the G-code post-processor (S9) and the safety validator (S10-lite) read the
    result. Extrusion amounts are not computed here (ADR-0005: derived later).

Non-planar (S15, ADR-0010):
    A part with anchor faces (the roof test piece) gets a ``BlendedField``: flat
    layers up to z0, then layers that blend into its anchor. Its curved layers are
    cut along each layer's middle surface (``Solid.section_along``), planned in XY
    like flat ones, and lifted onto the surface with a bead height per vertex
    (``slicing.lift``). Solid lines on curved layers run along the contours of the
    gap, so each line keeps a constant thickness (ADR-0010 §7; ``skin_direction``
    "gradient" turns them up the slope instead, for comparison prints). Each part
    with anchor faces gets its own blend; other parts keep ordinary flat layers
    (ADR-0010 §8); all layers print interleaved by height. A free anchor surface
    passing through a part shapes it too (S16), and above an anchor the layers blend
    back to flat or fade into the part's top. Two anchors in one part (stacked) are
    refused with a clear message until ``blend_to_next_anchor`` lands.

Travel:
    Short hops (shorter than ``retraction_min_travel_mm``, rising or falling at most
    ``SHORT_TRAVEL_MAX_RISE_MM``, as between neighbouring lines of a curved layer) go
    straight. So does the way from one line of sparse infill to the next while it stays
    inside the walls (``reduce_infill_retraction``).
    Longer ones and every layer change lift by ``z_hop_mm`` above the higher of the
    two heights, move across, then lower, so the nozzle doesn't drag over printed
    parts. (Retraction itself is added by the post-processor from these travels.)
"""

from __future__ import annotations

import dataclasses
import itertools
import logging
import math
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Final

import numpy as np
from numpy.typing import NDArray

from anticline.model.anchors import steep_anchor_mask
from anticline.model.balance import WidthField
from anticline.model.body import Body, BodyKind, Role
from anticline.model.project import Plate
from anticline.model.transform import BedMove
from anticline.slicing import waves
from anticline.slicing.anchor_clip import anchor_coverage, anchor_outline
from anticline.slicing.blend import CURVED_REFINE_MM, BlendError, anchor_range, is_single_plane
from anticline.slicing.brim import brim_lines
from anticline.slicing.cubic import cubic_paths
from anticline.slicing.extension import Extension, extend_anchor
from anticline.slicing.field import Layer, LayerField, LayerSurface, PlanarField
from anticline.slicing.geometry import GeometryError, Region, Solid
from anticline.slicing.lift import CurvedLift, FlatLift, Lift, OffSurfaceError
from anticline.slicing.paths import (
    SPARSE_PATTERNS,
    bead_spacing,
    gyroid_paths,
    hops_inside,
    order_paths,
    scanline_fill,
    sparse_fill,
    start_loop_near,
    zoned_walls,
)
from anticline.slicing.stack import StackAnchor, StackedField, build_stack
from anticline.slicing.support_clash import SupportedParts, first_clash
from anticline.slicing.support_solid import (
    fin_support_solid,
    grid_support_solid,
    overhang_triangles,
)
from anticline.slicing.supports import (
    SupportLayer,
    layers_from_cuts,
    plan_supports,
    support_fill,
    support_gap_layers,
)
from anticline.slicing.surface import AnchorSurface
from anticline.slicing.travels import clear_other_parts
from anticline.slicing.tree import plan_tree_supports
from anticline.slicing.widths import vary_width
from anticline.toolpath.ir import Feature, Toolpath, ToolpathBuilder, bead_area
from anticline.toolpath.safety import EDGE_TOLERANCE_MM

log = logging.getLogger(__name__)

ON_PLATE_TOLERANCE_MM: Final = 0.01
"""A part whose lowest point is higher than this above the bed is "floating"."""
SKIN_DIRECTIONS: Final = ("alternate", "contour", "gradient")
"""Solid-line direction on curved layers (ADR-0012): contour and across it on alternate
layers, always along the contours, or always up the slope."""
BRIDGE_METHODS: Final = ("wave_overhangs", "regular")
"""How unsupported spans are printed (ADR-0014): wave rings grown from the supported
edge, or ordinary bridge lines."""
SUPPORT_PATTERNS: Final = ("grid", "tree", "fin")
BRIM_TYPES: Final = ("none", "outer", "ears")
"""How support is built (ADR-0015, ADR-0017): straight columns or merging branches."""
FILL_ANGLE_RAD: Final = math.pi / 4.0
"""Fill direction on even layers; odd layers turn 90° (so ±45°)."""
GAP_CHECK_MM: Final = 1e-6
"""Slack on the blend invariant t_min <= gap <= h (ADR-0010 §2), mm."""
MAX_SIZING_ROUNDS: Final = 20
"""Rounds of re-sizing a blend as its footprint grows downward (see ``_blend_field``)."""
ANCHOR_OVERLAP_MM2: Final = 0.01
"""A piece whose shadow overlaps an anchor's outline by more than this is bent by it."""
SLAB_LAYERS: Final = 16
"""Curved layers cut from one slab of the part (``_sources``)."""
SLAB_MARGIN_MM: Final = 2.0 * CURVED_REFINE_MM
"""How far the slab reaches past the layers cut from it, mm."""
SLAB_MIN_TRIANGLES: Final = 4096
"""Solids with fewer triangles are cut whole."""
BELOW_ANCHOR_MM: Final = 0.01
"""The first footprint is taken this far below the anchor's lowest point, so an anchor
that is the part's flat top still has the part beneath it."""


class SliceError(ValueError):
    """The plate can't be sliced; ``str()`` says why, for the user."""


class SliceCancelled(Exception):  # noqa: N818 (a stop the user asked for, not an error)
    """Slicing was stopped by its ``cancel`` callback ("[stop slicing]")."""


def _stopper(cancel: Callable[[], bool] | None) -> Callable[[], None]:
    """A check to call between steps: raises ``SliceCancelled`` once ``cancel()`` is true."""

    def stop() -> None:
        if cancel is not None and cancel():
            raise SliceCancelled("slicing was stopped")

    return stop


@dataclass(frozen=True, slots=True)
class SliceSettings:
    """The settings the planner uses, as plain numbers (units in the names).

    Context:
        Built from the resolved preset stack with ``from_values`` so the planner
        doesn't depend on the settings machinery, and tests can make one directly.
    """

    layer_height_mm: float = 0.2
    initial_layer_height_mm: float = 0.2
    line_width_mm: float = 0.42
    initial_layer_line_width_mm: float = 0.5
    wall_loops: int = 2
    outer_wall_speed_mm_s: float = 200.0
    inner_wall_speed_mm_s: float = 300.0
    solid_infill_speed_mm_s: float = 250.0
    initial_layer_speed_mm_s: float = 50.0
    travel_speed_mm_s: float = 700.0
    max_volumetric_speed_mm3_s: float = 12.0
    z_hop_mm: float = 0.4
    retraction_min_travel_mm: float = 1.0
    reduce_infill_retraction: bool = True
    resolution_mm: float = 0.012
    min_layer_ratio: float = 0.6
    min_blend_height_mm: float = 0.0
    chord_length_mm: float = 1.0
    skin_direction: str = "contour"
    sparse_infill_density_pct: float = 100.0
    sparse_infill_pattern: str = "cubic"
    top_shell_layers: int = 5
    bottom_shell_layers: int = 3
    sparse_infill_speed_mm_s: float = 270.0
    top_surface_speed_mm_s: float = 200.0
    internal_bridge_speed_mm_s: float = 50.0
    bridge_method: str = "wave_overhangs"
    support_enabled: bool = False
    support_threshold_angle_deg: float = 45.0
    support_pattern: str = "grid"
    tree_branch_radius_mm: float = 0.8
    tree_branch_max_radius_mm: float = 2.0
    tree_merge_distance_mm: float = 1.2
    tree_branch_angle_deg: float = 45.0
    tree_seed_spacing_mm: float = 1.0
    fin_spacing_mm: float = 8.0
    fin_width_mm: float = 0.8
    fin_foot_mm: float = 2.0
    brim_type: str = "none"
    brim_width_mm: float = 5.0
    brim_object_gap_mm: float = 0.1
    support_density_pct: float = 15.0
    support_z_gap_mm: float = 0.2
    support_xy_distance_mm: float = 0.35
    support_interface_layers: int = 2
    support_wall_loops: int = 1
    support_wall_offset_mm: float = 0.4
    support_speed_mm_s: float = 150.0
    support_interface_speed_mm_s: float = 80.0
    top_shell_thickness_mm: float = 0.0
    machine_min_layer_mm: float = 0.0
    """The printer's thinnest layer (``MachineConfig.layer_height.min_mm``), mm; 0 when
    unknown (tests). Set by ``with_machine_limits``."""

    @property
    def min_layer_mm(self) -> float:
        """t_min, the thinnest blend layer, mm.

        PLAN §2.1: t_min = max(the printer's minimum layer height, r·h), with r the
        ``min_layer_ratio`` (review finding 2: the printer minimum was ignored, so a
        low ratio or layer height gave beads below what the profile allows).
        """
        return max(self.min_layer_ratio * self.layer_height_mm, self.machine_min_layer_mm)

    def with_machine_limits(self, min_layer_mm: float) -> SliceSettings:
        """These settings for a printer whose thinnest layer is ``min_layer_mm``."""
        return dataclasses.replace(self, machine_min_layer_mm=min_layer_mm)

    @staticmethod
    def from_values(values: Mapping[str, object]) -> SliceSettings:
        """Pick the planner's settings out of resolved setting values.

        Args:
            values: Setting key -> value, e.g. ``SettingsSession.resolved().values``.
                Keys are the catalog's (``layer_height_mm``, ...).

        Raises:
            KeyError: If a needed key is missing.
            TypeError: If a value isn't a number.
        """

        def choice(key: str, allowed: tuple[str, ...]) -> str:
            value = values[key]
            if value not in allowed:
                raise TypeError(f"setting {key} must be one of {allowed}, got {value!r}")
            return str(value)

        def number(key: str) -> float:
            value = values[key]
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise TypeError(f"setting {key} must be a number, got {value!r}")
            return float(value)

        def flag(key: str) -> bool:
            value = values[key]
            if not isinstance(value, bool):
                raise TypeError(f"setting {key} must be true or false, got {value!r}")
            return value

        return SliceSettings(
            layer_height_mm=number("layer_height_mm"),
            initial_layer_height_mm=number("initial_layer_height_mm"),
            line_width_mm=number("line_width_mm"),
            initial_layer_line_width_mm=number("initial_layer_line_width_mm"),
            wall_loops=int(number("wall_loops")),
            outer_wall_speed_mm_s=number("outer_wall_speed_mm_s"),
            inner_wall_speed_mm_s=number("inner_wall_speed_mm_s"),
            solid_infill_speed_mm_s=number("internal_solid_infill_speed_mm_s"),
            initial_layer_speed_mm_s=number("initial_layer_speed_mm_s"),
            travel_speed_mm_s=number("travel_speed_mm_s"),
            max_volumetric_speed_mm3_s=number("max_volumetric_speed_mm3_s"),
            z_hop_mm=number("z_hop_mm"),
            retraction_min_travel_mm=number("retraction_min_travel_mm"),
            reduce_infill_retraction=flag("reduce_infill_retraction"),
            resolution_mm=number("resolution_mm"),
            min_layer_ratio=number("min_layer_ratio"),
            min_blend_height_mm=number("min_blend_height_mm"),
            chord_length_mm=number("chord_length_mm"),
            skin_direction=choice("skin_direction", SKIN_DIRECTIONS),
            sparse_infill_density_pct=number("sparse_infill_density_pct"),
            sparse_infill_pattern=choice("sparse_infill_pattern", SPARSE_PATTERNS),
            top_shell_layers=int(number("top_shell_layers")),
            bottom_shell_layers=int(number("bottom_shell_layers")),
            sparse_infill_speed_mm_s=number("sparse_infill_speed_mm_s"),
            top_surface_speed_mm_s=number("top_surface_speed_mm_s"),
            internal_bridge_speed_mm_s=number("internal_bridge_speed_mm_s"),
            bridge_method=choice("bridge_method", BRIDGE_METHODS),
            support_enabled=flag("support_enabled"),
            support_threshold_angle_deg=number("support_threshold_angle_deg"),
            support_pattern=choice("support_pattern", SUPPORT_PATTERNS),
            tree_branch_radius_mm=number("tree_branch_radius_mm"),
            tree_branch_max_radius_mm=number("tree_branch_max_radius_mm"),
            tree_merge_distance_mm=number("tree_merge_distance_mm"),
            tree_branch_angle_deg=number("tree_branch_angle_deg"),
            tree_seed_spacing_mm=number("tree_seed_spacing_mm"),
            fin_spacing_mm=number("fin_spacing_mm"),
            fin_width_mm=number("fin_width_mm"),
            fin_foot_mm=number("fin_foot_mm"),
            brim_type=choice("brim_type", BRIM_TYPES),
            brim_width_mm=number("brim_width_mm"),
            brim_object_gap_mm=number("brim_object_gap_mm"),
            support_density_pct=number("support_density_pct"),
            support_z_gap_mm=number("support_z_gap_mm"),
            support_xy_distance_mm=number("support_xy_distance_mm"),
            support_interface_layers=int(number("support_interface_layers")),
            support_wall_loops=int(number("support_wall_loops")),
            support_wall_offset_mm=number("support_wall_offset_mm"),
            support_speed_mm_s=number("support_speed_mm_s"),
            support_interface_speed_mm_s=number("support_interface_speed_mm_s"),
            top_shell_thickness_mm=number("top_shell_thickness_mm"),
        )


@dataclass(frozen=True, slots=True)
class SliceResult:
    """What slicing a plate produced.

    Attributes:
        toolpath: Every move, in print order.
        layer_count: Print layers (distinct layer labels, including empty ones).
            Layers of different part groups at the same height count once; a
            plate mixing flat and blended parts still counts each group's curved
            layers separately.
        part_volume_mm3: Volume of the sliced parts, for comparison with
            ``toolpath.deposited_volume()`` (the S7 ±5 % invariant).
        wave_fallback_mm2: Overhang area the wave fronts could not cover, mm2
            (ADR-0014). Non-zero means it was left to ordinary bridging, and a
            support fallback will be needed there once supports exist.
        support_blocked_mm2: Overhang area whose projection hits the part below,
            so bed-only support (ADR-0015) left it unsupported, mm2.
        support_skipped_curved: True when some supports of a part with an anchor
            could not be built (tree supports, flat pieces beside a blend, or a
            support outside the layer field's domain; ADR-0019 v1). The UI warns
            and the log says which.
        skipped_parts: Names of the parts left out because they aren't fully on the
            bed, in plate order. Every caller must tell the user about them.
        lost_balance: Names of the parts that were balanced and then tilted, scaled or
            lifted (ADR-0030). They are sliced like any other part, so they aren't
            balanced. Every caller must tell the user about them too.
        old_balance: Names of the parts that are balanced for another shape or other
            settings, so they may be off. ``pipeline.slice_and_check`` fills it in.
    """

    toolpath: Toolpath
    layer_count: int
    part_volume_mm3: float
    wave_fallback_mm2: float = 0.0
    support_blocked_mm2: float = 0.0
    support_skipped_curved: bool = False
    skipped_parts: tuple[str, ...] = ()
    lost_balance: tuple[str, ...] = ()
    old_balance: tuple[str, ...] = ()


def printable_bodies(plate: Plate) -> list[Body]:
    """The bodies that get printed: visible solid parts (anchors etc. are not)."""
    return [
        b for b in plate.bodies if b.visible and b.role is Role.PART and b.kind is BodyKind.SOLID
    ]


def slice_plate(
    plate: Plate,
    settings: SliceSettings,
    field: LayerField | None = None,
    *,
    slope_limit_deg: float | None = None,
    bed_mm: tuple[float, float, float] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> SliceResult:
    """Slice the plate's printable parts into one toolpath.

    Args:
        plate: The plate as placed (world coordinates, mm).
        settings: Planner settings (``SliceSettings.from_values``).
        field: The layer field for parts without anchors; defaults to a
            ``PlanarField`` from the settings.
        slope_limit_deg: The toolhead's steepest allowed layer slope
            (``ClearanceCone.max_layer_slope_deg``), or None if not measured (then
            only folding anchors are refused).
        bed_mm: The printable box (X, Y, Z sizes from the bed's front-left corner,
            ``BuildVolume``), mm. A part that isn't fully on the bed is left out
            and named in ``SliceResult.skipped_parts`` (owner, 2026-12-28). A part
            taller than the box is refused before any slicing, so it fails in a
            moment, not after a full slice (S20, owner 2026-12-06). None skips the
            check; the export gate still checks every move.
        cancel: Asked between parts and layers; when it returns True, slicing
            stops with ``SliceCancelled`` ("[stop slicing]", owner 2026-12-06). A
            single geometry call (a union, a cut) still runs to its end.

    Returns:
        The toolpath and some numbers about it.

    Raises:
        SliceError: If there is nothing to print (also if every part is off the
            bed), a part floats above the bed, lies wholly below it or is taller
            than ``bed_mm``, a part isn't a closed solid, a balanced part overlaps
            another, supports would run into a part that is laid out separately,
            or an anchor can't be used (too steep, folding, not covering
            its part, too close to the bed, or a case that comes in S16).

    Algorithm:
        Parts without anchors are unioned and laid out by ``field``; a part with
        anchor faces gets a ``BlendedField`` (``_blend_field``). All layers are
        sorted by height (bottom, then top) and planned in that order; the layer
        label is the position in that order. Per layer: cut the solid (flat: at
        mid-layer; curved: along the middle surface), simplify by
        ``resolution_mm``, split into islands, and visit islands nearest-first.
        Per island: inner walls, then the outer wall (each loop starting at the
        vertex nearest the nozzle), then the fill in nearest-neighbour order. Flat
        fill turns 90° every layer; curved fill runs along the gap's contours.

        A balanced part (ADR-0030) is laid out by itself, at the place where it was
        balanced, and its lines are moved to where it is now. So they are the same
        lines wherever it lies and whatever lies beside it.
    """
    _check_layer_heights(settings)
    bodies = printable_bodies(plate)
    if not bodies:
        raise SliceError("there is nothing to print: add a part to the plate")
    bodies, skipped = _leave_out_off_bed(bodies, bed_mm)
    _check_on_plate(bodies, bed_mm)
    anchored = _anchored_parts(plate, bodies)
    flat_bodies = [b for b in bodies if not any(b is part for part, _anchors in anchored)]
    moves = {b.id: move for b in bodies if (move := _balance_move(b)) is not None}
    balanced = [b for b in flat_bodies if b.id in moves]
    flat_bodies = [b for b in flat_bodies if b.id not in moves]
    jobs: list[_Job] = []
    series: list[tuple[list[_Job], list[bool]]] = []
    groups: list[tuple[str, Solid, list[_Job]]] = []  # what is laid out separately
    own_series: list[list[_Job]] = []  # the same, with a zone's flat pieces
    volume = 0.0
    stop = _stopper(cancel)
    flat_solid: Solid | None = None
    if flat_bodies:
        flat_solid = _solid(flat_bodies)
        _lo, hi = flat_solid.bounds()
        flat_field = field or PlanarField(
            settings.layer_height_mm, settings.initial_layer_height_mm
        )
        flat_jobs = [_Job(flat_solid, layer) for layer in flat_field.layers(float(hi[2]))]
        jobs.extend(flat_jobs)
        series.append((flat_jobs, [True] * len(flat_jobs)))
        named = flat_bodies[0].name if len(flat_bodies) == 1 else "another part"
        groups.append((named, flat_solid, flat_jobs))
        own_series.append(flat_jobs)
        volume += flat_solid.volume
    placed: list[Solid] = [flat_solid] if flat_solid is not None else []
    for part in balanced:
        stop()
        solid = _own_place(part, placed, "a balanced part has to be on its own")
        placed.append(solid)
        volume += solid.volume
        home = _solid([_at_home(part)])
        flat_field = field or PlanarField(
            settings.layer_height_mm, settings.initial_layer_height_mm
        )
        own_jobs = [_Job(home, layer) for layer in flat_field.layers(float(home.bounds()[1][2]))]
        _mark_balanced(own_jobs, part, moves)
        jobs.extend(own_jobs)
        series.append((own_jobs, [True] * len(own_jobs)))
        groups.append((part.name, solid, own_jobs))
        own_series.append(own_jobs)
    stacked: list[tuple[Solid, _PartStack, list[_Job]]] = []  # for supports (ADR-0019)
    for part, anchor_bodies in anchored:
        stop()
        bent = _own_place(
            part,
            placed,
            "overlapping parts with anchors can't be sliced yet (merge them into one part)",
        )
        placed.append(bent)
        lying = bent  # where it is printed; below, a balanced part is seen at home
        if part.id in moves:
            home_part = _at_home(part)
            anchor_bodies = [
                home_part if b is part else _seen_from_home(b, moves[part.id])
                for b in anchor_bodies
            ]
            part, bent = home_part, _solid([home_part])
        stack = _part_stack(part, anchor_bodies, bent, settings, slope_limit_deg)
        main, pieces = _stack_jobs(bent, stack, settings)
        _mark_balanced(main + pieces, part, moves)
        stacked.append((bent, stack, main))
        jobs.extend(main + pieces)
        series.append((main, [True] * len(main)))
        groups.append((part.name, lying, main))
        own_series.append(main + pieces)
        if pieces:
            # Flat pieces beside a zone: their neighbours past the zone's range are
            # the part's own layers there (classification context, not reprinted).
            bottom, top = stack.zone_range
            below = [j for j in main if j.layer.top_z <= bottom + 1e-9]
            above = [j for j in main if j.layer.top_z - j.layer.thickness >= top - 1e-9]
            context = below + pieces + above
            series.append(
                (context, [False] * len(below) + [True] * len(pieces) + [False] * len(above))
            )
        volume += bent.volume
    for job, source in _sources(jobs):
        stop()
        job.outline = _cut(_Job(source, job.layer), settings)
    modifiers = _modifier_bodies(plate)
    if modifiers:
        stop()
        _cut_modifiers(jobs, modifiers, settings)
    support_blocked = 0.0
    support_skipped = False
    if settings.support_enabled:
        for members, own in series:
            # Flat series keep the 2D planners (ADR-0015, ADR-0017). Anchored
            # parts are handled below, cut by their own layer field (ADR-0019);
            # context series around their blends are covered there too.
            if not all(own) or any(job.layer.surface is not None for job in members):
                continue
            stop()
            if settings.support_pattern == "fin":
                # Fins are 3D bodies on every series (ADR-0018 on the ADR-0019 path).
                blocked, done, _body = _plan_field_supports(
                    members[0].solid, None, members, settings, stop
                )
                support_blocked += blocked
                support_skipped = support_skipped or not done
            else:
                support_blocked += _plan_supports(members, settings)
        columns: dict[int, Solid] = {}
        for part_solid, stack, main in stacked:
            stop()
            blocked, done, columns[id(main)] = _plan_field_supports(
                part_solid, stack, main, settings, stop
            )
            support_blocked += blocked
            support_skipped = support_skipped or not done
        stop()
        _check_supports_apart(groups, columns)
    if settings.bridge_method == "wave_overhangs":
        for members, own in series:
            if not all(own):
                continue  # context series around blend pieces: no second wave pass
            stop()
            _plan_waves(members, settings)
    if (
        settings.sparse_infill_density_pct < 100.0
        or modifiers
        or any(job.wave_floor is not None for job in jobs)
    ):
        for members, own in series:
            stop()
            _classify(members, own, settings)
    # Interleave the groups by height; the sort is stable, so ties keep their order.
    jobs.sort(key=_job_key)
    if settings.brim_type != "none" and jobs:
        _plan_brim(jobs, settings, bed_mm)
    builder = ToolpathBuilder()
    # Which separately planned part each job belongs to, for travels past the others.
    part_of = {id(job): k for k, own in enumerate(own_series) for job in own}
    ends: list[int] = []
    # Jobs at the same height share a label: the label is a print layer, and the
    # post-processor treats it as one (first-layer temperatures and acceleration,
    # bed levelling box, fan, minimum layer time). Review finding 1: with a label
    # per job, a second part's first layer counted as layer 2. Equal keys sit next
    # to each other after the sort.
    label, previous = -1, None
    for job in jobs:
        stop()
        key = _job_key(job)
        if key != previous:
            label, previous = label + 1, key
        _plan_job(builder, job, settings, label=float(label))
        ends.append(builder.rows)
    toolpath = clear_other_parts(
        builder.build(),
        ends,
        [part_of[id(job)] for job in jobs],
        hop_mm=settings.z_hop_mm,
        slope_limit_deg=slope_limit_deg,
    )
    fallback = sum(job.wave_fallback.area for job in jobs if job.wave_fallback is not None)
    return SliceResult(
        toolpath,
        label + 1,
        volume,
        fallback,
        support_blocked,
        support_skipped,
        skipped_parts=skipped,
        lost_balance=tuple(b.name for b in bodies if b.balance is not None and b.id not in moves),
    )


def _balance_move(body: Body) -> BedMove | None:
    """From where a balanced part was balanced to where it is; None if it isn't balanced.

    Also None if it was tilted, scaled or lifted since: its old lines don't fit any more.
    """
    if body.balance is None:
        return None
    return BedMove.between(body.balance.home, body.transform)


def _at_home(body: Body) -> Body:
    """A balanced part where it was balanced; any other part as it is."""
    return body if body.balance is None else body.with_transform(body.balance.home)


def _seen_from_home(body: Body, move: BedMove | None) -> Body:
    """Another body as it lies beside a balanced part, once that part is at home."""
    return body if move is None else body.with_transform(move.undo_placement(body.transform))


def _own_place(part: Body, placed: list[Solid], why: str) -> Solid:
    """A part's solid as it lies on the bed, after checking that it overlaps no other."""
    solid = _solid([part])
    if any(other.intersection(solid).volume > 1e-6 for other in placed):
        raise SliceError(f"{part.name} overlaps another part; {why}")
    return solid


def _mark_balanced(jobs: list[_Job], part: Body, moves: Mapping[str, BedMove]) -> None:
    """Tell the layers of a balanced part where to go and how wide their infill is."""
    if part.balance is not None and part.id in moves:
        for job in jobs:
            job.move, job.widths = moves[part.id], part.balance.widths


def _check_supports_apart(
    groups: list[tuple[str, Solid, list[_Job]]], columns: Mapping[int, Solid]
) -> None:
    """Refuse a plate where supports would be printed into a part or into other supports.

    Args:
        groups: Name, solid where it is printed, and layers of everything that was laid
            out separately.
        columns: The support body of a group cut by curved layers, by ``id`` of its layers.

    Raises:
        SliceError: Naming the two parts.
    """
    if len(groups) < 2:
        return
    supported = []
    for name, solid, jobs in groups:
        if id(jobs) in columns:
            body = columns[id(jobs)].moved(jobs[0].move if jobs else None)
            supported.append(SupportedParts(name, solid, body))
        else:
            layers = [
                (job.layer.section_z, job.support.area.moved(job.move))
                for job in jobs
                if job.support is not None
            ]
            supported.append(SupportedParts(name, solid, layers=tuple(layers)))
    clash = first_clash(supported)
    if clash is not None:
        first, second = sorted(clash, key=lambda name: name == "another part")
        raise SliceError(
            f"{first} and {second} are too close together: the supports of one would run into "
            "the other. Move them apart, or turn supports off."
        )


TRAVEL_SAMPLE_MM: Final = 1.0
"""A lifted travel checks the layer's height this often along its path, mm."""
SHORT_TRAVEL_MAX_RISE_MM: Final = 0.2
"""A short travel (under ``retraction_min_travel_mm``) changing height by at most this
goes straight; on a curved layer that's up to an 11° slope over 1 mm, the steepest a
layer may be."""
HOP_BUMP_MM: Final = 0.05
"""A hop inside the infill goes straight if the layer rises at most this far above it, mm."""
LABEL_KEY_DECIMALS: Final = 6
"""Job heights are compared to this many decimals (nm) when sharing a layer label."""


def _job_key(job: _Job) -> tuple[float, float]:
    """A job's place in print order: its layer's bottom, then top, mm (rounded).

    Jobs with equal keys (the first layers of every part, flat layers at the same
    height in different groups) print as one layer and share a label.
    """
    bottom = job.layer.top_z - job.layer.thickness
    return (round(bottom, LABEL_KEY_DECIMALS), round(job.layer.top_z, LABEL_KEY_DECIMALS))


@dataclass(eq=False)
class _Job:
    """One layer of one group of parts, as the planner works through it (S19).

    Attributes:
        solid: What the layer is cut from.
        layer: The layer.
        outline: The cut, filled in before planning.
        shells: (solid, top surface, bottom surface) areas from ``_classify``, or
            None when everything is solid (100 % infill).
        modifiers: (area, density percent, pattern, wall count or None) of each
            modifier volume cut at this layer (``_cut_modifiers``), first listed
            first.
        wave_lines: Wave rings to print at this layer (ADR-0014).
        wave_reserved: Area the rings replace; ordinary fills skip it.
        wave_floor: Area forced solid for the floor layers above a wave band.
        wave_fallback: Overhang area the waves could not cover here.
        move: For a balanced part (ADR-0030): from where the layer is planned to where
            it is printed. Everything above is in the coordinates it is planned in.
        widths: For a balanced part: how wide the sparse infill is, in the same.
    """

    solid: Solid
    layer: Layer
    outline: Region | None = None
    shells: tuple[Region, Region, Region, Region] | None = None
    modifiers: list[tuple[Region, float, str, int | None]] = dataclasses.field(default_factory=list)
    wave_lines: list[waves.WaveLine] = dataclasses.field(default_factory=list)
    wave_reserved: Region | None = None
    wave_floor: Region | None = None
    wave_fallback: Region | None = None
    support: SupportLayer | None = None
    brim: list[waves.WaveLine] = dataclasses.field(default_factory=list)
    move: BedMove | None = None
    widths: WidthField | None = None


def _modifier_bodies(plate: Plate) -> list[Body]:
    """Visible closed bodies with the Modifier role, in plate order (S19)."""
    return [
        b
        for b in plate.bodies
        if b.visible and b.role is Role.MODIFIER and b.kind is BodyKind.SOLID
    ]


def _cut_modifiers(jobs: list[_Job], modifiers: list[Body], settings: SliceSettings) -> None:
    """Cut every modifier at every layer, inside the solid that layer is cut from.

    Context:
        S19 (owner, 2026-12-06): a modifier volume changes the sparse infill
        density and pattern inside it; its own None fields keep the plate's
        settings. It is first intersected with each solid the layers are cut from
        (once per pair), so a curved layer's surface, which only exists over its
        part, is never asked for heights outside it.

    Raises:
        SliceError: If a modifier isn't a closed solid.
    """
    solids: dict[int, list[Solid]] = {}  # by move: a balanced part is planned elsewhere
    clipped: dict[tuple[int, int], Solid] = {}
    for job in jobs:
        if id(job.move) not in solids:
            solids[id(job.move)] = [_solid([_seen_from_home(b, job.move)]) for b in modifiers]
        for k, (body, volume) in enumerate(zip(modifiers, solids[id(job.move)], strict=True)):
            key = (id(job.solid), k)
            if key not in clipped:
                clipped[key] = job.solid.intersection(volume)
            inside = clipped[key]
            if inside.is_empty:
                continue
            area = _cut(_Job(inside, job.layer), settings)
            if area.is_empty:
                continue
            density = (
                settings.sparse_infill_density_pct
                if body.infill_density_pct is None
                else body.infill_density_pct
            )
            pattern = body.infill_pattern or settings.sparse_infill_pattern
            job.modifiers.append((area, density, pattern, body.wall_loops))


def _sources(jobs: list[_Job]) -> Iterator[tuple[_Job, Solid]]:
    """Each job with the solid to cut its outline from: its own, or a slab of it.

    Context:
        A curved cut shifts every vertex of the solid (``section_along``), but only the
        triangles near the layer matter. On a tall part through several anchors, almost
        all of that work was for other layers (2026-12-26).

    Algorithm:
        Up to ``SLAB_LAYERS`` curved layers in a row share the slab between the lowest
        and highest point of their middle surfaces, plus ``SLAB_MARGIN_MM``. The margin
        is more than a refined triangle's height, so the triangles the layers cut are
        whole and the outlines come out the same. Small solids aren't worth it.
    """
    for (solid_id, curved), group in itertools.groupby(
        jobs, key=lambda job: (id(job.solid), job.layer.surface is not None)
    ):
        del solid_id
        members = list(group)
        if not curved or members[0].solid.triangle_count < SLAB_MIN_TRIANGLES:
            yield from ((job, job.solid) for job in members)
            continue
        for few in itertools.batched(members, SLAB_LAYERS, strict=False):
            ranges = [job.layer.surface.mid_range() for job in few if job.layer.surface]
            slab = few[0].solid.trimmed(
                min(low for low, _high in ranges) - SLAB_MARGIN_MM,
                max(high for _low, high in ranges) + SLAB_MARGIN_MM,
            )
            yield from ((job, slab) for job in few)


def _cut(job: _Job, settings: SliceSettings) -> Region:
    """The layer's outline: a flat section at mid-layer, or along the middle surface."""
    layer = job.layer
    if layer.surface is None:
        return job.solid.section(layer.section_z).simplify(settings.resolution_mm)
    try:
        cut = job.solid.section_along(layer.surface.mid)
    except GeometryError as exc:
        raise SliceError(f"layer {layer.index}: {exc}") from exc
    return cut.simplify(settings.resolution_mm)


def _classify(members: list[_Job], own: list[bool], settings: SliceSettings) -> None:
    """Shell areas for each job of a series (bottom to top) (S19, PLAN S19, ADR-0012).

    A layer's area is sparse only where every one of its top shell layers above and
    ``bottom_shell_layers`` below also covers it, in this series' order (the part's
    own layers, so shells follow curved layers). The top shell count is
    ``top_shell_layers``, raised until those layers are at least
    ``top_shell_thickness_mm`` thick (thin blend layers). Area the next layer up
    doesn't cover is top surface; area the next one down doesn't cover is bottom
    surface (all of the first layer). Solid area over the layer below's sparse area
    is internal bridge. Only jobs marked ``own`` are set; the others are neighbours
    for context.
    """
    outlines = [job.outline if job.outline is not None else Region.empty() for job in members]
    count = len(outlines)
    sparse: list[Region] = []
    for i in range(count):
        here = outlines[i]
        covered = here
        for j in range(1, _top_shell_count(members, i, settings) + 1):
            covered = _and(covered, outlines[i + j] if i + j < count else Region.empty())
        for j in range(1, settings.bottom_shell_layers + 1):
            covered = _and(covered, outlines[i - j] if i - j >= 0 else Region.empty())
        floor = members[i].wave_floor
        sparse.append(_minus(covered, floor) if floor is not None else covered)
    for i, job in enumerate(members):
        if not own[i]:
            continue
        here = outlines[i]
        solid = _minus(here, sparse[i])
        top = _minus(here, outlines[i + 1]) if i + 1 < count else here
        bottom = _minus(here, outlines[i - 1]) if i > 0 else here
        bridge = _and(solid, sparse[i - 1]) if i > 0 else Region.empty()
        job.shells = (solid, top, bottom, bridge)


SHELL_ROUNDING_MM: Final = 1e-3
"""A top shell this much too thin is thick enough. Solids keep their corners in single
precision, so a part 34.6 mm high can end at 34.599998 and five layers of 0.2 mm add up to
0.99999996: without this, such a part got a sixth solid layer (2026-12-30, test B1)."""


def _top_shell_count(members: list[_Job], i: int, settings: SliceSettings) -> int:
    """How many layers above layer ``i`` form its top shell (C of ADR-0012).

    ``top_shell_layers``, plus more while those layers together are thinner than
    ``top_shell_thickness_mm`` (each counted at its largest gap, and up to
    ``SHELL_ROUNDING_MM`` forgiven), up to the series' end. Zero top shell layers means
    no top shell, whatever the thickness (as in Bambu Studio).
    """
    count = settings.top_shell_layers
    if count == 0 or settings.top_shell_thickness_mm <= 0.0:
        return count

    def thickness(n: int) -> float:
        return sum(m.layer.thickness for m in members[i + 1 : i + 1 + n])

    enough = settings.top_shell_thickness_mm - SHELL_ROUNDING_MM
    while thickness(count) < enough and i + count < len(members):
        count += 1
    return count


XY_HELD_MM: Final = 0.5
"""Grid/tree support is taken to hold the overhang this far around its top, mm
(the support XY gap and a bead, so no ring sliver is left along a support's edge)."""


def _plan_waves(members: list[_Job], settings: SliceSettings) -> None:
    """Assign wave bands, reserved layers and floor layers to one series (ADR-0014).

    Context:
        Called once per series when ``bridge_method`` is ``wave_overhangs``, after
        every outline is cut. A layer that overhangs the one below beyond the 45°
        reach gets a wave band: rings grown from the supported edge, printed
        ``ceil(bead height / layer height)`` layers higher, with the layers in
        between reserved (no ordinary fill) and the next layers forced solid.

    Args:
        members: The series' jobs, bottom to top.
        settings: Planner settings (layer height, bridge method).

    Algorithm:
        For each layer i with an overhang, find the first layer j whose top is at
        least ``support_top + bead height``. Generate the rings on layer i, put
        them on j, reserve the overhang on i..j and mark the floor on j+1... A
        region the fronts cannot cover is recorded as fallback (bridging now,
        supports later).

    Invariants:
        A band is only ever put on a job that exists; reserved area is a union, so
        overlapping overhangs do not double-count.
    """
    # ADR-0014 decision 1: v1 is flat layers only. A series that reaches a curved
    # layer is left alone; the sloped spike comes later.
    if any(job.layer.surface is not None for job in members):
        return
    count = len(members)
    outlines = [job.outline if job.outline is not None else Region.empty() for job in members]
    for i in range(1, count):
        below = outlines[i - 1]
        if below.is_empty:
            continue
        reach = members[i - 1].layer.thickness
        overhang = waves.detect_overhang(outlines[i], below, reach)
        if overhang.area < waves.MIN_OVERHANG_MM2:
            continue
        support_top = members[i - 1].layer.top_z
        band_top = support_top + waves.BEAD_HEIGHT_MM
        j = next((k for k in range(i, count) if members[k].layer.top_z >= band_top - 1e-9), None)
        if j is None:
            log.warning("layer %d: wave overhang has no layer above it for the band", i)
            members[i].wave_fallback = _add(members[i].wave_fallback, overhang)
            continue
        seed = below
        held = Region.empty()
        gap = support_gap_layers(settings.support_z_gap_mm, [settings.layer_height_mm])
        for k in range(max(i - 1 - gap, 0), i):
            support = members[k].support
            if support is not None:
                held = _add(held, support.area)
        if not held.is_empty:
            if settings.support_pattern == "fin":
                # ADR-0018: fin tops are supported ground, so the rings grow from
                # every fin as well as from the part's edge.
                seed = _add(seed, held)
            else:
                # Grid and tree supports hold the area above them; waves only
                # bridge what they don't (owner's wave_overhang_quality_issue,
                # 2026-12-12: rings were printed over the trees at wave speed).
                overhang = Region(overhang.cross_section - held.offset(XY_HELD_MM).cross_section)
                if overhang.area < waves.MIN_OVERHANG_MM2:
                    continue
        band = waves.wave_band(overhang, seed, outlines[i])
        members[j].wave_lines.extend(band.lines)
        if not band.fallback.is_empty:
            members[j].wave_fallback = _add(members[j].wave_fallback, band.fallback)
        for k in range(i, j + 1):
            members[k].wave_reserved = _add(members[k].wave_reserved, overhang)
        for k in range(j + 1, min(count, j + 1 + waves.FLOOR_LAYERS)):
            members[k].wave_floor = _add(members[k].wave_floor, overhang)


def _plan_supports(members: list[_Job], settings: SliceSettings) -> float:
    """Assign bed-only grid supports to one flat series (ADR-0015).

    Args:
        members: The series' jobs, bottom to top.
        settings: Planner settings (threshold angle, gap, interface, density).

    Returns:
        Overhang area whose projection hits the part below, mm2 (no support in
        v1; the caller reports it).

    Context:
        Flat series only, like wave overhangs. Each job gets its ``support`` layer
        or None; the interface is a stub in the same PLA (Q-10 tracks its tuning).
    """
    if any(job.layer.surface is not None for job in members):
        return 0.0
    outlines = [job.outline if job.outline is not None else Region.empty() for job in members]
    thicknesses = [job.layer.thickness for job in members]
    if settings.support_pattern == "tree":
        plan = plan_tree_supports(
            outlines,
            thicknesses,
            threshold_angle_deg=settings.support_threshold_angle_deg,
            z_gap_mm=settings.support_z_gap_mm,
            xy_distance_mm=settings.support_xy_distance_mm,
            interface_layers=settings.support_interface_layers,
            branch_radius_mm=settings.tree_branch_radius_mm,
            max_radius_mm=settings.tree_branch_max_radius_mm,
            merge_mm=settings.tree_merge_distance_mm,
            slope_deg=settings.tree_branch_angle_deg,
            seed_spacing_mm=settings.tree_seed_spacing_mm,
            wall_offset_mm=settings.support_wall_offset_mm,
            wall_loops=settings.support_wall_loops,
        )
    else:
        plan = plan_supports(
            outlines,
            thicknesses,
            threshold_angle_deg=settings.support_threshold_angle_deg,
            z_gap_mm=settings.support_z_gap_mm,
            xy_distance_mm=settings.support_xy_distance_mm,
            interface_layers=settings.support_interface_layers,
            wall_offset_mm=settings.support_wall_offset_mm,
            wall_loops=settings.support_wall_loops,
        )
    for job, layer in zip(members, plan.layers, strict=True):
        job.support = layer
    return plan.blocked_mm2


def _plan_brim(
    jobs: list[_Job], settings: SliceSettings, bed_mm: tuple[float, float, float] | None
) -> None:
    """Put a brim on the first print layer, around every part (owner, 2026-12-12).

    Context:
        A general brim after OrcaSlicer (``slicing.brim``). It goes around the
        first-layer parts and never crosses first-layer material: parts and
        supports (fin feet included), each grown by the brim-object gap. It prints
        first, on the first job in print order.
    """
    first_key = _job_key(jobs[0])
    first = [job for job in jobs if _job_key(job) == first_key]
    parts = Region.empty()
    material = Region.empty()
    for job in first:
        if job.outline is not None and not job.outline.is_empty:
            outline = job.outline.moved(job.move)
            parts = _add(parts, outline)
            material = _add(material, outline)
        if job.support is not None:
            material = _add(material, job.support.area.moved(job.move))
    if parts.is_empty:
        return
    bed = None
    if bed_mm is not None:
        margin = BRIM_BED_MARGIN_MM
        bed = Region.from_polygons(
            [
                np.array(
                    [
                        [margin, margin],
                        [bed_mm[0] - margin, margin],
                        [bed_mm[0] - margin, bed_mm[1] - margin],
                        [margin, bed_mm[1] - margin],
                    ]
                )
            ]
        )
    lines = brim_lines(
        parts,
        material.offset(settings.brim_object_gap_mm),
        width_mm=settings.brim_width_mm,
        gap_mm=settings.brim_object_gap_mm,
        line_mm=settings.initial_layer_line_width_mm,
        ears=settings.brim_type == "ears",
        bed=bed,
    )
    move = jobs[0].move
    if move is not None:
        lines = [dataclasses.replace(line, points=move.undo(line.points)) for line in lines]
    jobs[0].brim = lines


BRIM_BED_MARGIN_MM: Final = 0.5
"""The brim stays this far inside the bed's edges, mm."""


def _plan_field_supports(
    part: Solid,
    stack: _PartStack | None,
    main: list[_Job],
    settings: SliceSettings,
    stop: Callable[[], None] | None = None,
) -> tuple[float, bool, Solid]:
    """Supports for an anchored part, cut with the part's own layers (ADR-0019).

    Args:
        part: The whole part, machine coordinates.
        stack: Its laid-out stack (the zone range and the solid curved layers
            are cut from), or None for a flat series (fins on flat parts).
        main: The part's own layers, bottom to top, with outlines already cut.
        settings: Planner settings.
        stop: Called before every layer's cut; raises when slicing was stopped.

    Returns:
        (support footprint dropped because it would stand on the part, mm2;
        False when supports could not be built for this part, so the UI warns;
        the body the supports were cut from, empty if there are none).

    Context:
        "The layer field everywhere" (owner, 2026-12-12). The support solid is
        cut exactly as the part is: from the zone-trimmed, refined solid inside
        the stack's curved range and from the whole solid outside it, along each
        layer's own surface. The spike showed the support then stops the gap's
        layers below the part in every column.

        v1 limits, each reported through the second return value and the log:
        tree supports on anchored parts are not built yet; overhangs on the flat
        pieces beside a blend get none; a support outside the field's domain
        (``section_along`` refuses it) skips the part's supports. The wall sits
        inside the support footprint (wall offset 0), because the field is only
        defined over the part's shadow.
    """
    fins = settings.support_pattern == "fin"
    if settings.support_pattern not in ("grid", "fin"):
        if len(overhang_triangles(part, settings.support_threshold_angle_deg)):
            log.warning("tree supports on parts with anchors are not built yet (ADR-0019)")
            return 0.0, False, Solid.union([])
        return 0.0, True, Solid.union([])
    done = True
    if (
        stack is not None
        and stack.flat is not None
        and len(overhang_triangles(stack.flat, settings.support_threshold_angle_deg))
    ):
        log.warning("overhangs on flat pieces beside a blend get no support yet (ADR-0019)")
        done = False
    if fins:
        built = fin_support_solid(
            part,
            settings.support_threshold_angle_deg,
            spacing_mm=settings.fin_spacing_mm,
            width_mm=settings.fin_width_mm,
        )
    else:
        built = grid_support_solid(part, settings.support_threshold_angle_deg)
    if built.solid.is_empty:
        return built.blocked_mm2, done, built.solid
    zone = built.solid
    if stack is not None:
        bottom, top = stack.zone_range
        zone = built.solid.trimmed(bottom, top).refined(CURVED_REFINE_MM)
    cuts: list[Region] = []
    try:
        for job in main:
            if stop is not None:
                stop()
            inside = stack is not None and job.solid is stack.bent
            source = zone if inside else built.solid
            cuts.append(
                Region.empty() if source.is_empty else _cut(_Job(source, job.layer), settings)
            )
    except SliceError as exc:
        log.warning("supports for an anchored part skipped: %s", exc)
        return built.blocked_mm2, False, Solid.union([])
    outlines = [job.outline if job.outline is not None else Region.empty() for job in main]
    layers = layers_from_cuts(
        cuts,
        outlines,
        gap_layers=support_gap_layers(settings.support_z_gap_mm, [settings.layer_height_mm]),
        xy_distance_mm=settings.support_xy_distance_mm,
        # Fins touch the part directly and are their own walls: no dense
        # interface, printed as closed loops (hollow), ADR-0018.
        interface_layers=0 if fins else settings.support_interface_layers,
        wall_offset_mm=0.0,
        wall_loops=settings.support_wall_loops,
    )
    for job, layer in zip(main, layers, strict=True):
        job.support = dataclasses.replace(layer, hollow=True) if fins and layer else layer
    if fins and settings.fin_foot_mm > 0.0:
        _fin_feet(main, settings)
    return built.blocked_mm2, done, built.solid


def _fin_feet(main: list[_Job], settings: SliceSettings) -> None:
    """Widen each fin's bed layer into a solid foot (ADR-0018; Orca widens support bases).

    Thin fins tip or peel; OrcaSlicer expands the first support layer by 2 to 3 mm
    instead of putting a brim under support (docs/research/orca-brim.md). The foot
    stays clear of the part by the XY distance and prints solid (walls plus a
    dense fill), not hollow.
    """
    for job in main:
        if job.layer.index != 0 or job.support is None:
            continue
        part = job.outline if job.outline is not None else Region.empty()
        clear = part.offset(settings.support_xy_distance_mm) if not part.is_empty else part
        foot = Region(
            job.support.area.offset(settings.fin_foot_mm).cross_section - clear.cross_section
        )
        if not foot.is_empty:
            job.support = SupportLayer(foot, foot, foot, hollow=False)


def _and(a: Region, b: Region) -> Region:
    """Area in both."""
    return Region(a.cross_section ^ b.cross_section)


def _minus(a: Region, b: Region) -> Region:
    """Area in ``a`` but not ``b``."""
    return Region(a.cross_section - b.cross_section)


def _add(current: Region | None, more: Region) -> Region:
    """Union of ``current`` (maybe None) and ``more``."""
    if current is None:
        return more
    return Region(current.cross_section + more.cross_section)


def _solid(bodies: list[Body]) -> Solid:
    """The union of ``bodies`` above the plate.

    A part sunk partly below the plate is cut off at z = 0 and the rest prints, as
    in Bambu Studio and OrcaSlicer (owner, 2026-12-06). Raises a ``SliceError``
    naming a body that isn't a closed solid.
    """
    try:
        solid = Solid.from_bodies(bodies)
    except ValueError as exc:
        raise SliceError(str(exc)) from exc
    if not solid.is_empty and float(solid.bounds()[0][2]) < 0.0:
        solid = solid.trimmed(z_lo=0.0)
    return solid


def _anchored_parts(plate: Plate, parts: list[Body]) -> list[tuple[Body, list[Body]]]:
    """Each part that blends, with the bodies carrying its anchors.

    A part's anchors are its own anchor faces (the part itself) and every free
    anchor surface (``Role.ANCHOR``) passing through it (S16). A free anchor through
    several parts shapes each of them. Free anchors outside every part are ignored,
    as the info card warns (owner, 2026-12-05).
    """
    free = [b for b in plate.bodies if b.visible and b.role is Role.ANCHOR]
    touched = {surface.id: set(anchor_coverage(surface, parts).part_ids) for surface in free}
    result: list[tuple[Body, list[Body]]] = []
    for part in parts:
        anchors = [part] if part.has_anchors else []
        anchors += [surface for surface in free if part.id in touched[surface.id]]
        if anchors:
            result.append((part, anchors))
    return result


@dataclass(frozen=True, slots=True, eq=False)
class _PartStack:
    """A part's laid-out stack and the solids its layers are cut from.

    Attributes:
        field: The part's layers.
        bent: The pieces its anchors pass through, over the stack's height range
            (refined when an anchor is curved): curved layers and flat runs between
            zones are cut from it.
        flat: The pieces no anchor passes through over that range, which keep
            ordinary flat layers (ADR-0010 §8), or None.
        zone_range: The stack's curved height range, (bottom, top), mm.
    """

    field: StackedField
    bent: Solid
    flat: Solid | None
    zone_range: tuple[float, float]


def _part_stack(
    part: Body,
    anchor_bodies: list[Body],
    solid: Solid,
    settings: SliceSettings,
    slope_limit_deg: float | None,
) -> _PartStack:
    """Lay out a part's layers through all its anchors (ADR-0010 §2, §4, §8; ADR-0011).

    Raises:
        SliceError: If an anchor (or its extension) is too steep or folds, a zone
            can't fit (too close to the bed, to the top or to the next anchor), or
            two anchors cross.

    Algorithm:
        The layer surfaces must exist over every column where the part exists in
        the stack's height range, so each anchor is extended across that shadow
        (ADR-0011). But the range depends on the sizing, which depends on the
        anchors' heights over the shadow. So: start with the shadow around the
        anchors' own heights, extend, sort the anchors bottom-up, build the stack
        (``slicing.stack.build_stack``), and if its zones reach further, take the
        shadow over the new range and do it again, unless it didn't change (upright
        walls). The shadow only grows, so this settles in a round or two. Then the
        part is split into pieces over the range; pieces no anchor passes through
        stay flat.
    """
    bases: list[tuple[Body, AnchorSurface, Region]] = []
    for body in anchor_bodies:
        if steep_anchor_mask(body, slope_limit_deg).any():
            limit = (
                "90 deg (it folds back)" if slope_limit_deg is None else f"{slope_limit_deg:g} deg"
            )
            raise SliceError(
                f"the anchor {_anchor_name(part, body)} is steeper than {limit} in places "
                "(shown in salmon); the toolhead can't follow it"
            )
        try:
            bases.append((body, AnchorSurface.from_body(body), anchor_outline(body)))
        except ValueError as exc:
            raise SliceError(f"{part.name}: {exc}") from exc
    part_top = float(solid.bounds()[1][2])
    lows = [base.z_range()[0] for _b, base, _o in bases]
    highs = [base.z_range()[1] for _b, base, _o in bases]
    lo_cut = min(lows) - BELOW_ANCHOR_MM
    hi_cut = min(max(highs) + BELOW_ANCHOR_MM, part_top)
    try:
        shadow: Region | None = None
        for _ in range(MAX_SIZING_ROUNDS):
            before = shadow
            shadow = solid.trimmed(lo_cut, hi_cut).footprint()
            if before is not None and shadow.same_outline(before):
                break  # the stack was sized over this very shadow
            extended = [
                (body, extend_anchor(base, outline, shadow, slope_limit_deg=slope_limit_deg))
                for body, base, outline in bases
            ]
            anchors = [
                StackAnchor(
                    ext.surface,
                    body.anchor_mode,
                    _anchor_name(part, body),
                    body.anchor_before_mode,
                )
                for body, ext in extended
            ]
            middle = [sum(anchor_range(a.surface, shadow)) / 2.0 for a in anchors]
            anchors = [a for _m, a in sorted(zip(middle, anchors, strict=True), key=lambda t: t[0])]
            field = build_stack(
                anchors,
                shadow,
                part_top,
                layer_height=settings.layer_height_mm,
                min_layer=settings.min_layer_mm,
                first_layer=settings.initial_layer_height_mm,
                min_height=settings.min_blend_height_mm,
            )
            zone_range = field.zone_range
            if zone_range is None:
                raise BlendError("no blend zone could be laid out")
            if zone_range[0] >= lo_cut - 1e-9 and zone_range[1] <= hi_cut + 1e-9:
                break
            lo_cut, hi_cut = min(lo_cut, zone_range[0]), max(hi_cut, zone_range[1])
        else:
            # Review finding 7: carrying on would size the extension over the
            # wrong footprint and fail later with a confusing message.
            raise BlendError(
                f"the blend zone's size did not settle after {MAX_SIZING_ROUNDS} rounds"
            )
    except (BlendError, ValueError) as exc:
        raise SliceError(f"{part.name}: {exc}") from exc
    if zone_range is None:  # checked in the loop; this narrows the type
        raise SliceError(f"{part.name}: no blend zone could be laid out")
    for body, ext in extended:
        _check_extension(ext, _anchor_name(part, body), slope_limit_deg)
    bent, flat = _split_pieces(solid.trimmed(*zone_range), [o for _b, _s, o in bases])
    if any(not is_single_plane(a.surface) for a in anchors):
        bent = bent.refined(CURVED_REFINE_MM)
    return _PartStack(field, bent, flat, zone_range)


def _anchor_name(part: Body, anchor_body: Body) -> str:
    """How messages name an anchor: the part's own faces, or the surface's name."""
    return f"faces of {part.name}" if anchor_body is part else f"{anchor_body.name} in {part.name}"


def _split_pieces(zone: Solid, outlines: list[Region]) -> tuple[Solid, Solid | None]:
    """(pieces some anchor passes through, the other pieces or None) (ADR-0010 §8).

    A piece counts as passed through when its shadow overlaps an anchor's own
    outline (not its extension). A single piece is always bent.
    """
    pieces = zone.pieces()
    if len(pieces) <= 1:
        return zone, None
    touched: list[Solid] = []
    untouched: list[Solid] = []
    for piece in pieces:
        shadow = piece.footprint()
        overlap = max(
            Region(shadow.cross_section ^ outline.cross_section).area for outline in outlines
        )
        (touched if overlap > ANCHOR_OVERLAP_MM2 else untouched).append(piece)
    if not touched:
        return zone, None
    return Solid.union(touched), (Solid.union(untouched) if untouched else None)


def _check_extension(extension: Extension, anchor_name: str, slope_limit_deg: float | None) -> None:
    """Refuse an anchor extension steeper than the toolhead allows (ADR-0011)."""
    limit = 90.0 if slope_limit_deg is None else slope_limit_deg
    if extension.max_slope_deg > limit:
        raise SliceError(
            f"beside the anchor ({anchor_name}), the layers would have to slope "
            f"{extension.max_slope_deg:.1f} deg to reach the rest of the part, steeper than "
            f"{limit:g} deg; try a flatter anchor, or one that covers more of the part"
        )


def _stack_jobs(
    solid: Solid, stack: _PartStack, settings: SliceSettings
) -> tuple[list[_Job], list[_Job]]:
    """Each layer of a stacked part with the solid to cut it from.

    Layers below and above the stack's curved range are cut from the whole part.
    Inside it, the stack's layers (curved, and flat runs between zones) are cut from
    the bent pieces, and the other pieces get ordinary flat layers of height h over
    the range (ADR-0010 §8).

    Returns:
        (the part's own layers bottom to top, the flat pieces' layers).
    """
    bottom, top = stack.zone_range
    jobs: list[_Job] = []
    pieces: list[_Job] = []
    for layer in stack.field.layers(top):
        inside = layer.top_z > bottom + 1e-9 and layer.top_z - layer.thickness < top - 1e-9
        jobs.append(_Job(stack.bent if inside or not layer.planar else solid, layer))
    if stack.flat is not None:
        flat_top = min(top, float(stack.flat.bounds()[1][2]))
        if flat_top > bottom + 1e-9:
            count = math.ceil((flat_top - bottom) / settings.layer_height_mm - 1e-9)
            thickness = (flat_top - bottom) / count
            for j in range(1, count + 1):
                z = flat_top if j == count else bottom + j * thickness
                pieces.append(_Job(stack.flat, Layer(j, z, thickness)))
    return jobs, pieces


def _plan_job(
    builder: ToolpathBuilder, job: _Job, settings: SliceSettings, *, label: float
) -> None:
    """Plan one cut layer's paths (see ``slice_plate``)."""
    with builder.moved(job.move):
        _plan_job_at_home(builder, job, settings, label)


def _plan_job_at_home(
    builder: ToolpathBuilder, job: _Job, settings: SliceSettings, label: float
) -> None:
    """``_plan_job`` in the coordinates the layer is planned in."""
    layer = job.layer
    outline = job.outline if job.outline is not None else Region.empty()
    first = layer.index == 0
    width = settings.initial_layer_line_width_mm if first else settings.line_width_mm
    parity = FILL_ANGLE_RAD if layer.index % 2 == 0 else -FILL_ANGLE_RAD
    lift: Lift
    # Sparse infill turns by layer index itself (rectilinear), so it gets a base
    # direction that doesn't alternate; solid lines get the alternating one.
    # Sparse infill keeps one direction on every layer, flat or curved, so its lines
    # stack on the lines below (grid and rectilinear infill rely on that). Following
    # the contours, as solid lines do (ADR-0012), turned it mid-print where a blend
    # began (owner's infill_direction_bug, 2026-12-06).
    sparse_angle = FILL_ANGLE_RAD
    if layer.surface is None:
        lift, angle = FlatLift(layer.top_z, layer.thickness), parity
    else:
        lift = _CheckedLift(
            CurvedLift(layer.surface, settings.chord_length_mm),
            settings.min_layer_mm,
            settings.layer_height_mm,
        )
        angle = _contour_angle(
            layer.surface, outline, parity, up_slope=settings.skin_direction == "gradient"
        )
        if settings.skin_direction == "alternate" and layer.index % 2:
            # ADR-0012: odd curved layers cross the contours, so layers cross.
            angle += math.pi / 2.0
    if job.brim:
        _emit_brim(builder, job.brim, lift, settings, label, _height_function(layer), width)
    _plan_layer(
        builder,
        outline,
        settings,
        lift=lift,
        height=layer.thickness,
        width=width,
        angle=angle,
        label=label,
        first=first,
        shells=job.shells,
        index=layer.index,
        z_of=_height_function(layer),
        modifiers=job.modifiers,
        sparse_angle=sparse_angle,
        wave_lines=job.wave_lines,
        wave_reserved=job.wave_reserved,
        support=job.support,
        widths=job.widths,
    )


def _height_function(layer: Layer) -> Callable[[NDArray[np.float64]], NDArray[np.float64]]:
    """The layer's top height at points (n, 2): ``_FlatHeight``, or its curved surface."""
    return _FlatHeight(layer.top_z) if layer.surface is None else layer.surface.z


@dataclass(frozen=True, slots=True)
class _FlatHeight:
    """The height function of a flat layer; ``z`` lets infill take the exact, faster way."""

    z: float

    def __call__(self, xy: NDArray[np.float64]) -> NDArray[np.float64]:
        """``z`` at each of the points (n, 2)."""
        return np.full(len(xy), self.z)


@dataclass(frozen=True, slots=True)
class _CheckedLift:
    """``lift`` that also asserts the blend invariant t_min <= gap <= h (ADR-0010 §2).

    A violation is a bug in sizing, not a user error; it is reported rather than
    printed.
    """

    lift: CurvedLift
    t_min: float
    h: float

    def __call__(self, xy: NDArray[np.float64]) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
        """One polyline lifted and checked."""
        return self.many([xy])[0]

    def many(
        self, paths: Sequence[NDArray[np.float64]]
    ) -> list[tuple[NDArray[np.float64], NDArray[np.float64]]]:
        """Several polylines lifted and checked.

        Raises:
            SliceError: If a path leaves the surface or a gap is out of range.
        """
        try:
            lifted = self.lift.many(paths)
        except OffSurfaceError as exc:
            raise SliceError(str(exc)) from exc
        for _points, heights in lifted:
            if heights.min() < self.t_min - GAP_CHECK_MM or heights.max() > self.h + GAP_CHECK_MM:
                raise SliceError(
                    f"internal error: a blend layer is {heights.min():.3f} to "
                    f"{heights.max():.3f} mm thick, outside {self.t_min:.3f} to {self.h:.3f} mm"
                )
        return lifted


def _contour_angle(
    surface: LayerSurface, outline: Region, fallback: float, *, up_slope: bool = False
) -> float:
    """Direction for solid lines on a curved layer: along the gap's contours.

    Lines perpendicular to the mean gradient of the gap (sampled at the outline's
    vertices) keep a constant thickness and flow along their length (ADR-0010 §7).
    One angle per layer is exact for a planar anchor (the roof) and a fair fit for
    gentle curves. With ``up_slope`` the lines run along the gradient instead, so
    each one thins along its length (the comparison print). ``fallback`` is used
    when the gap doesn't change (a flat anchor).
    """
    polygons = outline.polygons()
    if not polygons:
        return fallback
    gradient = surface.gap_gradient(np.concatenate(polygons))
    mean = np.nanmean(gradient, axis=0) if np.isfinite(gradient).any() else np.zeros(2)
    if not np.isfinite(mean).all() or float(np.hypot(*mean)) < 1e-9:
        return fallback
    along_gradient = math.atan2(mean[1], mean[0])
    return float(along_gradient if up_slope else along_gradient + math.pi / 2.0)


def _check_layer_heights(settings: SliceSettings) -> None:
    """Refuse a layer height below the printer's minimum, or t_min above the height."""
    h = settings.layer_height_mm
    floor = settings.machine_min_layer_mm
    if floor > 0.0 and h < floor - GAP_CHECK_MM:
        raise SliceError(
            f"the layer height ({h:.3f} mm) is below the printer's minimum ({floor:.3f} mm)"
        )
    if settings.min_layer_mm > h + GAP_CHECK_MM:
        raise SliceError(
            f"the thinnest blend layer ({settings.min_layer_mm:.3f} mm, the printer's minimum) "
            f"is thicker than the layer height ({h:.3f} mm); raise the layer height"
        )


def off_bed_reason(body: Body, bed_mm: tuple[float, float, float]) -> str | None:
    """Why a part isn't fully on the bed in X and Y, or None if it is.

    Context:
        Issue #2 (owner, 2026-12-28): parts can be parked beside the bed, and slicing
        leaves them out. A part hanging over the edge counts too: printing half of it
        would be useless. Only the part above the plate counts, so a sunk portion may
        overhang the bed (``_solid`` cuts it off). A part wholly below the plate is
        judged by its full outline.

    Args:
        body: The part as placed (bed coordinates, mm).
        bed_mm: The printable box's X, Y and Z sizes, mm.

    Returns:
        A sentence for the user naming the part and the axis, or None.
    """
    lo, hi = _above_plate_bounds(body) or body.world_bounds()
    for axis, name in ((0, "X"), (1, "Y")):
        size = bed_mm[axis]
        if lo[axis] < -EDGE_TOLERANCE_MM or hi[axis] > size + EDGE_TOLERANCE_MM:
            return (
                f"{body.name} is off the bed: {name} spans {lo[axis]:.1f} to "
                f"{hi[axis]:.1f} mm, the bed is 0 to {size:g} mm"
            )
    return None


def _leave_out_off_bed(
    bodies: list[Body], bed_mm: tuple[float, float, float] | None
) -> tuple[list[Body], tuple[str, ...]]:
    """Split off the parts that aren't fully on the bed.

    Args:
        bodies: The printable parts, in plate order; at least one.
        bed_mm: The printable box, mm; None keeps every part.

    Returns:
        (the parts to slice, the names of the parts left out), both in plate order.

    Raises:
        SliceError: If no part is left. It gives the first part's reason, because an
            empty print is never what the user wanted.
    """
    if bed_mm is None:
        return bodies, ()
    reasons = [off_bed_reason(body, bed_mm) for body in bodies]
    kept = [body for body, reason in zip(bodies, reasons, strict=True) if reason is None]
    if not kept:
        raise SliceError(next(reason for reason in reasons if reason is not None))
    return kept, tuple(
        body.name for body, reason in zip(bodies, reasons, strict=True) if reason is not None
    )


def _check_on_plate(bodies: list[Body], bed_mm: tuple[float, float, float] | None = None) -> None:
    """Refuse parts that float above the bed, lie wholly below it, or are too tall.

    Context:
        Runs before any slicing, so the cheap refusals come first (S20: a large mesh too
        long for the bed used to be refused by the export gate after a 161 s
        slice). A part partly below the plate is allowed: ``_solid`` cuts it at
        z = 0. Parts beside the bed are gone by now (``_leave_out_off_bed``).
    """
    for body in bodies:
        z_min = float(body.world_bounds()[0][2])
        if z_min > ON_PLATE_TOLERANCE_MM:
            raise SliceError(
                f"{body.name} floats {z_min:.2f} mm above the plate; use Drop to plate first"
            )
        above = _above_plate_bounds(body)
        if above is None:
            raise SliceError(f"{body.name} is entirely below the plate; move it up")
        if bed_mm is None:
            continue
        _lo, hi = above
        if hi[2] > bed_mm[2] + EDGE_TOLERANCE_MM:
            raise SliceError(
                f"{body.name} is {hi[2]:.1f} mm tall; the build height is {bed_mm[2]:g} mm"
            )


def _above_plate_bounds(
    body: Body,
) -> tuple[NDArray[np.float64], NDArray[np.float64]] | None:
    """Bounds of the part of ``body`` at or above z = 0, mm; None if none of it is.

    Algorithm:
        The part above the plate is the mesh clipped by the plane z = 0. Its
        extreme points are mesh vertices above the plane or points where mesh
        edges cross it, so the bounds of those points are exact. Vectorised over
        the edges.

    Complexity:
        O(F) for F triangles.
    """
    vertices = body.world_vertices()
    lo, hi = vertices.min(axis=0), vertices.max(axis=0)
    if lo[2] >= 0.0:
        return lo, hi
    if hi[2] < 0.0:
        return None
    faces = np.asarray(body.mesh.faces, dtype=np.int64)
    edges = faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
    a, b = vertices[edges[:, 0]], vertices[edges[:, 1]]
    crossing = (a[:, 2] < 0.0) != (b[:, 2] < 0.0)
    a, b = a[crossing], b[crossing]
    t = a[:, 2] / (a[:, 2] - b[:, 2])
    points = np.vstack([vertices[vertices[:, 2] >= 0.0], a + t[:, None] * (b - a)])
    return points.min(axis=0), points.max(axis=0)


def _feed(speed_mm_s: float, width: float, height: float, settings: SliceSettings) -> float:
    """``speed_mm_s`` capped so the hot end's volumetric limit isn't exceeded (PLAN §4.3)."""
    area = float(bead_area(width, height))
    if area <= 0.0:
        return speed_mm_s
    return min(speed_mm_s, settings.max_volumetric_speed_mm3_s / area)


def _travel(
    builder: ToolpathBuilder,
    target: NDArray[np.float64],
    settings: SliceSettings,
    label: float,
    z_of: Callable[[NDArray[np.float64]], NDArray[np.float64]] | None = None,
    *,
    hidden: bool = False,
) -> None:
    """Travel to ``target`` (3,), lifting by the Z-hop unless it's a short hop on the layer.

    ``z_of`` is the layer's top height at points (n, 2). A lifted travel clears the
    highest point of the layer along its path, not just its two ends: on a curved
    layer the surface between two points can rise above both (a wave's crest; the
    part's top between islands of a continue-to-top layer), and a straight hop at
    the higher end's height would cut through it (owner's question, 2026-12-06;
    review finding 6).

    ``hidden`` says that the way stays inside the infill, between two of its lines. Then
    a longer hop goes straight as well, unless the layer rises above it. The writer knows
    such a hop by its single move, and doesn't retract (owner, 2026-12-30).
    """
    feed = settings.travel_speed_mm_s
    here = builder.position
    if here is None:
        # First move of the print: arrive from above, wherever the start G-code left us.
        lifted = target + np.array([0.0, 0.0, settings.z_hop_mm])
        builder.travel_to([lifted, target], feed=feed, layer=label)
        return
    distance = float(np.linalg.norm(target[:2] - here[:2]))
    rise = abs(float(target[2] - here[2]))
    if distance < 1e-9 and rise < 1e-9:
        return
    # A short travel on the layer being printed goes straight, as on a flat layer.
    # On a curved layer its two ends always differ a little in height (tens of
    # microns between neighbouring infill lines), and requiring them to be exactly
    # level made every one a Z-hop without retraction: the nozzle paused and oozed,
    # leaving blobs at the corners where wall loops start and end (owner's S17
    # pillar and roof prints, 2026-12-06: +0.15 to 0.2 mm per side).
    # Only within the layer: the first travel of a new layer climbs onto it, and a
    # straight climb up a slope could cut through the layer just printed.
    same_layer = builder.last_layer == label
    short = distance < settings.retraction_min_travel_mm
    if short and (rise < 1e-9 or (same_layer and rise <= SHORT_TRAVEL_MAX_RISE_MM)):
        builder.travel_to([target], feed=feed, layer=label)
        return
    if hidden and same_layer and isinstance(z_of, _FlatHeight) and rise < 1e-9:
        builder.travel_to([target], feed=feed, layer=label)
        return
    highest = max(float(here[2]), float(target[2]))
    if z_of is not None and distance > TRAVEL_SAMPLE_MM:
        steps = math.ceil(distance / TRAVEL_SAMPLE_MM)
        t = np.linspace(0.0, 1.0, steps + 1)[:, None]
        path_xy = here[:2] + t * (target[:2] - here[:2])
        with np.errstate(invalid="ignore"):
            along = z_of(path_xy)
        straight = here[2] + t[:, 0] * (target[2] - here[2])
        if hidden and same_layer and np.all(along <= straight + HOP_BUMP_MM):
            builder.travel_to([target], feed=feed, layer=label)
            return
        if np.isfinite(along).any():
            highest = max(highest, float(np.nanmax(along)))
    safe_z = highest + settings.z_hop_mm
    legs = np.array([[here[0], here[1], safe_z], [target[0], target[1], safe_z], target])
    builder.travel_to(legs, feed=feed, layer=label)


def _plan_layer(
    builder: ToolpathBuilder,
    outline: Region,
    settings: SliceSettings,
    *,
    lift: Lift,
    height: float,
    width: float,
    angle: float,
    label: float,
    first: bool,
    shells: tuple[Region, Region, Region, Region] | None = None,
    index: int = 0,
    z_of: Callable[[NDArray[np.float64]], NDArray[np.float64]] | None = None,
    modifiers: list[tuple[Region, float, str, int | None]] | None = None,
    sparse_angle: float | None = None,
    wave_lines: list[waves.WaveLine] | None = None,
    wave_reserved: Region | None = None,
    support: SupportLayer | None = None,
    widths: WidthField | None = None,
) -> None:
    """Add one layer's walls and fill to ``builder`` (see ``slice_plate``).

    ``lift`` puts the flat paths onto the layer (``slicing.lift``); ``height`` is
    the layer's largest gap, which sets the bead spacing. ``shells`` splits the area
    inside the walls into sparse infill, solid infill, bottom and top surface
    (``_classify``); None fills it all solid. ``angle`` is the solid-line
    direction, which already alternates layer to layer; ``sparse_angle`` is the
    sparse infill's base direction, which doesn't (rectilinear turns by ``index``
    itself). None uses ``angle``. ``wave_lines`` are wave rings to print before the
    fill, and ``wave_reserved`` is the area they replace (ADR-0014). ``support``
    prints first, before any part geometry on the layer (ADR-0015). ``widths`` makes the
    sparse infill lines wider and narrower along their way (ADR-0030).
    """
    if support is not None:
        _emit_support(builder, support, lift, settings, label, z_of, width, index)
    # Degenerate islands (no polygon: a sliver where a curved layer just grazes the
    # part, as continue-to-top's last layers do) have nothing to print.
    pairs = [(isl, isl.polygons()) for isl in outline.islands()]
    pairs = [(isl, polys) for isl, polys in pairs if polys and len(polys[0])]
    if not pairs:
        return
    islands = [isl for isl, _polys in pairs]
    # S20: each island's first point and box once (a lattice layer has thousands of
    # islands), and the layer's shell and modifier areas indexed by polygon box,
    # so each island only works with the polygons near it.
    island_polygons = [polys for _isl, polys in pairs]
    firsts = np.array([polys[0][0] for polys in island_polygons])
    boxes = [_box(polys) for polys in island_polygons]
    shell_index = tuple(_PolygonIndex.of(r) for r in shells) if shells is not None else None
    modifier_index = [(_PolygonIndex.of(a), d, p, w) for a, d, p, w in modifiers or []]
    left = np.ones(len(islands), dtype=bool)
    here = builder.position
    while left.any():
        # Nearest island next (by its first outline point), starting from the nozzle.
        if here is None:
            pick = int(np.flatnonzero(left)[0])
        else:
            distance = np.linalg.norm(firsts - here[:2], axis=1)
            pick = int(np.argmin(np.where(left, distance, np.inf)))
        left[pick] = False
        island = islands[pick]
        lo, hi = boxes[pick]
        local_shells: tuple[Region, Region, Region, Region] | None = None
        if shell_index is not None:
            solid_ix, top_ix, bottom_ix, bridge_ix = shell_index
            local_shells = (
                solid_ix.near(lo, hi),
                top_ix.near(lo, hi),
                bottom_ix.near(lo, hi),
                bridge_ix.near(lo, hi),
            )
        local_modifiers = [(ix.near(lo, hi), d, p, w) for ix, d, p, w in modifier_index]
        # Modifier wall counts are seamless: extra (or missing) loops only inside
        # the modifier, with no wall along its edge (S19, owner 2026-12-06).
        zones = [(area, walls) for area, _d, _p, walls in local_modifiers if walls is not None]
        loops, inner = zoned_walls(
            island, walls=settings.wall_loops, zones=zones, width_mm=width, height_mm=height
        )
        # Wave rings print before the walls: they are the support the overhang's own
        # perimeter lands on (ADR-0014). The rings are already concentric expanding
        # paths; printing them first is the ordering that matters.
        reserved_here = _and(inner, wave_reserved) if wave_reserved is not None else Region.empty()
        if wave_lines:
            rings = waves.clip_lines(wave_lines, inner)
            if rings:
                _emit_waves(builder, rings, lift, settings, label, z_of)
        # On a reserved layer the overhang's own walls must wait for the wave band
        # above them (ADR-0014); otherwise the perimeter prints in the air before
        # its support. The band layer itself keeps its walls, after the rings.
        # Clip against the overhang itself, not ``inner``: a wall loop lies outside
        # the area inside the walls.
        clip_walls = (
            wave_reserved if wave_reserved is not None and not wave_lines else Region.empty()
        )
        # Inner walls first, outer wall last (owner decision, 2026-12-05).
        for loop in sorted(loops, key=lambda lp: -lp.wall):
            pieces = (
                waves.clip_lines(
                    [waves.WaveLine(loop.points, closed=loop.closed)],
                    clip_walls,
                    outside=True,
                )
                if not clip_walls.is_empty
                else [waves.WaveLine(loop.points, closed=loop.closed)]
            )
            for piece in pieces:
                near = builder.position
                near_xy = piece.points[0] if near is None else near[:2]
                if piece.closed:
                    ring = start_loop_near(piece.points, near_xy)
                else:  # a piece cut at a zone edge: start from its nearer end
                    ends = np.linalg.norm(piece.points[[0, -1]] - near_xy, axis=1)
                    ring = piece.points if ends[0] <= ends[1] else piece.points[::-1]
                points, heights = lift(ring)
                _travel(builder, points[0], settings, label, z_of)
                feature = Feature.OUTER_WALL if loop.wall == 0 else Feature.INNER_WALL
                speed = (
                    settings.outer_wall_speed_mm_s
                    if loop.wall == 0
                    else (settings.inner_wall_speed_mm_s)
                )
                if first:
                    speed = settings.initial_layer_speed_mm_s
                builder.extrude(
                    points,
                    width=width,
                    height=heights,
                    feed=_feed(speed, width, float(heights.max()), settings),
                    feature=feature,
                    layer=label,
                )
        fill_inner = inner if reserved_here.is_empty else _minus(inner, reserved_here)
        spacing = bead_spacing(width, height)
        for paths, feature, speed in _fills(
            fill_inner,
            local_shells,
            settings,
            spacing=spacing,
            width=width,
            angle=angle,
            index=index,
            z_of=z_of,
            modifiers=local_modifiers,
            sparse_angle=angle if sparse_angle is None else sparse_angle,
        ):
            if first:
                speed = settings.initial_layer_speed_mm_s
            position = builder.position
            start_xy = (
                paths[0][0]
                if position is None and paths
                else (position[:2] if position is not None else np.zeros(2))
            )
            lifted = lift.many(order_paths(paths, start_xy))
            hidden = _hidden_hops(fill_inner, lifted, feature, settings)
            for (points, heights), stays_inside in zip(lifted, hidden, strict=True):
                _travel(builder, points[0], settings, label, z_of, hidden=stays_inside)
                bead, widest = np.asarray(width), width
                if widths is not None and feature == Feature.SPARSE_INFILL:
                    points, heights, bead = vary_width(points, heights, width, widths)
                    widest = float(bead.max())
                builder.extrude(
                    points,
                    width=bead,
                    height=heights,
                    feed=_feed(speed, widest, float(heights.max()), settings),
                    feature=feature,
                    layer=label,
                )
        here = builder.position


def _hidden_hops(
    area: Region,
    lines: list[tuple[NDArray[np.float64], NDArray[np.float64]]],
    feature: Feature,
    settings: SliceSettings,
) -> list[bool]:
    """For each line of a fill, whether the way to it from the line before stays inside ``area``.

    Only between two lines of sparse infill, and only if ``reduce_infill_retraction`` is on.
    Ooze shows on solid layers, and could end up in a top surface.
    """
    hidden = np.zeros(len(lines), dtype=bool)
    if settings.reduce_infill_retraction and feature == Feature.SPARSE_INFILL and len(lines) > 1:
        ends = np.array([points[-1, :2] for points, _heights in lines[:-1]])
        starts = np.array([points[0, :2] for points, _heights in lines[1:]])
        hidden[1:] = hops_inside(area, ends, starts)
    out: list[bool] = hidden.tolist()
    return out


def _emit_waves(
    builder: ToolpathBuilder,
    lines: list[waves.WaveLine],
    lift: Lift,
    settings: SliceSettings,
    label: float,
    z_of: Callable[[NDArray[np.float64]], NDArray[np.float64]] | None,
) -> None:
    """Print wave rings in nearest-neighbour order (ADR-0014).

    Args:
        builder: Where the moves go.
        lines: Ring pieces inside this island's walls.
        lift: Puts a flat XY path onto the layer surface.
        settings: Planner settings (speeds).
        label: The layer label.
        z_of: The layer's height at points, for lifting travels.

    Context:
        The bead is the paper's fixed teardrop stand-in: width and height do not
        follow the layer height, because the ring hangs in air. A closed ring is
        turned into an open path starting nearest the nozzle, so its seam is a
        short travel away.
    """
    here = builder.position
    start = here[:2] if here is not None else np.zeros(2)
    paths = [start_loop_near(line.points, start) if line.closed else line.points for line in lines]
    ordered = [path for path in order_paths(paths, start) if len(path) >= 2]
    for points, _heights in lift.many(ordered):
        _travel(builder, points[0], settings, label, z_of)
        builder.extrude(
            points,
            width=waves.BEAD_WIDTH_MM,
            height=waves.BEAD_HEIGHT_MM,
            feed=_feed(waves.SPEED_MM_S, waves.BEAD_WIDTH_MM, waves.BEAD_HEIGHT_MM, settings),
            feature=Feature.WAVE_OVERHANG,
            layer=label,
        )


def _emit_brim(
    builder: ToolpathBuilder,
    lines: list[waves.WaveLine],
    lift: Lift,
    settings: SliceSettings,
    label: float,
    z_of: Callable[[NDArray[np.float64]], NDArray[np.float64]] | None,
    width: float,
) -> None:
    """Print the brim, outermost loop first, before anything else on the layer.

    Each closed loop starts near the nozzle, so the seam is a short travel away;
    open pieces (cut around other parts) keep their order.
    """
    for line in lines:
        here = builder.position
        start = here[:2] if here is not None else line.points[0]
        path = start_loop_near(line.points, start) if line.closed else line.points
        if len(path) < 2:
            continue
        points, heights = lift(path)
        _travel(builder, points[0], settings, label, z_of)
        builder.extrude(
            points,
            width=width,
            height=heights,
            feed=_feed(settings.initial_layer_speed_mm_s, width, float(heights.max()), settings),
            feature=Feature.BRIM,
            layer=label,
        )


def _emit_support(
    builder: ToolpathBuilder,
    support: SupportLayer,
    lift: Lift,
    settings: SliceSettings,
    label: float,
    z_of: Callable[[NDArray[np.float64]], NDArray[np.float64]] | None,
    width: float,
    index: int = 0,
) -> None:
    """Print one layer's support: wall loops, grid, then dense interface (ADR-0015).

    Args:
        builder: Where the moves go.
        support: The support area, interface and wall boundary for this layer.
        lift: Puts a flat XY path onto the layer surface.
        settings: Planner settings (density, wall loops, speeds).
        label: The layer label.
        z_of: The layer's height at points, for lifting travels.
        width: Extrusion width, mm.
        index: The layer's index in its series; alternates the interface
            direction (``support_fill``).

    Context:
        The wall is printed first on every support layer, interface layers
        included, so it contains the grid and the dense interface
        (owner, 2026-12-09).
    """
    normal, interface, walls = support_fill(
        support,
        width_mm=width,
        density_pct=settings.support_density_pct,
        wall_loops=settings.support_wall_loops,
        layer_index=index,
    )
    here = builder.position
    start = here[:2] if here is not None else np.zeros(2)
    for paths, feature, speed in (
        (walls, Feature.SUPPORT_WALL, settings.support_speed_mm_s),
        (normal, Feature.SUPPORT, settings.support_speed_mm_s),
        (interface, Feature.SUPPORT_INTERFACE, settings.support_interface_speed_mm_s),
    ):
        for points, heights in lift.many(order_paths(paths, start)):
            _travel(builder, points[0], settings, label, z_of)
            builder.extrude(
                points,
                width=width,
                height=heights,
                feed=_feed(speed, width, float(heights.max()), settings),
                feature=feature,
                layer=label,
            )
        position = builder.position
        if position is not None:
            start = position[:2]


def _box(polygons: list[NDArray[np.float64]]) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """(min corner, max corner) of a set of polygons, mm."""
    points = np.concatenate(polygons) if polygons else np.zeros((1, 2))
    return points.min(axis=0), points.max(axis=0)


@dataclass(frozen=True, slots=True)
class _PolygonIndex:
    """A region's polygons with their boxes, to pull out the part near an island (S20).

    Context:
        Intersecting each of a layer's islands with the whole layer's shell areas cost
        O(islands × polygons): 12 of 52 s on a lattice test part with thousands of islands
        per layer. An island can only overlap polygons whose boxes overlap its own,
        so ``near`` keeps those. Holes lie inside their outlines, so a kept hole
        always comes with its outline, and the even-odd rebuild is exact over the
        island.
    """

    polygons: list[NDArray[np.float64]]
    lo: NDArray[np.float64]
    hi: NDArray[np.float64]

    @staticmethod
    def of(region: Region) -> _PolygonIndex:
        """Index ``region``'s polygons by their boxes."""
        polygons = region.polygons()
        if not polygons:
            return _PolygonIndex([], np.zeros((0, 2)), np.zeros((0, 2)))
        lo = np.array([p.min(axis=0) for p in polygons])
        hi = np.array([p.max(axis=0) for p in polygons])
        return _PolygonIndex(polygons, lo, hi)

    def near(self, lo: NDArray[np.float64], hi: NDArray[np.float64]) -> Region:
        """The region's part that can overlap the box ``lo``..``hi`` (all of it there)."""
        if not self.polygons:
            return Region.empty()
        hit = np.all(self.lo <= hi + 1e-6, axis=1) & np.all(self.hi >= lo - 1e-6, axis=1)
        return Region.from_polygons([p for p, keep in zip(self.polygons, hit, strict=True) if keep])


def _sparse_lines(
    area: Region,
    density_pct: float,
    pattern: str,
    width: float,
    angle: float,
    index: int,
    z_of: Callable[[NDArray[np.float64]], NDArray[np.float64]] | None,
) -> list[NDArray[np.float64]]:
    """Sparse infill polylines for one area: cut at the layer's height, or plain lines."""
    density = density_pct / 100.0
    if pattern == "cubic" and z_of is not None:
        height = z_of.z if isinstance(z_of, _FlatHeight) else z_of
        return cubic_paths(area, width_mm=width, density=density, angle_rad=angle, height=height)
    if pattern == "gyroid" and z_of is not None:
        return gyroid_paths(area, width_mm=width, density=density, z_of=z_of)
    segments = sparse_fill(
        area,
        width_mm=width,
        density=density,
        pattern=pattern,
        angle_rad=angle,
        layer_index=index,
    )
    return list(segments)


def _fills(
    inner: Region,
    shells: tuple[Region, Region, Region, Region] | None,
    settings: SliceSettings,
    *,
    spacing: float,
    width: float,
    angle: float,
    index: int,
    z_of: Callable[[NDArray[np.float64]], NDArray[np.float64]] | None = None,
    modifiers: list[tuple[Region, float, str, int | None]] | None = None,
    sparse_angle: float | None = None,
) -> list[tuple[list[NDArray[np.float64]], Feature, float]]:
    """The fill inside one island's walls, in print order: (polylines, feature, speed).

    All solid without ``shells``. With them: sparse infill first, then internal
    bridge (solid over sparse, slower; ADR-0012), solid infill, bottom surface and
    top surface last (so the visible top is laid down over finished infill). Cubic and
    gyroid sparse infill are cut at the layer's own height
    (``z_of``), so they stay continuous through curved layers. Inside each modifier
    area the sparse infill uses that modifier's density and pattern (the first
    listed wins where they overlap); at a plate density of 100 % the rest of the
    sparse area is printed solid, as without modifiers.
    """
    solid_speed = settings.solid_infill_speed_mm_s
    # Rectilinear sparse infill turns by ``index`` itself, so it starts from a base
    # direction that doesn't already alternate (else the two turns cancel).
    base = angle if sparse_angle is None else sparse_angle

    def lines(segments: NDArray[np.float64]) -> list[NDArray[np.float64]]:
        return list(segments)

    if shells is None:
        return [(lines(scanline_fill(inner, spacing, angle)), Feature.SOLID_INFILL, solid_speed)]
    solid, top, bottom, bridge = shells
    bridge_area = _and(inner, bridge)
    top_area = _minus(_and(inner, top), bridge_area)
    bottom_area = _minus(_minus(_and(inner, bottom), top_area), bridge_area)
    solid_area = _minus(_minus(_minus(_and(inner, solid), top_area), bottom_area), bridge_area)
    # Top and bottom surfaces are never sparse, even with zero shell layers (then
    # they fall outside ``solid``).
    sparse_area = _minus(_minus(_minus(_minus(inner, solid), top_area), bottom_area), bridge_area)
    sparse: list[NDArray[np.float64]] = []
    for area, density_pct, pattern, _walls in modifiers or []:
        inside = _and(sparse_area, area)
        sparse_area = _minus(sparse_area, inside)
        sparse += _sparse_lines(inside, density_pct, pattern, width, base, index, z_of)
    if settings.sparse_infill_density_pct >= 100.0:
        solid_area = Region(solid_area.cross_section + sparse_area.cross_section)
    else:
        sparse += _sparse_lines(
            sparse_area,
            settings.sparse_infill_density_pct,
            settings.sparse_infill_pattern,
            width,
            base,
            index,
            z_of,
        )
    return [
        (sparse, Feature.SPARSE_INFILL, settings.sparse_infill_speed_mm_s),
        (
            lines(scanline_fill(bridge_area, spacing, angle)),
            Feature.BRIDGE,
            settings.internal_bridge_speed_mm_s,
        ),
        (lines(scanline_fill(solid_area, spacing, angle)), Feature.SOLID_INFILL, solid_speed),
        (lines(scanline_fill(bottom_area, spacing, angle)), Feature.BOTTOM_SURFACE, solid_speed),
        (
            lines(scanline_fill(top_area, spacing, angle)),
            Feature.TOP_SURFACE,
            settings.top_surface_speed_mm_s,
        ),
    ]
