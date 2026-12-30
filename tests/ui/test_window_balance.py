"""The window's view for balancing one part (ADR-0030): menu, opening, leaving, Esc, keeping.

Built with a stand-in viewport that records what the window asks of it (no GPU), like
``test_context_menu``. Slicing is replaced by fakes of ``measure_part`` and ``balance_part``
in ``anticline.ui.balance_view``: they wait for a ``threading.Event`` that a test can hold
back, so "something is running" is under the test's control.
"""

from __future__ import annotations

import dataclasses
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import manifold3d  # type: ignore[import-not-found]  # untyped, as in the source
import numpy as np
import pytest
from numpy.typing import NDArray
from PySide6 import QtGui
from pytestqt.qtbot import QtBot

from anticline.balance.axis import Axis
from anticline.balance.part import Balanced
from anticline.balance.spin import Spin
from anticline.balance.widths import WidthPlan
from anticline.io.step_mesh import TriMesh
from anticline.model.balance import Balance, BalanceGoal, WidthField
from anticline.model.body import Body, BodyKind, Role, body_from_mesh
from anticline.model.placement import set_position
from anticline.model.primitives import Shape, SurfaceSpec, surface_body
from anticline.model.project import History, Plate, Project
from anticline.model.transform import Transform
from anticline.slicing.planner import SliceSettings
from anticline.ui import balance_view
from anticline.ui import window as window_module
from anticline.ui.context_menu import Entry
from anticline.ui.startup import load_startup

pytestmark = pytest.mark.gui

F64 = NDArray[np.float64]
_QUADS = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))
BORE_MM, OUTSIDE_MM, HEIGHT_MM = 2.5, 15.0, 14.0
TOP = 2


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


def _first_triangle(want: Callable[[F64, F64, float], bool]) -> int:
    for i, tri in enumerate(MESH.vertices[MESH.faces]):
        normal = np.cross(tri[1] - tri[0], tri[2] - tri[0])
        normal /= np.linalg.norm(normal)
        centre = tri.mean(axis=0)
        if want(centre, normal, float(np.hypot(centre[0], centre[1]))):
            return i
    raise AssertionError("no such triangle")


BORE_TRIANGLE = _first_triangle(
    lambda c, n, r: abs(r - BORE_MM) < 0.05 and abs(n[2]) < 1e-6 and n[0] * c[0] + n[1] * c[1] < 0
)
FLAT_TRIANGLE = _first_triangle(lambda c, n, r: bool(n[2] > 0.99))
DRUM_TRANSFORM = Transform.from_parts((70.0, 90.0, 0.0), (0.0, 0.0, 25.0))


def drum(body_id: str = "drum") -> Body:
    return body_from_mesh(body_id, "Drum", MESH).with_transform(DRUM_TRANSFORM)


def box(body_id: str, x: float, role: Role = Role.PART) -> Body:
    corners = np.array([[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], np.float64)
    tris = [t for a, b, c, d in _QUADS for t in ((a, b, c), (a, c, d))]
    mesh = TriMesh(corners * 10.0, np.array(tris, dtype=np.int32))
    body = set_position(body_from_mesh(body_id, f"part {body_id}", mesh), x, 150.0, 0.0)
    return dataclasses.replace(body, role=role)


def balance_for(body: Body, fingerprint: str = "0" * 64) -> Balance:
    return Balance(
        body.transform,
        np.zeros(3),
        np.array([0.0, 0.0, 1.0]),
        BalanceGoal.EITHER,
        WidthField(np.zeros(3), 5.0, np.ones((2, 2, 2))),
        None,
        fingerprint,
    )


def spin(offset: float = 0.5) -> Spin:
    return Spin(
        1000.0,
        np.array([offset, 0.0, 0.0]),
        np.array([0.0, 20.0, 0.0]),
        np.array([70.0, 90.0, 7.0]),
    )


# ------------------------------------------------------------------------ the fakes
class _FakeViewport:
    """Stands in for the GPU viewport and records what the window asks of it."""

    def __init__(self, parent: Any, *_args: Any) -> None:
        self.widget = __import__("PySide6.QtWidgets", fromlist=["QWidget"]).QWidget(parent)
        self.on_menu: Any = None
        self.info: Any = None
        self.axes: list[tuple[Any, Any]] = []
        self.previews: list[tuple[Any, Any]] = []
        self.framed: list[tuple[Body, float]] = []
        self.restored: list[dict[str, Any]] = []
        self.shown: list[list[str]] = []
        self.states = 0
        self.stop_link = False

    @property
    def camera_state(self) -> dict[str, Any]:
        self.states += 1
        return {"camera": self.states}

    def restore_camera(self, state: dict[str, Any]) -> None:
        self.restored.append(state)

    def frame_body(self, body: Body, covered_px: float = 0.0) -> None:
        self.framed.append((body, covered_px))

    def set_axis(self, line: Any, center: Any = None) -> None:
        self.axes.append((line, center))

    def set_anchor_preview(self, body_id: Any, region: Any) -> None:
        self.previews.append((body_id, region))

    def set_bodies(self, bodies: Any, *_args: Any, **_kw: Any) -> None:
        self.shown.append([b.id for b in bodies])

    def set_stop_link(self, on: bool) -> None:
        self.stop_link = on

    def set_info(self, lines: Any) -> None:
        self.info = lines

    def set_toolpath(self, toolpath: Any, *_args: Any) -> None:
        self.toolpath = toolpath

    @property
    def toolpath_segment_count(self) -> int:
        toolpath = getattr(self, "toolpath", None)
        return 0 if toolpath is None else int(toolpath.extruding.sum())

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *_a, **_k: None


class Slicer:
    """Fakes of ``measure_part`` and ``balance_part`` that wait for ``go``."""

    def __init__(self) -> None:
        self.go = threading.Event()
        self.go.set()
        self.measured: list[Body] = []
        self.balanced: list[dict[str, Any]] = []
        self.finished = 0
        self.result_for: Callable[[Body], Balanced] = lambda body: Balanced(
            dataclasses.replace(body, balance=balance_for(body)),
            spin(1.0),
            spin(0.001),
            WidthPlan(WidthField(np.zeros(3), 5.0, np.ones((2, 2, 2))), 1.0, 500.0, 300.0),
        )

    def hold(self) -> None:
        self.go.clear()

    def release(self) -> None:
        self.go.set()

    def _wait(self, stop: Callable[[], bool]) -> None:
        while not self.go.wait(0.01):
            if stop():
                break

    def measure(
        self, plate: Plate, part: Body, axis: Axis, settings: SliceSettings, **more: Any
    ) -> Spin:
        self.measured.append(part)
        self._wait(more["cancel"])
        self.finished += 1
        return spin()

    def balance(
        self, plate: Plate, part: Body, axis: Axis, settings: SliceSettings, **more: Any
    ) -> Balanced:
        self.balanced.append({"part": part, "axis": axis, **more})
        self._wait(more["cancel"])
        self.finished += 1
        return self.result_for(part)


@pytest.fixture
def slicer(monkeypatch: pytest.MonkeyPatch) -> Slicer:
    fake = Slicer()
    monkeypatch.setattr(balance_view, "measure_part", fake.measure)
    monkeypatch.setattr(balance_view, "balance_part", fake.balance)
    return fake


@pytest.fixture
def win(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, slicer: Slicer
) -> window_module.MainWindow:
    monkeypatch.setattr(window_module, "Viewport", _FakeViewport)
    w = window_module.MainWindow(load_startup(tmp_path, with_models=False), "test GPU")
    qtbot.addWidget(w)
    load(w, Plate(bodies=(box("a", 30.0), box("b", 70.0), drum())))
    return w


def load(w: window_module.MainWindow, *plates: Plate) -> None:
    project = Project(plates=plates, active=0)
    w.history = History(project)
    w._saved_project = project
    w.selected_id = None
    w._slices.clear()
    w.refresh_project()


def viewport(w: window_module.MainWindow) -> _FakeViewport:
    assert isinstance(w.viewport, _FakeViewport)
    return w.viewport


def texts(entries: list[Entry | None]) -> list[str | None]:
    return [None if e is None else e.text for e in entries]


def where(w: window_module.MainWindow) -> str:
    """The workspace, read through a call so mypy sees each change."""
    return w._workspace


def axis_now(w: window_module.MainWindow) -> object:
    return w.balance.axis


def job_now(w: window_module.MainWindow) -> object:
    return w._job


def idle(qtbot: QtBot, w: window_module.MainWindow) -> None:
    qtbot.waitUntil(lambda: w._job is None, timeout=10_000)


def open_view(
    qtbot: QtBot, w: window_module.MainWindow, triangle: int | None = BORE_TRIANGLE
) -> None:
    w.select("drum")
    w.balance_part("drum", triangle)
    idle(qtbot, w)


# -------------------------------------------------------------------- 13. the menu entry
def test_balance_is_in_the_menu_of_a_single_solid_part(win: window_module.MainWindow) -> None:
    assert "Balance…" in texts(win.menu_entries("drum", None))
    assert "Balance…" in texts(win.menu_entries("drum", FLAT_TRIANGLE))
    assert "Balance…" in texts(win.menu_entries("a", TOP))


def test_balance_is_not_in_the_menu_for_several_selected_parts(
    win: window_module.MainWindow,
) -> None:
    win.select_all()
    assert "Balance…" not in texts(win.menu_entries("a", TOP))


@pytest.mark.parametrize("role", [Role.MODIFIER, Role.ANCHOR])
def test_balance_is_not_in_the_menu_of_a_modifier_or_an_anchor(
    win: window_module.MainWindow, role: Role
) -> None:
    special = box("x", 110.0, role)
    load(win, Plate(bodies=(box("a", 30.0), special)))
    assert "Balance…" not in texts(win.menu_entries("x", TOP))
    assert "Balance…" in texts(win.menu_entries("a", TOP))


def test_balance_is_not_in_the_menu_of_a_surface(win: window_module.MainWindow) -> None:
    surface = surface_body(SurfaceSpec(Shape.PLANE, 30.0, 20.0), "s", "surface")
    assert surface.kind is BodyKind.SURFACE
    load(win, Plate(bodies=(box("a", 30.0), set_position(surface, 90.0, 90.0, 0.0))))
    assert "Balance…" not in texts(win.menu_entries("s", None))


def test_the_entry_opens_the_view_on_that_part_and_triangle(
    win: window_module.MainWindow, qtbot: QtBot
) -> None:
    entry = next(e for e in win.menu_entries("drum", BORE_TRIANGLE) if e and e.text == "Balance…")
    entry.action()
    idle(qtbot, win)
    assert where(win) == "Balance"
    assert win.balance.part_id == "drum"
    assert win.balance.axis is not None  # the bore was under the pointer


# --------------------------------------------------------------------- 14. open and leave
def test_opening_shows_only_that_part(win: window_module.MainWindow, qtbot: QtBot) -> None:
    open_view(qtbot, win)
    assert viewport(win).shown[-1] == ["drum"]
    assert [b.id for b in win.project.plate.bodies] == ["a", "b", "drum"]  # the project is whole


def test_opening_keeps_the_prepare_tab_marked(win: window_module.MainWindow, qtbot: QtBot) -> None:
    open_view(qtbot, win)
    assert win.top_bar.tab_buttons["Prepare"].isChecked()
    assert not win.top_bar.tab_buttons["Preview"].isChecked()


def test_opening_shows_the_balance_panel_instead_of_the_settings_panel(
    win: window_module.MainWindow, qtbot: QtBot
) -> None:
    assert win.panel in win.tracker._active()
    open_view(qtbot, win)
    active = win.tracker._active()
    assert win.balance_window in active
    assert win.panel not in active
    assert win.balance_section is not None


def test_opening_frames_the_part_beside_the_panel(
    win: window_module.MainWindow, qtbot: QtBot
) -> None:
    open_view(qtbot, win)
    ((framed, covered),) = viewport(win).framed
    assert framed.id == "drum"
    assert covered >= win.balance_window.width()


def test_leaving_restores_the_camera_and_all_the_parts(
    win: window_module.MainWindow, qtbot: QtBot
) -> None:
    before = win.viewport.camera_state  # a fresh state to compare with
    open_view(qtbot, win)
    taken = win._camera_before
    assert taken is not None
    win.show_workspace("Prepare")
    assert viewport(win).restored == [taken]
    assert viewport(win).shown[-1] == ["a", "b", "drum"]
    assert win._camera_before is None
    assert where(win) == "Prepare"
    assert win.tracker._active().count(win.panel) == 1
    assert before != taken


def test_the_back_button_leaves(win: window_module.MainWindow, qtbot: QtBot) -> None:
    open_view(qtbot, win)
    win.balance_panel.back_button.click()
    assert where(win) == "Prepare"
    assert win.balance.part_id is None


def test_leaving_removes_the_axis_and_the_hover_tint(
    win: window_module.MainWindow, qtbot: QtBot
) -> None:
    open_view(qtbot, win)
    win.show_workspace("Prepare")
    assert viewport(win).axes[-1] == (None, None)
    assert viewport(win).previews[-1] == (None, None)


def test_the_view_can_be_opened_again(win: window_module.MainWindow, qtbot: QtBot) -> None:
    open_view(qtbot, win)
    win.show_workspace("Prepare")
    open_view(qtbot, win, None)
    assert where(win) == "Balance"
    assert win.balance.axis is None


def test_clicks_in_the_view_go_to_the_balance_view(
    win: window_module.MainWindow, qtbot: QtBot
) -> None:
    open_view(qtbot, win, None)
    assert axis_now(win) is None
    win._picked("drum", BORE_TRIANGLE)
    idle(qtbot, win)
    assert axis_now(win) is not None
    win.select("a")  # a click on a part in Prepare selects; here it must not
    before = list(win.selected_ids)
    win._picked("a", TOP)
    assert win.selected_ids == before


def test_clicks_without_a_part_do_not_change_the_selection_in_the_view(
    win: window_module.MainWindow, qtbot: QtBot
) -> None:
    open_view(qtbot, win)
    selected = list(win.selected_ids)
    win._picked(None, None)
    assert win.selected_ids == selected


# ---------------------------------------------------------------------------- 15. keys
def test_esc_leaves_when_nothing_runs(win: window_module.MainWindow, qtbot: QtBot) -> None:
    open_view(qtbot, win)
    win._escape()
    assert where(win) == "Prepare"


def test_esc_stops_running_work_first_and_leaves_on_the_second_press(
    win: window_module.MainWindow, qtbot: QtBot, slicer: Slicer
) -> None:
    slicer.hold()
    win.select("drum")
    win.balance_part("drum", BORE_TRIANGLE)
    qtbot.waitUntil(lambda: bool(slicer.measured), timeout=10_000)
    assert job_now(win) is not None
    win._escape()
    assert job_now(win) is None  # stopped
    assert where(win) == "Balance"
    win._escape()
    assert where(win) == "Prepare"
    slicer.release()


def test_esc_with_balancing_running_stops_it_too(
    win: window_module.MainWindow, qtbot: QtBot, slicer: Slicer
) -> None:
    open_view(qtbot, win)
    slicer.hold()
    win.balance_panel.balance_button.click()
    qtbot.waitUntil(lambda: bool(slicer.balanced), timeout=10_000)
    win._escape()
    assert win._job is None
    assert where(win) == "Balance"
    assert win.balance.result is None
    slicer.release()


@pytest.mark.parametrize("key", ["Delete", "Ctrl+C", "Ctrl+V", "Ctrl+D", "Ctrl+A"])
def test_these_shortcuts_do_nothing_in_the_view(
    win: window_module.MainWindow, qtbot: QtBot, key: str
) -> None:
    open_view(qtbot, win)
    ran: list[str] = []
    win._shortcut(key, lambda: ran.append(key))
    assert ran == []
    win.show_workspace("Prepare")
    win._shortcut(key, lambda: ran.append(key))
    assert ran == [key]


@pytest.mark.parametrize("key", ["Ctrl+Z", "Ctrl+Y", "Ctrl+Shift+Z", "Ctrl+S"])
def test_undo_redo_and_the_others_still_work_in_the_view(
    win: window_module.MainWindow, qtbot: QtBot, key: str
) -> None:
    open_view(qtbot, win)
    ran: list[str] = []
    win._shortcut(key, lambda: ran.append(key))
    assert ran == [key]


def test_the_real_delete_shortcut_leaves_the_project_alone_in_the_view(
    win: window_module.MainWindow, qtbot: QtBot
) -> None:
    open_view(qtbot, win)
    before = win.project
    shortcuts = [s for s in win.findChildren(QtGui.QShortcut) if s.key().toString() == "Del"]
    assert shortcuts, "the Delete shortcut exists"
    for shortcut in shortcuts:
        shortcut.activated.emit()
    assert win.project is before
    assert win.balance.part is not None


def test_undo_in_the_view_works(
    win: window_module.MainWindow, qtbot: QtBot, slicer: Slicer
) -> None:
    open_view(qtbot, win)
    win.balance_panel.balance_button.click()
    idle(qtbot, win)
    win.balance_panel.keep_button.click()
    assert where(win) == "Prepare"
    win.undo()
    assert win.project.body("drum").balance is None
    win.redo()
    assert win.project.body("drum").balance is not None


# ------------------------------------------------------------------ 16. keep and copies
def kept(win: window_module.MainWindow, qtbot: QtBot) -> None:
    open_view(qtbot, win)
    win.balance_panel.balance_button.click()
    idle(qtbot, win)
    assert win.balance.result is not None
    win.balance_panel.keep_button.click()


def test_keep_puts_the_balance_into_the_project_and_returns_to_prepare(
    win: window_module.MainWindow, qtbot: QtBot
) -> None:
    kept(win, qtbot)
    assert where(win) == "Prepare"
    assert win.project.body("drum").balance is not None
    assert [b.id for b in win.project.plate.bodies] == ["a", "b", "drum"]


def test_keep_is_one_undo_step(win: window_module.MainWindow, qtbot: QtBot) -> None:
    before = win.project
    assert not win.history.can_undo
    kept(win, qtbot)
    win.undo()
    assert win.project == before
    assert not win.history.can_undo


def test_copies_made_afterwards_keep_the_balance(
    win: window_module.MainWindow, qtbot: QtBot
) -> None:
    kept(win, qtbot)
    original = win.project.body("drum").balance
    win.select("drum")
    win.duplicate_selected()
    copies = [b for b in win.project.plate.bodies if b.id not in ("a", "b", "drum")]
    assert len(copies) == 1
    assert copies[0].balance == original
    assert copies[0].balance is not None
    assert copies[0].balance.home == original.home  # type: ignore[union-attr]  # where it was balanced
    assert copies[0].transform != win.project.body("drum").transform  # beside it


def test_a_copy_and_a_paste_keep_it_too(win: window_module.MainWindow, qtbot: QtBot) -> None:
    kept(win, qtbot)
    win.select("drum")
    win.copy_selected()
    win.paste()
    win.paste()
    copies = [b for b in win.project.plate.bodies if b.id not in ("a", "b", "drum")]
    assert len(copies) == 2
    assert all(c.balance == win.project.body("drum").balance for c in copies)


def test_the_balance_that_was_kept_is_the_one_that_was_shown(
    win: window_module.MainWindow, qtbot: QtBot, slicer: Slicer
) -> None:
    open_view(qtbot, win)
    win.balance_panel.balance_button.click()
    idle(qtbot, win)
    shown = win.balance.result
    assert shown is not None
    win.balance_panel.keep_button.click()
    assert win.project.body("drum") == shown.body


def test_nothing_is_measured_again_after_keeping(
    win: window_module.MainWindow, qtbot: QtBot, slicer: Slicer
) -> None:
    open_view(qtbot, win)
    win.balance_panel.balance_button.click()
    idle(qtbot, win)
    count = len(slicer.measured)
    win.balance_panel.keep_button.click()
    idle(qtbot, win)
    assert len(slicer.measured) == count


def test_removing_the_balance_stays_in_the_view_and_is_undoable(
    win: window_module.MainWindow, qtbot: QtBot, slicer: Slicer
) -> None:
    kept(win, qtbot)
    win.balance_part("drum", None)
    idle(qtbot, win)
    before = len(slicer.measured)
    win.balance_panel.remove_button.click()
    idle(qtbot, win)
    assert where(win) == "Balance"
    assert win.project.body("drum").balance is None
    assert len(slicer.measured) == before + 1
    win.undo()
    assert win.project.body("drum").balance is not None


# --------------------------------------------------------------------- 17. part removed
def test_removing_the_part_while_the_view_is_open_goes_back_to_prepare(
    win: window_module.MainWindow, qtbot: QtBot
) -> None:
    open_view(qtbot, win)
    win.commit(win.project.with_plate(win.project.plate.without("drum")))
    assert where(win) == "Prepare"
    assert win.balance.part_id is None
    assert [b.id for b in win.project.plate.bodies] == ["a", "b"]


def test_undoing_the_import_of_the_part_goes_back_to_prepare(
    win: window_module.MainWindow, qtbot: QtBot
) -> None:
    load(win, Plate(bodies=(box("a", 30.0),)))
    win.commit(win.project.with_plate(win.project.plate.with_body(drum())))
    open_view(qtbot, win)
    win.undo()
    assert where(win) == "Prepare"
    assert win.project.plate.bodies[0].id == "a"
    assert win.balance.part is None
    assert viewport(win).axes[-1] == (None, None)


def test_another_part_going_away_does_not_matter(
    win: window_module.MainWindow, qtbot: QtBot
) -> None:
    open_view(qtbot, win)
    win.commit(win.project.with_plate(win.project.plate.without("a")))
    assert where(win) == "Balance"
    assert win.balance.part is not None


# ----------------------------------------------------------------- 18. work dropped
def test_leaving_while_something_runs_drops_the_work(
    win: window_module.MainWindow, qtbot: QtBot, slicer: Slicer
) -> None:
    slicer.hold()
    win.select("drum")
    win.balance_part("drum", BORE_TRIANGLE)
    qtbot.waitUntil(lambda: bool(slicer.measured), timeout=10_000)
    win.show_workspace("Prepare")
    assert win._job is None
    assert not viewport(win).stop_link
    assert where(win) == "Prepare"


def test_a_late_result_after_leaving_changes_nothing(
    win: window_module.MainWindow, qtbot: QtBot, slicer: Slicer
) -> None:
    slicer.hold()
    win.select("drum")
    win.balance_part("drum", BORE_TRIANGLE)
    qtbot.waitUntil(lambda: bool(slicer.measured), timeout=10_000)
    win.show_workspace("Prepare")
    axes, project = list(viewport(win).axes), win.project
    slicer.release()
    qtbot.waitUntil(lambda: slicer.finished >= 1, timeout=10_000)
    qtbot.wait(300)
    assert win.balance.now is None
    assert win.balance.part_id is None
    assert viewport(win).axes == axes
    assert win.project is project
    assert where(win) == "Prepare"


def test_a_late_balancing_result_is_never_kept(
    win: window_module.MainWindow, qtbot: QtBot, slicer: Slicer
) -> None:
    open_view(qtbot, win)
    slicer.hold()
    win.balance_panel.balance_button.click()
    qtbot.waitUntil(lambda: bool(slicer.balanced), timeout=10_000)
    win.show_workspace("Prepare")
    slicer.release()
    qtbot.waitUntil(lambda: slicer.finished >= 2, timeout=10_000)
    qtbot.wait(300)
    assert win.balance.result is None
    assert win.project.body("drum").balance is None


def test_the_window_is_free_for_the_next_job_after_leaving(
    win: window_module.MainWindow, qtbot: QtBot, slicer: Slicer
) -> None:
    slicer.hold()
    win.select("drum")
    win.balance_part("drum", BORE_TRIANGLE)
    qtbot.waitUntil(lambda: bool(slicer.measured), timeout=10_000)
    win.show_workspace("Prepare")
    slicer.release()
    open_view(qtbot, win)  # a new view starts a new measurement at once
    assert win.balance.now is not None


# --------------------------------------------------------------------------- 19. hover
def test_hovering_a_round_face_passes_its_region_to_the_viewport(
    win: window_module.MainWindow, qtbot: QtBot
) -> None:
    open_view(qtbot, win)
    win._hovered_face("drum", BORE_TRIANGLE)
    body_id, region = viewport(win).previews[-1]
    assert body_id == "drum"
    assert region.dtype == bool
    assert region.shape == (len(MESH.faces),)
    assert region[BORE_TRIANGLE]
    assert 0 < region.sum() < len(region)
    assert not region[FLAT_TRIANGLE]


def test_hovering_a_flat_face_clears_the_preview(
    win: window_module.MainWindow, qtbot: QtBot
) -> None:
    open_view(qtbot, win)
    win._hovered_face("drum", BORE_TRIANGLE)
    win._hovered_face("drum", FLAT_TRIANGLE)
    assert viewport(win).previews[-1] == (None, None)


def test_hovering_nothing_or_another_body_clears_the_preview(
    win: window_module.MainWindow, qtbot: QtBot
) -> None:
    open_view(qtbot, win)
    for body_id, triangle in ((None, None), ("drum", None), ("a", TOP), (None, 3)):
        win._hovered_face("drum", BORE_TRIANGLE)
        win._hovered_face(body_id, triangle)
        assert viewport(win).previews[-1] == (None, None)


def test_the_hover_does_not_arm_anchor_picking(win: window_module.MainWindow, qtbot: QtBot) -> None:
    open_view(qtbot, win)
    win._hovered_face("drum", BORE_TRIANGLE)
    assert not win._anchor_armed
    assert not win._lay_flat_armed


# ---------------------------------------------------------------- 20. the notice strip
def real_slice(qtbot: QtBot, w: window_module.MainWindow) -> None:
    w.slice_now()
    qtbot.waitUntil(lambda: w._slice is not None and w._job is None, timeout=120_000)


@pytest.mark.slow
def test_the_notice_strip_names_a_part_balanced_with_other_settings(
    win: window_module.MainWindow, qtbot: QtBot
) -> None:
    cube = box("c", 60.0)
    cube = set_position(cube, 90.0, 90.0, 0.0)
    cube = dataclasses.replace(cube, name="Gear", balance=balance_for(cube))  # another fingerprint
    load(win, Plate(bodies=(cube,)))
    real_slice(qtbot, win)
    assert not win.notice.isHidden()
    assert "Gear" in win.notice.text
    assert "balance it again" in win.notice.text


@pytest.mark.slow
def test_the_notice_strip_names_a_part_that_lost_its_balance(
    win: window_module.MainWindow, qtbot: QtBot
) -> None:
    cube = set_position(box("c", 60.0), 90.0, 90.0, 0.0)
    cube = dataclasses.replace(cube, name="Gear", balance=balance_for(cube))
    scaled = cube.with_transform(
        Transform.from_parts((90.0, 90.0, 0.0), (0.0, 0.0, 0.0), (1.3, 1.3, 1.3))
    )
    load(win, Plate(bodies=(scaled,)))
    real_slice(qtbot, win)
    assert "Gear" in win.notice.text
    assert "not balanced any more" in win.notice.text


@pytest.mark.slow
def test_the_notice_strip_says_nothing_for_a_part_without_a_balance(
    win: window_module.MainWindow, qtbot: QtBot
) -> None:
    load(win, Plate(bodies=(set_position(box("c", 60.0), 90.0, 90.0, 0.0),)))
    real_slice(qtbot, win)
    assert win.notice.isHidden()
