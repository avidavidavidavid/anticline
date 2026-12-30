"""The main window: top bar, workspaces, viewport and the floating panel.

Context:
    S4 step 3, the first launchable UI (ui-spec "Layout"). Prepare shows the viewport
    and the floating panel; Preview draws the sliced toolpath; Printers shows the
    printer's own web page (ADR-0029).
"""

from __future__ import annotations

import concurrent.futures
import dataclasses
import logging
import math
import shutil
import tempfile
import threading
import time
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Literal

import msgspec
import numpy as np
from numpy.typing import NDArray
from PySide6 import QtCore, QtGui, QtWidgets

from anticline.balance.mass import Mass, part_masses, total_mass
from anticline.balance.part import Balanced
from anticline.balance.spin import Spin
from anticline.core.debuglog import REPORT_FOLDER, current_ring
from anticline.core.paths import local_data_dir, user_data_dir
from anticline.core.session_dir import SessionDir
from anticline.io.importer import ImportResult, ModelImportError, clean_text, import_file
from anticline.io.model_export import (
    MODEL_SUFFIXES,
    ModelExport,
    ModelExportError,
    cad_source,
    export_models,
)
from anticline.io.project_codec import (
    OpenedProject,
    apply_settings,
    open_project_file,
    save_project_file,
)
from anticline.io.project_file import PROJECT_SUFFIX, ProjectFileError, SettingsDoc
from anticline.io.step_mesh import TriMesh
from anticline.issue_report import machine_rules
from anticline.machine.config import MachineConfig
from anticline.machine.configfile import entry_for, machine_for
from anticline.model.anchors import (
    anchor_card_lines,
    anchor_region,
    anchor_stats,
    selection_slope_limit_deg,
    set_anchor_before_mode,
    set_anchor_mode,
    set_modifier_infill,
    set_modifier_walls,
    set_role,
    toggle_anchor_face,
)
from anticline.model.body import (
    AnchorBeforeMode,
    AnchorMode,
    Body,
    BodyKind,
    Role,
    SourceRef,
    body_from_mesh,
)
from anticline.model.overhangs import overhang_card_line, overhang_stats
from anticline.model.placement import (
    drop_to_plate,
    lay_flat,
    place_group,
    set_position,
    set_rotation,
    set_scale,
)
from anticline.model.plate_layout import settle
from anticline.model.primitives import (
    SHAPE_LABELS,
    Shape,
    default_spec,
    fit_to_part,
    surface_body,
    with_parameter,
    with_spec,
)
from anticline.model.project import MAX_PLATES, History, Plate, Project, showing_change
from anticline.model.transform import Transform
from anticline.pipeline import (
    export_gcode_file,
    machine_limits,
    plate_gcode_path,
    slice_and_check,
    slice_warnings,
)
from anticline.post.bambu import (
    GcodeResult,
    GcodeTemplates,
    PostError,
    PostSettings,
    PrintEstimate,
    estimate_print,
    format_duration,
)
from anticline.settings.catalog import BUILTIN_CATALOG, MACHINE_GCODE_KEYS
from anticline.settings.files import SettingsFileError
from anticline.settings.library import PRESET_KINDS, load_preset_library, save_user_preset
from anticline.settings.prefs import (
    AnchorSelectionPrefs,
    PrefsFileError,
    UpdatePrefs,
    anchor_selection_prefs,
    pinned_keys,
    save_prefs,
    update_prefs,
    with_anchor_selection,
    with_pins,
    with_update_prefs,
)
from anticline.settings.presets import LayerKind
from anticline.settings.printer_address import printer_address, with_printer_address
from anticline.settings.schema import Scope, SettingError
from anticline.settings.session import SettingsSession
from anticline.sim.collision import machine_cone
from anticline.slicing.anchor_clip import AnchorSpan, anchor_spans, span_card_lines
from anticline.slicing.planner import (
    SliceCancelled,
    SliceError,
    SliceResult,
    SliceSettings,
    off_bed_reason,
    printable_bodies,
)
from anticline.toolpath.flow import flow_summary, summary_lines
from anticline.toolpath.ir import Toolpath
from anticline.toolpath.safety import SafetyReport
from anticline.ui.balance_view import BalancePanel, BalanceView, Host, Inputs, Work
from anticline.ui.bug_report import BugReportDialog, open_folder
from anticline.ui.confetti import animations_enabled
from anticline.ui.context_menu import Entry, show_menu
from anticline.ui.head_look import head_look
from anticline.ui.issue_preview import qt_open_url
from anticline.ui.layer_slider import LayerSlider
from anticline.ui.notice_bar import NoticeBar
from anticline.ui.panel import (
    SHADOW_MARGIN,
    VIEWPORT_INSET,
    FloatingPanel,
    FloatingToolbar,
    PanelSection,
    PanelTracker,
)
from anticline.ui.placement_view import (
    SCALE_KEYS,
    PlacementView,
    placement_values,
    scale_factors,
)
from anticline.ui.preferences_ui import PreferencesDialog
from anticline.ui.presets_ui import PresetRow, SettingsDialog, confirm, inform, warn
from anticline.ui.printer_page import AddressEdit, PagePrinter, PrinterPage, address_group
from anticline.ui.settings_view import SettingsView
from anticline.ui.startup import DEV_MODELS_DIR, Startup
from anticline.ui.theme import TOKENS, Tokens
from anticline.ui.toolhead import clearance_cone_mesh, head_meshes, load_toolhead_model
from anticline.ui.topbar import MODELS_OUTPUT, TopBar, svg_icon
from anticline.ui.update_ui import UpdateChecker, UpdateNotice
from anticline.ui.viewport import (
    ANCHOR_COLOR,
    COLOR_MODES,
    Viewport,
    color_range,
    layer_stops,
)
from anticline.ui.widgets import NoWheelComboBox

log = logging.getLogger(__name__)

MIN_WINDOW_W: Final = 720
NOT_WHILE_BALANCING: Final = frozenset({"Delete", "Ctrl+C", "Ctrl+V", "Ctrl+D", "Ctrl+A"})
"""Shortcuts for parts that do nothing in the view for balancing one (``ui.balance_view``)."""
CELEBRATED_KEY: Final = "celebrated_first_nonplanar_slice"
"""Preferences ``extensions`` key: the first-non-planar-slice confetti has run."""
MIN_WINDOW_H: Final = 480

MAX_PLATE_NAME_CHARS: Final = 40
"""Longest plate name that can be typed; longer ones from a file are cut on the label."""


def offered_plate_type(machine: MachineConfig, name: str) -> str:
    """``name`` if the machine has that plate type, else its first one."""
    return name if any(plate.name == name for plate in machine.plates) else machine.plates[0].name


def plate_label(machine: MachineConfig, plate_type: str = "", name: str = "") -> str:
    """Text of the label under a plate.

    Args:
        machine: The printer.
        plate_type: The plate's type; one the machine doesn't have shows its first type.
        name: What the plate is called, shown first; empty for the only plate.

    Example: "Plate 2 · Bambu Lab A1 mini · Textured PEI plate · 180 × 180 mm".
    """
    kind = offered_plate_type(machine, plate_type)
    label = next(plate.label for plate in machine.plates if plate.name == kind)
    v = machine.build_volume
    text = f"{machine.name} · {label} · {v.x_mm:g} × {v.y_mm:g} mm"
    if len(name) > MAX_PLATE_NAME_CHARS:
        name = name[: MAX_PLATE_NAME_CHARS - 1] + "…"
    return f"{name} · {text}" if name else text


@dataclass(frozen=True, slots=True, eq=False)
class PlateSlice:
    """One plate's finished slice, kept until the plate, a setting or the printer changes.

    Attributes:
        bodies: What was sliced. Bodies are immutable, so a plate with the same bodies
            still has this toolpath; renaming it or choosing its type changes nothing.
        result: The toolpath and its numbers.
        report: What the export gate found, or None if it didn't run.
        seconds: How long slicing and the gate took, or None if unknown.
        estimate: Print time and filament, or None if they couldn't be worked out.
    """

    bodies: tuple[Body, ...]
    result: SliceResult
    report: SafetyReport | None = None
    seconds: float | None = None
    estimate: PrintEstimate | None = None


IMPORT_FILTER: Final = (
    "CAD and mesh files (*.step *.stp *.iges *.igs *.brep *.brp *.stl *.obj);;All files (*)"
)
UP_AXIS_CHOICES: Final = ["Z up (most CAD exports)", "Y up"]
PROJECT_FILTER: Final = "Anticline projects (*.anticline)"
COVERAGE_CACHE_SIZE: Final = 64
"""Anchor coverage results kept for the info card before the cache is cleared."""
AIR_PRINT_LIFT_MM: Final = 10.0
"""How far the S11 air-print test raises the print above the plate, mm."""
PASTE_GAP_MM: Final = 5.0
"""Space between a pasted copy and the body it was copied from, mm."""
CENTER_LINES: Final = 8
"""Parts whose center of mass the Preview card lists; the marks show all of them."""
PREVIEW_COLOR_CHOICES: Final = (
    ("feature", "Color: feature"),
    ("height", "Color: bead height"),
    ("flow", "Color: flow"),
)
"""(mode, label) for the Preview's colour dropdown (S17)."""


def _export_safely(
    toolpath: Toolpath,
    machine: MachineConfig,
    settings: PostSettings,
    plate: str,
    path: Path,
    air_lift_mm: float | None = None,
) -> GcodeResult | str:
    """Generate and write G-code on the background thread; a message on failure.

    The same ``pipeline.export_gcode_file`` the command line uses, so both write the
    same file. ``air_lift_mm`` makes the S11 air-print test instead.
    """
    try:
        return export_gcode_file(toolpath, machine, settings, plate, path, air_lift_mm)
    except PostError as exc:
        return clean_text(str(exc), 2000)


def _export_models_safely(
    bodies: list[Body],
    sources: dict[str, Path],
    path: Path,
    work_dir: Path,
    cancel: threading.Event,
) -> ModelExport | str:
    """Write the models on the background thread; a message on failure."""
    try:
        return export_models(bodies, sources, path, work_dir=work_dir, cancel=cancel)
    except ModelExportError as exc:
        return clean_text(str(exc), 2000)


SLICE_STOPPED: Final = "Slicing stopped."
"""What a slice job returns when "[stop slicing]" ended it (not an error)."""


def _slice_and_check(
    plate: Plate,
    settings: SliceSettings,
    machine: MachineConfig,
    cancel: Callable[[], bool] | None = None,
) -> tuple[SliceResult, SafetyReport] | str:
    """Slice, then run the export gate (bounds and collisions), on the background thread.

    Context:
        ``pipeline.slice_and_check`` does the work, the same as ``anticline slice``:
        the toolhead's slope limit (S6) bounds the anchors (S15), parts off the bed
        are left out (``_sliced`` warns about them), and t_min respects the printer's
        minimum (PLAN §2.1).
        Once ``cancel()`` is true, slicing stops between layers and this returns
        ``SLICE_STOPPED``.

    Returns:
        (slice, gate report), or a readable message (control characters removed,
        at most 500 characters) if the plate can't be sliced.
    """
    try:
        return slice_and_check(plate, settings, machine, cancel)
    except SliceCancelled:
        return SLICE_STOPPED
    except SliceError as exc:
        return clean_text(str(exc), 500)


def _estimate_safely(
    toolpath: Toolpath, machine: MachineConfig, settings: PostSettings | None
) -> PrintEstimate | None:
    """The print estimate for the box, on the background thread; None if unavailable.

    The estimate is a convenience: settings the G-code writer can't use, or a
    numeric failure, hide the box instead of failing the slice.
    """
    if settings is None:
        return None
    try:
        return estimate_print(toolpath, machine, settings)
    except (ValueError, TypeError, ArithmeticError):
        log.exception("print estimate failed")
        return None


def unsafe_points(sliced: PlateSlice | None) -> NDArray[np.float64]:
    """Where the export gate found a slice's toolpath unsafe, mm (k, 3), bed coordinates."""
    report = sliced.report if sliced is not None else None
    bad = [v.position for v in report.violations] if report is not None else []
    return np.array(bad, dtype=np.float64).reshape(-1, 3)


def center_lines(
    parts: Sequence[tuple[str, Mass]], density_g_cm3: float, flow_ratio: float
) -> list[str]:
    """The Preview card's text on centers of mass (owner, 2026-12-30).

    Args:
        parts: Each printed part's name and mass.
        density_g_cm3: The filament's density.
        flow_ratio: The filament's flow ratio.

    Returns:
        A heading, the whole plate if there are several parts, then each part with its
        weight; at most ``CENTER_LINES`` parts.
    """
    if not parts:
        return []

    def line(name: str, mass: Mass) -> str:
        x, y, z = mass.center_mm
        weight = mass.weight_g(density_g_cm3, flow_ratio)
        return f"{clean_text(name, 28)}: X {x:.2f}  Y {y:.2f}  Z {z:.2f} mm, {weight:.1f} g"

    lines = ["Center of mass, from the bed's front left corner:"]
    whole = total_mass([mass for _name, mass in parts])
    if len(parts) > 1 and whole is not None:
        lines.append(line("Whole plate (blue)", whole))
    lines += [line(name, mass) for name, mass in parts[:CENTER_LINES]]
    if len(parts) > CENTER_LINES:
        lines.append(f"and {len(parts) - CENTER_LINES} more parts")
    return lines


def estimate_lines(estimate: PrintEstimate, plate: str = "") -> list[str]:
    """The estimate box's text (owner wishlist, 2026-12-06): a heading, then the numbers.

    Args:
        estimate: From ``post.bambu.estimate_print``; the same numbers the exported
            G-code's header will carry.
        plate: Which plate it is for, if there are several; the user may have named it.

    Returns:
        Lines for ``Viewport.set_estimate``. Plain words ("about"): the viewport font
        has no "approximately" sign.
    """
    return [
        f"Estimate: {clean_text(plate, MAX_PLATE_NAME_CHARS)}" if plate else "Estimate",
        f"Print time: about {format_duration(estimate.time_s)}",
        f"Filament: {estimate.filament_g:.1f} g ({estimate.filament_mm / 1000.0:.2f} m)",
        f"Volume: {estimate.filament_mm3:,.0f} mm\u00b3",
        "Time counts the moves only (no heat-up or levelling)",
    ]


OFF_BED_LINE: Final = "Warning: not fully on the bed; left out when slicing"
"""Info-card warning for a selected part that slicing will leave out (issue #2)."""
SUPPORT_SKIPPED_LINE: Final = (
    "Some supports skipped on a part with anchors (not built yet; see the log)"
)
"""Preview-card warning when part of an anchored part's supports could not be built (ADR-0019)."""
SUPPORT_REPORT_MIN_MM2: Final = 0.5
"""Blocked overhang area below this is not reported, mm2 (slivers at edges)."""


def support_lines(result: SliceResult) -> list[str]:
    """The Preview card's support warnings: what the support step could not do.

    Context:
        Supports run on all-flat parts only, and only from the bed (ADR-0015). The
        owner found anchored parts silently losing their supports (2026-12-12), so
        both limits are stated on the card until ADR-0019 lifts them.

    Args:
        result: The slice.

    Returns:
        Zero, one or two lines.
    """
    lines: list[str] = []
    if result.support_skipped_curved:
        lines.append(SUPPORT_SKIPPED_LINE)
    if result.support_blocked_mm2 >= SUPPORT_REPORT_MIN_MM2:
        lines.append(
            f"Unsupported: {result.support_blocked_mm2:,.0f} mm² of overhang above "
            "the part (supports start from the bed only)"
        )
    return lines


def _open_safely(path: Path, folder: Path, cancel: threading.Event) -> OpenedProject | str:
    """Open a project on the background thread; a readable message on failure."""
    try:
        return open_project_file(path, folder, cancel=cancel)
    except ProjectFileError as exc:
        return clean_text(str(exc), 500)
    except (ValueError, OSError, MemoryError) as exc:  # e.g. a body the model refuses
        log.exception("opening %s failed", path.name)
        return clean_text(f"{path.name}: could not be opened ({exc})", 500)


def _import_all(
    files: list[Path], up_axis: Literal["Z", "Y"]
) -> list[tuple[Path, ImportResult | str]]:
    """Import files one by one (runs on a background thread); errors become messages."""
    out: list[tuple[Path, ImportResult | str]] = []
    for path in files:
        try:
            out.append((path, import_file(path, up_axis=up_axis)))
        except ModelImportError as exc:
            out.append((path, str(exc)))
    return out


VIEW_SHORTCUTS: Final = {
    "Ctrl+1": "front",
    "Ctrl+2": "back",
    "Ctrl+3": "left",
    "Ctrl+4": "right",
    "Ctrl+5": "top",
    "Ctrl+6": "bottom",
    "Ctrl+7": "iso",
}
"""SolidWorks' standard view shortcuts (PLAN S5)."""

OBJECT_LIST_MIN_ROWS: Final = 3
OBJECT_LIST_MAX_ROWS: Final = 8


def info_card_lines(body: Body, slope_limit_deg: float | None = None) -> list[str]:
    """The selection info card: name, size (mm) and volume (ui-spec "Viewport").

    Bodies that are or carry anchors (S12) also get the anchor's area and steepest
    slope against the toolhead's ``slope_limit_deg`` (S6; None = not measured).
    """
    lo, hi = body.world_bounds()
    size = hi - lo
    lines = [body.name, f"{size[0]:.2f} × {size[1]:.2f} × {size[2]:.2f} mm"]
    volume = body.volume_mm3()
    lines.append(f"{volume:.1f} mm³" if volume > 0 else "open surface")
    stats = anchor_stats(body, slope_limit_deg) if body.has_anchors else None
    if stats is not None:
        lines += anchor_card_lines(stats)
    return lines


def _placed_at(transform: Transform) -> Callable[[Body], Body]:
    """An edit that moves a body to ``transform`` (for ``Project.edit_body``)."""
    return lambda body: body.with_transform(transform)


def fit_list_height(widget: QtWidgets.QListWidget) -> None:
    """Size a list to its rows: at least 3 rows tall, scrolling beyond 8 (owner feedback)."""
    row = widget.sizeHintForRow(0) if widget.count() else 0
    row = max(row, widget.fontMetrics().height() + 10)
    rows = min(max(widget.count(), OBJECT_LIST_MIN_ROWS), OBJECT_LIST_MAX_ROWS)
    widget.setFixedHeight(rows * row + 2 * widget.frameWidth() + 6)


def _caption(text: str) -> QtWidgets.QLabel:
    label = QtWidgets.QLabel(text)
    label.setObjectName("Caption")
    label.setWordWrap(True)
    return label


def _field(title: str, widget: QtWidgets.QWidget) -> QtWidgets.QWidget:
    box = QtWidgets.QWidget()
    column = QtWidgets.QVBoxLayout(box)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(3)
    label = QtWidgets.QLabel(title)
    label.setObjectName("FieldLabel")
    column.addWidget(label)
    column.addWidget(widget)
    return box


def _body(*widgets: QtWidgets.QWidget) -> QtWidgets.QWidget:
    body = QtWidgets.QWidget()
    column = QtWidgets.QVBoxLayout(body)
    column.setContentsMargins(12, 2, 12, 10)
    column.setSpacing(8)
    for w in widgets:
        column.addWidget(w)
    return body


class MainWindow(QtWidgets.QMainWindow):
    """Anticline's main window.

    Args:
        startup: Configs and objects loaded before the window opens.
        gpu_label: Adapter name for the viewport readout.
        tokens: Design tokens.
    """

    def __init__(
        self,
        startup: Startup,
        gpu_label: str,
        tokens: Tokens = TOKENS,
        *,
        preload_toolhead: bool = False,
    ) -> None:
        """Build the window.

        Args:
            startup: Everything loaded at start-up (configs, presets, project).
            gpu_label: Adapter name for the fps readout.
            tokens: Design tokens.
            preload_toolhead: Import the print-head graphic in the background right
                away, so Preview's Toolhead toggle is instant (the app does; tests
                leave it off so they don't start the import worker).
        """
        super().__init__()
        self._startup = startup
        self._machine_id = startup.machine_id
        self._prefs = startup.prefs
        self.session = SettingsSession(BUILTIN_CATALOG, startup.presets, startup.prefs.presets)
        self.setWindowTitle("Anticline")
        # Small enough for a half-screen snap on a 1536 px-wide (250 %) display, big
        # enough that nothing clips (owner feedback, 2026-12-05).
        self.setMinimumSize(MIN_WINDOW_W, MIN_WINDOW_H)
        central = QtWidgets.QWidget(self)
        central.setObjectName("Central")
        column = QtWidgets.QVBoxLayout(central)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.top_bar = TopBar(central, tokens)
        column.addWidget(self.top_bar)
        self.notice = NoticeBar(central, tokens)
        """Warnings that aren't popups, such as parts left out of the slice."""
        column.addWidget(self.notice)
        self.update_notice = UpdateNotice(central, tokens)
        column.addWidget(self.update_notice)
        self.updates = UpdateChecker(
            self,
            self.update_notice,
            load=lambda: update_prefs(self._prefs),
            save=self._save_updates,
            open_page=qt_open_url,
            tell=lambda title, text: inform(self, title, text),
        )
        """Says when there is a newer version; ``ui.app`` starts it (ADR-0028)."""
        self.pages = QtWidgets.QStackedWidget(central)
        column.addWidget(self.pages, 1)
        self.setCentralWidget(central)

        prepare = QtWidgets.QWidget()
        prepare_layout = QtWidgets.QVBoxLayout(prepare)
        prepare_layout.setContentsMargins(0, 0, 0, 0)
        machine = startup.machine
        self.viewport = Viewport(prepare, machine, plate_label(machine), gpu_label, tokens)
        self._gpu_label = gpu_label
        self.history: History[Project] = History(startup.project)
        # Multi-select (owner wishlist, 2026-12-06): the primary body is the one the
        # Objects panel, Role and the face tools work on; Shift+click adds others.
        self._primary: str | None = None
        self._also_selected: list[str] = []
        self.viewport.on_pick = self._picked
        self.viewport.on_pick_plate = self.activate_plate
        self.viewport.on_pick_extend = self._picked_extend
        self.viewport.on_menu = self._right_clicked
        self.viewport.on_hover = self._hovered
        self.viewport.on_hover_face = self._hovered_face
        prepare_layout.addWidget(self.viewport.widget)
        self.pages.addWidget(prepare)
        # Preview shares the Prepare page: one canvas, switched to toolpath lines
        # (ADR-0003 allows a single screen-present canvas). So does balancing a part.
        self._page_index = {"Prepare": 0, "Preview": 0, "Balance": 0}
        self._workspace = "Prepare"
        self._slices: list[PlateSlice] = []  # every plate keeps its own (ADR-0027)
        self._shown: PlateSlice | None = None  # the active plate's, which Preview is about
        # What the colours span, with the mode and toolpaths it was worked out for.
        self._ramp: tuple[str, list[Toolpath], tuple[float, float] | None] = ("feature", [], None)
        self._slicing: tuple[Body, ...] | None = None  # the plate being sliced
        self._slice_queue: list[tuple[Body, ...]] = []  # Slice all: the plates after it
        self._slice_all_problems: list[str] | None = None  # None: not slicing all plates
        self._progress = ""  # the running job's message, for the info card
        self._left_out = ""  # what the notice strip said last
        self._job_started = 0.0  # perf_counter time the running job began
        self._color_mode = "feature"  # Preview colouring (S17): feature, height or flow
        self.printer_page = PrinterPage(qt_open_url, tokens)
        self.printer_page.address_changed.connect(self._save_printer_address)
        self._page_index["Printers"] = self.pages.addWidget(self.printer_page)

        self.panel = FloatingPanel(self, self.viewport.widget, tokens)
        self.tracker = PanelTracker(self.panel, self)
        self.toolbar = FloatingToolbar(self, self.viewport.widget, tokens)
        tb = self.toolbar
        muted = tokens.text_muted
        tb.add_button("import", svg_icon("import_model", muted), "Import models (Ctrl+I)")
        tb.add_button(
            "handles",
            svg_icon("handles", muted),
            "Handles: drag arrows and planes to move, spheres to rotate, cubes and the "
            "centre to scale the selected part",
            checkable=True,
        )
        tb.add_button(
            "lay_flat",
            svg_icon("lay_flat", muted),
            "Lay flat: then click a face of the selected part (Esc cancels)",
            checkable=True,
        )
        tb.add_button(
            "anchor_face",
            svg_icon("anchor", muted),
            "Anchor face: click faces of a part to mark them as anchors the layers will "
            "follow, or click again to unmark (Esc ends)",
            checkable=True,
        )
        surface_button = tb.add_button(
            "add_surface",
            svg_icon("surface", muted),
            "Add surface: an anchor surface (plane, wave, dome, barrel, saddle or ripple), "
            "fitted to the selected part",
        )
        surface_menu = QtWidgets.QMenu(surface_button)
        for shape, shape_label in SHAPE_LABELS.items():
            shape_action = surface_menu.addAction(shape_label)
            shape_action.triggered.connect(lambda _checked=False, s=shape: self.add_surface(s))
        surface_button.setMenu(surface_menu)
        surface_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        # No menu arrow under the icon (owner, 2026-12-21): the tooltip says it's a menu.
        surface_button.setStyleSheet("QToolButton::menu-indicator { image: none; width: 0px; }")
        plates_button = tb.add_button(
            "plates",
            svg_icon("plates", muted),
            "Plates: add, name or remove a build plate. Click a plate to work on it; drag a "
            "part onto another plate to move it there",
        )
        plates_menu = QtWidgets.QMenu(plates_button)
        plates_menu.addAction("Add plate", self.add_plate)
        self.rename_plate_action = plates_menu.addAction("Rename plate…", self.rename_plate)
        self.remove_plate_action = plates_menu.addAction("Remove plate", self.remove_plate)
        plates_button.setMenu(plates_menu)
        plates_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        plates_button.setStyleSheet("QToolButton::menu-indicator { image: none; width: 0px; }")
        tb.add_button("drop", svg_icon("drop", muted), "Drop to plate: rest the part on the plate")
        tb.add_button("delete", svg_icon("delete", muted), "Delete the selected part (Delete)")
        tb.buttons["import"].clicked.connect(self.import_models)
        tb.buttons["handles"].toggled.connect(self.set_handles_enabled)
        tb.buttons["lay_flat"].toggled.connect(self.arm_lay_flat)
        tb.buttons["anchor_face"].toggled.connect(self.arm_anchor_face)
        tb.buttons["drop"].clicked.connect(self._drop_selected)
        tb.buttons["delete"].clicked.connect(self.delete_selected)
        # Handles show on whatever is clicked (owner, 2026-12-06); the toolbar
        # button still hides them.
        self._handles_enabled = True
        tb.buttons["handles"].blockSignals(True)
        tb.buttons["handles"].setChecked(True)
        tb.buttons["handles"].blockSignals(False)
        self.viewport.on_transformed = self._handles_moved
        self.viewport.on_group_transformed = self._group_moved
        self.viewport.on_stop = self._stop_slicing
        self.tracker.add_follower(tb)
        self._build_preview_bar(tokens)
        self._build_balance(tokens)
        self._build_sections()
        self.top_bar.workspace_changed.connect(self.show_workspace)
        for key, view in VIEW_SHORTCUTS.items():
            shortcut = QtGui.QShortcut(QtGui.QKeySequence(key), self)
            shortcut.setContext(QtCore.Qt.ShortcutContext.ApplicationShortcut)
            shortcut.activated.connect(lambda v=view: self.viewport.set_view(v))
        # Editing shortcuts belong to the main window only, so typing in the panel's
        # fields (a separate window) never deletes or undoes plate edits.
        editing: list[tuple[str, Callable[[], object]]] = [
            ("Ctrl+Z", self.undo),
            ("Ctrl+Y", self.redo),
            ("Ctrl+Shift+Z", self.redo),
            ("Delete", self.delete_selected),
            ("Ctrl+C", self.copy_selected),
            ("Ctrl+V", self.paste),
            ("Ctrl+D", self.duplicate_selected),
            ("Ctrl+A", self.select_all),
            ("Ctrl+Shift+B", self.report_bug),
            ("Ctrl+I", self.import_models),
            ("Escape", self._escape),
            ("Ctrl+N", self.new_project),
            ("Ctrl+O", self.open_project),
            ("Ctrl+S", self.save_project),
            ("Ctrl+Shift+S", self.save_project_as),
        ]
        for key, action in editing:
            QtGui.QShortcut(QtGui.QKeySequence(key), self).activated.connect(
                lambda k=key, act=action: self._shortcut(k, act)
            )
        buttons = self.top_bar.file_buttons
        buttons["undo"].clicked.connect(self.undo)
        buttons["redo"].clicked.connect(self.redo)
        buttons["import_model"].clicked.connect(self.import_models)
        buttons["new"].clicked.connect(self.new_project)
        buttons["open"].clicked.connect(self.open_project)
        buttons["save"].clicked.connect(self.save_project)
        buttons["settings"].clicked.connect(self.open_preferences)
        self.top_bar.mark.clicked.connect(self._show_app_menu)
        self.top_bar.slice_button.clicked.connect(self.slice_now)
        self.top_bar.slice_plate_action.triggered.connect(self.slice_now)
        self.top_bar.slice_all_action.triggered.connect(self.slice_all)
        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+R"), self).activated.connect(self.slice_now)
        # Export G-code: the output button's main part (once sliced) and the first menu entry.
        self.top_bar.output_button.clicked.connect(self._output_clicked)
        self.top_bar.output_actions[0].triggered.connect(self.export_gcode)
        self.top_bar.output_actions[1].triggered.connect(self.export_all_plates)
        self.top_bar.output_actions[2].triggered.connect(self.export_air_print)
        self.top_bar.output_actions[MODELS_OUTPUT].triggered.connect(self.export_models)
        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+E"), self).activated.connect(self.export_gcode)
        self.top_bar.set_outputs(sliced=False, models=False)
        # One background job at a time (import, open), polled from the UI thread.
        self._job: concurrent.futures.Future[Any] | None = None
        self._job_done: Callable[[Any], None] | None = None
        self._job_cancel = threading.Event()
        # A slice the user stopped may need a moment to notice; the window doesn't wait
        # for it, but the next slice does (``_let_go_of_slice``).
        self._ending_slice: concurrent.futures.Future[Any] | None = None
        self._job_timer = QtCore.QTimer(self)
        self._job_timer.setInterval(100)
        self._job_timer.timeout.connect(self._poll_job)
        # Imported sources are copied here so saving works even if the originals move.
        self._session = SessionDir()
        self._session_dir = self._session.path
        self._source_names: dict[str, str] = {}
        self._sources: dict[str, Path] = {
            b.source.file: DEV_MODELS_DIR / b.source.file
            for b in startup.project.bodies
            if b.source is not None and (DEV_MODELS_DIR / b.source.file).is_file()
        }
        self._counter = len(startup.project.bodies)
        self._clipboard: tuple[Body, ...] = ()  # Copy/Paste (Ctrl+C / Ctrl+V)
        self._project_path: Path | None = None
        self._saved_project: Project = self.history.present
        self.refresh_project()
        if preload_toolhead:
            # Owner wishlist (2026-12-06): the toolhead is shown by default. Checked
            # without the signal: the preload shows it once loaded (_toolhead_ready).
            self.toolhead_button.blockSignals(True)
            self.toolhead_button.setChecked(True)
            self.toolhead_button.blockSignals(False)
            self.preload_toolhead()

    def _build_sections(self) -> None:
        startup = self._startup
        self.machine_combo = NoWheelComboBox()
        for entry in startup.system.machines:
            self.machine_combo.addItem(entry.name, entry.id)
        self.machine_combo.setCurrentIndex(self.machine_combo.findData(self._machine_id))
        self.plate_combo = NoWheelComboBox()
        self.nozzle_combo = NoWheelComboBox()
        row = QtWidgets.QWidget()
        pair = QtWidgets.QHBoxLayout(row)
        pair.setContentsMargins(0, 0, 0, 0)
        pair.setSpacing(8)
        pair.addWidget(_field("Plate type", self.plate_combo), 3)
        pair.addWidget(_field("Nozzle", self.nozzle_combo), 2)
        self.preset_rows: dict[LayerKind, PresetRow] = {
            LayerKind.MACHINE: PresetRow(editable=True, savable=False, what="printer"),
            LayerKind.FILAMENT: PresetRow(editable=True, savable=False, what="filament"),
            LayerKind.PROCESS: PresetRow(editable=False, savable=True, what="process"),
        }
        for kind, preset_row in self.preset_rows.items():
            preset_row.chosen.connect(lambda name, k=kind: self.choose_preset(k, name))
            preset_row.edit_clicked.connect(lambda k=kind: self.edit_presets(k))
            preset_row.save_clicked.connect(lambda k=kind: self.save_preset(k))
        self.printer = self.panel.add_section(
            PanelSection(
                "Printer",
                _body(
                    self.machine_combo,
                    row,
                    _field("Printer preset", self.preset_rows[LayerKind.MACHINE]),
                ),
            )
        )
        self.machine_combo.currentIndexChanged.connect(self._machine_changed)
        self.plate_combo.currentIndexChanged.connect(self._plate_changed)

        self.filament = self.panel.add_section(
            PanelSection("Filament", _body(self.preset_rows[LayerKind.FILAMENT]))
        )

        self.object_list = QtWidgets.QListWidget()
        self.object_list.setObjectName("ObjectList")
        # Shift/Ctrl+click in the list selects several parts, as in the viewport.
        self.object_list.setSelectionMode(
            QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self.object_list.itemSelectionChanged.connect(self._list_selection_changed)
        self.objects = self.panel.add_section(
            PanelSection(
                "Objects",
                _body(self.object_list, _caption("Click a part in the viewport or the list.")),
                open_=False,
            )
        )

        scope_switch = QtWidgets.QWidget()
        switch_row = QtWidgets.QHBoxLayout(scope_switch)
        switch_row.setContentsMargins(0, 0, 0, 0)
        switch_row.setSpacing(0)
        self.scope_buttons: dict[str, QtWidgets.QPushButton] = {}
        scope_group = QtWidgets.QButtonGroup(scope_switch)
        for title in ("Global", "Objects"):
            button = QtWidgets.QPushButton(title, scope_switch)
            button.setObjectName("Tab")
            button.setCheckable(True)
            scope_group.addButton(button)
            switch_row.addWidget(button)
            self.scope_buttons[title] = button
        self.scope_buttons["Global"].setChecked(True)
        self.scope_buttons["Objects"].setToolTip("Select a part to edit its placement")
        self.scope_buttons["Global"].clicked.connect(lambda: self.set_scope("Global"))
        self.scope_buttons["Objects"].clicked.connect(lambda: self.set_scope("Objects"))
        self.placement_view = PlacementView()
        self.placement_view.edited.connect(self._placement_edited)
        self.placement_view.lay_flat_toggled.connect(self.arm_lay_flat)
        self.placement_view.drop_requested.connect(self._drop_selected)
        self._lay_flat_armed = False
        self._anchor_armed = False
        # The anchor-face hover preview: the key it was computed for, and the region.
        self._anchor_preview: tuple[tuple[object, ...], NDArray[np.bool_]] | None = None
        self._coverage_cache: dict[tuple[object, ...], list[AnchorSpan]] = {}
        self.placement_view.role_chosen.connect(self._role_chosen)
        self.placement_view.anchor_mode_chosen.connect(self._anchor_mode_chosen)
        self.placement_view.anchor_before_mode_chosen.connect(self._anchor_before_mode_chosen)
        self.placement_view.modifier_infill_chosen.connect(self._modifier_infill_chosen)
        self.placement_view.modifier_walls_chosen.connect(self._modifier_walls_chosen)
        self.placement_view.surface_edited.connect(self._surface_edited)
        self.placement_view.surface_export_requested.connect(self._export_surface_step)
        marker = QtGui.QPixmap(10, 10)
        marker.fill(QtGui.QColor(ANCHOR_COLOR))
        self._anchor_icon = QtGui.QIcon(marker)
        self.settings_view = SettingsView(
            self.session,
            (Scope.PROCESS,),
            quick_access=True,
            pins=pinned_keys(self._prefs, self.session.catalog),
            advanced=self._prefs.advanced,
        )
        self.settings_view.layout_changed.connect(self.panel.refit)
        self.settings_view.values_changed.connect(self._refresh_presets)
        self.settings_view.values_changed.connect(self._drop_slice)
        self.settings_view.prefs_changed.connect(self._view_prefs_changed)
        process_body = _body(self.preset_rows[LayerKind.PROCESS], scope_switch)
        self.scope_pages = QtWidgets.QStackedWidget(process_body)
        self.scope_pages.addWidget(self.settings_view)
        self.scope_pages.addWidget(self.placement_view)
        process_layout = process_body.layout()
        if process_layout is not None:
            process_layout.addWidget(self.scope_pages)
        self.process = self.panel.add_section(PanelSection("Process", process_body))
        self._refresh_machine_fields()
        self._refresh_presets()

    # ------------------------------------------------------------------ presets
    def _refresh_presets(self) -> None:
        s = self.session
        for kind, preset_row in self.preset_rows.items():
            preset_row.set_presets(
                s.library.names(kind), s.selected(kind), modified=bool(s.edits(kind))
            )
        self.filament.set_summary(s.selected(LayerKind.FILAMENT))
        self.process.set_summary(
            s.selected(LayerKind.PROCESS) + (" (modified)" if s.edits(LayerKind.PROCESS) else "")
        )

    def choose_preset(self, kind: LayerKind, name: str) -> None:
        """Switch a preset, asking first if that would discard unsaved changes."""
        s = self.session
        if name == s.selected(kind):
            return
        if s.edits(kind):
            answer = confirm(
                self,
                "Discard changes?",
                f"{len(s.edits(kind))} changed setting(s) in \u201c{s.selected(kind)}\u201d "
                f"are not saved. Switch to \u201c{name}\u201d and discard them?",
            )
            if not answer:
                self._refresh_presets()
                return
        s.select(kind, name)
        self._after_preset_change()

    def edit_presets(self, kind: LayerKind) -> None:
        """Open the dialog with every setting of a printer or filament preset."""
        scope = Scope.MACHINE if kind is LayerKind.MACHINE else Scope.FILAMENT
        what = "Printer" if kind is LayerKind.MACHINE else "Filament"
        address = self._address_edit() if kind is LayerKind.MACHINE else None
        dialog = SettingsDialog(
            self,
            f"{what} settings: {self.session.selected(kind)}",
            self.session,
            (scope,),
            above=address_group(address, has_page=self._page_printer().has_page)
            if address is not None
            else None,
            finish=address.commit if address is not None else None,
        )
        dialog.view.text_defaults = self._builtin_gcode
        dialog.view.values_changed.connect(self._refresh_presets)
        dialog.save_clicked.connect(lambda: self.save_preset(kind, dialog))
        dialog.exec()
        self._after_preset_change()

    def _address_edit(self) -> AddressEdit:
        """The field for the current printer's web address; saves when it is left (ADR-0029)."""
        edit = AddressEdit(self._page_printer().address)
        edit.field.editingFinished.connect(edit.commit)
        edit.saved.connect(lambda url, m=self._machine_id: self._save_printer_address(m, url))
        return edit

    def _page_printer(self) -> PagePrinter:
        """What the Printers tab needs to know about the current printer."""
        machine_id = self._machine_id
        return PagePrinter(
            id=machine_id,
            name=entry_for(self._startup.system, machine_id).name,
            has_page=self._current_machine().post_processor.dialect == "klipper",
            address=printer_address(self._prefs, machine_id),
        )

    def _save_printer_address(self, machine_id: str, url: str) -> None:
        """Remember a printer's web address in the preferences, and show its page."""
        prefs = with_printer_address(self._prefs, machine_id, url)
        self._save_prefs(extensions=dict(prefs.extensions))
        self.printer_page.set_printer(self._page_printer())

    def _builtin_gcode(self, key: str) -> str:
        """The current printer's built-in start or end G-code, for the text editor.

        A user's copy of a built-in printer uses the built-in's templates, as the
        G-code writer does. Empty for the handshake (there is no built-in one) or
        a printer without templates.
        """
        machine = self._current_machine()
        try:
            templates = GcodeTemplates.builtin(machine.based_on or machine.id)
        except PostError:
            return ""
        if key == "machine_start_gcode":
            return templates.start
        if key == "machine_end_gcode":
            return templates.end
        return ""

    def save_preset(self, kind: LayerKind, parent: QtWidgets.QWidget | None = None) -> None:
        """Ask for a name and save the current settings of ``kind`` as a user preset."""
        owner = parent or self
        startup, s = self._startup, self.session
        if startup.user_dir is None:
            warn(owner, "Save preset", "There is no user folder to save into.")
            return
        default = (
            s.selected(kind)
            if not s.library.entry(kind, s.selected(kind)).builtin
            else f"{s.selected(kind)} (mine)"
        )
        name, ok = QtWidgets.QInputDialog.getText(
            owner, "Save preset", "Preset name:", text=default
        )
        name = name.strip()
        if not ok or not name:
            return
        existing = s.library.entries.get(kind, {}).get(name)
        if existing is not None and existing.builtin:
            warn(
                owner,
                "Save preset",
                f"\u201c{name}\u201d is a built-in preset. Choose another name.",
            )
            return
        if existing is not None and name != s.selected(kind):
            answer = confirm(owner, "Replace preset?", f"Replace your preset \u201c{name}\u201d?")
            if not answer:
                return
        preset = s.as_preset(kind, name)
        if existing is not None and name == s.selected(kind):
            # Saving over the selected user preset: keep its parent, merge the edits.
            current = existing.preset
            merged = dict(current.values)
            merged.update(s.edits(kind))
            preset = msgspec.structs.replace(current, values=merged)
        try:
            save_user_preset(preset, startup.user_dir, s.catalog, s.library)
        except (ValueError, SettingError, SettingsFileError) as exc:
            warn(owner, "Save preset", f"Could not save: {exc}")
            return
        s.set_library(load_preset_library(s.catalog, startup.user_dir))
        s.select(kind, name)
        self._after_preset_change()

    def _after_preset_change(self) -> None:
        self._drop_slice()
        self.settings_view.refresh_values()
        self._refresh_presets()
        self._save_prefs(presets=self.session.selected_names())

    # ------------------------------------------------------------------ prefs
    def _view_prefs_changed(self, pins: object, advanced: bool) -> None:
        if isinstance(pins, frozenset):
            self._save_prefs(pins=frozenset(str(k) for k in pins), advanced=advanced)

    def _save_prefs(
        self,
        *,
        pins: frozenset[str] | None = None,
        advanced: bool | None = None,
        presets: dict[str, str] | None = None,
        extensions: dict[str, object] | None = None,
    ) -> None:
        prefs = self._prefs
        if pins is not None:
            prefs = with_pins(prefs, pins)
        if advanced is not None:
            prefs = msgspec.structs.replace(prefs, advanced=advanced)
        if presets is not None:
            prefs = msgspec.structs.replace(prefs, presets=presets)
        if extensions is not None:
            prefs = msgspec.structs.replace(prefs, extensions=extensions)
        self._prefs = prefs
        if self._startup.user_dir is not None:
            try:
                save_prefs(prefs, self._startup.user_dir)
            except PrefsFileError as exc:
                log.warning("could not save preferences: %s", exc)

    # ------------------------------------------------------------------ project
    @property
    def project(self) -> Project:
        """The document as it is now."""
        return self.history.present

    def refresh_project(self) -> None:
        """Push the current project and selection into the viewport, list and card."""
        project = self.project
        if self._workspace == "Balance" and self.balance.part is None:
            self.show_workspace("Prepare")  # the part is gone; refreshes too
            return
        plates = [plate.bodies for plate in project.plates]
        # An edit of a plate that is being sliced, or waits for it, makes that pointless.
        run = [] if self._slicing is None else [self._slicing, *self._slice_queue]
        stopped = any(bodies not in plates for bodies in run)
        if stopped and self._let_go_of_slice():
            log.info("slicing stopped: a plate changed")
        self._slices = [s for s in self._slices if s.bodies in plates]
        bodies = project.plate.bodies
        self._prune_selection({b.id for b in bodies})
        self._show_plates()
        self._show_slice()  # after the plates: the toolpaths lie where those are
        self.viewport.set_bodies(
            bodies,
            self._selection_arg(),
            self._slope_limit_deg(),
            {i: p.bodies for i, p in enumerate(project.plates) if i != project.active},
        )
        self.object_list.blockSignals(True)
        self.object_list.clear()
        for body in bodies:
            item = QtWidgets.QListWidgetItem(body.name)
            if body.has_anchors:
                # An amber marker for bodies that are or carry anchors (S12).
                item.setIcon(self._anchor_icon)
                item.setToolTip(
                    "Anchor surface" if body.role is Role.ANCHOR else "Has anchor faces"
                )
            self.object_list.addItem(item)
        ids = [b.id for b in bodies]
        self.object_list.setCurrentRow(
            ids.index(self.selected_id) if self.selected_id in ids else -1
        )
        chosen = set(self.selected_ids)
        for row, body_id in enumerate(ids):
            self.object_list.item(row).setSelected(body_id in chosen)
        self.object_list.blockSignals(False)
        fit_list_height(self.object_list)
        several = len(project.plates) > 1
        on = f" on plate {project.active + 1}" if several else ""
        parts = "1 part" if len(bodies) == 1 else f"{len(bodies)} parts"
        self.objects.set_summary(f"{parts}{on}")
        self.remove_plate_action.setEnabled(several)
        name = self._project_path.name if self._project_path is not None else "untitled"
        self.setWindowTitle(f"{name}{'*' if self.dirty else ''} \u2014 Anticline")
        self.panel.refit()
        self._show_card(self.selected_id)
        has_selection = self.selected_id is not None
        self.scope_buttons["Objects"].setEnabled(has_selection)
        for key in ("handles", "lay_flat", "drop", "delete"):
            self.toolbar.buttons[key].setEnabled(has_selection)
        self.toolbar.buttons["anchor_face"].setEnabled(bool(bodies))
        self.viewport.set_handles(self._selection_arg() if self._handles_enabled else None)
        if has_selection and self.selected_id is not None:
            self.placement_view.show_body(
                self.project.plate.body(self.selected_id), self._slope_limit_deg()
            )
        if stopped:
            self.viewport.set_info([f"{SLICE_STOPPED} The plate changed."])
        if self._workspace == "Balance":
            self._show_one_part()

    def commit(self, project: Project) -> None:
        """Make ``project`` current (recorded for undo) and redraw.

        Context:
            ADR-0027: a part lies on the plate it is over. Bodies this edit placed over
            another plate move there in the same undo step, and the plate the selected
            part is on becomes the active one.
        """
        before = {b.id: b for b in self.project.bodies}
        placed = {b.id for b in project.bodies if before.get(b.id) is not b}
        project = settle(project, placed, self._bed_size_mm())
        if self.selected_id in placed:
            project = project.with_active(project.plate_index(self.selected_id))
        log.debug("edit: %d bodies on plate %d", len(project.plate.bodies), project.active + 1)
        self.history.push(project)
        self.refresh_project()

    def undo(self) -> None:
        """Go back one edit, on the plate it was made on."""
        before = self.project
        self.history.replace(showing_change(before, self.history.undo()))
        self.refresh_project()

    def redo(self) -> None:
        """Re-apply an undone edit, on the plate it was made on."""
        before = self.project
        self.history.replace(showing_change(before, self.history.redo()))
        self.refresh_project()

    # ------------------------------------------------------------------ plates (ADR-0027)
    def _bed_size_mm(self) -> tuple[float, float]:
        volume = self._current_machine().build_volume
        return volume.x_mm, volume.y_mm

    def _show_plates(self) -> None:
        """Lay out the plates in the viewport and show the active one's type in the panel."""
        project = self.project
        self.viewport.set_plates(self._plate_labels(), project.active)
        kind = offered_plate_type(self._current_machine(), project.plate.plate_type)
        self.plate_combo.blockSignals(True)
        self.plate_combo.setCurrentIndex(self.plate_combo.findData(kind))
        self.plate_combo.blockSignals(False)

    def _frame_plates(self) -> None:
        """Show all plates at once, beside the settings panel that floats over the canvas."""
        self.viewport.frame_plates(VIEWPORT_INSET + self.panel.width())

    def _plate_labels(self) -> list[str]:
        """The text under each plate; a project's only plate is named if the user named it."""
        project, machine = self.project, self._current_machine()
        several = len(project.plates) > 1
        return [
            plate_label(
                machine, plate.plate_type, project.plate_label(i) if several else plate.name
            )
            for i, plate in enumerate(project.plates)
        ]

    def activate_plate(self, index: int) -> None:
        """Work on another plate: the one that is edited, sliced and exported from now on.

        Not an edit: there is nothing to undo or to save.
        """
        if index == self.project.active:
            return
        self.arm_lay_flat(False)
        self.arm_anchor_face(False)
        self.selected_id = None
        self.history.replace(self.project.with_active(index))
        self.refresh_project()
        self.set_scope("Global")

    def add_plate(self) -> None:
        """Add an empty plate after the others and work on it (undoable).

        Parts beside the bed that lie where the new plate comes move onto it.
        """
        if len(self.project.plates) >= MAX_PLATES:
            inform(self, "Plates", f"A project can have {MAX_PLATES} plates at most.")
            return
        project = self.project.with_new_plate()
        everything = {b.id for b in project.bodies}
        project = settle(project, everything, self._bed_size_mm(), onto=project.active)
        self.selected_id = None
        self.commit(project)
        self._frame_plates()
        self.set_scope("Global")

    def remove_plate(self) -> None:
        """Remove the active plate with everything on it (undoable)."""
        if len(self.project.plates) == 1:
            return
        self.selected_id = None
        self.commit(self.project.without_plate(self.project.active))
        self.set_scope("Global")

    def rename_plate(self) -> None:
        """Ask for the active plate's name; an empty one brings its number back (undoable)."""
        project = self.project
        name, ok = QtWidgets.QInputDialog.getText(
            self,
            "Rename plate",
            "Name of this plate (empty: its number)",
            text=project.plate.name,
        )
        if ok:
            name = clean_text(name, MAX_PLATE_NAME_CHARS)
            self.commit(project.with_plate(dataclasses.replace(project.plate, name=name)))

    def delete_selected(self) -> None:
        """Remove the selected bodies (one undoable step)."""
        plate = self.project.plate
        for body_id in self.selected_ids:
            plate = plate.without(body_id)
        if plate is not self.project.plate:
            self.commit(self.project.with_plate(plate))

    def copy_selected(self) -> None:
        """Copy the selected bodies (Ctrl+C); Paste places copies (owner, 2026-12-06).

        Bodies are immutable, so keeping the bodies themselves is a safe copy. A copy
        shares the original's embedded source file and keeps its role, anchors and
        modes. Without a selection the clipboard keeps what it had.
        """
        if self.selected_ids:
            plate = self.project.plate
            self._clipboard = tuple(plate.body(i) for i in self.selected_ids)

    def paste(self) -> None:
        """Place copies of the copied bodies beside them and select them (Ctrl+V, undoable).

        Each paste goes the copied group's footprint width plus ``PASTE_GAP_MM`` to the
        right of the previous one, so repeated pastes line up instead of stacking, and
        the copies keep their places relative to each other. On another plate than the
        originals', the first copy goes to the same place as on theirs. A copy that ends
        up off the bed is left out of the slice, with a warning.
        """
        originals = self._clipboard
        if not originals:
            return
        plate = self.project.plate
        lows, highs = zip(*(b.world_bounds() for b in originals), strict=True)
        shift = float(max(h[0] for h in highs) - min(lo[0] for lo in lows)) + PASTE_GAP_MM
        elsewhere = {b.id for p in self.project.plates if p is not plate for b in p.bodies}
        if {b.id for b in originals} <= elsewhere:
            shift = 0.0  # the originals are on another plate: nothing here to stack on
        taken = {b.id for b in self.project.bodies}
        copies: list[Body] = []
        for original in originals:
            body_id = self._new_id("body", taken)
            taken.add(body_id)
            copies.append(
                dataclasses.replace(
                    original.with_transform(original.transform.translated((shift, 0.0, 0.0))),
                    id=body_id,
                )
            )
            plate = plate.with_body(copies[-1])
        self.selected_id = copies[-1].id
        self._also_selected = [c.id for c in copies[:-1]]
        self.commit(self.project.with_plate(plate))
        # As placed: a copy over another plate now has that plate's coordinates.
        self._clipboard = tuple(self.project.body(c.id) for c in copies)

    def duplicate_selected(self) -> None:
        """Copy and paste the selected bodies in one step (Ctrl+D)."""
        if self.selected_id is not None:
            self.copy_selected()
            self.paste()

    # ------------------------------------------------------------------ jobs
    def _start_job(
        self, work: Callable[[], Any], done: Callable[[Any], None], message: str
    ) -> bool:
        """Run ``work`` on a background thread, then ``done(result)`` on the UI thread.

        The thread is a daemon, so closing the window never waits for it; an import
        worker it started dies with this process (SEC-019).
        """
        if self._job is not None:
            return False
        job: concurrent.futures.Future[Any] = concurrent.futures.Future()

        def run() -> None:
            if not job.set_running_or_notify_cancel():
                return
            try:
                job.set_result(work())
            except BaseException as exc:  # handed to the UI thread, which reports it
                job.set_exception(exc)

        self._job, self._job_done = job, done
        self._job_cancel = threading.Event()
        self._job_started = time.perf_counter()
        self._progress = message
        log.debug("job started: %s", message)
        threading.Thread(target=run, name="anticline-job", daemon=True).start()
        self.viewport.set_info([message])
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.BusyCursor)
        self.top_bar.mark.set_busy(True)  # the logo is the loading indicator
        self._job_timer.start()
        return True

    def _poll_job(self) -> None:
        job, done = self._job, self._job_done
        if job is None or done is None or not job.done():
            return
        self._end_job()
        log.debug("job finished after %.2f s", time.perf_counter() - self._job_started)
        try:
            result = job.result()
        except Exception as exc:  # job boundary: report anything unexpected
            log.exception("background job failed")
            warn(self, "Anticline", f"Something went wrong: {clean_text(str(exc), 300)}")
            self.refresh_project()
            return
        done(result)

    def _end_job(self) -> None:
        """Forget the current job and clear every sign of it: cursor, logo, stop link."""
        self._job_timer.stop()
        self._job, self._job_done, self._slicing = None, None, None
        self._progress = ""
        QtWidgets.QApplication.restoreOverrideCursor()
        self.top_bar.mark.set_busy(False)
        self.viewport.set_stop_link(False)

    def _let_go_of_slice(self) -> bool:
        """Stop the running slice, if there is one, and free the window at once.

        Context:
            Issue #3: slicing only notices a stop between its steps, and planning
            supports took a minute on a laptop, with the logo still moving and
            "Stopping…" on screen. The result isn't wanted any more, so nobody has
            to wait for it: the thread ends by itself and its result is dropped. The
            next slice starts only after it has ended (``_start_slice``), so two never
            compete for memory. Plates that waited for their turn (Slice all) are
            dropped too; plates already sliced keep their results.

        Returns:
            True if a slice was running.
        """
        job, started = self._job, self._job_started
        if self._slicing is None or job is None:
            return False
        self._job_cancel.set()
        self._ending_slice = job
        self._slice_queue, self._slice_all_problems = [], None
        self._end_job()

        def ended(future: concurrent.futures.Future[Any]) -> None:  # on the slicing thread
            error = future.exception()
            log.debug("stopped slice ended after %.2f s", time.perf_counter() - started)
            if error is not None:
                log.error("a stopped slice failed", exc_info=error)

        job.add_done_callback(ended)
        return True

    def _shortcut(self, key: str, action: Callable[[], object]) -> None:
        """Run an editing shortcut, unless it makes no sense in the view for balancing."""
        if self._workspace != "Balance" or key not in NOT_WHILE_BALANCING:
            action()

    def _escape(self) -> None:
        """Esc: leave lay flat or anchor picking, stop a slice or opening a project.

        While a part is being balanced it stops that first, then leaves the view.
        """
        if self._workspace == "Balance" and self._slicing is None:
            self.show_workspace("Prepare")
            return
        self.arm_lay_flat(False)
        self.arm_anchor_face(False)
        self._stop_slicing()
        self._job_cancel.set()

    def _replace_sources(self, sources: Mapping[str, Path], names: Mapping[str, str]) -> None:
        """Swap the source map, deleting session copies nothing refers to any more."""
        keep = {self._session_folder(p) for p in sources.values()}
        for old in self._sources.values():
            folder = self._session_folder(old)
            if folder is not None and folder not in keep:
                shutil.rmtree(folder, ignore_errors=True)
        self._sources = dict(sources)
        self._source_names = dict(names)

    def _session_folder(self, path: Path) -> Path | None:
        """The top-level session sub-folder holding ``path``, or None if not ours."""
        try:
            relative = path.relative_to(self._session_dir)
        except ValueError:
            return None
        return self._session_dir / relative.parts[0] if len(relative.parts) > 1 else None

    # ------------------------------------------------------------------ import
    def import_models(self) -> None:
        """Ask for files and an up axis, then import them in the background."""
        if self._job is not None:
            return
        paths, _filter = QtWidgets.QFileDialog.getOpenFileNames(
            self, "Import models", "", IMPORT_FILTER
        )
        if not paths:
            return
        choice, ok = QtWidgets.QInputDialog.getItem(
            self, "Import models", "Which axis points up in these files?", UP_AXIS_CHOICES, 0, False
        )
        if not ok:
            return
        up_axis: Literal["Z", "Y"] = "Y" if choice.startswith("Y") else "Z"
        files = [Path(p) for p in paths]
        self._start_job(
            lambda: _import_all(files, up_axis),
            self._imports_done,
            f"Importing {len(files)} file(s)\u2026",
        )

    def _imports_done(self, results: list[tuple[Path, ImportResult | str]]) -> None:
        problems: list[str] = []
        project = self.project
        plate = project.plate
        machine = self._current_machine()
        centre = (machine.build_volume.x_mm / 2, machine.build_volume.y_mm / 2)
        last_id: str | None = None
        for path, outcome in results:
            if isinstance(outcome, str):
                problems.append(outcome)
                continue
            source_id = self._new_id("src", self._sources)
            try:
                # Keep the original name (display only) in a folder of its own.
                folder = self._session_dir / source_id
                folder.mkdir()
                self._sources[source_id] = Path(shutil.copyfile(path, folder / path.name))
            except OSError as exc:
                problems.append(
                    f"{path.name}: imported, but not kept for saving ({exc.strerror or exc})"
                )
            bodies = []
            taken = {b.id for b in (*project.bodies, *plate.bodies)}
            for index, imported in enumerate(outcome.bodies):
                body_id = self._new_id("body", taken)
                taken.add(body_id)
                solid = imported.kind == "solid"
                bodies.append(
                    body_from_mesh(
                        body_id,
                        imported.name,
                        imported.mesh,
                        kind=BodyKind.SOLID if solid else BodyKind.SURFACE,
                        role=Role.PART if solid else Role.ANCHOR,
                        face_ids=imported.face_ids,
                        source=SourceRef(source_id, index, outcome.up_axis),
                    )
                )
            for body in place_group(bodies, *centre):
                plate = plate.with_body(body)
                last_id = body.id
        if last_id is not None:
            self.selected_id = last_id
            self.commit(project.with_plate(plate))
        else:
            self.refresh_project()
        if problems:
            warn(self, "Import", "\n\n".join(problems))

    # ------------------------------------------------------------------ generated surfaces
    def add_surface(self, shape: Shape) -> None:
        """Add a generated anchor surface (ADR-0021), fitted to the selected part.

        With a part selected, the surface covers its footprint plus a margin at its
        mid-height (``fit_to_part``); otherwise it is 40 x 40 mm at the bed's centre,
        10 mm up. Either way its steepest slope stays under the printer's limit. The
        new surface is selected, so its shape fields show at once.
        """
        plate = self.project.plate
        limit = self._slope_limit_deg()
        part = plate.body(self.selected_id) if self.selected_id is not None else None
        if part is not None and part.role is Role.PART and part.generated is None:
            spec, placement = fit_to_part(shape, part, limit)
        else:
            volume = self._current_machine().build_volume
            spec = default_spec(shape, 40.0, 40.0, limit)
            placement = Transform.identity().with_translation(
                (volume.x_mm / 2.0, volume.y_mm / 2.0, 10.0)
            )
        body_id = self._new_id("surface", {b.id for b in self.project.bodies})
        body = surface_body(spec, body_id).with_transform(placement)
        self.commit(self.project.with_plate(plate.with_body(body)))
        self.select(body_id)

    def _surface_edited(self, key: str, value: float) -> None:
        """A shape field of the selected generated surface changed: rebuild it (undoable)."""
        body_id = self.selected_id
        if body_id is None:
            return
        body = self.project.plate.body(body_id)
        if body.generated is None:
            return
        try:
            spec = with_parameter(body.generated, key, value)
        except ValueError as exc:
            warn(self, "Surface", f"That value can't be used: {exc}")
            self.refresh_project()
            return
        self.commit(self.project.edit_body(body_id, lambda b: with_spec(b, spec)))

    def _export_surface_step(self) -> None:
        """Save the selected generated surface as a STEP file, placed as on the bed."""
        body_id = self.selected_id
        if body_id is None:
            return
        body = self.project.plate.body(body_id)
        if body.generated is None:
            return
        name, _filter = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export surface as STEP", f"{body.name}.step", "STEP files (*.step *.stp)"
        )
        if not name:
            return
        from anticline.io.step_export import StepExportError, export_surface_step

        try:
            export_surface_step(body.generated, body.transform, Path(name), body.name)
        except (OSError, StepExportError) as exc:
            warn(self, "Export STEP", f"The STEP file could not be written: {exc}")
            return
        inform(self, "Export STEP", f"Saved {Path(name).name}.")

    def _new_id(self, prefix: str, taken: Collection[str]) -> str:
        """The next ``<prefix>-<n>`` id not in ``taken`` (ids from opened files may be anything)."""
        while True:
            self._counter += 1
            candidate = f"{prefix}-{self._counter}"
            if candidate not in taken:
                return candidate

    # ------------------------------------------------------------------ project files
    @property
    def dirty(self) -> bool:
        """True if the project changed since it was opened or saved."""
        return self.project != self._saved_project  # equal if only another plate is active

    def _settings_doc(self) -> SettingsDoc:
        s = self.session
        return SettingsDoc(
            presets=s.selected_names(),
            # Printer G-code stays out of project files (SEC-045): it lives in the
            # user's printer presets, and a project's copy would be refused on open.
            edits={
                kind.value: {k: v for k, v in s.edits(kind).items() if k not in MACHINE_GCODE_KEYS}
                for kind in PRESET_KINDS
                if any(k not in MACHINE_GCODE_KEYS for k in s.edits(kind))
            },
        )

    def _project_to_save(self) -> Project:
        """The project as saved: for the printer in the panel, with plate types it has."""
        machine = self._current_machine()
        plates = tuple(
            dataclasses.replace(p, plate_type=offered_plate_type(machine, p.plate_type))
            for p in self.project.plates
        )
        return dataclasses.replace(self.project, plates=plates, machine_id=self._machine_id)

    def _restore_settings(self, settings: SettingsDoc) -> list[str]:
        """Apply a project's presets and edits, replacing the current ones.

        ``project_codec.apply_settings`` does it, the same as ``anticline slice``.
        """
        return apply_settings(self.session, settings)

    def _restore_machine(self, machine_id: str) -> list[str]:
        """Select the project's printer in the panel, if known."""
        index = self.machine_combo.findData(machine_id)
        if index < 0:
            return [f"Printer {machine_id!r} is not set up here; kept the current one"]
        self.machine_combo.setCurrentIndex(index)
        return []

    def save_project(self) -> bool:
        """Save to the current file, or ask for one (Ctrl+S). Returns True if saved."""
        if self._project_path is None:
            return self.save_project_as()
        return self._write_project(self._project_path)

    def save_project_as(self) -> bool:
        """Ask for a file name and save (Ctrl+Shift+S)."""
        name, _filter = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save project", "untitled" + PROJECT_SUFFIX, PROJECT_FILTER
        )
        if not name:
            return False
        path = Path(name)
        if path.suffix.lower() != PROJECT_SUFFIX:
            path = path.with_name(path.name + PROJECT_SUFFIX)
        return self._write_project(path)

    def _write_project(self, path: Path) -> bool:
        try:
            skipped = save_project_file(
                path,
                self._project_to_save(),
                self._sources,
                self._settings_doc(),
                self._source_names,
            )
        except ProjectFileError as exc:
            warn(self, "Save project", str(exc))
            return False
        self._project_path = path
        self._saved_project = self.project
        self.refresh_project()
        if skipped:
            warn(self, "Save project", "\n".join(skipped))
        return True

    def open_project(self) -> None:
        """Ask for a ``.anticline`` file and open it in the background (Ctrl+O)."""
        if self._job is not None or not self._may_replace_plate():
            return
        name, _filter = QtWidgets.QFileDialog.getOpenFileName(
            self, "Open project", "", PROJECT_FILTER
        )
        if name:
            self.open_project_path(Path(name), ask=False)

    def _may_replace_plate(self) -> bool:
        """True unless the project has unsaved changes and the user says no."""
        return not (
            self.dirty
            and self.project.bodies
            and not confirm(
                self,
                "Open project",
                "The current project has unsaved changes. Open another one anyway?",
            )
        )

    def open_project_path(self, path: Path, *, ask: bool = True) -> None:
        """Open the project at ``path`` in the background.

        Context:
            Used by Open (after its dialog) and at start-up for a project passed on
            the command line, which is how Windows opens a double-clicked
            ``.anticline`` file once the installer has associated it. The file is
            untrusted and is read in the import worker like any opened project.

        Args:
            path: The project file.
            ask: Ask first if the current project has unsaved changes.
        """
        if self._job is not None or (ask and not self._may_replace_plate()):
            return
        if path.suffix.lower() != PROJECT_SUFFIX or not path.is_file():
            warn(self, "Open project", f"{clean_text(path.name, 80)} is not a project file.")
            return
        try:
            folder = Path(tempfile.mkdtemp(prefix="open-", dir=self._session_dir))
        except OSError as exc:
            warn(self, "Open project", f"No room to unpack the project ({exc.strerror or exc})")
            return
        self._start_job(
            lambda: _open_safely(path, folder, self._job_cancel),
            lambda result: self._opened(path, folder, result),
            f"Opening {clean_text(path.name, 80)}\u2026 (Esc stops)",
        )

    def _opened(self, path: Path, folder: Path, result: OpenedProject | str) -> None:
        if isinstance(result, str):
            shutil.rmtree(folder, ignore_errors=True)
            warn(self, "Open project", result)
            self.refresh_project()
            return
        problems = list(result.warnings)
        # The old plate and its undo history go, so its sources can too.
        self._replace_sources(result.sources, result.source_names)
        problems += self._restore_machine(result.project.machine_id)
        problems += self._restore_settings(result.settings)
        self._after_preset_change()
        several = max(len(p.plates) for p in (self.project, result.project)) > 1
        self.history = History(result.project)
        self._saved_project = result.project
        self._project_path = path
        self.selected_id = None
        self.refresh_project()
        if several:  # the view was for other plates than these
            self._frame_plates()
        self.set_scope("Global")
        if problems:
            warn(self, "Open project", "\n".join(problems))

    def new_project(self) -> None:
        """Start an empty plate (Ctrl+N), asking first if there are unsaved changes."""
        if self._job is not None:
            return
        if (
            self.dirty
            and self.project.bodies
            and not confirm(
                self,
                "New project",
                "The current project has unsaved changes. Start a new one anyway?",
            )
        ):
            return
        empty = Project(
            plates=(Plate(plate_type=self.project.plate.plate_type),),
            machine_id=self.project.machine_id,
        )
        # Session copies belong to the old plate; files outside the session stay.
        outside = {k: v for k, v in self._sources.items() if self._session_folder(v) is None}
        self._replace_sources(outside, {})
        several = len(self.project.plates) > 1
        self.history = History(empty)
        self._saved_project = empty
        self._project_path = None
        self.selected_id = None
        self.refresh_project()
        if several:
            self._frame_plates()
        self.set_scope("Global")

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:  # noqa: N802
        self.printer_page.close_page()
        self._job_cancel.set()
        self._job_timer.stop()
        self._session.close()
        super().closeEvent(event)

    # ------------------------------------------------------------------ selection
    @property
    def selected_id(self) -> str | None:
        """The primary selected body: the one the Objects panel and face tools edit."""
        return self._primary

    @selected_id.setter
    def selected_id(self, body_id: str | None) -> None:
        """Select just ``body_id`` (or nothing): setting the primary drops the others."""
        self._primary = body_id
        self._also_selected = []

    @property
    def selected_ids(self) -> list[str]:
        """Every selected body, the primary last (empty when nothing is selected)."""
        if self._primary is None:
            return []
        return [*self._also_selected, self._primary]

    def _selection_arg(self) -> str | tuple[str, ...] | None:
        """The selection as the viewport takes it: one id, several, or None."""
        ids = self.selected_ids
        if not ids:
            return None
        return ids[0] if len(ids) == 1 else tuple(ids)

    def _prune_selection(self, present: Collection[str]) -> None:
        """Forget selected bodies that are gone; the last remaining one becomes primary."""
        kept = [i for i in self.selected_ids if i in present]
        self._primary = kept[-1] if kept else None
        self._also_selected = kept[:-1]

    def select(self, body_id: str | None) -> None:
        """Select a body (or nothing) and switch the panel to Objects (or back to Global).

        A body on another plate makes that plate active first.
        """
        project = self.project
        if body_id is not None and body_id not in {b.id for b in project.plate.bodies}:
            elsewhere = [
                i for i, p in enumerate(project.plates) if body_id in {b.id for b in p.bodies}
            ]
            if elsewhere:
                self.history.replace(project.with_active(elsewhere[0]))
        self.selected_id = body_id
        if body_id is None:
            self.arm_lay_flat(False)
        self.refresh_project()
        self.set_scope("Objects" if self.selected_id is not None else "Global")

    def _set_selection(self, ids: list[str]) -> None:
        """Select ``ids`` (the last is primary) and show them."""
        self._primary = ids[-1] if ids else None
        self._also_selected = ids[:-1]
        if not ids:
            self.arm_lay_flat(False)
        self.refresh_project()
        self.set_scope("Objects" if self.selected_id is not None else "Global")

    def _picked_extend(self, body_id: str | None, triangle: int | None) -> None:
        """Shift+click: add the body to the selection, or take it out if it's in.

        The face tools (anchor faces, lay flat) take Shift+clicks as plain clicks,
        and Shift+click on empty space leaves the selection alone. A selection is on one
        plate, so a part on another plate is selected alone.
        """
        if self._workspace == "Balance":
            self.balance.picked(body_id, triangle)
            return
        if self._anchor_armed or self._lay_flat_armed:
            self._picked(body_id, triangle)
            return
        if body_id is None:
            return
        if self.project.plate_index(body_id) != self.project.active:
            self.select(body_id)
            return
        ids = self.selected_ids
        self._set_selection([i for i in ids if i != body_id] if body_id in ids else [*ids, body_id])

    def select_all(self) -> None:
        """Select every body on the plate (Ctrl+A)."""
        self._set_selection([b.id for b in self.project.plate.bodies])

    def _picked(self, body_id: str | None, triangle: int | None) -> None:
        if self._workspace == "Balance":
            self.balance.picked(body_id, triangle)
            return
        if self._anchor_armed:
            # Anchor face: a click on a face toggles it; a click on nothing ends.
            if body_id is None or triangle is None:
                self.arm_anchor_face(False)
                return
            if self.project.plate_index(body_id) != self.project.active:
                self.select(body_id)  # it is on another plate: go there first
            self.selected_id = body_id
            self._toggle_anchor(body_id, triangle)
            self.viewport.set_info(["Anchor face: click faces to mark or unmark them", "Esc ends"])
            return
        if self._lay_flat_armed:
            # Lay flat: the click picks a face of the selected part; clicks elsewhere cancel.
            selected = self.selected_id
            if body_id is not None and body_id == selected and triangle is not None:
                self.commit(self.project.edit_body(body_id, lambda b: lay_flat(b, triangle)))
            self.arm_lay_flat(False)
            return
        self.select(body_id)

    def _toggle_anchor(self, body_id: str, triangle: int) -> None:
        """Mark the face under ``triangle`` as an anchor, or unmark it (undoable)."""
        limit = self._anchor_slope_limit_deg()
        self.commit(
            self.project.edit_body(
                body_id, lambda b: toggle_anchor_face(b, triangle, max_slope_deg=limit)
            )
        )

    # ------------------------------------------------------------------ right-click menu
    def _right_clicked(self, body_id: str | None, triangle: int | None, x: float, y: float) -> None:
        """Open the menu for what was right-clicked; ``x``, ``y`` are canvas px."""
        entries = self.menu_entries(body_id, triangle)
        where = self.viewport.widget.mapToGlobal(QtCore.QPoint(round(x), round(y)))
        show_menu(self, entries, where)

    def menu_entries(self, body_id: str | None, triangle: int | None) -> list[Entry | None]:
        """What the right-click menu offers; None is a separating line.

        Context:
            Owner (2026-12-30). A right click selects like a click does, except that a
            click on one of several selected parts keeps them all, so the menu can act
            on the whole selection. The face entries are about the one face under the
            pointer, so they are only there for a single part.

        Args:
            body_id: The part under the pointer, or None for the bed or nothing.
            triangle: The triangle of it, or None if that isn't known.

        Returns:
            The entries, empty where there is nothing to do (the Preview).
        """
        if self._workspace != "Prepare":
            return []
        self.arm_lay_flat(False)
        self.arm_anchor_face(False)
        if body_id is None:
            several = len(self.project.plates) > 1
            return [
                Entry("Paste", self.paste, "Ctrl+V", enabled=bool(self._clipboard)),
                Entry(
                    "Select all",
                    self.select_all,
                    "Ctrl+A",
                    enabled=bool(self.project.plate.bodies),
                ),
                Entry("Import models…", self.import_models, "Ctrl+I"),
                None,
                Entry("Add plate", self.add_plate),
                Entry("Rename plate…", self.rename_plate),
                Entry("Remove plate", self.remove_plate, enabled=several),
            ]
        if body_id not in self.selected_ids:
            self.select(body_id)
        entries: list[Entry | None] = []
        single = self.project.body(body_id) if len(self.selected_ids) == 1 else None
        if single is not None and triangle is not None:
            entries += self._face_entries(body_id, triangle)
        if single is not None and single.role is Role.PART and single.kind is BodyKind.SOLID:
            entries.append(Entry("Balance…", lambda: self.balance_part(body_id, triangle)))
        entries += [
            Entry("Drop to plate", self._drop_selected),
            None,
            Entry("Copy", self.copy_selected, "Ctrl+C"),
            Entry("Duplicate", self.duplicate_selected, "Ctrl+D"),
            Entry("Delete", self.delete_selected, "Delete"),
        ]
        return entries

    def _face_entries(self, body_id: str, triangle: int) -> list[Entry | None]:
        """The entries about the face that was right-clicked."""
        body = self.project.body(body_id)

        def flat() -> None:
            self.commit(self.project.edit_body(body_id, lambda b: lay_flat(b, triangle)))

        entries: list[Entry | None] = [Entry("Lay this face flat", flat)]
        if body.role is Role.PART:  # an anchor surface is an anchor everywhere already
            region = anchor_region(body, triangle, max_slope_deg=self._anchor_slope_limit_deg())
            marked = bool(body.anchor_mask()[region].all())
            text = "Unmark this anchor face" if marked else "Mark this face as an anchor"
            entries.append(Entry(text, lambda: self._toggle_anchor(body_id, triangle)))
        return entries

    # ------------------------------------------------------------------ balancing (ADR-0030)
    def _build_balance(self, tokens: Tokens) -> None:
        """The panel for balancing one part, in place of the settings while that is open."""
        self.balance_window = FloatingPanel(self, self.viewport.widget, tokens)
        self.balance_panel = BalancePanel()
        self.balance_section = self.balance_window.add_section(
            PanelSection("Balance", self.balance_panel)
        )
        self.tracker.add_follower(self.balance_window, ("Balance",))
        self.balance = BalanceView(
            self.balance_panel,
            Host(
                plate=lambda: self.project.plate,
                inputs=self._balance_inputs,
                busy=lambda: self._job is not None,
                run=self._run_balancing,
                keep=lambda body: self.commit(self.project.edit_body(body.id, lambda _old: body)),
                leave=lambda: self.show_workspace("Prepare"),
                show_axis=lambda ends, center: self.viewport.set_axis(ends, center),
                refit=self.balance_window.refit,
            ),
        )
        self._camera_before: dict[str, Any] | None = None
        """Where the camera was before the view for balancing was opened."""

    def balance_part(self, body_id: str, triangle: int | None = None) -> None:
        """Open the view for balancing a part ("Balance…" in the right-click menu).

        Args:
            body_id: The part; it is on the active plate, since a right click selects it.
            triangle: The triangle under the pointer. On a round face, its center line is
                the first choice for the axis.
        """
        self._camera_before = self.viewport.camera_state
        body = self.project.body(body_id)
        self.balance_section.set_summary(clean_text(body.name, 40))
        self.balance.part_id = body_id
        self.show_workspace("Balance")
        self.viewport.frame_body(body, VIEWPORT_INSET + self.balance_window.width())
        self.balance.open(body, triangle)

    def _balance_inputs(self) -> Inputs | str:
        """What slicing a part needs from the settings and the printer, or a message."""
        values, machine = self.session.resolved().values, self._current_machine()
        try:
            settings, post = SliceSettings.from_values(values), PostSettings.from_values(values)
        except (KeyError, TypeError, ValueError) as exc:
            return f"The settings can't be used for slicing: {exc}"
        limits = machine_limits(machine)
        return Inputs(
            settings.with_machine_limits(limits.min_layer_mm),
            machine.toolheads[0].nozzle_diameter_mm,
            limits.slope_limit_deg,
            post.filament_density_g_cm3 * post.flow_ratio / 1000.0,
        )

    def _run_balancing(
        self, work: Work, done: Callable[[Balanced | Spin | str], None], message: str
    ) -> bool:
        """Slice one part in the background; it can be stopped like slicing a plate."""

        def job(stop: Callable[[], bool]) -> Balanced | Spin | str:
            try:
                return work(stop)
            except SliceCancelled:
                return SLICE_STOPPED

        def finished(outcome: Balanced | Spin | str) -> None:
            done(outcome)
            self._show_card(self.selected_id)

        return self._start_slicing(job, finished, message, self.project.plate.bodies)

    def _show_one_part(self) -> None:
        """Only the part that is being balanced, on an otherwise empty plate."""
        body = self.balance.part
        if body is None:
            return
        self.viewport.set_plates([self._plate_labels()[self.project.active]])
        self.viewport.set_bodies([body], None, None, {})
        self.viewport.set_handles(None)
        self.balance.refresh()

    # ------------------------------------------------------------------ placement
    def set_scope(self, scope: str) -> None:
        """Show the process settings (Global) or the selected part's placement (Objects)."""
        objects = scope == "Objects" and self.selected_id is not None
        self.scope_buttons["Objects" if objects else "Global"].setChecked(True)
        current, hidden = (
            (self.placement_view, self.settings_view)
            if objects
            else (self.settings_view, self.placement_view)
        )
        # A stacked widget is as tall as its tallest page; ignore the hidden one so the
        # panel fits what is shown.
        hidden.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Ignored
        )
        current.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Preferred
        )
        self.scope_pages.setCurrentWidget(current)
        self.scope_pages.adjustSize()
        self.panel.refit()

    def _placement_edited(self, key: str, value: float) -> None:
        body_id = self.selected_id
        if body_id is None:
            return
        body = self.project.plate.body(body_id)
        current = placement_values(body)
        v = {**current, key: value}  # the fields as they read now, one of them edited
        try:
            if key in ("x", "y"):
                edited = set_position(body, v["x"], v["y"])
            elif key == "z":
                edited = set_position(body, v["x"], v["y"], v["z"])
            elif key in SCALE_KEYS:
                # Uniform on: all three axes follow the edited one's ratio.
                factors = scale_factors(
                    [current[k] for k in SCALE_KEYS],
                    key,
                    value,
                    uniform=self.placement_view.uniform,
                )
                edited = set_scale(body, factors)
            else:
                edited = set_rotation(body, (v["rx"], v["ry"], v["rz"]))
        except ValueError as exc:
            warn(self, "Placement", str(exc))
            self.refresh_project()
            return
        self.commit(self.project.edit_body(body_id, lambda _b: edited))

    def set_handles_enabled(self, enabled: bool) -> None:
        """Show (or hide) the on-canvas handles on the selected part."""
        self._handles_enabled = enabled
        self.viewport.set_handles(self.selected_id if enabled else None)

    def _handles_moved(self, body_id: str, matrix: NDArray[np.float64]) -> None:
        """A handle drag finished: record the new placement (undoable)."""
        try:
            transform = Transform(matrix)
        except ValueError as exc:
            warn(self, "Handles", f"That placement isn't valid ({exc}); it was undone.")
            self.refresh_project()
            return
        self.commit(self.project.edit_body(body_id, lambda b: b.with_transform(transform)))

    def _group_moved(self, matrices: Mapping[str, NDArray[np.float64]]) -> None:
        """A handle drag on several bodies finished: record their placements (one undo step)."""
        project = self.project
        try:
            for body_id, matrix in matrices.items():
                project = project.edit_body(body_id, _placed_at(Transform(matrix)))
        except ValueError as exc:
            warn(self, "Handles", f"That placement isn't valid ({exc}); it was undone.")
            self.refresh_project()
            return
        self.commit(project)

    def _drop_selected(self) -> None:
        """Drop every selected body onto the plate (one undoable step)."""
        project = self.project
        for body_id in self.selected_ids:
            project = project.edit_body(body_id, drop_to_plate)
        if project is not self.project:
            self.commit(project)

    def arm_anchor_face(self, armed: bool) -> None:
        """Arm (or end) anchor picking: each click on a part's face toggles it (S12).

        Context:
            Owner-agreed controls (2026-12-05): arm the tool, click a face; it stays
            armed for more faces until Esc, a click on empty space, or the button.
            Arming it ends Lay flat, and the other way round.
        """
        has_bodies = bool(self.project.plate.bodies)
        self._anchor_armed = armed and has_bodies
        if self._anchor_armed and self._lay_flat_armed:
            self.arm_lay_flat(False)
        button = self.toolbar.buttons["anchor_face"]
        button.blockSignals(True)
        button.setChecked(self._anchor_armed)
        button.blockSignals(False)
        if self._anchor_armed:
            self.viewport.set_info(["Anchor face: click faces to mark or unmark them", "Esc ends"])
        else:
            self._clear_anchor_preview()
            self._show_card(self.selected_id)

    def _anchor_slope_limit_deg(self) -> float | None:
        """Steepest slope anchor picks on meshes grow onto (degrees); None: flat region.

        From the user's preferences (Preferences > Selection) and the selected
        printer's layer-slope limit; see ``selection_slope_limit_deg``.
        """
        selection = anchor_selection_prefs(self._prefs)
        return selection_slope_limit_deg(
            selection.expand, selection.slope_limit_deg, self._slope_limit_deg()
        )

    def _hovered_face(self, body_id: str | None, triangle: int | None) -> None:
        """Hover with the anchor-face tool armed: preview the region a click toggles.

        Context:
            Owner request (2026-12-20): the preview shows the whole pick, including
            the growth across gentle edges up to the slope limit, so the user sees what
            a click will mark before clicking. The viewport throttles hover events
            (``HOVER_INTERVAL_S``); the region is recomputed only when the hovered
            triangle, the body's mesh or placement, or the limit changes.
        """
        if self._workspace == "Balance":
            self._hovered_round(body_id, triangle)
            return
        if not self._anchor_armed or body_id is None or triangle is None:
            self._clear_anchor_preview()
            return
        try:
            body = self.project.body(body_id)
        except KeyError:
            self._clear_anchor_preview()
            return
        if not 0 <= triangle < len(body.mesh.faces):
            self._clear_anchor_preview()
            return
        limit = self._anchor_slope_limit_deg()
        key: tuple[object, ...] = (
            body_id,
            triangle,
            id(body.mesh),
            body.transform.matrix.tobytes(),
            limit,
        )
        if self._anchor_preview is not None and self._anchor_preview[0] == key:
            return
        region = anchor_region(body, triangle, max_slope_deg=limit)
        self._anchor_preview = (key, region)
        self.viewport.set_anchor_preview(body_id, region)

    def _hovered_round(self, body_id: str | None, triangle: int | None) -> None:
        """While a part is balanced: tint the round face that a click would take the axis of."""
        body = self.balance.part
        found = None
        if body is not None and body_id == body.id and triangle is not None:
            found = self.balance.cylinder(body, triangle)
        if found is None:
            self.viewport.set_anchor_preview(None, None)
        else:
            self.viewport.set_anchor_preview(body_id, found.region)

    def _clear_anchor_preview(self) -> None:
        """Remove the anchor-face hover preview, if one is shown."""
        if self._anchor_preview is None:
            return
        self._anchor_preview = None
        self.viewport.set_anchor_preview(None, None)

    # ------------------------------------------------------------------ preferences
    def open_preferences(self) -> None:
        """The gear in the top bar: edit the user preferences."""
        updates = update_prefs(self._prefs)
        dialog = PreferencesDialog(
            self,
            anchor_selection_prefs(self._prefs),
            self._slope_limit_deg(),
            updates.at_startup,
        )
        if dialog.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            self.set_anchor_selection(dialog.selection())
            # Read again: an answer from GitHub may have come in while this was open.
            self._save_updates(
                msgspec.structs.replace(
                    update_prefs(self._prefs), at_startup=dialog.check_updates()
                )
            )

    def _save_updates(self, updates: UpdatePrefs) -> None:
        """Remember what the update check knows (ADR-0028)."""
        self._save_prefs(extensions=dict(with_update_prefs(self._prefs, updates).extensions))

    def set_anchor_selection(self, selection: AnchorSelectionPrefs) -> None:
        """Store the anchor selection preferences (saved to the preferences file)."""
        prefs = with_anchor_selection(self._prefs, selection)
        self._save_prefs(extensions=dict(prefs.extensions))
        self._clear_anchor_preview()  # the next hover shows the new reach

    def _role_chosen(self, role: str) -> None:
        """The Role dropdown changed: record it for the selected body (undoable)."""
        body_id = self.selected_id
        if body_id is None:
            return
        if self.project.plate.body(body_id).generated is not None:
            self.refresh_project()  # generated surfaces are always anchors (ADR-0021)
            return
        try:
            chosen = Role(role)
        except ValueError:
            return
        values = self.session.resolved().values
        density = values.get("sparse_infill_density_pct")
        pattern = values.get("sparse_infill_pattern")
        walls = values.get("wall_loops")

        def apply(body: Body) -> Body:
            changed = set_role(body, chosen)
            if chosen is Role.MODIFIER and changed.infill_density_pct is None:
                # A new modifier starts from the plate's own infill (S19).
                changed = set_modifier_infill(
                    changed,
                    float(density) if isinstance(density, int | float) else None,
                    pattern if isinstance(pattern, str) else None,
                )
            if chosen is Role.MODIFIER and changed.wall_loops is None:
                changed = set_modifier_walls(
                    changed, int(walls) if isinstance(walls, int | float) else None
                )
            return changed

        self.commit(self.project.edit_body(body_id, apply))

    def _modifier_infill_chosen(self, density_pct: float, pattern: str) -> None:
        """The modifier's Infill fields changed: record them (undoable, S19)."""
        body_id = self.selected_id
        if body_id is None:
            return
        self.commit(
            self.project.edit_body(body_id, lambda b: set_modifier_infill(b, density_pct, pattern))
        )

    def _modifier_walls_chosen(self, walls: int) -> None:
        """The modifier's Walls field changed: record it (undoable, S19)."""
        body_id = self.selected_id
        if body_id is None:
            return
        self.commit(self.project.edit_body(body_id, lambda b: set_modifier_walls(b, walls)))

    def _anchor_mode_chosen(self, mode: str) -> None:
        """The After-anchor dropdown changed: record it for the selected body (undoable)."""
        body_id = self.selected_id
        if body_id is None:
            return
        try:
            chosen = AnchorMode(mode)
        except ValueError:
            return
        self.commit(self.project.edit_body(body_id, lambda b: set_anchor_mode(b, chosen)))

    def _anchor_before_mode_chosen(self, mode: str) -> None:
        """The Before-anchor dropdown changed: record it for the selected body (undoable)."""
        body_id = self.selected_id
        if body_id is None:
            return
        try:
            chosen = AnchorBeforeMode(mode)
        except ValueError:
            return
        self.commit(self.project.edit_body(body_id, lambda b: set_anchor_before_mode(b, chosen)))

    def arm_lay_flat(self, armed: bool) -> None:
        """Arm (or cancel) lay flat: the next click on a face of the selected part."""
        self._lay_flat_armed = armed and self.selected_id is not None
        if self._lay_flat_armed and self._anchor_armed:
            self.arm_anchor_face(False)  # one picking tool at a time
        self.placement_view.set_lay_flat_armed(self._lay_flat_armed)
        button = self.toolbar.buttons["lay_flat"]
        button.blockSignals(True)
        button.setChecked(self._lay_flat_armed)
        button.blockSignals(False)
        if self._lay_flat_armed:
            self.viewport.set_info(["Lay flat: click a face of the selected part", "Esc cancels"])
        else:
            self._show_card(self.selected_id)

    def _hovered(self, body_id: str | None) -> None:
        # The card shows the hovered body while nothing is selected (ui-spec).
        if self.selected_id is None:
            self._show_card(body_id)

    def _list_selection_changed(self) -> None:
        """The list's selection changed: select those bodies; the current row is primary."""
        bodies = self.project.plate.bodies
        rows = sorted(i.row() for i in self.object_list.selectedIndexes())
        rows = [r for r in rows if 0 <= r < len(bodies)]
        current = self.object_list.currentRow()
        if current in rows:  # the clicked row is the primary: put it last
            rows = [r for r in rows if r != current] + [current]
        self._set_selection([bodies[r].id for r in rows])

    def _show_card(self, body_id: str | None) -> None:
        if self._workspace == "Preview":
            self.viewport.set_info(self._preview_card())  # slice numbers, not parts
            return
        if self._workspace == "Balance":  # its panel has the numbers
            self.viewport.set_info([self._progress] if self._slicing is not None else None)
            return
        if body_id is None:
            self.viewport.set_info([self._progress] if self._slicing is not None else None)
            return
        if len(self.selected_ids) > 1:
            self.viewport.set_info(self._group_card())
            return
        try:
            body = self.project.body(body_id)
        except KeyError:
            self.viewport.set_info(None)
            return
        lines = info_card_lines(body, self._slope_limit_deg())
        lines += self._validation_lines(body)
        self.viewport.set_info(lines)

    def _show_app_menu(self) -> None:
        """The logo's menu: Report a bug, Check for updates, and the folders of both logs."""
        menu = QtWidgets.QMenu(self)
        menu.addAction("Report a bug…", QtGui.QKeySequence("Ctrl+Shift+B"), self.report_bug)
        menu.addAction("Check for updates", self.updates.now)
        menu.addSeparator()
        menu.addAction("Open the bug reports folder", lambda: self._open_data_folder(REPORT_FOLDER))
        menu.addAction(
            "Open the debug log folder", lambda: self._open_folder(local_data_dir() / "logs")
        )
        mark = self.top_bar.mark
        menu.exec(mark.mapToGlobal(QtCore.QPoint(0, mark.height() + 4)))

    def _open_data_folder(self, name: str) -> None:
        """Show a folder in the per-user data folder (made if missing)."""
        self._open_folder(user_data_dir() / name)

    def _open_folder(self, folder: Path) -> None:
        """Show ``folder`` in the file browser (made if missing)."""
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            warn(self, "Anticline", f"The folder couldn't be made: {exc}")
            return
        if not open_folder(folder):
            inform(self, "Anticline", f"The folder is:\n{folder}")

    def report_bug(self) -> None:
        """Ask for a bug description and save it with the recent debug log (Ctrl+Shift+B).

        Context:
            Owner request (2026-12-06). The report is a dated text file in the
            per-user ``bug reporting`` folder (``core.debuglog``); nothing is sent.
        """
        ring = current_ring()
        dialog = BugReportDialog(
            self,
            user_data_dir() / REPORT_FOLDER,
            ring.lines if ring is not None else list,
            self._bug_context(),
            rules=machine_rules(extra_literals=self._project_name_literals()),
        )
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted or dialog.saved_path is None:
            return
        log.info("bug report saved: %s", dialog.saved_path.name)
        if confirm(
            self,
            "Report a bug",
            f"Saved as {dialog.saved_path.name} in\n{dialog.saved_path.parent}\n\nOpen the folder?",
        ):
            open_folder(dialog.saved_path.parent)

    def _project_name_literals(self) -> tuple[tuple[str, str], ...]:
        """The open project's file name and stem, each to be shown as ``<project>``.

        Context:
            A project name can be private ("Dad's surprise gift"), so a GitHub issue
            never carries it. Stems under 3 characters are skipped: replacing "a"
            everywhere would wreck the text and protect nothing.
        """
        if self._project_path is None:
            return ()
        literals = [(self._project_path.name, "<project>")]
        if len(self._project_path.stem) >= 3:
            literals.append((self._project_path.stem, "<project>"))
        return tuple(literals)

    def _bug_context(self) -> dict[str, str]:
        """App state for a bug report: GPU, machine, project, plate, slice, selection."""
        plate = self.project.plate
        return {
            "GPU": self._gpu_label,
            "Machine": self._machine_id,
            "Project": self._project_path.name if self._project_path is not None else "untitled",
            "Workspace": self._workspace,
            "Plate": f"{self.project.active + 1} of {len(self.project.plates)}",
            "Bodies": f"{len(plate.bodies)} ({len(self.selected_ids)} selected)",
            "Sliced": "yes" if self._slice is not None else "no",
        }

    def _group_card(self) -> list[str]:
        """The info card for several selected bodies: how many, and their combined size."""
        plate = self.project.plate
        bounds = [plate.body(i).world_bounds() for i in self.selected_ids]
        lows = np.array([b[0] for b in bounds], dtype=np.float64)
        highs = np.array([b[1] for b in bounds], dtype=np.float64)
        size = highs.max(axis=0) - lows.min(axis=0)
        return [
            f"{len(bounds)} parts selected",
            f"{size[0]:.2f} × {size[1]:.2f} × {size[2]:.2f} mm together",
            f"The panel edits {plate.body(self.selected_ids[-1]).name}",
            "Shift+click adds or removes a part",
        ]

    def _validation_lines(self, body: Body) -> list[str]:
        """S13 warnings for the card: part overhangs, and free anchors outside parts.

        Context:
            Owner decisions (2026-12-05): overhangs on parts are a warning only (no
            supports yet); the part of a free anchor outside every part is warned
            about and ignored. The coverage test builds solids, so it is cached per
            placement of the anchor and the parts.
        """
        lines: list[str] = []
        if body.role is Role.PART and body.kind is BodyKind.SOLID:
            bed_mm = machine_limits(self._current_machine()).bed_mm
            if off_bed_reason(body, bed_mm) is not None:
                lines.append(OFF_BED_LINE)
            stats = overhang_stats(body)
            if stats is not None:
                lines.append(overhang_card_line(stats))
            if body.has_anchors:  # anchor faces must cover the part (S13)
                lines += span_card_lines(self._cached_spans(body, [body]))
            return lines
        if body.role is not Role.ANCHOR:
            return lines
        plate = self.project.plates[self.project.plate_index(body.id)]
        parts = [b for b in printable_bodies(plate) if b.id != body.id]
        spans = self._cached_spans(body, parts)
        if not spans:
            return ["Warning: not inside any part; ignored when slicing"]
        return span_card_lines(spans) or [f"Spans {', '.join(s.part_name for s in spans)}"]

    def _cached_spans(self, anchor: Body, parts: list[Body]) -> list[AnchorSpan]:
        """``anchor_spans`` cached per placement of the anchor and the parts."""
        key = (
            anchor.id,
            anchor.transform.matrix.tobytes(),
            anchor.anchor_faces,
            anchor.anchor_triangles,
            tuple((p.id, p.transform.matrix.tobytes(), id(p.mesh)) for p in parts),
        )
        spans = self._coverage_cache.get(key)
        if spans is None:
            if len(self._coverage_cache) > COVERAGE_CACHE_SIZE:
                self._coverage_cache.clear()
            spans = anchor_spans(anchor, parts)
            self._coverage_cache[key] = spans
        return spans

    def _slope_limit_deg(self) -> float | None:
        """The toolhead's layer-slope limit (S6), or None if not measured."""
        cone = machine_cone(self._current_machine())
        return cone.max_layer_slope_deg if cone is not None else None

    def _current_machine(self) -> MachineConfig:
        return machine_for(self._startup.system, self._machine_id, self._startup.library.configs)

    def _refresh_machine_fields(self) -> None:
        machine = self._current_machine()
        self.plate_combo.blockSignals(True)
        self.plate_combo.clear()
        for plate in machine.plates:
            self.plate_combo.addItem(plate.label, plate.name)
        self.plate_combo.blockSignals(False)
        self.nozzle_combo.clear()
        for head in machine.toolheads:
            self.nozzle_combo.addItem(f"{head.nozzle_diameter_mm:g} mm")
        self.printer.set_summary(entry_for(self._startup.system, self._machine_id).name)
        self.printer_page.set_printer(self._page_printer())

    def _machine_changed(self, index: int) -> None:
        """Switch to another printer; slices, finished or running, were for the old one."""
        stopped = self._slicing is not None
        self._drop_slice()
        self._machine_id = str(self.machine_combo.itemData(index))
        self._refresh_machine_fields()
        machine = self._current_machine()
        self.viewport.set_machine(machine, self._plate_labels(), self.project.active)
        if self._toolhead_loaded:
            self._show_toolhead_for(machine)  # its head and clearance cone, not the last one's
        self.refresh_project()  # the slope limit and the info card depend on the printer
        if stopped:
            self.viewport.set_info([f"{SLICE_STOPPED} The printer changed."])

    def _show_toolhead_for(self, machine: MachineConfig) -> None:
        """Give the viewport ``machine``'s head graphic and clearance cone.

        The realistic head if there is one (``head_look``). Otherwise the CAD model for
        the A1 mini, and the head parts in the config, or a flat stand-in, for other
        machines (``toolhead.head_meshes``).
        """
        self.viewport.set_toolhead(
            head_look(machine) or head_meshes(machine, self._toolhead_model),
            clearance_cone_mesh(machine),
        )

    def _plate_changed(self, index: int) -> None:
        """Another plate type was chosen for the active plate (undoable, saved with it)."""
        kind = self.plate_combo.itemData(index)
        if isinstance(kind, str):
            plate = dataclasses.replace(self.project.plate, plate_type=kind)
            self.commit(self.project.with_plate(plate))

    def show_workspace(self, name: str) -> None:
        """Switch the main area to Prepare, Preview or Printers.

        Preview reuses the Prepare page's canvas in preview mode: toolpath lines
        instead of parts, the "show up to" bar instead of the panel and toolbar. The view
        for balancing one part ("Balance") is a side room of Prepare without its own tab.
        """
        leaving = self._workspace == "Balance" and name != "Balance"
        if leaving:
            if self._slicing is not None:
                self._let_go_of_slice()
            self.balance.close()
            self.viewport.set_anchor_preview(None, None)
        self._workspace = name
        self.pages.setCurrentIndex(self._page_index[name])
        self.top_bar.set_workspace("Prepare" if name == "Balance" else name)
        self.tracker.set_workspace(name)
        self.viewport.set_preview(name == "Preview")
        if name == "Preview":
            self.arm_lay_flat(False)
        if name == "Printers":
            self.printer_page.open()
        else:
            self.printer_page.leave()
        self.refresh_project()
        if leaving and self._camera_before is not None:
            self.viewport.restore_camera(self._camera_before)
            self._camera_before = None

    # ------------------------------------------------------------------ slicing (S7, S8-lite)
    def _build_preview_bar(self, tokens: Tokens) -> None:
        """The Preview workspace's floating bar: a "show up to" slider.

        Context:
            S8-lite (owner, 2026-12-05): scrub the toolpath by print order, as
            ADR-0005 asks (no layer slider). The bar is a separate floating window
            like the plate toolbar, because nothing may sit over the canvas.
        """
        bar = FloatingToolbar(self, self.viewport.widget, tokens)
        label = QtWidgets.QLabel("Show up to", bar)
        label.setContentsMargins(6, 0, 4, 0)
        bar.row.addWidget(label)
        self.preview_slider = LayerSlider(bar)
        self.preview_slider.setFixedWidth(360)
        self.preview_slider.setRange(0, 0)
        self.preview_slider.setToolTip(
            "Drag to show the print up to that point in print order. The mouse wheel "
            "and Up/Down step a layer; Ctrl+wheel and Left/Right step a move; Home/End jump"
        )
        self.preview_slider.setAccessibleName("Show up to")
        self.preview_slider.valueChanged.connect(self.viewport.show_up_to)
        bar.row.addWidget(self.preview_slider)
        # S17: colour the toolpath by feature, bead height or flow, so thickness
        # transitions on curved layers can be reviewed before printing.
        self.color_combo = NoWheelComboBox(bar)
        for value, text in PREVIEW_COLOR_CHOICES:
            self.color_combo.addItem(text, value)
        self.color_combo.setToolTip(
            "Colour the toolpath by feature, by bead height (layer thickness at each point), "
            "or by flow (mm3/s). Purple is low, yellow is high; the card shows the range."
        )
        self.color_combo.setAccessibleName("Color by")
        self.color_combo.activated.connect(
            lambda index: self.set_color_mode(str(self.color_combo.itemData(index)))
        )
        bar.row.addWidget(self.color_combo)
        # S6: the print head and its measured clearance cone at the slider's point.
        self.toolhead_button = QtWidgets.QToolButton(bar)
        self.toolhead_button.setText("Toolhead")
        self.toolhead_button.setCheckable(True)
        self.toolhead_button.setAutoRaise(True)
        self.toolhead_button.setToolTip(
            "Show the print head and its clearance cone at the Show-up-to point. The cone "
            "is the measured clearance from the machine config; the head is a picture only."
        )
        self.toolhead_button.toggled.connect(self._toolhead_toggled)
        bar.row.addWidget(self.toolhead_button)
        self.center_button = QtWidgets.QToolButton(bar)
        self.center_button.setText("Center of mass")
        self.center_button.setCheckable(True)
        self.center_button.setAutoRaise(True)
        self.center_button.setToolTip(
            "Show where the weight of each part and of the whole plate is centered, worked "
            "out from the printed lines (walls and infill as sliced, without brim and "
            "supports). The large mark is the whole plate."
        )
        self.center_button.toggled.connect(self._centers_toggled)
        bar.row.addWidget(self.center_button)
        self._masses: tuple[PlateSlice, list[Mass | None]] | None = None
        """The active slice's part masses, once worked out (``_part_masses``)."""
        self._toolhead_loaded = False
        self._toolhead_model: list[TriMesh] = []  # the A1 mini CAD head, once loaded
        # Optional start-up preload (owner, 2026-12-05: the first open stalled).
        # A daemon thread of its own, so it never blocks Slice, Open or Import.
        self._toolhead_preload: concurrent.futures.Future[list[TriMesh] | str] | None = None
        self._toolhead_timer = QtCore.QTimer(self)
        self._toolhead_timer.setInterval(200)
        self._toolhead_timer.timeout.connect(self._poll_toolhead_preload)
        self.preview_bar = bar
        self.tracker.add_follower(bar, ("Preview",))
        # The estimate box goes below the bar, which can reach the top-right corner.
        bar_bottom = VIEWPORT_INSET + bar.sizeHint().height() - 2 * SHADOW_MARGIN
        self.viewport.set_estimate_top(bar_bottom + VIEWPORT_INSET)

    def _centers_toggled(self, _on: bool) -> None:
        """Show or hide the centers of mass (the Preview bar's button)."""
        self._show_centers()
        if self._workspace == "Preview":
            self.viewport.set_info(self._preview_card())

    def _part_masses(self) -> list[tuple[Body, Mass]]:
        """The active slice's parts with their masses, worked out when first needed.

        Context:
            About a second for a plate of a million moves, so it isn't done for every
            slice, only while "Center of mass" is on.
        """
        sliced = self._shown
        if sliced is None:
            return []
        bodies = printable_bodies(Plate(bodies=sliced.bodies))
        if self._masses is None or self._masses[0] is not sliced:
            self._masses = (sliced, part_masses(sliced.result.toolpath, bodies))
        found = zip(bodies, self._masses[1], strict=True)
        return [(body, mass) for body, mass in found if mass is not None]

    def _show_centers(self) -> None:
        """Mark the active plate's centers of mass, if "Center of mass" is on."""
        masses = [m for _body, m in self._part_masses()] if self.center_button.isChecked() else []
        whole = total_mass(masses) if len(masses) > 1 else None
        self.viewport.set_centers(
            np.array([m.center_mm for m in masses], dtype=np.float64).reshape(-1, 3),
            whole.center_mm if whole is not None else None,
        )

    def _center_lines(self) -> list[str]:
        """The card's lines on the centers of mass, if "Center of mass" is on."""
        if not self.center_button.isChecked():
            return []
        try:
            post = PostSettings.from_values(self.session.resolved().values)
        except TypeError:  # the settings can't be used; slicing says so
            return []
        return center_lines(
            [(body.name, mass) for body, mass in self._part_masses()],
            post.filament_density_g_cm3,
            post.flow_ratio,
        )

    def set_color_mode(self, mode: str) -> None:
        """Recolour the Preview toolpath (``COLOR_MODES``), keeping the Show-up-to point."""
        if mode not in COLOR_MODES or mode == self._color_mode:
            return
        self._color_mode = mode
        index = self.color_combo.findData(mode)
        if index >= 0 and index != self.color_combo.currentIndex():
            self.color_combo.blockSignals(True)
            self.color_combo.setCurrentIndex(index)
            self.color_combo.blockSignals(False)
        self._show_slice()
        if self._workspace == "Preview":
            self.viewport.set_info(self._preview_card())

    def preload_toolhead(self) -> None:
        """Start importing the print-head graphic in the background (at start-up).

        Context:
            The CAD model takes a couple of seconds to import through the worker,
            and its first draw builds GPU pipelines; doing both at start-up makes
            the Toolhead toggle instant. ``_poll_toolhead_preload`` picks up the
            result on the UI thread.
        """
        if self._toolhead_loaded or self._toolhead_preload is not None:
            return
        future: concurrent.futures.Future[list[TriMesh] | str] = concurrent.futures.Future()

        def run() -> None:
            if not future.set_running_or_notify_cancel():
                return
            try:
                future.set_result(load_toolhead_model())
            except BaseException as exc:  # reported on the UI thread
                future.set_exception(exc)

        self._toolhead_preload = future
        threading.Thread(target=run, name="anticline-toolhead", daemon=True).start()
        self._toolhead_timer.start()

    def _poll_toolhead_preload(self) -> None:
        """Hand a finished preload to the viewport (UI thread)."""
        future = self._toolhead_preload
        if future is None or not future.done():
            return
        self._toolhead_timer.stop()
        try:
            result = future.result()
        except Exception as exc:  # never fatal: Preview just lacks the picture
            log.warning("toolhead preload failed: %s", exc)
            result = "the print-head model couldn't be loaded"
        self._toolhead_ready(result, self._current_machine(), refresh=False)
        self.viewport.warm_up_toolhead()

    def _toolhead_toggled(self, on: bool) -> None:
        """Show or hide the print head in Preview, loading it if needed.

        Context:
            Normally the model was preloaded at start-up. If the preload is still
            running, the head appears as soon as it finishes. Without a preload
            (tests), it is loaded on first use as a background job.
        """
        if not on or self._toolhead_loaded:
            self.viewport.set_toolhead_enabled(on)
            return
        if self._toolhead_preload is not None:
            return  # still loading: _toolhead_ready shows it when done
        machine = self._current_machine()
        started = self._start_job(
            load_toolhead_model,
            lambda result: self._toolhead_ready(result, machine),
            "Loading the print head…",
        )
        if not started:  # busy with another job: try again later
            self.toolhead_button.blockSignals(True)
            self.toolhead_button.setChecked(False)
            self.toolhead_button.blockSignals(False)

    def _toolhead_ready(
        self, result: list[TriMesh] | str, machine: MachineConfig, *, refresh: bool = True
    ) -> None:
        """Hand the loaded print head (or just the cone) to the viewport."""
        self._toolhead_model = result if isinstance(result, list) else []
        if isinstance(result, str):
            log.info("toolhead: %s", result)
        self._show_toolhead_for(machine)
        self._toolhead_loaded = True
        self.viewport.set_toolhead_enabled(self.toolhead_button.isChecked())
        if refresh:
            self.refresh_project()

    def slice_now(self) -> None:
        """Slice the active plate in the background (Slice plate, Ctrl+R), then show Preview."""
        if self._job is None:
            self._slice_all_problems = None
            self._start_slice(self.project.active)

    def slice_all(self) -> None:
        """Slice every plate that has parts on it, one after the other, then show Preview.

        Context:
            Owner (2026-12-28): "Slice all" is the second option of the Slice button,
            like in Orca. Plates that are already sliced are skipped. A plate that
            can't be sliced doesn't stop the others; the problems are shown at the end.
        """
        if self._job is not None:
            return
        filled = [plate.bodies for plate in self.project.plates if plate.bodies]
        if not filled:
            warn(self, "Slice all", "There is nothing on the plates.")
            return
        self._slice_all_problems = []
        done = [s.bodies for s in self._slices]
        self._slice_queue = [bodies for bodies in filled if bodies not in done]
        self._slice_next()

    def _slice_next(self) -> None:
        """Slice the next plate of Slice all, or wrap up if there is none left."""
        project = self.project
        if self._slice_queue:
            bodies = self._slice_queue.pop(0)
            # An edit of a waiting plate ends the run, so the plate is still there.
            self._start_slice([plate.bodies for plate in project.plates].index(bodies))
            return
        problems, self._slice_all_problems = self._slice_all_problems or [], None
        if self._slice_of(project.plate) is None:
            # Show a plate that has something to show.
            sliced = [i for i, p in enumerate(project.plates) if self._slice_of(p) is not None]
            if sliced:
                self.activate_plate(sliced[0])
        if self._slices:
            self.show_workspace("Preview")
        if problems:
            warn(self, "Slice all", "\n\n".join(problems))

    def _start_slice(self, index: int) -> None:
        """Slice one plate of the project in the background; ``_sliced`` gets the result."""
        project = self.project.with_active(index)
        try:
            settings = SliceSettings.from_values(self.session.resolved().values)
        except (KeyError, TypeError) as exc:
            self._slice_queue, self._slice_all_problems = [], None
            warn(self, "Slice", f"The settings can't be used for slicing: {exc}")
            return
        try:
            post: PostSettings | None = PostSettings.from_values(self.session.resolved().values)
        except (KeyError, TypeError, ValueError):
            post = None  # no estimate box; slicing itself doesn't need these settings
        machine = self._current_machine()
        started = time.perf_counter()

        def job(
            stop: Callable[[], bool],
        ) -> tuple[SliceResult, SafetyReport, PrintEstimate | None] | str:
            outcome = _slice_and_check(project.plate, settings, machine, stop)
            if isinstance(outcome, str):
                return outcome
            return (*outcome, _estimate_safely(outcome[0].toolpath, machine, post))

        which = f" plate {index + 1}" if self._slice_all_problems is not None else ""
        self._start_slicing(
            job,
            lambda outcome: (
                self._sliced(
                    project, outcome[0], outcome[1], time.perf_counter() - started, outcome[2]
                )
                if isinstance(outcome, tuple)
                else self._sliced(project, outcome)
            ),
            f"Slicing{which}\u2026",
            project.plate.bodies,
        )

    def _start_slicing(
        self,
        work: Callable[[Callable[[], bool]], Any],
        done: Callable[[Any], None],
        message: str,
        bodies: tuple[Body, ...],
    ) -> bool:
        """``_start_job`` for work that slices: it shows the stop link and can be dropped.

        Args:
            work: Run in the background; it is given "should I stop?".
            done: As for ``_start_job``. It isn't called if the work was stopped.
            message: As for ``_start_job``.
            bodies: The plate it is about: an edit of that plate stops the work.

        Returns:
            False if another job is running.
        """
        # The job's own cancel event: "[stop slicing]" sets it (_stop_slicing).
        cancel = threading.Event()
        previous = self._ending_slice

        def job() -> Any:
            if previous is not None:  # a stopped slice that hasn't noticed yet
                concurrent.futures.wait([previous])
            return work(cancel.is_set)

        if not self._start_job(job, done, message):
            return False
        self._ending_slice = None
        self._job_cancel = cancel
        self._slicing = bodies
        self.viewport.set_stop_link(True)
        return True

    def _maybe_celebrate(self, project: Project) -> None:
        """Confetti on the first slice with an anchor, once per install (owner, 2026-12-19).

        Remembered under ``CELEBRATED_KEY`` in the preferences' ``extensions``, which
        older versions keep untouched, so no schema change is needed. Skipped (but
        still remembered) when Windows animations are off.
        """
        if self._prefs.extensions.get(CELEBRATED_KEY):
            return
        if not any(body.has_anchors for body in project.plate.bodies):
            return
        if animations_enabled():
            self.viewport.celebrate()
        self._save_prefs(extensions={**self._prefs.extensions, CELEBRATED_KEY: True})

    def _stop_slicing(self) -> None:
        """The "[stop slicing]" link was clicked: stop the slice (owner, 2026-12-06)."""
        if not self._let_go_of_slice():
            return
        log.info("slicing stopped by the user")
        self.refresh_project()
        self.viewport.set_info([SLICE_STOPPED])

    def _sliced(
        self,
        project: Project,
        result: SliceResult | str,
        report: SafetyReport | None = None,
        seconds: float | None = None,
        estimate: PrintEstimate | None = None,
    ) -> None:
        """Keep a finished slice and show it, or say why it failed.

        Args:
            project: The project as it was sliced; its active plate is the sliced one.
            result: The slice, or a message.
            report: The export gate's safety report (S10).
            seconds: How long slicing and the gate took, for the Preview card (owner
                wishlist, 2026-12-06).
            estimate: Print time and filament for the box in the viewport's top-right
                corner; None hides it.
        """
        problems, bodies = self._slice_all_problems, project.plate.bodies
        if result == SLICE_STOPPED:
            self._slice_queue, self._slice_all_problems = [], None
            self.refresh_project()
            self.viewport.set_info([SLICE_STOPPED])
            return
        if isinstance(result, str):
            log.info("slice refused: %s", result)
            if problems is None:
                warn(self, "Slice", result)
            else:
                name = clean_text(project.plate_label(project.active), MAX_PLATE_NAME_CHARS)
                problems.append(f"{name}: {result}")
        else:
            log.info(
                "sliced: %d layers, %d moves in %s s, safety %s",
                result.layer_count,
                len(result.toolpath),
                "?" if seconds is None else f"{seconds:.2f}",
                "ok" if report is None or report.ok else f"{report.total} unsafe moves",
            )
            if all(plate.bodies != bodies for plate in self.project.plates):
                return  # the plate changed while slicing; the result is already stale
            self._slices = [s for s in self._slices if s.bodies != bodies]
            self._slices.append(PlateSlice(bodies, result, report, seconds, estimate))
            self._left_out = ""  # a new slice says again what it leaves out
            self._maybe_celebrate(project)
        if problems is not None:
            self._slice_next()
        elif not isinstance(result, str) and self.project.plate.bodies == bodies:
            self.show_workspace("Preview")  # refreshes too
            return
        self.refresh_project()

    @property
    def _slice(self) -> SliceResult | None:
        """The active plate's slice, as shown in Preview, or None."""
        return self._shown.result if self._shown is not None else None

    def _slice_of(self, plate: Plate) -> PlateSlice | None:
        """The finished slice of a plate as it is now, or None."""
        return next((s for s in self._slices if s.bodies == plate.bodies), None)

    def _show_slice(self) -> None:
        """Put the slices of all plates on the canvas, or clear what was there.

        Context:
            Owner (2026-12-28): Preview shows every sliced plate at once. The slider, the
            estimate box, the info card and the print head are about the active one; the
            other plates are shown complete.
        """
        self.top_bar.set_outputs(
            sliced=bool(self._slices), models=bool(printable_bodies(self.project.plate))
        )
        self._show_left_out()
        project = self.project
        others = {i: self._slice_of(plate) for i, plate in enumerate(project.plates)}
        sliced = others.pop(project.active)
        there = {i: s for i, s in others.items() if s is not None}
        toolpaths = {i: s.result.toolpath for i, s in there.items()}
        toolpath = sliced.result.toolpath if sliced is not None else None
        self.viewport.set_toolpath(
            toolpath,
            self._color_mode,
            toolpaths,
            self._value_range([*([] if toolpath is None else [toolpath]), *toolpaths.values()]),
        )
        # Red marks where a toolpath is unsafe (export refuses it, S10).
        self.viewport.set_violations(
            unsafe_points(sliced), {i: unsafe_points(s) for i, s in there.items()}
        )
        changed = sliced is not self._shown
        self._shown = sliced
        self._show_centers()
        estimate = sliced.estimate if sliced is not None else None
        plate = project.plate_label(project.active) if len(project.plates) > 1 else ""
        self.viewport.set_estimate(
            estimate_lines(estimate, plate) if estimate is not None else None
        )
        if not changed:  # the slider stays where it was
            self.viewport.show_up_to(self.preview_slider.value())
            return
        count = self.viewport.toolpath_segment_count
        self.preview_slider.blockSignals(True)
        self.preview_slider.setRange(0, count)
        self.preview_slider.setValue(count)
        self.preview_slider.blockSignals(False)
        self.preview_slider.set_stops(
            layer_stops(toolpath) if toolpath is not None else np.zeros(0, dtype=np.int64)
        )

    def _value_range(self, toolpaths: list[Toolpath]) -> tuple[float, float] | None:
        """What the colours span over all plates shown; worked out again only if needed."""
        mode, known, span = self._ramp
        same = len(known) == len(toolpaths) and all(
            a is b for a, b in zip(known, toolpaths, strict=True)
        )
        if mode != self._color_mode or not same:
            span = color_range(toolpaths, self._color_mode)
            self._ramp = (self._color_mode, toolpaths, span)
        return span

    def _show_left_out(self) -> None:
        """Say in the notice strip which parts the slices leave out, or no longer balance.

        Not a popup (owner, 2026-12-28). It stays until those slices are gone or the
        user closes it, and comes back only if there is something new to say.
        """
        project = self.project
        lines = []
        for i, plate in enumerate(project.plates):
            sliced = self._slice_of(plate)
            for text in slice_warnings(sliced.result) if sliced is not None else ():
                where = f"{project.plate_label(i)}: " if len(project.plates) > 1 else ""
                lines.append(clean_text(where + text, 500))
        message = "\n".join(lines)
        if message != self._left_out:
            self._left_out = message
            self.notice.show_text(message)

    def export_air_print(self) -> None:
        """Save the S11 air-print test of the current slice (Export air-print test).

        Context:
            The first thing to run on the printer (docs/test-prints/s11-first-print.md):
            the same file as ``export_gcode`` but with the print raised by
            ``AIR_PRINT_LIFT_MM``, nothing extruded and the bed unheated.
        """
        self.export_gcode(air=True)

    def export_gcode(self, air: bool = False) -> None:
        """Save the active plate's slice as plain ``.gcode`` (Export, Ctrl+E).

        Context:
            S9 (fast path, owner 2026-12-05). Needs an up-to-date slice: editing
            the plate or the settings drops it, so the file always
            matches what Preview shows. The G-code writer runs the safety gate
            first and refuses unsafe toolpaths (S10-lite). Generation and writing
            run in the background; the file name is asked for first.
        """
        if self._job is not None:
            return
        result = self._slice
        if result is None:
            warn(self, "Export G-code", "Slice the plate first (Slice plate, Ctrl+R).")
            return
        try:
            settings = PostSettings.from_values(self.session.resolved().values)
        except TypeError as exc:
            warn(self, "Export G-code", f"The settings can't be used: {exc}")
            return
        project = self.project
        proposed = plate_gcode_path(
            Path(self._export_stem() + ("-air-test.gcode" if air else ".gcode")),
            project.active,
            len(project.plates),
        )
        name, _filter = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Export air-print test" if air else "Export G-code",
            proposed.name,
            "G-code (*.gcode)",
        )
        if not name:
            return
        path = Path(name)
        if path.suffix.lower() != ".gcode":
            path = path.with_name(path.name + ".gcode")
        machine = self._current_machine()
        plate = offered_plate_type(machine, project.plate.plate_type)
        toolpath = result.toolpath
        self._start_job(
            lambda: _export_safely(
                toolpath, machine, settings, plate, path, AIR_PRINT_LIFT_MM if air else None
            ),
            lambda outcome: self._exported(path, outcome, air, slice_warnings(result)),
            f"Writing {clean_text(path.name, 80)}…",
        )

    def _output_clicked(self) -> None:
        """The Export button itself: G-code once something is sliced, else show the choices."""
        if self._slices:
            self.export_gcode()
        else:
            self.top_bar.output_button.showMenu()

    def export_models(self) -> None:
        """Save the active plate's parts as one STEP or STL file (Export models).

        Context:
            Owner, 2026-12-30. The parts are the ones slicing prints: visible solids, not
            anchors or modifiers. STEP is offered first if any part came from a CAD file;
            parts that did not are left out of it, and the message afterwards names them.
        """
        if self._job is not None:
            return
        title = "Export models"
        project = self.project
        bodies = printable_bodies(project.plate)
        if not bodies:
            warn(self, title, "There are no parts on this plate.")
            return
        sources, work_dir = dict(self._sources), self._session_dir
        step, stl = "STEP, exact shapes (*.step *.stp)", "STL, triangles (*.stl)"
        exact = any(cad_source(b, sources) is not None for b in bodies)
        filters = [step, stl] if exact else [stl]
        proposed = plate_gcode_path(
            Path(self._export_stem() + (".step" if exact else ".stl")),
            project.active,
            len(project.plates),
        )
        name, chosen = QtWidgets.QFileDialog.getSaveFileName(
            self, title, proposed.name, ";;".join(filters)
        )
        if not name:
            return
        path = Path(name)
        if path.suffix.lower() not in MODEL_SUFFIXES:
            path = path.with_name(path.name + (".stl" if chosen == stl else ".step"))
        self._start_job(
            lambda: _export_models_safely(bodies, sources, path, work_dir, self._job_cancel),
            lambda outcome: self._models_exported(path, outcome),
            f"Writing {clean_text(path.name, 80)}…",
        )

    def _models_exported(self, path: Path, outcome: ModelExport | str) -> None:
        """Say what the model file holds, and which parts it leaves out."""
        self.refresh_project()
        title = "Export models"
        if isinstance(outcome, str):
            warn(self, title, outcome)
            return
        parts = "1 part" if outcome.parts == 1 else f"{outcome.parts} parts"
        text = f"Saved {path.name} with {parts}."
        if outcome.left_out:
            names = clean_text(", ".join(outcome.left_out), 500)
            text += (
                f"\n\nLeft out, because they came from a mesh file and have no exact shape: "
                f"{names}. Export as STL to include them."
            )
        inform(self, title, text)

    def _export_stem(self) -> str:
        """The proposed name of exported files, without a suffix."""
        return self._project_path.stem if self._project_path is not None else "plate"

    def export_all_plates(self) -> None:
        """Save every sliced plate as its own ``.gcode`` file in one folder (ADR-0027).

        Context:
            One file per plate (owner, 2026-12-28), named after the project and the
            plate's number. Every plate with parts on it has to be sliced first, so that
            none is missing without notice.
        """
        if self._job is not None:
            return
        title = "Export all plates"
        project, machine = self.project, self._current_machine()
        filled = [(i, p, self._slice_of(p)) for i, p in enumerate(project.plates) if p.bodies]
        if not filled:
            warn(self, title, "There is nothing on the plates.")
            return
        unsliced = [project.plate_label(i) for i, _plate, sliced in filled if sliced is None]
        if unsliced:
            names = clean_text(", ".join(unsliced), 300)
            hint = "Use Slice all first (the arrow next to Slice plate)."
            warn(self, title, f"Not sliced yet: {names}.\n{hint}")
            return
        try:
            settings = PostSettings.from_values(self.session.resolved().values)
        except TypeError as exc:
            warn(self, title, f"The settings can't be used: {exc}")
            return
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Folder for the G-code files")
        if not folder:
            return
        whole = Path(folder) / f"{self._export_stem()}.gcode"
        work = [
            (
                project.plate_label(i),
                plate_gcode_path(whole, i, len(project.plates)),
                offered_plate_type(machine, plate.plate_type),
                sliced.result,
            )
            for i, plate, sliced in filled
            if sliced is not None
        ]
        existing = "\n".join(path.name for _label, path, _type, _r in work if path.exists())
        if existing and not confirm(
            self, title, f"These files are already in that folder:\n{existing}\n\nReplace them?"
        ):
            return
        self._start_job(
            lambda: [
                (label, path, _export_safely(r.toolpath, machine, settings, kind, path), r)
                for label, path, kind, r in work
            ],
            self._all_exported,
            f"Writing {len(work)} G-code file(s)…",
        )

    def _all_exported(
        self, outcomes: list[tuple[str, Path, GcodeResult | str, SliceResult]]
    ) -> None:
        """Report which files were written, what each needs, and what went wrong."""
        self.refresh_project()
        lines: list[str] = []
        failed = False
        for plate_name, path, outcome, result in outcomes:
            name = clean_text(plate_name, MAX_PLATE_NAME_CHARS)
            if isinstance(outcome, str):
                failed = True
                lines.append(f"{name}: not saved. {outcome}")
                continue
            minutes = math.ceil(outcome.estimated_time_s / 60.0)
            lines.append(
                f"{name}: saved {path.name}, {outcome.layer_count} layers, "
                f"{outcome.filament_g:.1f} g of filament, about {minutes} min"
            )
            lines += [clean_text(message, 500) for message in slice_warnings(result)]
        # Plain text: file and plate names are shown as typed (SEC-011).
        (warn if failed else inform)(self, "Export all plates", "\n\n".join(lines))

    def _exported(
        self,
        path: Path,
        outcome: GcodeResult | str,
        air: bool = False,
        warnings: Sequence[str] = (),
    ) -> None:
        """Report how the export went, with what the slice warned about."""
        self.refresh_project()
        if isinstance(outcome, str):
            warn(self, "Export G-code", outcome)
            return
        minutes = math.ceil(outcome.estimated_time_s / 60.0)
        told = "".join(f"\n\n{clean_text(message, 500)}" for message in warnings)
        if air:
            inform(
                self,
                "Export air-print test",
                f"Saved {path.name}\nAir-print test: {outcome.layer_count} layers raised "
                f"{AIR_PRINT_LIFT_MM:g} mm, nothing extruded, bed unheated, about {minutes} min "
                f"of motion. Unload the filament before running it.{told}",
            )
            return
        # Plain text: the file name is shown as typed (SEC-011).
        inform(
            self,
            "Export G-code",
            f"Saved {path.name}\n{outcome.layer_count} layers, "
            f"{outcome.filament_g:.1f} g of filament, about {minutes} min of printing "
            f"(plus heating, levelling and the purge line).{told}",
        )

    def _drop_slice(self) -> None:
        """Forget every plate's toolpath: a setting or the printer changed since slicing.

        A slice that is still running is stopped too, because its result would no longer
        match what is on screen. An edit only drops the slice of the plate it changed
        (``refresh_project``).
        """
        if self._let_go_of_slice():
            log.info("slicing stopped: a setting or the printer changed")
            self.viewport.set_info([f"{SLICE_STOPPED} The settings changed."])
        self._slices.clear()
        self._show_slice()

    def _preview_card(self) -> list[str]:
        """The info card in Preview: what the slice contains.

        Filament length and weight are in the estimate box (top right) only, which
        uses the G-code writer's numbers (owner, 2026-12-07: no second, slightly
        different filament figure here).
        """
        busy = [self._progress] if self._slicing is not None else []
        if self._shown is None:
            return busy or ["No toolpath yet", "Press Slice plate (Ctrl+R)"]
        result, seconds = self._shown.result, self._shown.seconds
        deposited = result.toolpath.deposited_volume()
        took = [] if seconds is None else [f"Sliced in {seconds:.1f} s"]
        return [
            *busy,
            *took,
            f"{result.layer_count} layers \u00b7 {len(result.toolpath):,} moves",
            f"Material {deposited:,.0f} mm\u00b3 (parts {result.part_volume_mm3:,.0f} mm\u00b3)",
            *self._flow_lines(result),
            *support_lines(result),
            *self._safety_lines(),
            *self._center_lines(),
        ]

    def _flow_lines(self, result: SliceResult) -> list[str]:
        """The card's flow lines (S17): what the colours mean, and the flow numbers."""
        summary = flow_summary(result.toolpath)
        if summary is None:
            return []
        lines = summary_lines(summary)
        span = self._ramp[2]
        if span is None:
            return lines
        # The span covers all plates shown. This plate's own line is left out if it would
        # only say the same again.
        low, high = span
        if self._color_mode == "height":
            colours = f"Colours: bead height, purple {low:.3f} to yellow {high:.3f} mm"
            own, others = (summary.height_min_mm, summary.height_max_mm), lines[1:]
        else:
            colours = f"Colours: flow, purple {low:.1f} to yellow {high:.1f} mm3/s"
            own, others = (summary.flow_min_mm3_s, summary.flow_max_mm3_s), [lines[0], lines[2]]
        return [colours, *(others if own == span else lines)]

    def _safety_lines(self) -> list[str]:
        """The card's safety line(s): collisions and slopes found after slicing (S10)."""
        report = self._shown.report if self._shown is not None else None
        if report is None:
            return []
        if report.ok:
            return ["Safety check: no collisions"]
        first = report.violations[0].reason if report.violations else ""
        return [
            f"Safety check: {report.total} problem(s), export blocked (red marks)",
            clean_text(first, 70),
        ]
