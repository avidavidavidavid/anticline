"""The selected part's placement fields (ui-spec Objects mode; S5 step 4b).

Context:
    When a part is selected the Process section switches to Objects mode and shows
    these fields instead of the process settings:

    - Position X / Y: the footprint centre on the bed, mm;
    - Position Z: the height of the part's lowest point (0 = resting on the plate);
    - Rotation Rx / Ry / Rz: degrees about the fixed bed axes, X then Y then Z
      (ADR-0004);
    - Scale X / Y / Z: percent of the imported size along the part's *own* axes
      (the transform is M = T·R·S, so S acts before the rotation, ADR-0004). A
      **Uniform scale** switch (on by default) keeps the three in proportion: editing
      one scales all three by the same ratio, as Orca and Bambu Studio do.

    Plus **Lay flat** (arm it, then click a face in the viewport) and **Drop to
    plate**. The view only reports what the user typed; the window turns that into
    ``model.placement`` operations and records them for undo.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from PySide6 import QtCore, QtWidgets

from anticline.model.body import Body, Role
from anticline.ui.theme import TOKENS, Tokens
from anticline.ui.widgets import (
    NoWheelComboBox,
    NoWheelDoubleSpinBox,
    NoWheelSpinBox,
    ToggleSwitch,
)

FIELDS: Final = (
    # (key, label, unit, minimum, maximum, decimals, help)
    (
        "x",
        "Position X",
        "mm",
        -1000.0,
        1000.0,
        2,
        "Centre of the part's footprint on the bed, along X.",
    ),
    (
        "y",
        "Position Y",
        "mm",
        -1000.0,
        1000.0,
        2,
        "Centre of the part's footprint on the bed, along Y.",
    ),
    (
        "z",
        "Position Z",
        "mm",
        -1000.0,
        1000.0,
        2,
        "Height of the part's lowest point; 0 rests it on the plate.",
    ),
    (
        "rx",
        "Rotation Rx",
        "°",
        -180.0,
        180.0,
        1,
        "Rotation about the bed X axis, applied first (ADR-0004).",
    ),
    ("ry", "Rotation Ry", "°", -180.0, 180.0, 1, "Rotation about the bed Y axis, applied second."),
    ("rz", "Rotation Rz", "°", -180.0, 180.0, 1, "Rotation about the bed Z axis, applied last."),
    (
        "sx",
        "Scale X",
        "%",
        1.0,
        10000.0,
        1,
        "Size along the part's own X axis, percent of its imported size.",
    ),
    (
        "sy",
        "Scale Y",
        "%",
        1.0,
        10000.0,
        1,
        "Size along the part's own Y axis, percent of its imported size.",
    ),
    (
        "sz",
        "Scale Z",
        "%",
        1.0,
        10000.0,
        1,
        "Size along the part's own Z axis, percent of its imported size.",
    ),
)
"""The placement fields in display order."""

ROLE_CHOICES: Final = (
    ("part", "Part", True),
    ("anchor", "Anchor", True),
    ("modifier", "Modifier", True),
    ("keepout", "Keep-out (later)", False),
)
"""(role value, label, available yet) for the Role dropdown (S12)."""

ANCHOR_MODE_CHOICES: Final = (
    ("blend_to_flat", "Blend to flat"),
    ("fade_to_top", "Fade to top"),
    ("blend_to_next_anchor", "Blend to next anchor"),
    ("continue_to_top", "Continue to top"),
)
"""(mode value, label) for the After-anchor dropdown (S16, ADR-0010 §4)."""

ANCHOR_BEFORE_CHOICES: Final = (
    ("blend_from_flat", "Blend from flat"),
    ("fade_from_bottom", "Fade from bottom"),
    ("blend_from_last_anchor", "Blend from last anchor"),
    ("continue_from_bottom", "Continue from bottom"),
)
"""(mode value, label) for the Before-anchor dropdown (owner, 2026-12-06; ADR-0013)."""

INFILL_PATTERN_CHOICES: Final = (
    ("cubic", "Cubic"),
    ("grid", "Grid"),
    ("rectilinear", "Rectilinear"),
    ("gyroid", "Gyroid"),
)
"""(pattern value, label) for a modifier's infill pattern (S19)."""

SCALE_KEYS: Final = ("sx", "sy", "sz")
"""The three scale fields, in axis order (own X, Y, Z)."""


def placement_values(body: Body) -> dict[str, float]:
    """The numbers the fields show for ``body``, keyed like ``FIELDS``.

    Args:
        body: The selected part.

    Returns:
        Footprint centre x/y and lowest point z (mm, world frame), rotation angles
        rx/ry/rz (degrees, ADR-0004 order) and scale sx/sy/sz (percent, own axes).
        Values are exact; the fields round them only for display.
    """
    lo, hi = body.world_bounds()
    rx, ry, rz = body.transform.rotation_deg
    sx, sy, sz = body.transform.scale
    return {
        "x": float((lo[0] + hi[0]) / 2),
        "y": float((lo[1] + hi[1]) / 2),
        "z": float(lo[2]),
        "rx": rx,
        "ry": ry,
        "rz": rz,
        "sx": sx * 100.0,
        "sy": sy * 100.0,
        "sz": sz * 100.0,
    }


def scale_factors(
    current_pct: Sequence[float], axis: str, value_pct: float, *, uniform: bool
) -> tuple[float, float, float]:
    """The new scale factors after one scale field was edited.

    Context:
        Pure arithmetic behind the Scale X / Y / Z fields, kept out of the widget so
        it can be tested without Qt. The window passes the result to
        ``model.placement.set_scale``.

    Args:
        current_pct: The part's current scale, percent (sx, sy, sz), exact values
            from ``placement_values`` (not the rounded field text).
        axis: The edited field: one of ``SCALE_KEYS``.
        value_pct: The value typed into it, percent.
        uniform: The Uniform scale switch. On: all three axes change by the same
            ratio, so a part stretched earlier keeps its proportions. Off: only
            ``axis`` changes.

    Returns:
        (sx, sy, sz) as factors (1.0 = imported size), for ``set_scale``.

    Raises:
        ValueError: If ``axis`` is not a scale field, or a percentage is not
            strictly positive (a zero scale would collapse the part).

    Examples:
        >>> scale_factors((100, 200, 100), "sx", 150, uniform=True)
        (1.5, 3.0, 1.5)
        >>> scale_factors((100, 200, 100), "sx", 150, uniform=False)
        (1.5, 2.0, 1.0)
    """
    if axis not in SCALE_KEYS:
        raise ValueError(f"{axis!r} is not a scale field")
    if len(current_pct) != 3 or value_pct <= 0 or min(current_pct) <= 0:
        raise ValueError("scale percentages must be positive")
    index = SCALE_KEYS.index(axis)
    if uniform:
        ratio = value_pct / current_pct[index]
        pct = [c * ratio for c in current_pct]
    else:
        pct = list(current_pct)
        pct[index] = value_pct
    return pct[0] / 100.0, pct[1] / 100.0, pct[2] / 100.0


SURFACE_FIELDS: Final = (
    # key, label, unit, low, high, decimals, shapes that use it, tooltip
    ("width_mm", "Width", "mm", 1.0, 1000.0, 1, None, "Size of the surface along its x axis"),
    ("depth_mm", "Depth", "mm", 1.0, 1000.0, 1, None, "Size of the surface along its y axis"),
    ("slope_deg", "Tilt", "°", -60.0, 60.0, 1, ("plane",), "How steeply the plane rises"),
    (
        "amplitude_mm",
        "Amplitude",
        "mm",
        -100.0,
        100.0,
        2,
        ("wave", "ripple"),
        "Height of the crests above the middle",
    ),
    (
        "wavelength_mm",
        "Wavelength",
        "mm",
        1.0,
        2000.0,
        1,
        ("wave", "ripple"),
        "Distance from one crest to the next",
    ),
    (
        "height_mm",
        "Height",
        "mm",
        -100.0,
        100.0,
        2,
        ("dome", "barrel", "saddle"),
        "Rise at the centre; negative for a bowl or a trough",
    ),
    (
        "direction_deg",
        "Direction",
        "°",
        -360.0,
        360.0,
        0,
        ("plane", "wave", "barrel", "saddle"),
        "Which way the slope, waves, arc or saddle run, from the x axis",
    ),
)
"""Shape fields for a generated surface (ADR-0021), shown only for the shapes that use them."""


class PlacementView(QtWidgets.QWidget):
    """Placement fields and actions for one selected part.

    Signals:
        edited(str, float): A field was committed (key from ``FIELDS``, new value).
        lay_flat_toggled(bool): The Lay flat button was armed or disarmed.
        drop_requested(): Drop to plate was pressed.
    """

    edited = QtCore.Signal(str, float)
    role_chosen = QtCore.Signal(str)
    anchor_mode_chosen = QtCore.Signal(str)
    anchor_before_mode_chosen = QtCore.Signal(str)
    modifier_infill_chosen = QtCore.Signal(float, str)
    modifier_walls_chosen = QtCore.Signal(int)
    lay_flat_toggled = QtCore.Signal(bool)
    drop_requested = QtCore.Signal()
    surface_edited = QtCore.Signal(str, float)
    """A generated surface's shape field was committed (``SURFACE_FIELDS`` key, value)."""
    surface_export_requested = QtCore.Signal()

    def __init__(self, tokens: Tokens = TOKENS) -> None:
        super().__init__()
        self._t = tokens
        column = QtWidgets.QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        self.title = QtWidgets.QLabel("", self)
        # Body names come from files: never let Qt read them as rich text (SEC-018).
        self.title.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.title.setStyleSheet(f"color: {tokens.heading}; font-weight: 600;")
        self.title.setContentsMargins(14, 6, 0, 4)
        column.addWidget(self.title)
        # Role (S12): what the body is for. Modifier and Keep-out arrive with the
        # stages that use them (S19, S10+), so they are listed but disabled.
        role_row = QtWidgets.QWidget(self)
        role_line = QtWidgets.QHBoxLayout(role_row)
        role_line.setContentsMargins(14, 0, 8, 0)
        role_label = QtWidgets.QLabel("Role", role_row)
        role_tip = (
            "Part: printed. Anchor: a surface the layers will follow (not printed). "
            "Modifier and Keep-out come later."
        )
        role_label.setToolTip(role_tip)
        role_line.addWidget(role_label, 1)
        self.role_combo = NoWheelComboBox(role_row)
        for value, text, ready in ROLE_CHOICES:
            self.role_combo.addItem(text, value)
            if not ready:
                item = self.role_combo.model().item(self.role_combo.count() - 1)  # type: ignore[attr-defined]  # QStandardItemModel
                item.setEnabled(False)
        self.role_combo.setToolTip(role_tip)
        self.role_combo.setAccessibleName("Role")
        self.role_combo.activated.connect(
            lambda index: self.role_chosen.emit(str(self.role_combo.itemData(index)))
        )
        role_line.addWidget(self.role_combo)
        role_row.setFixedHeight(30)
        column.addWidget(role_row)
        # Before anchor (owner, 2026-12-06; ADR-0013): what the layers do below this
        # body's anchor. Shown, like After anchor, only for bodies with an anchor.
        self.before_row = QtWidgets.QWidget(self)
        before_line = QtWidgets.QHBoxLayout(self.before_row)
        before_line.setContentsMargins(14, 0, 8, 0)
        before_label = QtWidgets.QLabel("Before anchor", self.before_row)
        before_tip = (
            "Below the anchor: Blend from flat bends up from flat layers just below it; "
            "Fade from bottom bends gradually from the part's first layer; Blend from "
            "last anchor goes straight from the anchor below; Continue from bottom keeps "
            "the anchor's shape all the way down, blending from flat as low as it can."
        )
        before_label.setToolTip(before_tip)
        before_line.addWidget(before_label, 1)
        self.before_combo = NoWheelComboBox(self.before_row)
        for value, text in ANCHOR_BEFORE_CHOICES:
            self.before_combo.addItem(text, value)
        self.before_combo.setToolTip(before_tip)
        self.before_combo.setAccessibleName("Before anchor")
        self.before_combo.activated.connect(
            lambda index: self.anchor_before_mode_chosen.emit(
                str(self.before_combo.itemData(index))
            )
        )
        before_line.addWidget(self.before_combo)
        self.before_row.setFixedHeight(30)
        column.addWidget(self.before_row)
        # After anchor (S16): what the layers do above this body's anchor. Shown only
        # for bodies that carry an anchor (an anchor surface, or a part with anchor
        # faces).
        self.mode_row = QtWidgets.QWidget(self)
        mode_line = QtWidgets.QHBoxLayout(self.mode_row)
        mode_line.setContentsMargins(14, 0, 8, 0)
        mode_label = QtWidgets.QLabel("After anchor", self.mode_row)
        mode_tip = (
            "Above the anchor: Blend to flat returns to flat layers (or fades into the "
            "part's top if there's no room); Fade to top bends all the way into the "
            "part's top; Blend to next anchor goes straight to the anchor above; Continue "
            "to top keeps the anchor's shape, a layer at a time, past the part's top."
        )
        mode_label.setToolTip(mode_tip)
        mode_line.addWidget(mode_label, 1)
        self.mode_combo = NoWheelComboBox(self.mode_row)
        for value, text in ANCHOR_MODE_CHOICES:
            self.mode_combo.addItem(text, value)
        self.mode_combo.setToolTip(mode_tip)
        self.mode_combo.setAccessibleName("After anchor")
        self.mode_combo.activated.connect(
            lambda index: self.anchor_mode_chosen.emit(str(self.mode_combo.itemData(index)))
        )
        mode_line.addWidget(self.mode_combo)
        self.mode_row.setFixedHeight(30)
        column.addWidget(self.mode_row)
        # Generated surface (ADR-0021): its shape fields, steepest slope and STEP export.
        self.surface_box = QtWidgets.QWidget(self)
        surface_column = QtWidgets.QVBoxLayout(self.surface_box)
        surface_column.setContentsMargins(0, 0, 0, 0)
        surface_column.setSpacing(2)
        self.surface_fields: dict[str, QtWidgets.QDoubleSpinBox] = {}
        self.surface_rows: dict[str, QtWidgets.QWidget] = {}
        for key, label, unit, lo, hi, decimals, _shapes, tip in SURFACE_FIELDS:
            row = QtWidgets.QWidget(self.surface_box)
            line = QtWidgets.QHBoxLayout(row)
            line.setContentsMargins(14, 0, 8, 0)
            line.setSpacing(6)
            name = QtWidgets.QLabel(label, row)
            name.setToolTip(tip)
            line.addWidget(name, 1)
            field = NoWheelDoubleSpinBox(row)
            field.setRange(lo, hi)
            field.setDecimals(decimals)
            field.setKeyboardTracking(False)
            field.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
            field.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight)
            field.setFixedSize(86, 24)
            field.setToolTip(tip)
            field.setAccessibleName(f"Surface {label.lower()}")
            field.valueChanged.connect(lambda v, k=key: self.surface_edited.emit(k, float(v)))
            line.addWidget(field)
            unit_label = QtWidgets.QLabel(unit, row)
            unit_label.setObjectName("Caption")
            unit_label.setFixedWidth(28)
            line.addWidget(unit_label)
            row.setFixedHeight(30)
            surface_column.addWidget(row)
            self.surface_fields[key] = field
            self.surface_rows[key] = row
        slope_row = QtWidgets.QWidget(self.surface_box)
        slope_line = QtWidgets.QHBoxLayout(slope_row)
        slope_line.setContentsMargins(14, 2, 8, 2)
        self.slope_label = QtWidgets.QLabel("", slope_row)
        self.slope_label.setObjectName("Caption")
        self.slope_label.setToolTip(
            "The steepest slope anywhere on the surface. Above the printer's limit the "
            "toolhead can't follow it, and those areas show in salmon."
        )
        slope_line.addWidget(self.slope_label, 1)
        self.export_step_button = QtWidgets.QPushButton("Export STEP…", slope_row)
        self.export_step_button.setToolTip(
            "Save this surface as a STEP file, placed where it sits on the bed, to use in CAD"
        )
        self.export_step_button.clicked.connect(self.surface_export_requested.emit)
        slope_line.addWidget(self.export_step_button)
        surface_column.addWidget(slope_row)
        self.surface_box.setVisible(False)
        column.addWidget(self.surface_box)
        # Modifier infill (S19, owner 2026-12-06): density and pattern inside a
        # modifier volume. Shown only for bodies with the Modifier role.
        self.modifier_row = QtWidgets.QWidget(self)
        modifier_line = QtWidgets.QHBoxLayout(self.modifier_row)
        modifier_line.setContentsMargins(14, 0, 8, 0)
        modifier_line.setSpacing(6)
        modifier_label = QtWidgets.QLabel("Infill", self.modifier_row)
        modifier_tip = (
            "Sparse infill inside this modifier: density and pattern. Walls and the "
            "top and bottom shells of the parts it overlaps are unchanged."
        )
        modifier_label.setToolTip(modifier_tip)
        modifier_line.addWidget(modifier_label, 1)
        self.density_field = NoWheelDoubleSpinBox(self.modifier_row)
        self.density_field.setRange(0.0, 100.0)
        self.density_field.setDecimals(0)
        self.density_field.setSingleStep(5.0)
        self.density_field.setSuffix(" %")
        self.density_field.setToolTip(modifier_tip)
        self.density_field.setAccessibleName("Modifier infill density")
        self.density_field.editingFinished.connect(self._emit_modifier_infill)
        modifier_line.addWidget(self.density_field)
        self.pattern_combo = NoWheelComboBox(self.modifier_row)
        for value, text in INFILL_PATTERN_CHOICES:
            self.pattern_combo.addItem(text, value)
        self.pattern_combo.setToolTip(modifier_tip)
        self.pattern_combo.setAccessibleName("Modifier infill pattern")
        self.pattern_combo.activated.connect(lambda _index: self._emit_modifier_infill())
        modifier_line.addWidget(self.pattern_combo)
        self.modifier_row.setFixedHeight(30)
        column.addWidget(self.modifier_row)
        # Modifier walls (S19): seamless, so extra walls appear only inside it.
        self.walls_row = QtWidgets.QWidget(self)
        walls_line = QtWidgets.QHBoxLayout(self.walls_row)
        walls_line.setContentsMargins(14, 0, 8, 0)
        walls_label = QtWidgets.QLabel("Walls", self.walls_row)
        walls_tip = (
            "Wall loops inside this modifier. Extra (or fewer) inner walls run only inside "
            "it and simply end at its edge, so no wall is added along the boundary."
        )
        walls_label.setToolTip(walls_tip)
        walls_line.addWidget(walls_label, 1)
        self.walls_field = NoWheelSpinBox(self.walls_row)
        self.walls_field.setRange(0, 20)
        self.walls_field.setToolTip(walls_tip)
        self.walls_field.setAccessibleName("Modifier wall loops")
        self.walls_field.editingFinished.connect(
            lambda: self.modifier_walls_chosen.emit(int(self.walls_field.value()))
        )
        walls_line.addWidget(self.walls_field)
        self.walls_row.setFixedHeight(30)
        column.addWidget(self.walls_row)
        self.fields: dict[str, QtWidgets.QDoubleSpinBox] = {}
        for key, label, unit, lo, hi, decimals, tip in FIELDS:
            row = QtWidgets.QWidget(self)
            line = QtWidgets.QHBoxLayout(row)
            line.setContentsMargins(14, 0, 8, 0)
            line.setSpacing(6)
            name = QtWidgets.QLabel(label, row)
            name.setToolTip(tip)
            line.addWidget(name, 1)
            field = NoWheelDoubleSpinBox(row)
            field.setRange(lo, hi)
            field.setDecimals(decimals)
            field.setKeyboardTracking(False)
            field.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
            field.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight)
            field.setFixedSize(86, 24)
            field.setToolTip(tip)
            field.setAccessibleName(label)
            field.valueChanged.connect(lambda v, k=key: self.edited.emit(k, float(v)))
            line.addWidget(field)
            unit_label = QtWidgets.QLabel(unit, row)
            unit_label.setObjectName("Caption")
            unit_label.setFixedWidth(28)
            line.addWidget(unit_label)
            row.setFixedHeight(30)
            column.addWidget(row)
            self.fields[key] = field
        # The Uniform switch sits right under Scale Z (the last field). The view only
        # reports it; the window reads ``uniform`` when a scale field is edited.
        uniform_row = QtWidgets.QWidget(self)
        uniform_line = QtWidgets.QHBoxLayout(uniform_row)
        uniform_line.setContentsMargins(14, 0, 8, 0)
        uniform_label = QtWidgets.QLabel("Uniform scale", uniform_row)
        tip = "On: changing one scale changes all three in proportion. Off: per axis."
        uniform_label.setToolTip(tip)
        uniform_line.addWidget(uniform_label, 1)
        self.uniform_switch = ToggleSwitch(uniform_row, tokens)
        self.uniform_switch.setChecked(True)
        self.uniform_switch.setToolTip(tip)
        self.uniform_switch.setAccessibleName("Uniform scale")
        uniform_line.addWidget(self.uniform_switch)
        uniform_row.setFixedHeight(30)
        column.addWidget(uniform_row)
        actions = QtWidgets.QWidget(self)
        buttons = QtWidgets.QHBoxLayout(actions)
        buttons.setContentsMargins(14, 6, 8, 4)
        self.lay_flat_button = QtWidgets.QPushButton("Lay flat", actions)
        self.lay_flat_button.setCheckable(True)
        self.lay_flat_button.setToolTip(
            "Lay flat on face: then click a face of the part (Esc cancels)"
        )
        self.lay_flat_button.toggled.connect(self.lay_flat_toggled.emit)
        self.drop_button = QtWidgets.QPushButton("Drop to plate", actions)
        self.drop_button.setToolTip("Move the part down until its lowest point rests on the plate")
        self.drop_button.clicked.connect(self.drop_requested.emit)
        buttons.addWidget(self.lay_flat_button)
        buttons.addWidget(self.drop_button)
        buttons.addStretch(1)
        column.addWidget(actions)

    @property
    def uniform(self) -> bool:
        """True while the Uniform scale switch is on."""
        return self.uniform_switch.isChecked()

    def show_body(self, body: Body, slope_limit_deg: float | None = None) -> None:
        """Fill the fields and the role from ``body`` without emitting signals.

        ``slope_limit_deg`` is the printer's layer-slope limit, shown next to a
        generated surface's steepest slope (None if not measured).
        """
        self.title.setText(body.name)
        self.role_combo.blockSignals(True)
        self.role_combo.setCurrentIndex(max(0, self.role_combo.findData(body.role.value)))
        self.role_combo.blockSignals(False)
        # Generated surfaces are always anchors (ADR-0021; a project file refuses others).
        self.role_combo.setEnabled(body.generated is None)
        self.mode_combo.blockSignals(True)
        self.mode_combo.setCurrentIndex(max(0, self.mode_combo.findData(body.anchor_mode.value)))
        self.mode_combo.blockSignals(False)
        self.before_combo.blockSignals(True)
        self.before_combo.setCurrentIndex(
            max(0, self.before_combo.findData(body.anchor_before_mode.value))
        )
        self.before_combo.blockSignals(False)
        self.mode_row.setVisible(body.has_anchors)
        self.before_row.setVisible(body.has_anchors)
        self.modifier_row.setVisible(body.role is Role.MODIFIER)
        self.walls_row.setVisible(body.role is Role.MODIFIER)
        if body.wall_loops is not None:
            self.walls_field.blockSignals(True)
            self.walls_field.setValue(body.wall_loops)
            self.walls_field.blockSignals(False)
        for widget in (self.density_field, self.pattern_combo):
            widget.blockSignals(True)
        if body.infill_density_pct is not None:
            self.density_field.setValue(body.infill_density_pct)
        if body.infill_pattern is not None:
            self.pattern_combo.setCurrentIndex(
                max(0, self.pattern_combo.findData(body.infill_pattern))
            )
        for widget in (self.density_field, self.pattern_combo):
            widget.blockSignals(False)
        for key, value in placement_values(body).items():
            field = self.fields[key]
            field.blockSignals(True)
            field.setValue(value)
            field.blockSignals(False)
        self._show_surface(body, slope_limit_deg)

    def _show_surface(self, body: Body, slope_limit_deg: float | None) -> None:
        """Show the shape fields of a generated surface (only those its shape uses)."""
        spec = body.generated
        self.surface_box.setVisible(spec is not None)
        if spec is None:
            return
        for key, _label, _unit, _lo, _hi, _decimals, shapes, _tip in SURFACE_FIELDS:
            self.surface_rows[key].setVisible(shapes is None or spec.shape.value in shapes)
            field = self.surface_fields[key]
            field.blockSignals(True)
            field.setValue(float(getattr(spec, key)))
            field.blockSignals(False)
        slope = spec.max_slope_deg()
        text = f"{spec.label}: steepest slope {slope:.1f}°"
        if slope_limit_deg is not None:
            text += f" (limit {slope_limit_deg:.1f}°)"
            too_steep = slope > slope_limit_deg
            self.slope_label.setStyleSheet(f"color: {self._t.modified};" if too_steep else "")
        self.slope_label.setText(text)

    def _emit_modifier_infill(self) -> None:
        """Report the modifier's infill fields (density percent, pattern)."""
        self.modifier_infill_chosen.emit(
            float(self.density_field.value()), str(self.pattern_combo.currentData())
        )

    def set_lay_flat_armed(self, armed: bool) -> None:
        """Reflect the lay-flat mode on the button without emitting a signal."""
        self.lay_flat_button.blockSignals(True)
        self.lay_flat_button.setChecked(armed)
        self.lay_flat_button.blockSignals(False)
