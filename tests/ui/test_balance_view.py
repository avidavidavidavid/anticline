"""The view for balancing one part (``anticline.ui.balance_view``), without a window.

The window is a fake ``Host`` that records what the view asks for. ``run`` keeps the work, so
a test decides when it finishes, or refuses it. ``measure_part`` and ``balance_part`` are
replaced by fakes: slicing is tested in ``tests/balance``. The round faces are real, found by
``cylinder_at`` on a drum with a bore.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Callable
from typing import Any

import manifold3d  # type: ignore[import-not-found]  # untyped, as in the source
import numpy as np
import pytest
from numpy.typing import NDArray
from PySide6 import QtCore, QtWidgets
from pytestqt.qtbot import QtBot

from anticline.balance.axis import Axis, cylinder_at
from anticline.balance.part import Balanced
from anticline.balance.spin import Spin
from anticline.balance.widths import BalanceError, WeightOutOfReach, WidthPlan
from anticline.io.step_mesh import TriMesh
from anticline.model.balance import Balance, BalanceGoal, WidthField
from anticline.model.body import Body, body_from_mesh
from anticline.model.project import Plate
from anticline.model.transform import Transform
from anticline.slicing.planner import SliceError, SliceSettings
from anticline.ui import balance_view
from anticline.ui.balance_view import (
    ALL_OF_IT,
    ASK_FOR_AXIS,
    AXIS_OVERHANG_MM,
    DEFAULT_RPM,
    GOAL_CHOICES,
    ROWS,
    BalancePanel,
    BalanceView,
    Host,
    Inputs,
    axis_line,
    spin_cells,
    verdict,
)

pytestmark = pytest.mark.gui

F64 = NDArray[np.float64]
GRAMS_PER_MM3 = 0.00124
BORE_MM, OUTSIDE_MM, HEIGHT_MM = 2.5, 15.0, 14.0
PLACED = Transform.from_parts((70.0, 90.0, 0.0), (0.0, 0.0, 25.0))


# ------------------------------------------------------------------------ builders
def drum_mesh() -> TriMesh:
    outer = manifold3d.Manifold.cylinder(HEIGHT_MM, OUTSIDE_MM, OUTSIDE_MM, 64)
    bore = manifold3d.Manifold.cylinder(HEIGHT_MM + 2.0, BORE_MM, BORE_MM, 48).translate([0, 0, -1])
    out = (outer - bore).to_mesh()
    return TriMesh(
        np.asarray(out.vert_properties, dtype=np.float64)[:, :3].copy(),
        np.asarray(out.tri_verts, dtype=np.int32),
    )


MESH = drum_mesh()


def drum(body_id: str = "drum", transform: Transform = PLACED) -> Body:
    return body_from_mesh(body_id, "Drum", MESH).with_transform(transform)


def triangle_where(want: Callable[[F64, F64, float], bool]) -> int:
    """First triangle (in the drum's own frame) with centre, unit normal and radius that fit."""
    corners = MESH.vertices[MESH.faces]
    for i, tri in enumerate(corners):
        normal = np.cross(tri[1] - tri[0], tri[2] - tri[0])
        normal /= np.linalg.norm(normal)
        centre = tri.mean(axis=0)
        if want(centre, normal, float(np.hypot(centre[0], centre[1]))):
            return i
    raise AssertionError("no such triangle")


def _on_wall(radius: float, inward: bool) -> Callable[[F64, F64, float], bool]:
    def want(centre: F64, normal: F64, r: float) -> bool:
        if abs(r - radius) > 0.05 or abs(normal[2]) > 1e-6 or 1.0 < centre[2] < 13.0 == False:
            return False
        facing = float(normal[0] * centre[0] + normal[1] * centre[1]) / max(r, 1e-9)
        return facing < -0.9 if inward else facing > 0.9

    return want


BORE_TRIANGLE = triangle_where(_on_wall(BORE_MM, inward=True))
OUTSIDE_TRIANGLE = triangle_where(_on_wall(OUTSIDE_MM, inward=False))
TOP_TRIANGLE = triangle_where(lambda c, n, r: bool(n[2] > 0.99))


def spin(volume: float = 1000.0, offset: float = 0.5, wobble: float = 50.0) -> Spin:
    return Spin(
        volume,
        np.array([offset, 0.0, 0.0]),
        np.array([0.0, wobble, 0.0]),
        np.array([1.0, 2.0, 3.0]),
    )


def plan(corrected: float = 1.0, added: float = 0.0, removed: float = 0.0) -> WidthPlan:
    field = WidthField(np.zeros(3), 5.0, np.ones((2, 2, 2)))
    return WidthPlan(field, corrected, added, removed)


def balance_of(
    goal: BalanceGoal = BalanceGoal.EITHER,
    target_g: float | None = None,
    home: Transform = PLACED,
) -> Balance:
    return Balance(
        home,
        np.array([0.0, 0.0, 0.0]),
        np.array([0.0, 0.0, 1.0]),
        goal,
        WidthField(np.zeros(3), 5.0, np.ones((2, 2, 2))),
        target_g,
        "ab" * 32,
    )


def balanced_result(
    body: Body,
    goal: BalanceGoal = BalanceGoal.EITHER,
    target_g: float | None = None,
    corrected: float = 1.0,
    added: float = 1000.0,
    removed: float = 500.0,
) -> Balanced:
    changed = dataclasses.replace(body, balance=balance_of(goal, target_g, body.transform))
    return Balanced(
        changed, spin(1000.0, 0.8), spin(1100.0, 0.001), plan(corrected, added, removed)
    )


INPUTS = Inputs(SliceSettings(), 0.4, None, GRAMS_PER_MM3)


class Window:
    """The fake host: one plate, and a record of everything the view asked for."""

    def __init__(self, *bodies: Body) -> None:
        self.bodies = list(bodies)
        self.inputs: Inputs | str = INPUTS
        self.busy = False
        self.accept = True
        self.jobs: list[tuple[Any, Callable[[Any], None], str]] = []
        self.kept: list[Body] = []
        self.left = 0
        self.axes: list[tuple[F64 | None, F64 | None]] = []
        self.refits = 0

    def host(self) -> Host:
        return Host(
            plate=lambda: Plate(bodies=tuple(self.bodies)),
            inputs=lambda: self.inputs,
            busy=lambda: self.busy,
            run=self._run,
            keep=self._keep,
            leave=self._leave,
            show_axis=lambda line, center: self.axes.append((line, center)),
            refit=self._refit,
        )

    def _run(self, work: Any, done: Callable[[Any], None], text: str) -> bool:
        if not self.accept:
            return False
        self.jobs.append((work, done, text))
        return True

    def _keep(self, body: Body) -> None:
        self.kept.append(body)
        self.bodies = [body if b.id == body.id else b for b in self.bodies]

    def _leave(self) -> None:
        self.left += 1

    def _refit(self) -> None:
        self.refits += 1

    def finish(self, index: int = -1, stopped: bool = False) -> Any:
        """Run a kept job and hand its result to the view, as the window would."""
        work, done, _text = self.jobs[index]
        outcome = work(lambda: stopped)
        done(outcome)
        return outcome

    def replace(self, body: Body) -> None:
        self.bodies = [body if b.id == body.id else b for b in self.bodies]


class Calls:
    """The fakes of ``measure_part`` and ``balance_part``."""

    def __init__(self) -> None:
        self.measured: list[tuple[Any, ...]] = []
        self.balanced: list[dict[str, Any]] = []
        self.spin = spin()
        self.result: Balanced | None = None
        self.error: Exception | None = None


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> Calls:
    record = Calls()

    def measure(plate: Plate, part: Body, axis: Axis, settings: SliceSettings, **more: Any) -> Spin:
        record.measured.append((plate, part, axis, settings, more))
        if record.error is not None:
            raise record.error
        return record.spin

    def balance(
        plate: Plate, part: Body, axis: Axis, settings: SliceSettings, **more: Any
    ) -> Balanced:
        record.balanced.append(
            {"plate": plate, "part": part, "axis": axis, "settings": settings, **more}
        )
        if record.error is not None:
            raise record.error
        assert record.result is not None
        return record.result

    monkeypatch.setattr(balance_view, "measure_part", measure)
    monkeypatch.setattr(balance_view, "balance_part", balance)
    return record


@pytest.fixture
def panel(qtbot: QtBot) -> BalancePanel:
    widget = BalancePanel()
    qtbot.addWidget(widget)
    return widget


def make_view(panel: BalancePanel, *bodies: Body) -> tuple[BalanceView, Window]:
    window = Window(*bodies)
    return BalanceView(panel, window.host()), window


def shown(widget: QtWidgets.QWidget, panel: QtWidgets.QWidget) -> bool:
    """Whether it would be visible if the panel were: it isn't hidden by itself or a parent."""
    return widget.isVisibleTo(panel)


# ------------------------------------------------------------------------ 1. spin_cells
def test_the_cells_say_weight_offset_wobble_and_the_two_loads() -> None:
    cells = spin_cells(spin(1000.0, 0.5, 50.0), 10_000, GRAMS_PER_MM3)
    assert len(cells) == len(ROWS) == 5
    assert cells[0] == "1.24 g"
    assert cells[1] == "0.500 mm"
    assert cells[2] == "0.1 g·mm²"  # 50 mm5 x 0.00124 g/mm3 = 0.062
    assert cells[3].endswith(" N")
    assert cells[4].endswith(" N·mm")


@pytest.mark.parametrize(
    ("volume", "text"),
    [(1000.0, "1.24 g"), (1.0, "0.00 g"), (123_456.0, "153.09 g"), (0.0, "0.00 g")],
)
def test_the_weight_has_two_decimals_in_grams(volume: float, text: str) -> None:
    assert spin_cells(spin(volume), 1000, GRAMS_PER_MM3)[0] == text


@pytest.mark.parametrize(
    ("offset", "text"),
    [(0.0, "0.000 mm"), (0.0004, "0.000 mm"), (0.0005, "0.001 mm"), (12.3456, "12.346 mm")],
)
def test_the_offset_is_the_length_of_the_vector_with_three_decimals(
    offset: float, text: str
) -> None:
    got = spin_cells(spin(offset=offset), 1000, GRAMS_PER_MM3)[1]
    assert got in (text, f"{offset:.3f} mm")


def test_the_offset_is_the_length_of_the_whole_vector() -> None:
    s = Spin(1000.0, np.array([0.3, 0.4, 0.0]), np.zeros(3), np.zeros(3))
    assert spin_cells(s, 1000, GRAMS_PER_MM3)[1] == "0.500 mm"


def test_the_wobble_is_the_length_of_the_vector_in_gram_mm2() -> None:
    s = Spin(1000.0, np.zeros(3), np.array([3000.0, 4000.0, 0.0]), np.zeros(3))
    assert spin_cells(s, 1000, GRAMS_PER_MM3)[2] == f"{5000.0 * GRAMS_PER_MM3:.1f} g·mm²"


def number_of(text: str) -> float:
    return float(text.split()[0])


@pytest.mark.parametrize("rpm", [500, 3000, 10_000, 60_000])
@pytest.mark.parametrize("offset", [0.5, 2.0])
def test_the_loads_are_those_of_the_spin_with_the_density_in_g_per_cm3(
    rpm: int, offset: float
) -> None:
    s = spin(1000.0, offset, 300.0)
    cells = spin_cells(s, rpm, GRAMS_PER_MM3)
    force = s.force_n(rpm, GRAMS_PER_MM3 * 1000.0)
    couple = s.couple_n_mm(rpm, GRAMS_PER_MM3 * 1000.0)
    for cell, value in ((cells[3], force), (cells[4], couple)):
        assert number_of(cell) == pytest.approx(value, abs=0.06 if value < 100.0 else 0.6)


def test_the_loads_follow_the_speed_as_its_square() -> None:
    big = spin(1000.0, 8.0, 2_000_000.0)
    slow = spin_cells(big, 10_000, GRAMS_PER_MM3)
    fast = spin_cells(big, 20_000, GRAMS_PER_MM3)
    assert number_of(slow[3]) > 5.0
    assert number_of(slow[4]) > 5.0
    assert number_of(fast[3]) == pytest.approx(4.0 * number_of(slow[3]), rel=0.05)
    assert number_of(fast[4]) == pytest.approx(4.0 * number_of(slow[4]), rel=0.05)
    # the weight, offset and wobble don't depend on the speed
    assert fast[:3] == slow[:3]


def test_a_load_has_one_decimal_below_100_and_none_from_100() -> None:
    small = spin_cells(spin(offset=0.5), 3000, GRAMS_PER_MM3)[3]
    big = spin_cells(spin(offset=5.0), 60_000, GRAMS_PER_MM3)[3]
    assert "." in small.split()[0]
    assert "." not in big.split()[0]
    assert number_of(big) >= 100.0


def test_a_load_that_is_practically_nothing_says_zero() -> None:
    balanced = Spin(1000.0, np.zeros(3), np.zeros(3), np.zeros(3))
    cells = spin_cells(balanced, 10_000, GRAMS_PER_MM3)
    assert cells[3] == "0.0 N"
    assert cells[4] == "0.0 N·mm"
    assert cells[2] == "0.0 g·mm²"


# --------------------------------------------------------------------------- 2. verdict
def verdict_of(**kw: float) -> str:
    plan_ = plan(
        kw.get("corrected", 1.0), kw.get("added_g", 0.0) / 0.001, kw.get("removed_g", 0.0) / 0.001
    )
    result = Balanced(drum(), spin(), spin(), plan_)
    return verdict(result, 0.001)


def test_the_verdict_for_adding_only() -> None:
    text = verdict_of(added_g=2.5)
    assert text == "The infill adds 2.50 g."


def test_the_verdict_for_taking_away_only() -> None:
    text = verdict_of(removed_g=1.25)
    assert text == "The infill takes 1.25 g away."


def test_the_verdict_for_both() -> None:
    text = verdict_of(added_g=2.0, removed_g=1.0)
    assert text == "The infill adds 2.00 g and takes 1.00 g away."


@pytest.mark.parametrize("grams", [0.0, 0.001, 0.0049])
def test_the_verdict_for_almost_nothing(grams: float) -> None:
    assert verdict_of(added_g=grams, removed_g=grams) == "The infill changes almost nothing."


def test_one_tiny_side_is_left_out_of_the_sentence() -> None:
    text = verdict_of(added_g=3.0, removed_g=0.001)
    assert "away" not in text
    assert "adds 3.00 g" in text


@pytest.mark.parametrize(
    ("corrected", "percent"),
    [(0.6, 60), (0.0, 0), (0.1234, 12), (0.999, 99), (0.99949, 99), (0.2999999, 29)],
)
def test_a_part_that_is_only_partly_corrected_says_how_much_rounded_down(
    corrected: float, percent: int
) -> None:
    text = verdict_of(added_g=1.0, corrected=corrected)
    assert f"{percent} % of the imbalance" in text


@pytest.mark.parametrize("corrected", [ALL_OF_IT, 0.9996, 1.0])
def test_a_complete_correction_adds_no_percentage(corrected: float) -> None:
    text = verdict_of(added_g=1.0, corrected=corrected)
    assert "%" not in text
    assert "imbalance" not in text


def test_the_percentage_is_never_100() -> None:
    for corrected in np.linspace(0.9, 0.99999, 400):
        assert "100 %" not in verdict_of(added_g=1.0, corrected=float(corrected))


# ------------------------------------------------------------------------- 3. axis_line
def test_the_axis_line_goes_through_the_part_and_10_mm_out_at_both_ends() -> None:
    part = drum()
    axis = Axis(np.array([70.0, 90.0, 5.0]), np.array([0.0, 0.0, 1.0]))
    line = axis_line(part, axis)
    assert line.shape == (2, 3)
    assert line[:, :2] == pytest.approx(np.array([[70.0, 90.0]] * 2), abs=1e-9)
    assert line[:, 2] == pytest.approx([-AXIS_OVERHANG_MM, HEIGHT_MM + AXIS_OVERHANG_MM], abs=1e-6)
    assert AXIS_OVERHANG_MM == 10.0


@pytest.mark.parametrize(
    "placement",
    [
        Transform.from_parts((70.0, 90.0, 0.0), (0.0, 0.0, 25.0)),
        Transform.from_parts((20.0, 130.0, 12.0), (35.0, -20.0, 70.0)),
        Transform.from_parts((20.0, 30.0, 5.0), (90.0, 0.0, 0.0)),
    ],
    ids=["turned", "tilted", "on its side"],
)
def test_the_axis_line_of_a_placed_and_turned_part_covers_every_corner(
    placement: Transform,
) -> None:
    part = drum(transform=placement)
    axis = Axis(np.zeros(3), np.array([0.0, 0.0, 1.0])).placed(placement)
    line = axis_line(part, axis)
    along = (part.world_vertices() - axis.point) @ axis.direction
    ends = (line - axis.point) @ axis.direction
    assert ends[0] == pytest.approx(along.min() - AXIS_OVERHANG_MM, abs=1e-6)
    assert ends[1] == pytest.approx(along.max() + AXIS_OVERHANG_MM, abs=1e-6)
    for point in line:
        assert np.linalg.norm(axis.offset_of(point)) == pytest.approx(0.0, abs=1e-6)
    assert np.linalg.norm(line[1] - line[0]) == pytest.approx(
        along.max() - along.min() + 2.0 * AXIS_OVERHANG_MM, abs=1e-6
    )


def test_the_axis_line_runs_from_low_to_high_along_the_axis() -> None:
    part = drum()
    axis = Axis(np.array([70.0, 90.0, 5.0]), np.array([0.0, 0.0, -1.0]))
    line = axis_line(part, axis)
    assert (line[1] - line[0]) @ axis.direction > 0.0


# ------------------------------------------------------------------------- 4. the panel
def test_the_goal_choices_cover_every_goal_once(panel: BalancePanel) -> None:
    assert [g for g, _ in GOAL_CHOICES] == list(BalanceGoal)
    assert panel.goal_combo.count() == len(BalanceGoal)
    assert panel.goal is BalanceGoal.EITHER
    assert panel.rpm_spin.value() == DEFAULT_RPM


def test_set_goal_shows_it_without_a_changed_signal(panel: BalancePanel, qtbot: QtBot) -> None:
    with qtbot.assertNotEmitted(panel.changed):
        panel.set_goal(BalanceGoal.WEIGHT, 12.5)
        panel.set_goal(BalanceGoal.ADD, None)
        panel.set_goal(BalanceGoal.REMOVE, 3.0)
    assert panel.goal is BalanceGoal.REMOVE
    assert panel.weight_spin.value() == 3.0


def test_set_goal_without_a_weight_keeps_the_weight(panel: BalancePanel) -> None:
    panel.set_goal(BalanceGoal.WEIGHT, 7.5)
    panel.set_goal(BalanceGoal.ADD, None)
    assert panel.weight_spin.value() == 7.5


def test_editing_the_goal_the_weight_or_the_speed_emits_changed(
    panel: BalancePanel, qtbot: QtBot
) -> None:
    with qtbot.waitSignal(panel.changed, timeout=1000):
        panel.goal_combo.setCurrentIndex(2)
        panel.goal_combo.activated.emit(2)
    assert panel.goal is BalanceGoal.REMOVE
    with qtbot.waitSignal(panel.changed, timeout=1000):
        panel.weight_spin.setValue(21.0)
    with qtbot.waitSignal(panel.changed, timeout=1000):
        panel.rpm_spin.setValue(5000)


def test_the_buttons_emit_their_signals(panel: BalancePanel, qtbot: QtBot) -> None:
    for button, signal in (
        (panel.balance_button, panel.balance_clicked),
        (panel.keep_button, panel.keep_clicked),
        (panel.remove_button, panel.remove_clicked),
        (panel.back_button, panel.back_clicked),
    ):
        with qtbot.waitSignal(signal, timeout=1000):
            button.click()


def test_the_table_is_hidden_without_numbers(panel: BalancePanel) -> None:
    panel.show()
    panel.set_columns(None, None)
    assert not panel.table.isVisible()


def test_one_column_shows_the_table_but_not_the_second_column(panel: BalancePanel) -> None:
    panel.show()
    now = tuple(f"n{k}" for k in range(len(ROWS)))
    panel.set_columns(now, None)
    assert panel.table.isVisible()
    assert panel.heads[0].isVisible()
    assert not panel.heads[1].isVisible()
    for first, second in panel.cells:
        assert first.isVisible()
        assert not second.isVisible()
    assert [pair[0].text() for pair in panel.cells] == list(now)


def test_two_columns_show_both(panel: BalancePanel) -> None:
    panel.show()
    now = tuple(f"n{k}" for k in range(len(ROWS)))
    after = tuple(f"a{k}" for k in range(len(ROWS)))
    panel.set_columns(now, after)
    assert panel.table.isVisible()
    assert panel.heads[1].isVisible()
    assert all(second.isVisible() for _first, second in panel.cells)
    assert [pair[1].text() for pair in panel.cells] == list(after)


def test_the_second_column_alone_still_shows_the_table(panel: BalancePanel) -> None:
    panel.show()
    panel.set_columns(None, tuple("x" for _ in ROWS))
    assert panel.table.isVisible()
    assert panel.heads[1].isVisible()


def test_going_back_to_one_column_empties_the_second(panel: BalancePanel) -> None:
    panel.set_columns(tuple("a" for _ in ROWS), tuple("b" for _ in ROWS))
    panel.set_columns(tuple("a" for _ in ROWS), None)
    assert all(second.text() == "" for _first, second in panel.cells)


def test_every_label_shows_plain_text(panel: BalancePanel) -> None:
    labels = panel.findChildren(QtWidgets.QLabel)
    assert len(labels) > 10
    rich = {
        label.text() for label in labels if label.textFormat() != QtCore.Qt.TextFormat.PlainText
    }
    # Only the four fixed titles above the fields are left at Qt's automatic format; they hold
    # constant text, never a part name. Everything that can show file text is plain.
    assert rich <= {
        "Axis",
        "What may happen to the weight",
        "Wanted weight",
        "Speed, for the loads on the axle",
    }


def test_html_in_a_label_is_not_interpreted(panel: BalancePanel) -> None:
    panel.note.setText("<b>bold</b> <img src='x'>")
    assert panel.note.textFormat() == QtCore.Qt.TextFormat.PlainText
    assert panel.note.text() == "<b>bold</b> <img src='x'>"


# --------------------------------------------------------------------------- 5. open
def test_without_an_axis_nothing_runs_and_the_panel_asks_for_one(
    panel: BalancePanel, calls: Calls
) -> None:
    view, window = make_view(panel, drum())
    view.open(window.bodies[0])
    assert window.jobs == []
    assert view.axis is None
    assert view.part_id == "drum"
    assert panel.axis_label.text() == ASK_FOR_AXIS
    assert not panel.balance_button.isEnabled()
    assert window.axes[-1] == (None, None)
    assert window.refits >= 1


def test_a_triangle_on_a_round_hole_measures_at_once(panel: BalancePanel, calls: Calls) -> None:
    view, window = make_view(panel, drum())
    view.open(window.bodies[0], BORE_TRIANGLE)
    assert len(window.jobs) == 1
    assert window.jobs[0][2]  # a text for the wait
    assert view.axis is not None
    assert view.axis.direction == pytest.approx([0.0, 0.0, 1.0], abs=1e-6)
    assert view.axis.offset_of(np.array([70.0, 90.0, 0.0])) == pytest.approx(np.zeros(3), abs=1e-4)
    assert panel.axis_label.text() == "Round hole, 5.00 mm across"
    assert panel.balance_button.isEnabled()
    window.finish()
    assert len(calls.measured) == 1
    assert calls.measured[0][2] is view.axis
    assert calls.measured[0][3] is INPUTS.settings
    assert view.now is calls.spin


def test_a_measured_part_shows_its_numbers_and_the_axis(panel: BalancePanel, calls: Calls) -> None:
    view, window = make_view(panel, drum())
    panel.show()
    view.open(window.bodies[0], BORE_TRIANGLE)
    window.finish()
    assert panel.table.isVisible()
    assert [pair[0].text() for pair in panel.cells] == list(
        spin_cells(calls.spin, panel.rpm_spin.value(), GRAMS_PER_MM3)
    )
    line, center = window.axes[-1]
    assert line is not None
    assert center == pytest.approx(calls.spin.center_mm)
    assert panel.note.isVisible()
    assert "not from a print" in panel.note.text()


def test_the_wanted_weight_starts_at_what_the_part_weighs(
    panel: BalancePanel, calls: Calls
) -> None:
    view, window = make_view(panel, drum())
    view.open(window.bodies[0], BORE_TRIANGLE)
    window.finish()
    assert panel.weight_spin.value() == pytest.approx(1000.0 * GRAMS_PER_MM3, abs=0.006)
    assert panel.goal is BalanceGoal.EITHER


def test_a_triangle_on_a_flat_face_gives_no_axis(panel: BalancePanel, calls: Calls) -> None:
    view, window = make_view(panel, drum())
    view.open(window.bodies[0], TOP_TRIANGLE)
    assert view.axis is None
    assert window.jobs == []
    assert panel.axis_label.text() == ASK_FOR_AXIS


def test_a_part_that_is_balanced_already_shows_its_old_axis_goal_and_is_measured(
    panel: BalancePanel, calls: Calls
) -> None:
    home = Transform.from_parts((70.0, 90.0, 0.0))
    now = Transform.from_parts((40.0, 120.0, 0.0), (0.0, 0.0, 53.0))  # moved and turned since
    body = dataclasses.replace(
        drum(transform=now), balance=balance_of(BalanceGoal.WEIGHT, 12.5, home)
    )
    view, window = make_view(panel, body)
    view.open(body)
    assert view.axis is not None
    expected = Axis(np.zeros(3), np.array([0.0, 0.0, 1.0])).placed(now)
    assert view.axis.point == pytest.approx(expected.point, abs=1e-9)
    assert view.axis.direction == pytest.approx(expected.direction, abs=1e-9)
    assert panel.goal is BalanceGoal.WEIGHT
    assert panel.weight_spin.value() == 12.5
    assert len(window.jobs) == 1  # measured at once
    assert "Click another round face" in panel.axis_label.text()  # says it is the old one
    assert panel.remove_button.isEnabled() or panel.remove_button.isVisibleTo(panel)


def test_a_balanced_part_keeps_its_own_goal_after_measuring(
    panel: BalancePanel, calls: Calls
) -> None:
    body = dataclasses.replace(drum(), balance=balance_of(BalanceGoal.ADD))
    view, window = make_view(panel, body)
    view.open(body)
    window.finish()
    assert panel.goal is BalanceGoal.ADD  # measuring doesn't touch the goal of a balanced part
    assert view.now is calls.spin


def test_a_triangle_wins_over_the_old_axis(panel: BalancePanel, calls: Calls) -> None:
    body = dataclasses.replace(drum(), balance=balance_of())
    view, window = make_view(panel, body)
    view.open(body, BORE_TRIANGLE)
    assert panel.axis_label.text() == "Round hole, 5.00 mm across"
    assert len(window.jobs) == 1


def test_a_flat_triangle_on_a_balanced_part_falls_back_to_the_old_axis(
    panel: BalancePanel, calls: Calls
) -> None:
    body = dataclasses.replace(drum(), balance=balance_of())
    view, window = make_view(panel, body)
    view.open(body, TOP_TRIANGLE)
    assert view.axis is not None
    assert len(window.jobs) == 1


def test_settings_that_cannot_be_used_are_said_and_nothing_runs(
    panel: BalancePanel, calls: Calls
) -> None:
    view, window = make_view(panel, drum())
    window.inputs = "Pick a printer first."
    view.open(window.bodies[0], BORE_TRIANGLE)
    assert window.jobs == []
    assert "Pick a printer first." in panel.note.text()


def test_a_measurement_that_fails_shows_why(panel: BalancePanel, calls: Calls) -> None:
    view, window = make_view(panel, drum())
    view.open(window.bodies[0], BORE_TRIANGLE)
    calls.error = SliceError("the part floats")
    window.finish()
    assert "the part floats" in panel.note.text()
    assert view.now is None


def test_a_measurement_refused_by_the_window_is_said(panel: BalancePanel, calls: Calls) -> None:
    view, window = make_view(panel, drum())
    window.accept = False
    view.open(window.bodies[0], BORE_TRIANGLE)
    assert window.jobs == []
    assert "running" in panel.note.text()


# --------------------------------------------------------------------------- 6. picked
def opened_on_bore(panel: BalancePanel) -> tuple[BalanceView, Window]:
    view, window = make_view(
        panel, drum(), drum("other", Transform.from_parts((150.0, 150.0, 0.0)))
    )
    view.open(window.bodies[0], BORE_TRIANGLE)
    return view, window


def test_a_flat_face_gives_a_message_and_keeps_the_old_axis(
    panel: BalancePanel, calls: Calls
) -> None:
    view, window = opened_on_bore(panel)
    axis, jobs = view.axis, len(window.jobs)
    view.picked("drum", TOP_TRIANGLE)
    assert view.axis is axis
    assert len(window.jobs) == jobs
    assert panel.note.text().startswith("This face isn't round.")
    assert ASK_FOR_AXIS in panel.note.text()
    assert panel.axis_label.text() == "Round hole, 5.00 mm across"


def test_a_round_hole_is_named_with_its_diameter(panel: BalancePanel, calls: Calls) -> None:
    view, _window = make_view(panel, drum())
    view.open(_window.bodies[0])
    view.picked("drum", BORE_TRIANGLE)
    assert panel.axis_label.text() == "Round hole, 5.00 mm across"


def test_a_round_outside_face_is_named_as_such_with_its_diameter(
    panel: BalancePanel, calls: Calls
) -> None:
    view, window = make_view(panel, drum())
    view.open(window.bodies[0])
    view.picked("drum", OUTSIDE_TRIANGLE)
    assert panel.axis_label.text() == "Round outside, 30.00 mm across"
    assert len(window.jobs) == 1
    assert view.axis is not None
    assert view.axis.offset_of(np.array([70.0, 90.0, 4.0])) == pytest.approx(np.zeros(3), abs=1e-3)


def test_a_good_pick_clears_an_earlier_message(panel: BalancePanel, calls: Calls) -> None:
    view, window = make_view(panel, drum())
    view.open(window.bodies[0])
    view.picked("drum", TOP_TRIANGLE)
    assert "isn't round" in panel.note.text()
    view.picked("drum", BORE_TRIANGLE)
    assert "isn't round" not in panel.note.text()


def test_a_click_on_another_body_or_on_nothing_does_nothing(
    panel: BalancePanel, calls: Calls
) -> None:
    view, window = opened_on_bore(panel)
    axis, jobs, note = view.axis, len(window.jobs), panel.note.text()
    for body_id, triangle in (
        ("other", BORE_TRIANGLE),
        (None, None),
        (None, 3),
        ("drum", None),
        ("nope", 1),
    ):
        view.picked(body_id, triangle)
    assert view.axis is axis
    assert len(window.jobs) == jobs
    assert panel.note.text() == note
    assert panel.axis_label.text() == "Round hole, 5.00 mm across"


def test_a_click_while_the_view_is_closed_does_nothing(panel: BalancePanel, calls: Calls) -> None:
    view, window = make_view(panel, drum())
    view.picked("drum", BORE_TRIANGLE)
    assert view.axis is None
    assert window.jobs == []


def test_a_triangle_out_of_range_is_not_a_round_face(panel: BalancePanel, calls: Calls) -> None:
    view, window = make_view(panel, drum())
    view.open(window.bodies[0])
    view.picked("drum", 10**9)
    assert view.axis is None
    assert "isn't round" in panel.note.text()


def test_the_same_pick_asked_twice_is_worked_out_once(
    panel: BalancePanel, calls: Calls, monkeypatch: pytest.MonkeyPatch
) -> None:
    count = 0
    real = cylinder_at

    def counting(body: Body, triangle: int) -> Any:
        nonlocal count
        count += 1
        return real(body, triangle)

    monkeypatch.setattr(balance_view, "cylinder_at", counting)
    view, window = make_view(panel, drum())
    view.open(window.bodies[0])
    for _ in range(5):
        assert view.cylinder(window.bodies[0], BORE_TRIANGLE) is not None
    assert count == 1


# -------------------------------------------------------------------------- 7. balance
def ready(panel: BalancePanel, calls: Calls) -> tuple[BalanceView, Window]:
    view, window = make_view(panel, drum())
    view.open(window.bodies[0], BORE_TRIANGLE)
    window.finish()
    calls.result = balanced_result(window.bodies[0])
    return view, window


def test_balance_passes_goal_weight_and_nozzle_on(panel: BalancePanel, calls: Calls) -> None:
    window_inputs = Inputs(SliceSettings(), 0.6, 35.0, 0.002)
    view, window = ready(panel, calls)
    window.inputs = window_inputs
    panel.set_goal(BalanceGoal.WEIGHT, 12.5)
    calls.result = balanced_result(window.bodies[0], BalanceGoal.WEIGHT, 12.5)
    view.balance()
    assert window.jobs[-1][2]
    window.finish()
    (call,) = calls.balanced
    assert call["goal"] is BalanceGoal.WEIGHT
    assert call["target_g"] == 12.5
    assert call["nozzle_mm"] == 0.6
    assert call["grams_per_mm3"] == 0.002
    assert call["slope_limit_deg"] == 35.0
    assert call["settings"] is window_inputs.settings
    assert call["axis"] is view.axis
    assert call["part"].id == "drum"
    assert callable(call["cancel"])


@pytest.mark.parametrize("goal", [BalanceGoal.EITHER, BalanceGoal.ADD, BalanceGoal.REMOVE])
def test_only_the_weight_goal_passes_a_target(
    panel: BalancePanel, calls: Calls, goal: BalanceGoal
) -> None:
    view, window = ready(panel, calls)
    panel.set_goal(goal, 9.0)
    calls.result = balanced_result(window.bodies[0], goal)
    view.balance()
    window.finish()
    assert calls.balanced[0]["goal"] is goal
    assert calls.balanced[0]["target_g"] is None


def test_the_work_is_told_when_to_stop(panel: BalancePanel, calls: Calls) -> None:
    view, window = ready(panel, calls)
    view.balance()
    window.finish(stopped=True)
    assert calls.balanced[0]["cancel"]() is True


def test_the_result_shows_in_the_second_column(panel: BalancePanel, calls: Calls) -> None:
    view, window = ready(panel, calls)
    panel.show()
    view.balance()
    window.finish()
    assert view.result is calls.result
    assert panel.heads[1].isVisible()
    assert [pair[1].text() for pair in panel.cells] == list(
        spin_cells(calls.result.after, panel.rpm_spin.value(), GRAMS_PER_MM3)  # type: ignore[union-attr]
    )
    assert panel.keep_button.isVisible()
    assert verdict(calls.result, GRAMS_PER_MM3) in panel.note.text()  # type: ignore[arg-type]
    assert window.axes[-1][1] == pytest.approx(calls.result.after.center_mm)  # type: ignore[union-attr]


def test_a_weight_out_of_reach_becomes_a_sentence_with_both_limits_in_grams(
    panel: BalancePanel, calls: Calls
) -> None:
    view, window = ready(panel, calls)
    calls.error = WeightOutOfReach(800.0, 1500.0)
    view.balance()
    window.finish()
    text = panel.note.text()
    assert text.startswith("The infill can only give weights from 0.99 to 1.86 g.")
    assert view.result is None


@pytest.mark.parametrize(
    "error",
    [BalanceError("no infill here"), SliceError("the part floats")],
    ids=["balance", "slice"],
)
def test_other_errors_are_shown(panel: BalancePanel, calls: Calls, error: Exception) -> None:
    view, window = ready(panel, calls)
    calls.error = error
    view.balance()
    window.finish()
    assert str(error) in panel.note.text()
    assert view.result is None


def test_an_error_is_cleaned_of_control_characters_and_cut_at_500(
    panel: BalancePanel, calls: Calls
) -> None:
    view, window = ready(panel, calls)
    nasty = "bad\x1b[31m red\x00\x07 \u202egnirts\n\tnext " + "x" * 800
    calls.error = BalanceError(nasty)
    view.balance()
    window.finish()
    text = panel.note.text().split(" Calculated from")[0]
    assert 0 < len(text) <= 500
    assert all(ch.isprintable() for ch in text)
    assert "\x1b" not in text
    assert "\u202e" not in text
    assert text.startswith("bad")


def test_a_refused_run_gives_a_message(panel: BalancePanel, calls: Calls) -> None:
    view, window = ready(panel, calls)
    window.accept = False
    view.balance()
    assert "Something else is running" in panel.note.text()
    assert calls.balanced == []


def test_balance_without_an_axis_does_nothing(panel: BalancePanel, calls: Calls) -> None:
    view, window = make_view(panel, drum())
    view.open(window.bodies[0])
    view.balance()
    assert window.jobs == []


def test_balance_with_unusable_settings_says_so(panel: BalancePanel, calls: Calls) -> None:
    view, window = ready(panel, calls)
    window.inputs = "The printer has no nozzle."
    jobs = len(window.jobs)
    view.balance()
    assert len(window.jobs) == jobs
    assert "no nozzle" in panel.note.text()


def test_the_balance_button_is_off_while_something_runs(panel: BalancePanel, calls: Calls) -> None:
    view, window = ready(panel, calls)
    assert panel.balance_button.isEnabled()
    window.busy = True
    view.refresh()
    assert not panel.balance_button.isEnabled()
    window.busy = False
    view.refresh()
    assert panel.balance_button.isEnabled()


def test_a_new_balancing_drops_the_old_result_at_once(panel: BalancePanel, calls: Calls) -> None:
    view, window = ready(panel, calls)
    view.balance()
    window.finish()
    assert view.result is not None
    view.balance()
    assert view.result is None


# ------------------------------------------------------------------- 8. stale results
def test_a_measurement_for_another_axis_is_ignored(panel: BalancePanel, calls: Calls) -> None:
    view, window = make_view(panel, drum())
    view.open(window.bodies[0], BORE_TRIANGLE)
    view.picked("drum", OUTSIDE_TRIANGLE)  # a new axis while the first measurement runs
    first = window.jobs[0]
    done_value = first[0](lambda: False)
    first[1](done_value)
    assert view.now is None
    window.finish()  # the second one counts
    assert view.now is calls.spin


def test_a_measurement_for_a_part_that_changed_is_ignored(
    panel: BalancePanel, calls: Calls
) -> None:
    view, window = make_view(panel, drum())
    view.open(window.bodies[0], BORE_TRIANGLE)
    window.replace(drum(transform=Transform.from_parts((10.0, 10.0, 0.0))))
    window.finish(0)
    assert view.now is None


def test_a_balancing_for_another_axis_or_part_is_ignored(panel: BalancePanel, calls: Calls) -> None:
    view, window = ready(panel, calls)
    view.balance()
    view.picked("drum", OUTSIDE_TRIANGLE)
    window.finish(-2)
    assert view.result is None
    view.balance()
    window.replace(drum(transform=Transform.from_parts((10.0, 10.0, 0.0))))
    window.finish()
    assert view.result is None


def test_a_late_result_after_closing_changes_nothing(panel: BalancePanel, calls: Calls) -> None:
    view, window = ready(panel, calls)
    view.balance()
    view.close()
    shown_before = list(window.axes)
    window.finish()
    assert view.result is None
    assert view.now is None
    assert window.axes == shown_before


def test_a_result_for_a_part_that_was_removed_is_ignored(panel: BalancePanel, calls: Calls) -> None:
    view, window = ready(panel, calls)
    view.balance()
    window.bodies = []
    window.finish()
    assert view.result is None


# --------------------------------------------------- 9. a result for another goal or weight
def with_result(
    panel: BalancePanel,
    calls: Calls,
    goal: BalanceGoal = BalanceGoal.EITHER,
    target: float | None = None,
) -> tuple[BalanceView, Window]:
    view, window = ready(panel, calls)
    panel.set_goal(goal, target)
    calls.result = balanced_result(window.bodies[0], goal, target)
    view.balance()
    window.finish()
    assert view.result is not None
    return view, window


def test_changing_the_goal_drops_a_result_made_for_another(
    panel: BalancePanel, calls: Calls
) -> None:
    view, _window = with_result(panel, calls)
    panel.goal_combo.setCurrentIndex(1)
    panel.goal_combo.activated.emit(1)
    assert view.result is None
    assert not panel.keep_button.isVisibleTo(panel)


def test_choosing_the_same_goal_again_keeps_the_result(panel: BalancePanel, calls: Calls) -> None:
    view, _window = with_result(panel, calls)
    panel.goal_combo.activated.emit(panel.goal_combo.currentIndex())
    assert view.result is not None


def test_changing_the_wanted_weight_drops_a_weight_result(
    panel: BalancePanel, calls: Calls
) -> None:
    view, _window = with_result(panel, calls, BalanceGoal.WEIGHT, 12.5)
    panel.weight_spin.setValue(13.0)
    assert view.result is None


def test_the_same_wanted_weight_keeps_the_weight_result(panel: BalancePanel, calls: Calls) -> None:
    view, _window = with_result(panel, calls, BalanceGoal.WEIGHT, 12.5)
    panel.weight_spin.setValue(12.5)
    assert view.result is not None


def test_the_wanted_weight_means_nothing_to_another_goal(panel: BalancePanel, calls: Calls) -> None:
    view, _window = with_result(panel, calls, BalanceGoal.ADD)
    panel.weight_spin.setValue(77.0)
    assert view.result is not None


def test_changing_the_speed_keeps_the_result_and_changes_the_loads(
    panel: BalancePanel, calls: Calls
) -> None:
    view, _window = with_result(panel, calls)
    before = [pair[1].text() for pair in panel.cells]
    panel.rpm_spin.setValue(3000)
    assert view.result is not None
    after = [pair[1].text() for pair in panel.cells]
    assert after[:3] == before[:3]
    assert after[3] != before[3] or after[4] != before[4]
    assert [pair[0].text() for pair in panel.cells][3:] != [""] * 2


def test_the_wanted_weight_field_shows_only_for_that_goal(
    panel: BalancePanel, calls: Calls
) -> None:
    view, _window = ready(panel, calls)
    panel.show()
    assert not panel.weight_field.isVisible()
    panel.set_goal(BalanceGoal.WEIGHT, None)
    view.refresh()
    assert panel.weight_field.isVisible()


# ------------------------------------------------------------- 10. keep and remove
def test_keep_hands_over_the_balanced_body_and_leaves(panel: BalancePanel, calls: Calls) -> None:
    view, window = with_result(panel, calls)
    measured = len(window.jobs)
    view.keep()
    assert window.kept == [calls.result.body]  # type: ignore[union-attr]
    assert window.left == 1
    assert len(window.jobs) == measured


def test_nothing_is_measured_again_after_keeping(panel: BalancePanel, calls: Calls) -> None:
    view, window = with_result(panel, calls)
    view.keep()
    jobs = len(window.jobs)
    view.refresh()  # the project now holds the balanced part
    assert len(window.jobs) == jobs
    assert calls.measured.__len__() == 1


def test_keep_without_a_result_does_nothing(panel: BalancePanel, calls: Calls) -> None:
    view, window = ready(panel, calls)
    view.keep()
    assert window.kept == []
    assert window.left == 0


def test_the_keep_button_keeps(panel: BalancePanel, calls: Calls) -> None:
    _view, window = with_result(panel, calls)
    panel.keep_button.click()
    assert len(window.kept) == 1
    assert window.left == 1


def test_the_back_button_leaves_without_keeping(panel: BalancePanel, calls: Calls) -> None:
    _view, window = with_result(panel, calls)
    panel.back_button.click()
    assert window.left == 1
    assert window.kept == []


def test_remove_takes_the_balance_off_and_measures_again(panel: BalancePanel, calls: Calls) -> None:
    body = dataclasses.replace(drum(), balance=balance_of())
    view, window = make_view(panel, body)
    view.open(body)
    window.finish()
    jobs = len(window.jobs)
    view.remove()
    assert len(window.kept) == 1
    assert window.kept[0].balance is None
    assert window.kept[0].id == "drum"
    assert window.kept[0].mesh is body.mesh
    assert len(window.jobs) == jobs + 1  # measured again, without the balance
    assert window.left == 0  # it stays in the view


def test_remove_on_a_part_without_a_balance_does_nothing(panel: BalancePanel, calls: Calls) -> None:
    view, window = ready(panel, calls)
    view.remove()
    assert window.kept == []


def test_the_remove_button_only_shows_for_a_balanced_part_without_a_new_result(
    panel: BalancePanel, calls: Calls
) -> None:
    plain_view, plain_window = ready(panel, calls)
    assert not panel.remove_button.isVisibleTo(panel)
    del plain_view, plain_window
    body = dataclasses.replace(drum("b"), balance=balance_of())
    view, window = make_view(panel, body)
    view.open(body)
    assert panel.remove_button.isVisibleTo(panel)
    calls.result = balanced_result(body)
    view.balance()
    window.finish()
    assert not panel.remove_button.isVisibleTo(panel)


# ------------------------------------------------------------------------ 11. refresh
def test_a_balance_changed_from_outside_drops_the_numbers_and_measures_again(
    panel: BalancePanel, calls: Calls
) -> None:
    body = dataclasses.replace(drum(), balance=balance_of())
    view, window = make_view(panel, body)
    view.open(body)
    window.finish()
    had_numbers = view.now is not None
    axis = view.axis
    jobs = len(window.jobs)
    window.replace(dataclasses.replace(body, balance=balance_of(BalanceGoal.ADD)))  # undo, say
    view.refresh()
    assert had_numbers
    assert view.now is None
    assert view.result is None
    assert view.axis is axis  # the same axis
    assert len(window.jobs) == jobs + 1
    assert window.jobs[-1][2]


def test_a_balance_undone_to_none_is_measured_again_with_the_same_axis(
    panel: BalancePanel, calls: Calls
) -> None:
    body = dataclasses.replace(drum(), balance=balance_of())
    view, window = make_view(panel, body)
    view.open(body)
    window.finish()
    axis = view.axis
    window.replace(dataclasses.replace(body, balance=None))
    view.refresh()
    assert view.axis is axis
    window.finish()
    assert calls.measured[-1][1].balance is None
    assert calls.measured[-1][2] is axis


def test_a_result_is_dropped_when_the_balance_changes_from_outside(
    panel: BalancePanel, calls: Calls
) -> None:
    view, window = with_result(panel, calls)
    window.replace(dataclasses.replace(window.bodies[0], balance=balance_of()))
    view.refresh()
    assert view.result is None


def test_a_refresh_with_nothing_changed_measures_nothing(panel: BalancePanel, calls: Calls) -> None:
    view, window = ready(panel, calls)
    jobs = len(window.jobs)
    for _ in range(3):
        view.refresh()
    assert len(window.jobs) == jobs


def test_a_moved_part_starts_the_view_over(panel: BalancePanel, calls: Calls) -> None:
    view, window = ready(panel, calls)
    window.replace(drum(transform=Transform.from_parts((30.0, 40.0, 0.0))))
    view.refresh()
    assert view.axis is None  # the axis was where the part was
    assert view.now is None
    assert view.result is None
    assert panel.axis_label.text() == ASK_FOR_AXIS
    assert window.axes[-1] == (None, None)


def test_a_moved_balanced_part_starts_over_with_its_old_axis_where_it_is_now(
    panel: BalancePanel, calls: Calls
) -> None:
    body = dataclasses.replace(drum(), balance=balance_of())
    view, window = make_view(panel, body)
    view.open(body)
    window.finish()
    there = Transform.from_parts((30.0, 40.0, 0.0), (0.0, 0.0, 70.0))
    window.replace(dataclasses.replace(body, transform=there))
    view.refresh()
    assert view.axis is not None
    assert view.axis.point == pytest.approx([30.0, 40.0, 0.0], abs=1e-9)
    assert len(window.jobs) == 2


def test_a_part_with_another_mesh_starts_the_view_over(panel: BalancePanel, calls: Calls) -> None:
    view, window = ready(panel, calls)
    other = body_from_mesh("drum", "Drum", TriMesh(MESH.vertices * 1.5, MESH.faces)).with_transform(
        PLACED
    )
    window.replace(other)
    view.refresh()
    assert view.axis is None
    assert view.now is None


def test_refresh_with_the_part_gone_does_nothing(panel: BalancePanel, calls: Calls) -> None:
    view, window = ready(panel, calls)
    window.bodies = []
    refits = window.refits
    view.refresh()
    assert window.refits == refits
    assert view.part is None


def test_refresh_without_a_part_open_does_nothing(panel: BalancePanel, calls: Calls) -> None:
    view, window = make_view(panel, drum())
    view.refresh()
    assert window.axes == []


# -------------------------------------------------------------------------- 12. close
def test_close_clears_the_axis_from_the_view(panel: BalancePanel, calls: Calls) -> None:
    view, window = ready(panel, calls)
    assert window.axes[-1][0] is not None
    view.close()
    assert window.axes[-1] == (None, None)
    assert view.part_id is None
    assert view.axis is None
    assert view.now is None
    assert view.result is None
    assert view.part is None


def test_the_view_can_be_opened_again_after_closing(panel: BalancePanel, calls: Calls) -> None:
    view, window = ready(panel, calls)
    view.close()
    view.open(window.bodies[0], BORE_TRIANGLE)
    assert view.axis is not None
    assert view.part_id == "drum"
    assert math.isfinite(float(view.axis.point[0]))
