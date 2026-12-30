"""The view for balancing one part: choose its axis, see how far off it is, balance it.

Context:
    Owner (2026-12-30; ADR-0030): right-click a part, "Balance…", and work on it in a view
    of its own with nothing else in it. The window shows the part alone and passes on
    clicks; everything about balancing is here, and the numbers come from
    ``anticline.balance``.

    1. Click a round hole or a shaft: its center line is the axis. The part is sliced in
       the background to see how it is balanced now.
    2. Say what may happen to its weight, and press Balance.
    3. Compare, and keep the result or not. Keeping it is one step to undo.

    ``BalancePanel`` only shows and asks. ``BalanceView`` decides, and does its work
    through a ``Host``, so it can be tested without a window.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

import numpy as np
from numpy.typing import NDArray
from PySide6 import QtCore, QtWidgets

from anticline.balance.axis import Axis, AxisError, Cylinder, cylinder_at
from anticline.balance.part import Balanced, balance_part, measure_part
from anticline.balance.spin import Spin
from anticline.balance.widths import BalanceError, WeightOutOfReach
from anticline.io.importer import clean_text
from anticline.io.step_mesh import TriMesh
from anticline.model.balance import Balance, BalanceGoal
from anticline.model.body import Body
from anticline.model.project import Plate
from anticline.model.transform import Transform
from anticline.slicing.planner import SliceError, SliceSettings
from anticline.ui.widgets import NoWheelComboBox, NoWheelDoubleSpinBox, NoWheelSpinBox

GOAL_CHOICES: Final = (
    (BalanceGoal.EITHER, "Add and take away, as little as possible"),
    (BalanceGoal.ADD, "Only add weight"),
    (BalanceGoal.REMOVE, "Only take weight away"),
    (BalanceGoal.WEIGHT, "Aim for a weight"),
)
ROWS: Final = (
    ("Weight", "What the printed lines weigh, without brim and supports"),
    ("Off the axis", "Distance from the axis to the center of mass"),
    (
        "Wobble",
        "Weight on opposite sides at different heights. It tilts the axle to and fro, also "
        "with the center of mass on the axis",
    ),
    ("Pull on the axle", "The force sideways at this speed, from being off the axis"),
    ("Tilt on the axle", "The turning force at this speed, from the wobble"),
)
"""The table's rows and what they mean; the last two are at the speed in the field."""
DEFAULT_RPM: Final = 10_000
MAX_RPM: Final = 100_000
AXIS_OVERHANG_MM: Final = 10.0
"""How far the drawn axis sticks out of the part at both ends."""
ALL_OF_IT: Final = 0.9995
"""A correction this large is called complete."""
ASK_FOR_AXIS: Final = "Click the round hole it spins on, or a round outside face."


@dataclass(frozen=True, slots=True)
class Inputs:
    """What slicing needs, from the current settings and printer.

    Attributes:
        settings: The planner's settings, with the printer's limits applied.
        nozzle_mm: Diameter of the nozzle.
        slope_limit_deg: The print head's limit, or None.
        grams_per_mm3: What the plastic weighs, with the flow ratio.
    """

    settings: SliceSettings
    nozzle_mm: float
    slope_limit_deg: float | None
    grams_per_mm3: float


type Work = Callable[[Callable[[], bool]], Balanced | Spin | str]
"""Runs in the background, is given "should I stop?", and returns a result or a message."""


@dataclass(frozen=True, slots=True)
class Host:
    """What the view needs from the window.

    Attributes:
        plate: The active plate.
        inputs: The current settings, or a message if they can't be used.
        busy: Something is running in the background.
        run: Starts work in the background, with a function for its result and a text for
            the wait; False if something else is running.
        keep: Puts a changed body into the project, as one step to undo.
        leave: Goes back to Prepare.
        show_axis: Draws the axis (2, 3) and the center of mass (3,), or removes them.
        refit: The panel's content got taller or shorter.
    """

    plate: Callable[[], Plate]
    inputs: Callable[[], Inputs | str]
    busy: Callable[[], bool]
    run: Callable[[Work, Callable[[Balanced | Spin | str], None], str], bool]
    keep: Callable[[Body], None]
    leave: Callable[[], None]
    show_axis: Callable[[NDArray[np.float64] | None, NDArray[np.float64] | None], None]
    refit: Callable[[], None]


def spin_cells(spin: Spin, rpm: float, grams_per_mm3: float) -> tuple[str, ...]:
    """One column of the table: a text for each of ``ROWS``."""
    density = grams_per_mm3 * 1000.0
    grams = spin.volume_mm3 * grams_per_mm3
    wobble = float(np.linalg.norm(spin.wobble_mm5)) * grams_per_mm3
    return (
        f"{grams:.2f} g",
        f"{float(np.linalg.norm(spin.offset_mm)):.3f} mm",
        f"{wobble:.1f} g·mm²",
        _load(spin.force_n(rpm, density), "N"),
        _load(spin.couple_n_mm(rpm, density), "N·mm"),
    )


def verdict(result: Balanced, grams_per_mm3: float) -> str:
    """What the balancing did, in a sentence or two."""
    plan = result.plan
    added, removed = plan.added_mm3 * grams_per_mm3, plan.removed_mm3 * grams_per_mm3
    done = [
        text
        for grams, text in (
            (added, f"adds {added:.2f} g"),
            (removed, f"takes {removed:.2f} g away"),
        )
        if grams >= 0.005
    ]
    what = " and ".join(done) if done else "changes almost nothing"
    line = f"The infill {what}."
    if plan.corrected < ALL_OF_IT:
        share = math.floor(plan.corrected * 100.0)
        line += (
            f" It can only take away {share} % of the imbalance. Denser infill, or adding and "
            "taking away, gets further."
        )
    return line


def axis_line(part: Body, axis: Axis) -> NDArray[np.float64]:
    """The axis as drawn: through the whole part and a bit out of it, float64 (2, 3)."""
    along = (part.world_vertices() - axis.point) @ axis.direction
    ends = np.array([along.min() - AXIS_OVERHANG_MM, along.max() + AXIS_OVERHANG_MM])
    out: NDArray[np.float64] = axis.point + ends[:, None] * axis.direction
    return out


class BalancePanel(QtWidgets.QWidget):
    """The panel's content: texts, fields and buttons, without any knowledge of parts.

    Signals:
        balance_clicked: Balance the part.
        keep_clicked: Keep the result.
        remove_clicked: Take the balance off the part again.
        back_clicked: Leave without keeping anything.
        changed: A field was edited (the goal, the wanted weight or the speed).
    """

    balance_clicked = QtCore.Signal()
    keep_clicked = QtCore.Signal()
    remove_clicked = QtCore.Signal()
    back_clicked = QtCore.Signal()
    changed = QtCore.Signal()

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("PanelBody")
        column = QtWidgets.QVBoxLayout(self)
        column.setContentsMargins(12, 2, 12, 10)
        column.setSpacing(8)
        self.axis_label = self._text("")
        column.addWidget(_titled("Axis", self.axis_label))

        self.goal_combo = NoWheelComboBox(self)
        for goal, text in GOAL_CHOICES:
            self.goal_combo.addItem(text, goal.value)
        self.goal_combo.setAccessibleName("What may happen to the weight")
        self.goal_combo.activated.connect(self._edited)
        column.addWidget(_titled("What may happen to the weight", self.goal_combo))
        self.weight_spin = NoWheelDoubleSpinBox(self)
        self.weight_spin.setRange(0.01, 100_000.0)
        self.weight_spin.setDecimals(2)
        self.weight_spin.setSuffix(" g")
        self.weight_spin.setAccessibleName("Wanted weight")
        self.weight_spin.valueChanged.connect(self._edited)
        self.weight_field = _titled("Wanted weight", self.weight_spin)
        column.addWidget(self.weight_field)
        self.rpm_spin = NoWheelSpinBox(self)
        self.rpm_spin.setRange(1, MAX_RPM)
        self.rpm_spin.setValue(DEFAULT_RPM)
        self.rpm_spin.setGroupSeparatorShown(True)
        self.rpm_spin.setSuffix(" rpm")
        self.rpm_spin.setAccessibleName("Speed")
        self.rpm_spin.setToolTip("Only for the two loads on the axle below; it changes no part")
        self.rpm_spin.valueChanged.connect(self._edited)
        column.addWidget(_titled("Speed, for the loads on the axle", self.rpm_spin))

        self.balance_button = QtWidgets.QPushButton("Balance", self)
        self.balance_button.setObjectName("CardButton")
        self.balance_button.clicked.connect(self.balance_clicked)
        column.addWidget(self.balance_button)

        self.table = QtWidgets.QWidget(self)
        grid = QtWidgets.QGridLayout(self.table)
        grid.setContentsMargins(0, 4, 0, 0)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(5)
        grid.setColumnStretch(0, 1)
        right = QtCore.Qt.AlignmentFlag.AlignRight
        self.heads = (self._text("Now", "FieldLabel"), self._text("Balanced", "FieldLabel"))
        self.cells: list[tuple[QtWidgets.QLabel, QtWidgets.QLabel]] = []
        for k, head in enumerate(self.heads):
            grid.addWidget(head, 0, k + 1, right)
        for row, (title, meaning) in enumerate(ROWS, start=1):
            name = self._text(title)
            name.setToolTip(meaning)
            grid.addWidget(name, row, 0)
            pair = (self._text(""), self._text(""))
            for k, cell in enumerate(pair):
                cell.setWordWrap(False)
                grid.addWidget(cell, row, k + 1, right)
            self.cells.append(pair)
        column.addWidget(self.table)
        self.note = self._text("", "Caption")
        column.addWidget(self.note)

        self.keep_button = QtWidgets.QPushButton("Keep", self)
        self.keep_button.setObjectName("CardButton")
        self.keep_button.clicked.connect(self.keep_clicked)
        self.remove_button = QtWidgets.QPushButton("Remove the balance", self)
        self.remove_button.clicked.connect(self.remove_clicked)
        self.back_button = QtWidgets.QPushButton("Back", self)
        self.back_button.setToolTip("Back to Prepare without keeping anything new (Esc)")
        self.back_button.clicked.connect(self.back_clicked)
        row_of_buttons = QtWidgets.QHBoxLayout()
        row_of_buttons.setSpacing(8)
        for button in (self.keep_button, self.remove_button, self.back_button):
            row_of_buttons.addWidget(button)
        column.addLayout(row_of_buttons)

    @property
    def goal(self) -> BalanceGoal:
        """What may happen to the weight."""
        return BalanceGoal(self.goal_combo.currentData())

    def set_goal(self, goal: BalanceGoal, target_g: float | None) -> None:
        """Show a goal without reporting it as an edit."""
        for field in (self.goal_combo, self.weight_spin):
            field.blockSignals(True)
        self.goal_combo.setCurrentIndex(self.goal_combo.findData(goal.value))
        if target_g is not None:
            self.weight_spin.setValue(target_g)
        for field in (self.goal_combo, self.weight_spin):
            field.blockSignals(False)

    def set_columns(self, now: tuple[str, ...] | None, balanced: tuple[str, ...] | None) -> None:
        """Fill the table; without any numbers it isn't shown."""
        self.table.setVisible(now is not None or balanced is not None)
        self.heads[1].setVisible(balanced is not None)
        for k, pair in enumerate(self.cells):
            pair[0].setText(now[k] if now is not None else "")
            pair[1].setText(balanced[k] if balanced is not None else "")
            pair[1].setVisible(balanced is not None)

    def _edited(self, *_: object) -> None:
        self.changed.emit()

    def _text(self, text: str, name: str = "") -> QtWidgets.QLabel:
        """A label that shows plain text only: part names come from files (SEC-011)."""
        label = QtWidgets.QLabel(text, self)
        label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        if name:
            label.setObjectName(name)
        return label


class BalanceView:
    """Balancing one part, from choosing its axis to keeping the result.

    Args:
        panel: The panel's content.
        host: The window.

    Attributes:
        part_id: The part being balanced, or None while the view isn't open.
        axis: What it spins about, or None until one is chosen; machine coordinates.
        now: How it is balanced as it stands, once measured.
        result: The last balancing, until it is kept, or something it depends on changes.
    """

    def __init__(self, panel: BalancePanel, host: Host) -> None:
        self.panel, self._host = panel, host
        self.part_id: str | None = None
        self.axis: Axis | None = None
        self.now: Spin | None = None
        self.result: Balanced | None = None
        self._opened: tuple[TriMesh, Transform] | None = None
        self._balance: Balance | None = None  # the part's own balance that ``now`` is about
        self._axis_text = ASK_FOR_AXIS
        self._problem = ""
        self._found: tuple[tuple[object, ...], Cylinder | None] | None = None
        panel.balance_clicked.connect(self.balance)
        panel.keep_clicked.connect(self.keep)
        panel.remove_clicked.connect(self.remove)
        panel.back_clicked.connect(self._host.leave)
        panel.changed.connect(self._changed)

    # ------------------------------------------------------------------ open and close
    @property
    def part(self) -> Body | None:
        """The part as it is in the project now; None if the view is closed or it is gone."""
        if self.part_id is None:
            return None
        bodies = {b.id: b for b in self._host.plate().bodies}
        return bodies.get(self.part_id)

    def open(self, body: Body, triangle: int | None = None) -> None:
        """Start with a part. Its old axis is used, or the face it was right-clicked on.

        Args:
            body: The part; it has to be on the active plate.
            triangle: The triangle under the pointer, if one is known.
        """
        self.part_id, self._opened = body.id, (body.mesh, body.transform)
        self._balance = body.balance
        self.axis = self.now = self.result = None
        self._axis_text, self._problem = ASK_FOR_AXIS, ""
        found = None if triangle is None else self.cylinder(body, triangle)
        if found is not None:
            self._use(body, found)
        elif body.balance is not None:
            old = body.balance
            self.panel.set_goal(old.goal, old.target_g)
            self.axis = Axis(old.axis_point, old.axis_direction).placed(body.transform)
            self._axis_text = "The axis saved with the part. Click another round face to change it."
            self._measure()
        self.refresh()

    def close(self) -> None:
        """Forget everything."""
        self.part_id = self._opened = self._balance = None
        self.axis = self.now = self.result = None
        self._host.show_axis(None, None)

    # ------------------------------------------------------------------ choosing the axis
    def cylinder(self, body: Body, triangle: int) -> Cylinder | None:
        """The round face under the pointer, or None. The last one asked for is kept."""
        key = (id(body.mesh), body.transform.matrix.tobytes(), triangle)
        if self._found is None or self._found[0] != key:
            try:
                self._found = (key, cylinder_at(body, triangle))
            except (AxisError, IndexError):
                self._found = (key, None)
        return self._found[1]

    def picked(self, body_id: str | None, triangle: int | None) -> None:
        """A click in the view: on a round face it sets the axis."""
        body = self.part
        if body is None or body_id != body.id or triangle is None:
            return
        found = self.cylinder(body, triangle)
        if found is None:
            self._problem = "This face isn't round. " + ASK_FOR_AXIS
        else:
            self._use(body, found)
        self.refresh()

    def _use(self, body: Body, found: Cylinder) -> None:
        """Take the center line of a round face as the axis, and measure the part."""
        kind = "Round hole" if found.hole else "Round outside"
        self.axis = found.axis
        self._axis_text = f"{kind}, {2.0 * found.radius_mm:.2f} mm across"
        self.now = self.result = None
        self._problem = ""
        self._measure()

    # ------------------------------------------------------------------ measure and balance
    def _measure(self) -> None:
        """Find out in the background how the part is balanced now."""
        body, axis, inputs = self.part, self.axis, self._host.inputs()
        if body is None or axis is None:
            return
        if isinstance(inputs, str):
            self._problem = inputs
            return
        plate = self._host.plate()

        def work(stop: Callable[[], bool]) -> Balanced | Spin | str:
            try:
                return measure_part(
                    plate,
                    body,
                    axis,
                    inputs.settings,
                    slope_limit_deg=inputs.slope_limit_deg,
                    cancel=stop,
                )
            except (BalanceError, SliceError) as exc:
                return str(exc)

        def done(outcome: Balanced | Spin | str) -> None:
            if self.part != body or self.axis is not axis:
                return
            if isinstance(outcome, Spin):
                self.now = outcome
                if body.balance is None and self.panel.goal is not BalanceGoal.WEIGHT:
                    self.panel.set_goal(self.panel.goal, outcome.volume_mm3 * inputs.grams_per_mm3)
            elif isinstance(outcome, str):
                self._problem = clean_text(outcome, 500)
            self.refresh()

        if not self._host.run(work, done, "Weighing the part…"):
            self._problem = "Something else is running. Wait for it, then press Balance."

    def balance(self) -> None:
        """Balance the part in the background, and show what that gives."""
        body, axis, inputs = self.part, self.axis, self._host.inputs()
        if body is None or axis is None:
            return
        self.result, self._problem = None, ""
        if isinstance(inputs, str):
            self._problem = inputs
            self.refresh()
            return
        plate, goal = self._host.plate(), self.panel.goal
        target = self.panel.weight_spin.value() if goal is BalanceGoal.WEIGHT else None

        def work(stop: Callable[[], bool]) -> Balanced | Spin | str:
            try:
                return balance_part(
                    plate,
                    body,
                    axis,
                    inputs.settings,
                    nozzle_mm=inputs.nozzle_mm,
                    goal=goal,
                    target_g=target,
                    grams_per_mm3=inputs.grams_per_mm3,
                    slope_limit_deg=inputs.slope_limit_deg,
                    cancel=stop,
                )
            except WeightOutOfReach as exc:
                low, high = (v * inputs.grams_per_mm3 for v in (exc.lowest_mm3, exc.highest_mm3))
                return f"The infill can only give weights from {low:.2f} to {high:.2f} g."
            except (BalanceError, SliceError) as exc:
                return str(exc)

        def done(outcome: Balanced | Spin | str) -> None:
            if self.part != body or self.axis is not axis:
                return
            if isinstance(outcome, Balanced):
                self.result = outcome
                if body.balance is None:
                    self.now = outcome.before
            elif isinstance(outcome, str):
                self._problem = clean_text(outcome, 500)
            self.refresh()

        if not self._host.run(work, done, "Balancing…"):
            self._problem = "Something else is running. Try again when it is done."
        self.refresh()

    def _changed(self) -> None:
        """A field was edited. A result for another goal or weight isn't one any more."""
        if self.result is not None and self.result.body.balance is not None:
            old = self.result.body.balance
            wanted = self.panel.weight_spin.value()
            same = self.panel.goal is old.goal and (old.target_g is None or old.target_g == wanted)
            if not same:
                self.result = None
        self.refresh()

    # ------------------------------------------------------------------ the result
    def keep(self) -> None:
        """Put the balanced part into the project and go back."""
        if self.result is not None and self.part is not None:
            self._balance = self.result.body.balance  # so that nothing is measured again
            self._host.keep(self.result.body)
            self._host.leave()

    def remove(self) -> None:
        """Take the balance off the part: its infill gets its usual width again."""
        body = self.part
        if body is not None and body.balance is not None:
            self._host.keep(dataclasses.replace(body, balance=None))
            self.refresh()

    def refresh(self) -> None:
        """Bring the panel and the marks up to date with the project."""
        body, panel, busy = self.part, self.panel, self._host.busy()
        if body is None:
            return
        if self._opened is not None and self._opened != (body.mesh, body.transform):
            self.open(body)  # undo moved the part, and its axis with it
            return
        if body.balance is not self._balance:
            # Removed here, or undone or redone: the lines are others, the axis isn't.
            self._balance = body.balance
            self.now = self.result = None
            self._problem = ""
            self._measure()
            busy = self._host.busy()
        inputs = self._host.inputs()
        rpm = panel.rpm_spin.value()
        now = after = None
        note = self._problem
        if not isinstance(inputs, str):
            if self.now is not None:
                now = spin_cells(self.now, rpm, inputs.grams_per_mm3)
            if self.result is not None:
                after = spin_cells(self.result.after, rpm, inputs.grams_per_mm3)
                note = note or verdict(self.result, inputs.grams_per_mm3)
            if now is not None or after is not None:
                note = f"{note} Calculated from the printed lines, not from a print.".strip()
        panel.axis_label.setText(self._axis_text)
        panel.weight_field.setVisible(panel.goal is BalanceGoal.WEIGHT)
        panel.set_columns(now, after)
        panel.note.setText(note)
        panel.note.setVisible(bool(note))
        panel.balance_button.setEnabled(self.axis is not None and not busy)
        panel.keep_button.setVisible(self.result is not None)
        panel.keep_button.setEnabled(not busy)
        panel.remove_button.setVisible(body.balance is not None and self.result is None)
        panel.remove_button.setEnabled(not busy)
        shown = self.result.after if self.result is not None else self.now
        if self.axis is None:
            self._host.show_axis(None, None)
        else:
            center = shown.center_mm if shown is not None else None
            self._host.show_axis(axis_line(body, self.axis), center)
        self._host.refit()


def _load(value: float, unit: str) -> str:
    """A force or a couple with two or three digits, enough to compare."""
    if value < 0.05:
        return f"0.0 {unit}"
    return f"{value:.1f} {unit}" if value < 100.0 else f"{value:.0f} {unit}"


def _titled(title: str, widget: QtWidgets.QWidget) -> QtWidgets.QWidget:
    """A widget with a small title above it."""
    box = QtWidgets.QWidget()
    column = QtWidgets.QVBoxLayout(box)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(3)
    label = QtWidgets.QLabel(title, box)
    label.setObjectName("FieldLabel")
    column.addWidget(label)
    column.addWidget(widget)
    return box
