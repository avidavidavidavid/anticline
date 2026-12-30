"""Several build plates in the window (ADR-0027): plates, parts moving between them, slices, export.

The viewport is a GPU-free fake and slicing and G-code export are replaced by fakes that
return at once, so nothing here waits for real geometry. The tests that need a worker thread
to finish wait on the window's job.
"""

from __future__ import annotations

import json
import threading
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from PySide6 import QtWidgets
from pytestqt.qtbot import QtBot

from anticline.io.step_mesh import TriMesh
from anticline.model.body import Body, body_from_mesh
from anticline.model.placement import set_position
from anticline.model.plate_layout import footprint_centre
from anticline.model.primitives import Shape, SurfaceSpec, surface_body
from anticline.model.project import MAX_PLATES, History, Plate, Project
from anticline.post.bambu import GcodeResult, PrintEstimate
from anticline.slicing.planner import SliceResult
from anticline.toolpath.ir import Feature, ToolpathBuilder
from anticline.toolpath.safety import SafetyReport, Violation
from anticline.ui import window as window_module
from anticline.ui.startup import load_startup
from anticline.ui.viewport import color_range
from anticline.ui.window import MAX_PLATE_NAME_CHARS

pytestmark = pytest.mark.gui

BED = 180.0
STEP = BED * 1.2
BIDI = "\u202e"
_QUADS = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))


# ------------------------------------------------------------------ fakes and builders
class _FakeViewport:
    """A GPU-free viewport that records what the window tells it about plates and slices."""

    def __init__(self, parent: QtWidgets.QWidget, *_args: Any) -> None:
        self.widget = QtWidgets.QWidget(parent)
        self.toolpath: Any = None
        self.plates: list[tuple[tuple[str, ...], int]] = []
        self.others: dict[int, tuple[Body, ...]] = {}
        self.framed = 0
        self.toolpath_calls: list[tuple[Any, str, dict[int, Any], Any]] = []
        self.violation_calls: list[tuple[Any, dict[int, Any]]] = []
        self.estimates: list[list[str] | None] = []
        self.cuts: list[int] = []

    def set_centers(self, *_args: Any) -> None:
        pass

    def set_plates(self, labels: Any, active: int = 0) -> None:
        self.plates.append((tuple(labels), active))

    def frame_plates(self, *_args: Any) -> None:
        self.framed += 1

    def set_bodies(
        self, bodies: Any, selected: Any = None, slope: Any = None, others: Any = None
    ) -> None:
        self.others = {i: tuple(b) for i, b in (others or {}).items()}

    def set_toolpath(
        self,
        toolpath: Any,
        color_by: str = "feature",
        others: Any = None,
        value_range: Any = None,
    ) -> None:
        self.toolpath = toolpath
        self.toolpath_calls.append((toolpath, color_by, dict(others or {}), value_range))

    def set_violations(self, points: Any, others: Any = None) -> None:
        self.violation_calls.append((points, dict(others or {})))

    def set_estimate(self, lines: Any) -> None:
        self.estimates.append(None if lines is None else list(lines))

    def show_up_to(self, segments: int) -> None:
        self.cuts.append(segments)

    @property
    def toolpath_segment_count(self) -> int:
        return 0 if self.toolpath is None else int(self.toolpath.extruding.sum())

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *_a, **_k: None


class _Slicer:
    """Stands in for ``_slice_and_check``: instant, recording which plate it was given.

    ``refuse`` maps a plate's first body id to the message it is refused with; ``block``
    maps one to an event the slice waits for (``entered`` is set when it starts).
    """

    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.refuse: dict[str, str] = {}
        self.block: dict[str, threading.Event] = {}
        self.entered: dict[str, threading.Event] = {}
        self.toolpaths: dict[tuple[str, ...], Any] = {}
        self.skipped: dict[str, tuple[str, ...]] = {}
        self.heights: dict[str, float] = {}  # bead height by the plate's first body id
        self.segments: dict[str, int] = {}  # segments by the plate's first body id
        self.unsafe: dict[str, tuple[float, float, float]] = {}

    def started(self, body_id: str) -> bool:
        event = self.entered.get(body_id)
        return event is not None and event.is_set()

    def __call__(self, plate: Any, settings: Any, machine: Any, cancel: Any = None) -> Any:
        ids = tuple(b.id for b in plate.bodies)
        self.calls.append(ids)
        self.entered.setdefault(ids[0], threading.Event()).set()
        gate = self.block.get(ids[0])
        if gate is not None:
            gate.wait(30)
        if cancel is not None and cancel.is_set():
            return window_module.SLICE_STOPPED
        if ids[0] in self.refuse:
            return self.refuse[ids[0]]
        low, _high = plate.bodies[0].world_bounds()
        builder = ToolpathBuilder()
        builder.extrude(
            [[low[0] + 5.0 * i, low[1], 0.2] for i in range(self.segments.get(ids[0], 1) + 1)],
            width=0.42,
            height=self.heights.get(ids[0], 0.2),
            feed=50,
            feature=Feature.OUTER_WALL,
            layer=0,
        )
        toolpath = builder.build()
        self.toolpaths[ids] = toolpath
        result = SliceResult(toolpath, 1, 1.0, skipped_parts=self.skipped.get(ids[0], ()))
        if ids[0] in self.unsafe:
            report = SafetyReport((Violation(1, self.unsafe[ids[0]], "too close"),), 1)
            return result, report
        return result, SimpleNamespace(ok=True, total=0, violations=())


class _Dialogs:
    """Records the message boxes and answers the questions."""

    def __init__(self) -> None:
        self.warned: list[str] = []
        self.informed: list[str] = []
        self.asked: list[str] = []
        self.answer = True


class _Exports:
    """Stands in for ``_export_safely``: records every call, fails the files named in ``fail``."""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, str, Path]] = []
        self.fail: dict[str, str] = {}

    def __call__(
        self,
        toolpath: Any,
        machine: Any,
        settings: Any,
        plate: str,
        path: Path,
        air_lift_mm: float | None = None,
    ) -> Any:
        self.calls.append((toolpath, plate, path))
        if path.name in self.fail:
            return self.fail[path.name]
        path.write_text("; fake\n", encoding="ascii")
        return GcodeResult("; fake\n", 7, 1000.0, 2400.0, 3.0, 125.0, 10.0)


def _box(body_id: str, x: float = 50.0, y: float = 50.0) -> Body:
    corners = np.array([[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], np.float64)
    tris = [t for a, b, c, d in _QUADS for t in ((a, b, c), (a, c, d))]
    mesh = TriMesh(vertices=corners * (10.0, 20.0, 30.0), faces=np.array(tris, dtype=np.int32))
    return set_position(body_from_mesh(body_id, f"box {body_id}", mesh), x, y, 0.0)


def _plate(*ids: str, **kw: Any) -> Plate:
    return Plate(bodies=tuple(_box(i) for i in ids), **kw)


def _project(*plates: Plate, active: int = 0) -> Project:
    return Project(plates=plates, active=active)


@pytest.fixture
def slicer(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Slicer]:
    fake = _Slicer()
    monkeypatch.setattr(window_module, "_slice_and_check", fake)
    monkeypatch.setattr(window_module, "_estimate_safely", lambda *_a: None)
    yield fake
    for gate in fake.block.values():
        gate.set()  # never leave a thread hanging


@pytest.fixture
def dialogs(monkeypatch: pytest.MonkeyPatch) -> _Dialogs:
    seen = _Dialogs()
    monkeypatch.setattr(window_module, "warn", lambda _p, _t, text: seen.warned.append(text))
    monkeypatch.setattr(window_module, "inform", lambda _p, _t, text: seen.informed.append(text))

    def ask(_parent: Any, _title: str, text: str) -> bool:
        seen.asked.append(text)
        return seen.answer

    monkeypatch.setattr(window_module, "confirm", ask)
    return seen


@pytest.fixture
def exports(monkeypatch: pytest.MonkeyPatch) -> _Exports:
    fake = _Exports()
    monkeypatch.setattr(window_module, "_export_safely", fake)
    return fake


@pytest.fixture
def win(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    slicer: _Slicer,
    dialogs: _Dialogs,
) -> window_module.MainWindow:
    """A window with one plate holding box "a"."""
    monkeypatch.setattr(window_module, "Viewport", _FakeViewport)
    w = window_module.MainWindow(load_startup(tmp_path, with_models=False), "test GPU")
    qtbot.addWidget(w)
    _load(w, _project(_plate("a")))
    return w


def _load(w: window_module.MainWindow, project: Project) -> None:
    """Make ``project`` the clean starting state: nothing to undo, nothing changed."""
    w.history = History(project)
    w._saved_project = project
    w.selected_id = None
    w._slices.clear()
    w.refresh_project()


def _vp(w: window_module.MainWindow) -> _FakeViewport:
    assert isinstance(w.viewport, _FakeViewport)
    return w.viewport


def _ids(project: Project) -> list[list[str]]:
    return [[b.id for b in p.bodies] for p in project.plates]


def _gcode_exportable(win: window_module.MainWindow) -> bool:
    """Whether any G-code entry of the Export menu is enabled (the button itself also opens
    the menu for the models, which need no slice)."""
    return any(a.isEnabled() for a in win.top_bar.output_actions[:3])


def _can_undo(w: window_module.MainWindow) -> bool:
    # A call, so mypy doesn't carry a narrowed value across the window's changes.
    return w.history.can_undo


def _count(w: window_module.MainWindow) -> int:
    return len(w.project.plates)


def _dirty(w: window_module.MainWindow) -> bool:
    return w.dirty


def _can_redo(w: window_module.MainWindow) -> bool:
    return w.history.can_redo


def _finish(qtbot: QtBot, w: window_module.MainWindow) -> None:
    qtbot.waitUntil(lambda: w._job is None, timeout=10_000)


def _slice_plate(qtbot: QtBot, w: window_module.MainWindow, index: int | None = None) -> None:
    if index is not None:
        w.activate_plate(index)
    w.slice_now()
    _finish(qtbot, w)


def _nudge(body: Body) -> Body:
    return set_position(body, 90.0, 90.0, 0.0)


@pytest.fixture
def typed_name(monkeypatch: pytest.MonkeyPatch) -> Callable[[str, bool], None]:
    def set_answer(text: str, ok: bool = True) -> None:
        monkeypatch.setattr(
            QtWidgets.QInputDialog, "getText", staticmethod(lambda *_a, **_k: (text, ok))
        )

    return set_answer


# ------------------------------------------------------------- add, remove, rename
def test_add_plate_appends_activates_and_is_one_undo_step(win: window_module.MainWindow) -> None:
    win.add_plate()
    assert _count(win) == 2
    assert win.project.active == 1
    assert win.project.plate.bodies == ()
    assert _dirty(win)
    win.undo()
    assert _count(win) == 1
    assert not _dirty(win)
    win.redo()
    assert _count(win) == 2


def test_the_new_plate_has_the_type_of_the_active_one(win: window_module.MainWindow) -> None:
    _load(win, _project(_plate("a", plate_type="smooth_pei")))
    win.add_plate()
    assert win.project.plate.plate_type == "smooth_pei"


def test_add_plate_tells_the_viewport_and_frames_the_plates(win: window_module.MainWindow) -> None:
    framed = _vp(win).framed
    win.add_plate()
    labels, active = _vp(win).plates[-1]
    assert len(labels) == 2
    assert active == 1
    assert _vp(win).framed > framed


def test_add_plate_stops_at_the_limit_and_says_so(
    win: window_module.MainWindow, dialogs: _Dialogs
) -> None:
    _load(win, _project(*[_plate(f"b{i}") for i in range(MAX_PLATES)]))
    win.add_plate()
    assert _count(win) == MAX_PLATES
    assert not _dirty(win)
    assert not _can_undo(win)
    assert len(dialogs.informed) == 1
    assert str(MAX_PLATES) in dialogs.informed[0]


def test_add_plate_takes_parts_that_lay_beside_the_bed_where_the_plate_comes(
    win: window_module.MainWindow,
) -> None:
    beside = set_position(_box("beside"), STEP + 40.0, 60.0, 0.0)
    _load(win, _project(Plate(bodies=(_box("a"), beside))))
    win.add_plate()
    assert _ids(win.project) == [["a"], ["beside"]]
    assert footprint_centre(win.project.body("beside")) == pytest.approx((40.0, 60.0), abs=1e-6)
    assert win.project.active == 1
    win.undo()  # one step brings the plate and the part back
    assert _ids(win.project) == [["a", "beside"]]
    assert footprint_centre(win.project.body("beside")) == pytest.approx(
        (STEP + 40.0, 60.0), abs=1e-6
    )


def test_add_plate_leaves_parts_that_are_not_where_it_comes(win: window_module.MainWindow) -> None:
    far = set_position(_box("far"), 3 * STEP, 60.0, 0.0)
    _load(win, _project(Plate(bodies=(_box("a"), far))))
    win.add_plate()
    assert _ids(win.project) == [["a", "far"], []]


def test_remove_plate_needs_several_plates(win: window_module.MainWindow) -> None:
    assert not win.remove_plate_action.isEnabled()
    win.remove_plate()  # does nothing with the only plate
    assert _count(win) == 1
    assert not _can_undo(win)
    win.add_plate()
    assert win.remove_plate_action.isEnabled()
    win.remove_plate()
    assert not win.remove_plate_action.isEnabled()


def test_remove_plate_takes_its_parts_and_is_undoable(win: window_module.MainWindow) -> None:
    _load(win, _project(_plate("a"), _plate("b"), _plate("c"), active=1))
    win.remove_plate()
    assert _ids(win.project) == [["a"], ["c"]]
    assert win.project.active == 1  # the plate that took its place
    win.undo()
    assert _ids(win.project) == [["a"], ["b"], ["c"]]


def test_remove_plate_clears_the_selection(win: window_module.MainWindow) -> None:
    _load(win, _project(_plate("a"), _plate("b"), active=1))
    win.select("b")
    win.remove_plate()
    assert win.selected_ids == []


def test_rename_plate_names_the_active_plate_and_undoes(
    win: window_module.MainWindow, typed_name: Callable[[str, bool], None]
) -> None:
    _load(win, _project(_plate("a"), _plate("b"), active=1))
    typed_name("Lid", True)
    win.rename_plate()
    assert [p.name for p in win.project.plates] == ["", "Lid"]
    assert win.project.plate_label(1) == "Lid"
    assert _dirty(win)
    assert "Lid" in _vp(win).plates[-1][0][1]
    win.undo()
    assert win.project.plates[1].name == ""


def test_rename_plate_to_nothing_brings_the_number_back(
    win: window_module.MainWindow, typed_name: Callable[[str, bool], None]
) -> None:
    _load(win, _project(_plate("a", name="Old"), _plate("b")))
    typed_name("", True)
    win.rename_plate()
    assert win.project.plates[0].name == ""
    assert win.project.plate_label(0) == "Plate 1"


def test_cancelling_the_rename_changes_nothing(
    win: window_module.MainWindow, typed_name: Callable[[str, bool], None]
) -> None:
    typed_name("Nope", False)
    win.rename_plate()
    assert win.project.plate.name == ""
    assert not _dirty(win)


def test_a_typed_name_is_cleaned_and_cut(
    win: window_module.MainWindow, typed_name: Callable[[str, bool], None]
) -> None:
    typed_name(f"Li\x00d{BIDI}\n", True)
    win.rename_plate()
    assert win.project.plate.name == "Lid"
    typed_name("n" * 500, True)
    win.rename_plate()
    assert win.project.plate.name == "n" * MAX_PLATE_NAME_CHARS


def test_a_name_with_html_is_kept_as_plain_text(
    win: window_module.MainWindow, typed_name: Callable[[str, bool], None]
) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    typed_name("<b>Evil</b><img src=x>", True)
    win.rename_plate()
    assert win.project.plate.name == "<b>Evil</b><img src=x>"
    assert win._plate_labels()[0].startswith("<b>Evil</b><img src=x> · ")


def test_a_plate_name_from_a_file_with_bidi_characters_is_cleaned_in_messages(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer, dialogs: _Dialogs
) -> None:
    _load(win, _project(_plate("a", name=f"Fire{BIDI}<b>"), _plate("b")))
    slicer.refuse["a"] = "no good"
    win.slice_all()
    _finish(qtbot, win)
    (text,) = dialogs.warned
    assert BIDI not in text
    assert "Fire<b>" in text


def test_a_long_plate_name_is_cut_on_the_label(win: window_module.MainWindow) -> None:
    _load(win, _project(_plate("a", name="n" * 500), _plate("b")))
    label = win._plate_labels()[0]
    assert len(label) < 200
    assert "…" in label


# ------------------------------------------------------------------ activating
def test_activate_plate_is_not_an_edit(win: window_module.MainWindow) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    win.activate_plate(1)
    assert win.project.active == 1
    assert not _dirty(win)
    assert not _can_undo(win)
    assert _vp(win).plates[-1][1] == 1


def test_activate_plate_keeps_the_redo_steps(win: window_module.MainWindow) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    win.commit(win.project.edit_body("a", _nudge))
    win.undo()
    assert _can_redo(win)
    win.activate_plate(1)
    assert _can_redo(win)


def test_activating_the_active_plate_does_nothing(win: window_module.MainWindow) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    win.select("a")
    win.activate_plate(0)
    assert win.selected_ids == ["a"]


def test_activating_another_plate_drops_the_selection_and_shows_its_parts(
    win: window_module.MainWindow,
) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    win.select("a")
    win.activate_plate(1)
    assert win.selected_ids == []
    assert win.object_list.count() == 1
    assert win.object_list.item(0).text() == "box b"
    assert list(_vp(win).others) == [0]


def test_a_part_on_another_plate_is_selected_by_clicking_it(win: window_module.MainWindow) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    win._picked("b", 0)
    assert win.project.active == 1
    assert win.selected_ids == ["b"]
    assert not _dirty(win)
    assert not _can_undo(win)


def test_select_by_id_on_another_plate_activates_it(win: window_module.MainWindow) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    win.select("b")
    assert win.project.active == 1
    assert win.selected_id == "b"


def test_shift_click_on_a_part_of_another_plate_selects_it_alone(
    win: window_module.MainWindow,
) -> None:
    _load(win, _project(Plate(bodies=(_box("a"), _box("a2", 90.0))), _plate("b")))
    win.select("a")
    win._picked_extend("a2", 0)
    assert win.selected_ids == ["a", "a2"]
    win._picked_extend("b", 0)
    assert win.selected_ids == ["b"]
    assert win.project.active == 1


def test_shift_click_on_the_same_plate_still_adds_and_removes(
    win: window_module.MainWindow,
) -> None:
    _load(win, _project(Plate(bodies=(_box("a"), _box("a2", 90.0))), _plate("b")))
    win.select("a")
    win._picked_extend("a2", 0)
    win._picked_extend("a", 0)
    assert win.selected_ids == ["a2"]


# ------------------------------------------------------- parts move between plates
def test_a_part_edited_over_another_plate_moves_there_and_that_plate_is_active(
    win: window_module.MainWindow,
) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    win.select("a")
    win._placement_edited("x", STEP + 60.0)
    assert sorted(_ids(win.project)[1]) == ["a", "b"]
    assert _ids(win.project)[0] == []
    assert win.project.active == 1
    assert footprint_centre(win.project.body("a"))[0] == pytest.approx(60.0, abs=1e-6)
    assert win.selected_id == "a"


def test_one_undo_brings_both_the_part_and_the_plate_back(win: window_module.MainWindow) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    before = win.project
    win.select("a")
    win._placement_edited("x", STEP + 60.0)
    win.undo()
    assert win.project == before
    assert win.project.active == 0
    assert footprint_centre(win.project.body("a"))[0] == pytest.approx(50.0, abs=1e-6)
    assert not _can_undo(win)
    win.redo()
    assert win.project.plate_index("a") == 1
    assert win.project.active == 1


def test_a_part_dragged_into_the_gap_stays_on_its_plate(win: window_module.MainWindow) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    win.select("a")
    win._placement_edited("x", BED + 10.0)  # between the beds
    assert _ids(win.project) == [["a"], ["b"]]
    assert win.project.active == 0


def test_an_edit_inside_the_plate_changes_nothing_else(win: window_module.MainWindow) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    win.select("a")
    win._placement_edited("x", 100.0)
    assert _ids(win.project) == [["a"], ["b"]]
    assert win.project.active == 0


def test_a_handle_drag_over_another_plate_moves_the_part_too(
    win: window_module.MainWindow,
) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    win.select("a")
    matrix = np.array(win.project.body("a").transform.matrix)
    matrix[0, 3] += STEP
    win._handles_moved("a", matrix)
    assert win.project.plate_index("a") == 1
    assert win.project.active == 1


def test_pasting_on_the_same_plate_goes_to_the_right_of_the_original(
    win: window_module.MainWindow,
) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    win.select("a")
    win.copy_selected()
    win.paste()
    (copy,) = [b for b in win.project.plate.bodies if b.id != "a"]
    cx, cy = footprint_centre(copy)
    assert cx == pytest.approx(50.0 + 10.0 + window_module.PASTE_GAP_MM, abs=1e-6)
    assert cy == pytest.approx(50.0, abs=1e-6)


def test_pasting_on_another_plate_lands_where_the_original_is(
    win: window_module.MainWindow,
) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    win.select("a")
    win.copy_selected()
    win.activate_plate(1)
    win.paste()
    copies = [b for b in win.project.plate.bodies if b.id not in ("a", "b")]
    assert len(copies) == 1
    assert win.project.plate_index(copies[0].id) == 1
    assert footprint_centre(copies[0]) == pytest.approx((50.0, 50.0), abs=1e-6)
    assert _ids(win.project)[0] == ["a"]  # the original stays
    assert win.selected_id == copies[0].id


def test_pasting_twice_on_another_plate_then_lines_up(win: window_module.MainWindow) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    win.select("a")
    win.copy_selected()
    win.activate_plate(1)
    win.paste()
    win.paste()
    xs = sorted(footprint_centre(b)[0] for b in win.project.plate.bodies if b.id != "b")
    assert xs[1] - xs[0] == pytest.approx(10.0 + window_module.PASTE_GAP_MM, abs=1e-6)


def test_pasted_copies_get_ids_unique_across_all_plates(win: window_module.MainWindow) -> None:
    _load(win, _project(_plate("body-1"), _plate("body-2")))
    win.select("body-1")
    win.duplicate_selected()
    win.activate_plate(1)
    win.select("body-2")
    win.duplicate_selected()
    ids = [b.id for b in win.project.bodies]
    assert len(ids) == len(set(ids)) == 4


def test_delete_removes_from_the_active_plate_only(win: window_module.MainWindow) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    win.select("a")
    win.delete_selected()
    assert _ids(win.project) == [[], ["b"]]


# ------------------------------------------------------------------- undo and redo
def test_undo_shows_the_plate_the_edit_was_made_on(win: window_module.MainWindow) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    win.commit(win.project.edit_body("b", _nudge))
    assert win.project.active == 0  # the edit didn't change which plate is shown
    win.undo()
    assert win.project.active == 1
    assert footprint_centre(win.project.body("b"))[0] == pytest.approx(50.0, abs=1e-6)


def test_redo_shows_the_plate_the_edit_was_made_on(win: window_module.MainWindow) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    win.commit(win.project.edit_body("b", _nudge))
    win.undo()
    win.activate_plate(0)
    win.redo()
    assert win.project.active == 1
    assert footprint_centre(win.project.body("b"))[0] == pytest.approx(90.0, abs=1e-6)


def test_undo_goes_to_the_edited_plate_from_another_one(win: window_module.MainWindow) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    win.activate_plate(1)
    win.commit(win.project.edit_body("b", _nudge))
    win.activate_plate(0)
    win.undo()
    assert win.project.active == 1


def test_undo_with_nothing_to_undo_keeps_the_active_plate(win: window_module.MainWindow) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    win.activate_plate(1)
    win.undo()
    win.redo()
    assert win.project.active == 1


def test_undoing_a_plate_that_was_added_while_another_was_shown(
    win: window_module.MainWindow,
) -> None:
    win.add_plate()
    win.activate_plate(0)
    win.undo()
    assert _count(win) == 1
    assert win.project.active == 0


# --------------------------------------------------------------------- plate type
def test_the_plate_type_combo_follows_the_active_plate(win: window_module.MainWindow) -> None:
    _load(
        win,
        _project(_plate("a", plate_type="textured_pei"), _plate("b", plate_type="smooth_pei")),
    )
    assert win.plate_combo.currentData() == "textured_pei"
    win.activate_plate(1)
    assert win.plate_combo.currentData() == "smooth_pei"
    win.activate_plate(0)
    assert win.plate_combo.currentData() == "textured_pei"


def test_choosing_a_plate_type_changes_only_the_active_plate_and_undoes(
    win: window_module.MainWindow,
) -> None:
    _load(win, _project(_plate("a"), _plate("b"), active=1))
    win.plate_combo.setCurrentIndex(win.plate_combo.findData("smooth_pei"))
    assert [p.plate_type for p in win.project.plates] == ["textured_pei", "smooth_pei"]
    assert _dirty(win)
    win.undo()
    assert [p.plate_type for p in win.project.plates] == ["textured_pei", "textured_pei"]
    assert win.plate_combo.currentData() == "textured_pei"


def test_the_plate_types_are_saved_with_the_project(win: window_module.MainWindow) -> None:
    _load(win, _project(_plate("a"), _plate("b", plate_type="smooth_pei")))
    saved = win._project_to_save()
    assert [p.plate_type for p in saved.plates] == ["textured_pei", "smooth_pei"]
    assert saved.active == 0
    assert saved.machine_id == win._machine_id


def test_a_plate_type_the_printer_lacks_is_saved_as_its_first(
    win: window_module.MainWindow,
) -> None:
    _load(win, _project(_plate("a", plate_type="gold_sheet"), _plate("b")))
    first = win._current_machine().plates[0].name
    assert win._project_to_save().plates[0].plate_type == first


# ------------------------------------------------------------------- save, open, new
def _surface_project() -> Project:
    def surface(body_id: str, x: float) -> Body:
        spec = SurfaceSpec(Shape.PLANE, 30.0, 20.0)
        return set_position(surface_body(spec, body_id, body_id), x, 40.0, 0.0)

    return _project(
        Plate(bodies=(surface("s1", 50.0),), name="First"),
        Plate(bodies=(), plate_type="smooth_pei"),
        Plate(bodies=(surface("s2", 60.0),), name="Third"),
        active=2,
    )


def test_save_and_open_keep_the_plates_names_types_and_active_plate(
    qtbot: QtBot, win: window_module.MainWindow, tmp_path: Path
) -> None:
    _load(win, _surface_project())
    path = tmp_path / "job.anticline"
    assert win._write_project(path)
    assert not _dirty(win)
    _load(win, _project(_plate("zzz")))
    win.open_project_path(path, ask=False)
    _finish(qtbot, win)
    project = win.project
    assert _ids(project) == [["s1"], [], ["s2"]]
    assert [p.name for p in project.plates] == ["First", "", "Third"]
    assert [p.plate_type for p in project.plates] == ["textured_pei", "smooth_pei", "textured_pei"]
    assert project.active == 2
    assert not _dirty(win)
    assert not _can_undo(win)
    assert win.plate_combo.currentData() == "textured_pei"
    assert _vp(win).plates[-1][1] == 2


def test_opening_a_project_shows_all_its_plates(
    qtbot: QtBot, win: window_module.MainWindow, tmp_path: Path
) -> None:
    _load(win, _surface_project())
    path = tmp_path / "job.anticline"
    win._write_project(path)
    _load(win, _project(_plate("zzz")))
    framed = _vp(win).framed
    win.open_project_path(path, ask=False)
    _finish(qtbot, win)
    assert _vp(win).framed > framed


def test_a_project_with_one_plate_is_saved_in_the_older_format(
    win: window_module.MainWindow, tmp_path: Path
) -> None:
    spec = SurfaceSpec(Shape.PLANE, 30.0, 20.0)
    _load(win, _project(Plate(bodies=(surface_body(spec, "s1"),))))
    path = tmp_path / "one.anticline"
    win._write_project(path)
    with zipfile.ZipFile(path) as archive:
        raw = json.loads(archive.read("project.json"))
    assert raw["schema_version"] == 2
    assert "plates" not in raw


def test_choosing_a_plate_is_not_a_change_to_save(
    win: window_module.MainWindow, tmp_path: Path
) -> None:
    _load(win, _surface_project().with_active(0))
    win._write_project(tmp_path / "job.anticline")
    win.activate_plate(1)
    assert not _dirty(win)


def test_new_project_has_one_plate(win: window_module.MainWindow) -> None:
    _load(win, _project(_plate("a"), _plate("b", plate_type="smooth_pei"), active=1))
    win.new_project()
    assert _count(win) == 1
    assert win.project.active == 0
    assert win.project.bodies == ()
    assert not _dirty(win)
    assert not win.remove_plate_action.isEnabled()
    assert len(_vp(win).plates[-1][0]) == 1


def test_new_project_asks_first_if_there_are_unsaved_changes(
    win: window_module.MainWindow, dialogs: _Dialogs
) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    win.commit(win.project.edit_body("a", _nudge))
    dialogs.answer = False
    win.new_project()
    assert _count(win) == 2
    assert len(dialogs.asked) == 1


# ------------------------------------------------------------- slices per plate
def test_each_plate_keeps_its_own_slice_and_the_right_one_is_shown(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    _slice_plate(qtbot, win, 0)
    _slice_plate(qtbot, win, 1)
    assert len(win._slices) == 2
    assert _vp(win).toolpath is slicer.toolpaths[("b",)]
    win.activate_plate(0)
    assert _vp(win).toolpath is slicer.toolpaths[("a",)]
    assert win._slice is not None


def test_a_plate_that_isnt_sliced_shows_no_toolpath(
    qtbot: QtBot, win: window_module.MainWindow
) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    _slice_plate(qtbot, win, 0)
    win.activate_plate(1)
    assert win._slice is None
    assert _vp(win).toolpath is None
    assert win._slice_of(win.project.plates[0]) is not None
    assert win._slice_of(win.project.plates[1]) is None


def test_the_output_button_is_enabled_while_any_plate_is_sliced(
    qtbot: QtBot, win: window_module.MainWindow
) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    assert not _gcode_exportable(win)
    _slice_plate(qtbot, win, 0)
    assert _gcode_exportable(win)
    win.activate_plate(1)  # this plate has no slice, the other one does
    assert _gcode_exportable(win)


def test_editing_a_plate_keeps_the_slice_of_the_other(
    qtbot: QtBot, win: window_module.MainWindow
) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    _slice_plate(qtbot, win, 0)
    _slice_plate(qtbot, win, 1)
    win.commit(win.project.edit_body("a", _nudge))
    assert win._slice_of(win.project.plates[0]) is None
    assert win._slice_of(win.project.plates[1]) is not None
    assert len(win._slices) == 1
    assert _gcode_exportable(win)


def test_undoing_an_edit_does_not_bring_back_a_dropped_slice(
    qtbot: QtBot, win: window_module.MainWindow
) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    _slice_plate(qtbot, win, 0)
    win.commit(win.project.edit_body("a", _nudge))
    win.undo()
    assert win._slice is None


def test_renaming_a_plate_keeps_its_slice(
    qtbot: QtBot, win: window_module.MainWindow, typed_name: Callable[[str, bool], None]
) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    _slice_plate(qtbot, win, 0)
    typed_name("Base", True)
    win.rename_plate()
    assert win._slice is not None


def test_choosing_a_plate_type_keeps_its_slice(qtbot: QtBot, win: window_module.MainWindow) -> None:
    _load(win, _project(_plate("a")))
    _slice_plate(qtbot, win, 0)
    win.plate_combo.setCurrentIndex(win.plate_combo.findData("smooth_pei"))
    assert win._slice is not None


def test_a_setting_change_drops_every_slice(qtbot: QtBot, win: window_module.MainWindow) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    _slice_plate(qtbot, win, 0)
    _slice_plate(qtbot, win, 1)
    win.settings_view.values_changed.emit()
    assert win._slices == []
    assert _vp(win).toolpath is None
    assert not _gcode_exportable(win)


def test_another_printer_drops_every_slice(qtbot: QtBot, win: window_module.MainWindow) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    _slice_plate(qtbot, win, 0)
    _slice_plate(qtbot, win, 1)
    win.machine_combo.setCurrentIndex(win.machine_combo.findData("p1s"))
    assert win._slices == []
    assert not _gcode_exportable(win)


def test_a_plate_that_changes_while_it_is_sliced_gets_no_result(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    slicer.block["a"] = threading.Event()
    win.slice_now()
    qtbot.waitUntil(lambda: slicer.started("a"), timeout=5000)
    win.commit(win.project.edit_body("a", _nudge))
    slicer.block["a"].set()
    qtbot.wait(300)
    assert win._slices == []
    assert win._job is None


def test_left_out_parts_are_named_by_plate_in_the_notice(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    _load(win, _project(_plate("a", name="Base"), _plate("b")))
    slicer.skipped["b"] = ("Lid",)
    _slice_plate(qtbot, win, 0)
    assert win.notice.text == ""
    _slice_plate(qtbot, win, 1)
    assert "Plate 2" in win.notice.text
    assert "Lid" in win.notice.text


# ---------------------------------------------------------------------- slice all
def test_slice_all_slices_the_filled_plates_in_order_and_shows_preview(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    _load(win, _project(_plate("a"), _plate("b"), _plate("c")))
    win.slice_all()
    _finish(qtbot, win)
    assert slicer.calls == [("a",), ("b",), ("c",)]
    assert len(win._slices) == 3
    assert win._workspace == "Preview"
    assert win._slice is not None
    assert _gcode_exportable(win)


def test_slice_all_skips_empty_plates_and_plates_already_sliced(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    _load(win, _project(_plate("a"), Plate(), _plate("c")))
    _slice_plate(qtbot, win, 0)
    slicer.calls.clear()
    win.slice_all()
    _finish(qtbot, win)
    assert slicer.calls == [("c",)]
    assert len(win._slices) == 2


def test_slice_all_with_everything_sliced_slices_nothing(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    win.slice_all()
    _finish(qtbot, win)
    slicer.calls.clear()
    win.slice_all()
    _finish(qtbot, win)
    assert slicer.calls == []
    assert len(win._slices) == 2


def test_slice_all_with_nothing_on_the_plates_says_so(
    win: window_module.MainWindow, dialogs: _Dialogs, slicer: _Slicer
) -> None:
    _load(win, _project(Plate(), Plate()))
    win.slice_all()
    assert len(dialogs.warned) == 1
    assert "nothing on the plates" in dialogs.warned[0]
    assert slicer.calls == []
    assert win._job is None


def test_one_failing_plate_does_not_stop_the_rest_and_is_named_at_the_end(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer, dialogs: _Dialogs
) -> None:
    _load(win, _project(_plate("a"), _plate("b", name="Lid"), _plate("c")))
    slicer.refuse["b"] = "the layer field failed"
    win.slice_all()
    _finish(qtbot, win)
    assert slicer.calls == [("a",), ("b",), ("c",)]
    assert len(win._slices) == 2
    assert len(dialogs.warned) == 1  # one message at the end, not one per plate
    assert "Lid" in dialogs.warned[0]
    assert "the layer field failed" in dialogs.warned[0]


def test_several_failing_plates_are_all_named_in_one_message(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer, dialogs: _Dialogs
) -> None:
    _load(win, _project(_plate("a"), _plate("b"), _plate("c")))
    slicer.refuse["a"] = "first problem"
    slicer.refuse["c"] = "third problem"
    win.slice_all()
    _finish(qtbot, win)
    (text,) = dialogs.warned
    assert "Plate 1" in text
    assert "first problem" in text
    assert "Plate 3" in text
    assert "third problem" in text


def test_slice_all_shows_a_plate_that_has_a_slice_if_the_active_one_failed(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    slicer.refuse["a"] = "no"
    win.slice_all()
    _finish(qtbot, win)
    assert win.project.active == 1
    assert win._slice is not None


def test_a_single_slice_failure_is_a_popup_at_once(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer, dialogs: _Dialogs
) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    slicer.refuse["a"] = "too small"
    win.slice_now()
    _finish(qtbot, win)
    assert dialogs.warned == ["too small"]


def test_stopping_slice_all_ends_the_run_and_keeps_finished_plates(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    _load(win, _project(_plate("a"), _plate("b"), _plate("c")))
    slicer.block["b"] = threading.Event()
    win.slice_all()
    qtbot.waitUntil(lambda: slicer.started("b"), timeout=5000)
    win._stop_slicing()
    assert win._job is None
    assert win._slice_queue == []
    slicer.block["b"].set()
    qtbot.wait(400)
    assert slicer.calls == [("a",), ("b",)]  # c was never started
    assert [s.bodies[0].id for s in win._slices] == ["a"]


def test_editing_a_plate_that_waits_stops_the_run(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    _load(win, _project(_plate("a"), _plate("b"), _plate("c")))
    slicer.block["a"] = threading.Event()
    win.slice_all()
    qtbot.waitUntil(lambda: slicer.started("a"), timeout=5000)
    win.commit(win.project.edit_body("c", _nudge))
    assert win._job is None
    assert win._slice_queue == []
    slicer.block["a"].set()
    qtbot.wait(400)
    assert slicer.calls == [("a",)]


def test_editing_an_unrelated_plate_does_not_stop_the_run(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    """A plate that is done (or not part of the run) can change while the others slice."""
    _load(win, _project(_plate("a"), _plate("b"), _plate("c")))
    _slice_plate(qtbot, win, 0)
    slicer.calls.clear()
    slicer.block["b"] = threading.Event()
    win.slice_all()
    qtbot.waitUntil(lambda: slicer.started("b"), timeout=5000)
    win.commit(win.project.edit_body("a", _nudge))
    assert win._job is not None
    assert not win._job_cancel.is_set()
    slicer.block["b"].set()
    _finish(qtbot, win)
    assert slicer.calls == [("b",), ("c",)]
    assert {s.bodies[0].id for s in win._slices} == {"b", "c"}


def test_slice_all_does_nothing_while_another_job_runs(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    gate = threading.Event()
    assert win._start_job(lambda: gate.wait(30), lambda _r: None, "Working")
    win.slice_all()
    assert slicer.calls == []
    gate.set()
    _finish(qtbot, win)


def test_the_slice_all_menu_entry_runs_slice_all(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    win.top_bar.slice_all_action.trigger()
    _finish(qtbot, win)
    assert len(slicer.calls) == 2


def test_the_slice_plate_menu_entry_and_button_slice_only_the_active_plate(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    _load(win, _project(_plate("a"), _plate("b"), active=1))
    win.top_bar.slice_plate_action.trigger()
    _finish(qtbot, win)
    win.top_bar.slice_button.click()
    _finish(qtbot, win)
    assert slicer.calls == [("b",), ("b",)]


# ------------------------------------------------------------------ export
@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    target = tmp_path / "out"
    target.mkdir()
    monkeypatch.setattr(
        QtWidgets.QFileDialog, "getExistingDirectory", staticmethod(lambda *_a, **_k: str(target))
    )
    return target


def _sliced_all(qtbot: QtBot, win: window_module.MainWindow, project: Project) -> None:
    _load(win, project)
    win._project_path = win._session_dir / "job.anticline"
    win.slice_all()
    _finish(qtbot, win)


def test_export_all_plates_writes_one_numbered_file_per_filled_plate(
    qtbot: QtBot, win: window_module.MainWindow, exports: _Exports, folder: Path, dialogs: _Dialogs
) -> None:
    _sliced_all(qtbot, win, _project(_plate("a"), Plate(), _plate("c")))
    win.export_all_plates()
    _finish(qtbot, win)
    assert [c[2] for c in exports.calls] == [
        folder / "job-plate-1.gcode",
        folder / "job-plate-3.gcode",
    ]
    assert (folder / "job-plate-1.gcode").is_file()
    assert not (folder / "job-plate-2.gcode").exists()
    assert dialogs.warned == []
    (text,) = dialogs.informed
    assert "job-plate-1.gcode" in text
    assert "job-plate-3.gcode" in text


def test_export_all_plates_of_one_plate_uses_the_plain_name(
    qtbot: QtBot, win: window_module.MainWindow, exports: _Exports, folder: Path
) -> None:
    _sliced_all(qtbot, win, _project(_plate("a")))
    win.export_all_plates()
    _finish(qtbot, win)
    assert [c[2] for c in exports.calls] == [folder / "job.gcode"]


def test_export_all_plates_names_unsliced_plates_and_writes_nothing(
    qtbot: QtBot, win: window_module.MainWindow, exports: _Exports, dialogs: _Dialogs, folder: Path
) -> None:
    _sliced_all(qtbot, win, _project(_plate("a"), _plate("b", name="Lid"), _plate("c")))
    win.commit(win.project.edit_body("b", _nudge))
    win.export_all_plates()
    qtbot.wait(200)
    assert exports.calls == []
    assert list(folder.iterdir()) == []
    (text,) = dialogs.warned
    assert "Lid" in text
    assert "Plate 1" not in text
    assert "Slice all" in text


def test_export_all_plates_with_nothing_on_the_plates(
    win: window_module.MainWindow, exports: _Exports, dialogs: _Dialogs, folder: Path
) -> None:
    _load(win, _project(Plate(), Plate()))
    win.export_all_plates()
    assert exports.calls == []
    assert "nothing on the plates" in dialogs.warned[0]


def test_export_all_plates_without_a_folder_writes_nothing(
    qtbot: QtBot, win: window_module.MainWindow, exports: _Exports, monkeypatch: pytest.MonkeyPatch
) -> None:
    _sliced_all(qtbot, win, _project(_plate("a"), _plate("b")))
    monkeypatch.setattr(
        QtWidgets.QFileDialog, "getExistingDirectory", staticmethod(lambda *_a, **_k: "")
    )
    win.export_all_plates()
    assert exports.calls == []
    assert win._job is None


def test_export_all_plates_asks_before_replacing_files_and_no_stops_it(
    qtbot: QtBot, win: window_module.MainWindow, exports: _Exports, dialogs: _Dialogs, folder: Path
) -> None:
    _sliced_all(qtbot, win, _project(_plate("a"), _plate("b")))
    (folder / "job-plate-2.gcode").write_text("old", encoding="ascii")
    dialogs.answer = False
    win.export_all_plates()
    qtbot.wait(200)
    assert exports.calls == []
    assert (folder / "job-plate-2.gcode").read_text(encoding="ascii") == "old"
    (question,) = dialogs.asked
    assert "job-plate-2.gcode" in question
    assert "job-plate-1.gcode" not in question


def test_export_all_plates_replaces_files_when_the_answer_is_yes(
    qtbot: QtBot, win: window_module.MainWindow, exports: _Exports, folder: Path
) -> None:
    _sliced_all(qtbot, win, _project(_plate("a"), _plate("b")))
    (folder / "job-plate-2.gcode").write_text("old", encoding="ascii")
    win.export_all_plates()
    _finish(qtbot, win)
    assert len(exports.calls) == 2
    assert (folder / "job-plate-2.gcode").read_text(encoding="ascii") == "; fake\n"


def test_export_all_plates_does_not_ask_if_nothing_would_be_replaced(
    qtbot: QtBot, win: window_module.MainWindow, exports: _Exports, dialogs: _Dialogs, folder: Path
) -> None:
    _sliced_all(qtbot, win, _project(_plate("a"), _plate("b")))
    win.export_all_plates()
    _finish(qtbot, win)
    assert dialogs.asked == []


def test_a_plate_that_fails_to_export_is_reported_and_the_others_are_written(
    qtbot: QtBot, win: window_module.MainWindow, exports: _Exports, dialogs: _Dialogs, folder: Path
) -> None:
    _sliced_all(qtbot, win, _project(_plate("a"), _plate("b"), _plate("c")))
    exports.fail["job-plate-2.gcode"] = "export blocked: the toolpath leaves the bed"
    win.export_all_plates()
    _finish(qtbot, win)
    assert len(exports.calls) == 3
    assert (folder / "job-plate-1.gcode").is_file()
    assert (folder / "job-plate-3.gcode").is_file()
    assert not (folder / "job-plate-2.gcode").exists()
    assert dialogs.informed == []
    (text,) = dialogs.warned
    assert "Plate 2: not saved" in text
    assert "leaves the bed" in text
    assert "job-plate-1.gcode" in text
    assert "job-plate-3.gcode" in text


def test_each_plates_own_plate_type_reaches_the_export(
    qtbot: QtBot, win: window_module.MainWindow, exports: _Exports, folder: Path
) -> None:
    project = _project(
        _plate("a", plate_type="smooth_pei"),
        _plate("b"),
        _plate("c", plate_type="smooth_pei"),
    )
    _sliced_all(qtbot, win, project)
    win.export_all_plates()
    _finish(qtbot, win)
    assert [c[1] for c in exports.calls] == ["smooth_pei", "textured_pei", "smooth_pei"]


def test_a_plate_type_the_printer_lacks_is_exported_as_its_first(
    qtbot: QtBot, win: window_module.MainWindow, exports: _Exports, folder: Path
) -> None:
    _sliced_all(qtbot, win, _project(_plate("a", plate_type="gold_sheet"), _plate("b")))
    win.export_all_plates()
    _finish(qtbot, win)
    assert exports.calls[0][1] == win._current_machine().plates[0].name


def test_each_plate_is_exported_with_its_own_toolpath(
    qtbot: QtBot, win: window_module.MainWindow, exports: _Exports, folder: Path, slicer: _Slicer
) -> None:
    _sliced_all(qtbot, win, _project(_plate("a"), _plate("b")))
    win.export_all_plates()
    _finish(qtbot, win)
    assert exports.calls[0][0] is slicer.toolpaths[("a",)]
    assert exports.calls[1][0] is slicer.toolpaths[("b",)]


def test_export_all_plates_names_left_out_parts(
    qtbot: QtBot,
    win: window_module.MainWindow,
    exports: _Exports,
    dialogs: _Dialogs,
    folder: Path,
    slicer: _Slicer,
) -> None:
    slicer.skipped["b"] = ("Lid",)
    _sliced_all(qtbot, win, _project(_plate("a"), _plate("b")))
    win.export_all_plates()
    _finish(qtbot, win)
    assert "Lid" in dialogs.informed[0]


def test_export_messages_show_plate_names_as_plain_text_without_bidi_characters(
    qtbot: QtBot, win: window_module.MainWindow, exports: _Exports, dialogs: _Dialogs, folder: Path
) -> None:
    _sliced_all(qtbot, win, _project(_plate("a", name=f"<b>X</b>{BIDI}"), _plate("b")))
    win.export_all_plates()
    _finish(qtbot, win)
    (text,) = dialogs.informed
    assert BIDI not in text
    assert "<b>X</b>" in text


def test_the_export_all_menu_entry_runs_export_all_plates(
    win: window_module.MainWindow, dialogs: _Dialogs
) -> None:
    _load(win, _project(Plate(), Plate()))
    win.top_bar.output_actions[1].setEnabled(True)  # enabled once something is sliced
    win.top_bar.output_actions[1].trigger()
    assert "nothing on the plates" in dialogs.warned[0]


@pytest.fixture
def proposed_names(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    seen: list[str] = []

    def fake_dialog(_parent: Any, _title: str, proposed: str, _filter: str) -> tuple[str, str]:
        seen.append(proposed)
        return str(tmp_path / "chosen.gcode"), ""

    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", staticmethod(fake_dialog))
    return seen


def test_export_proposes_a_numbered_name_with_several_plates(
    qtbot: QtBot, win: window_module.MainWindow, exports: _Exports, proposed_names: list[str]
) -> None:
    _load(win, _project(_plate("a"), _plate("b"), active=1))
    win._project_path = win._session_dir / "job.anticline"
    _slice_plate(qtbot, win)
    win.export_gcode()
    _finish(qtbot, win)
    assert proposed_names == ["job-plate-2.gcode"]
    assert exports.calls[0][1] == "textured_pei"


def test_export_proposes_the_plain_name_with_one_plate(
    qtbot: QtBot, win: window_module.MainWindow, exports: _Exports, proposed_names: list[str]
) -> None:
    win._project_path = win._session_dir / "job.anticline"
    _slice_plate(qtbot, win)
    win.export_gcode()
    _finish(qtbot, win)
    assert proposed_names == ["job.gcode"]


def test_export_uses_the_active_plates_type_and_toolpath(
    qtbot: QtBot,
    win: window_module.MainWindow,
    exports: _Exports,
    proposed_names: list[str],
    slicer: _Slicer,
) -> None:
    _load(win, _project(_plate("a"), _plate("b", plate_type="smooth_pei")))
    _slice_plate(qtbot, win, 0)
    _slice_plate(qtbot, win, 1)
    win.export_gcode()
    _finish(qtbot, win)
    assert exports.calls[0][1] == "smooth_pei"
    assert exports.calls[0][0] is slicer.toolpaths[("b",)]


def test_export_of_an_unsliced_active_plate_asks_to_slice_first(
    qtbot: QtBot, win: window_module.MainWindow, exports: _Exports, dialogs: _Dialogs
) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    _slice_plate(qtbot, win, 0)
    win.activate_plate(1)
    win.export_gcode()
    assert exports.calls == []
    assert "Slice the plate first" in dialogs.warned[0]


# --------------------------------------------------------------------- wiring
def test_plates_menu_has_add_rename_and_remove(win: window_module.MainWindow) -> None:
    menu = win.toolbar.buttons["plates"].menu()
    assert menu is not None
    assert [a.text() for a in menu.actions()] == ["Add plate", "Rename plate…", "Remove plate"]


# ------------------------------------------------- Preview shows every sliced plate
def _sliced_three(qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer) -> dict[str, Any]:
    """Plates a, b, c sliced with 2, 3 and 1 segments and bead heights 0.2, 0.3 and 0.1 mm."""
    slicer.segments = {"a": 2, "b": 3, "c": 1}
    slicer.heights = {"a": 0.2, "b": 0.3, "c": 0.1}
    _load(win, _project(_plate("a"), _plate("b"), _plate("c")))
    win.slice_all()
    _finish(qtbot, win)
    return {name: slicer.toolpaths[(name,)] for name in "abc"}


def _last(win: window_module.MainWindow) -> tuple[Any, str, dict[int, Any], Any]:
    return _vp(win).toolpath_calls[-1]


def test_after_slice_all_every_toolpath_reaches_the_viewport(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    paths = _sliced_three(qtbot, win, slicer)
    toolpath, _mode, others, _span = _last(win)
    assert toolpath is paths["a"]  # the active plate first
    assert sorted(others) == [1, 2]
    assert others[1] is paths["b"]
    assert others[2] is paths["c"]


def test_switching_plates_swaps_them_and_resets_the_slider_to_the_new_plates_count(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    paths = _sliced_three(qtbot, win, slicer)
    win.activate_plate(2)
    toolpath, _mode, others, _span = _last(win)
    assert toolpath is paths["c"]
    assert sorted(others) == [0, 1]
    assert others[0] is paths["a"]
    assert (win.preview_slider.maximum(), win.preview_slider.value()) == (1, 1)
    win.activate_plate(1)
    assert _last(win)[0] is paths["b"]
    assert (win.preview_slider.maximum(), win.preview_slider.value()) == (3, 3)


def test_a_plate_without_a_slice_has_no_active_toolpath_but_the_others_show(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    paths = _sliced_three(qtbot, win, slicer)
    win.add_plate()
    toolpath, _mode, others, _span = _last(win)
    assert toolpath is None
    assert sorted(others) == [0, 1, 2]
    assert others[0] is paths["a"]
    assert win.preview_slider.maximum() == 0


def test_editing_one_plate_drops_only_its_toolpath(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    paths = _sliced_three(qtbot, win, slicer)
    win.commit(win.project.edit_body("b", _nudge))
    toolpath, _mode, others, _span = _last(win)
    assert toolpath is paths["a"]
    assert list(others) == [2]
    assert others[2] is paths["c"]


def test_removing_a_plate_shifts_the_indices(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    paths = _sliced_three(qtbot, win, slicer)
    win.commit(win.project.without_plate(0))
    toolpath, _mode, others, _span = _last(win)
    assert toolpath is paths["b"]  # the plate that took the active one's place
    assert list(others) == [1]
    assert others[1] is paths["c"]


def test_a_new_slice_of_another_plate_leaves_the_slider_where_the_user_put_it(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    slicer.segments = {"a": 4}
    _load(win, _project(_plate("a"), _plate("b")))
    _slice_plate(qtbot, win, 0)
    assert win.preview_slider.maximum() == 4
    win.preview_slider.setValue(2)  # the user scrubs
    win._start_slice(1)  # plate b is sliced while a is still the active one
    _finish(qtbot, win)
    assert win.project.active == 0
    assert (win.preview_slider.maximum(), win.preview_slider.value()) == (4, 2)
    assert _vp(win).cuts[-1] == 2  # and the viewport was told to cut there again
    assert sorted(_last(win)[2]) == [1]


def test_changing_the_colours_reaches_all_plates_and_the_range_spans_all(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    paths = _sliced_three(qtbot, win, slicer)
    assert _last(win)[3] is None  # feature colours need no range
    win.set_color_mode("height")
    toolpath, mode, others, span = _last(win)
    assert mode == "height"
    assert toolpath is paths["a"]
    assert sorted(others) == [1, 2]
    assert span == pytest.approx((0.1, 0.3), abs=1e-6)
    win.set_color_mode("flow")
    _toolpath, mode, _others, span = _last(win)
    assert mode == "flow"
    assert span == color_range(list(paths.values()), "flow")
    low, high = span
    assert low < high
    win.set_color_mode("feature")
    assert _last(win)[3] is None


def test_the_colour_range_follows_the_plates_that_are_shown(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    _sliced_three(qtbot, win, slicer)
    win.set_color_mode("height")
    win.commit(win.project.edit_body("b", _nudge))  # b (0.3 mm) is no longer sliced
    assert _last(win)[3] == pytest.approx((0.1, 0.2), abs=1e-6)


def test_the_card_gives_the_shared_range_and_the_plates_own_one_if_it_differs(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    _sliced_three(qtbot, win, slicer)
    win.set_color_mode("height")
    card = win._preview_card()
    assert "Colours: bead height, purple 0.100 to yellow 0.300 mm" in card
    assert any(line.startswith("Bead height 0.200 to 0.200") for line in card)
    win.set_color_mode("flow")
    card = win._preview_card()
    assert any(line.startswith("Colours: flow, purple") for line in card)
    assert any(line.startswith("Flow ") for line in card)


def test_the_card_leaves_out_the_plates_own_range_if_it_is_the_shared_one(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    _load(win, _project(_plate("a"), _plate("b")))  # the same bead height everywhere
    win.slice_all()
    _finish(qtbot, win)
    win.set_color_mode("height")
    card = win._preview_card()
    assert "Colours: bead height, purple 0.200 to yellow 0.200 mm" in card
    assert not any(line.startswith("Bead height") for line in card)
    win.set_color_mode("flow")
    card = win._preview_card()
    assert any(line.startswith("Colours: flow") for line in card)
    assert not any(line.startswith("Flow ") for line in card)


def test_the_card_for_feature_colours_has_no_colour_line(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    _sliced_three(qtbot, win, slicer)
    card = win._preview_card()
    assert not any(line.startswith("Colours:") for line in card)
    assert any(line.startswith("Bead height") for line in card)


@pytest.fixture
def estimates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        window_module, "_estimate_safely", lambda *_a: PrintEstimate(600.0, 1000.0, 400.0, 1.2)
    )


def test_the_estimate_heading_has_no_plate_name_with_one_plate(
    qtbot: QtBot, win: window_module.MainWindow, estimates: None
) -> None:
    _slice_plate(qtbot, win)
    lines = _vp(win).estimates[-1]
    assert lines is not None
    assert lines[0] == "Estimate"


def test_the_estimate_heading_names_the_plate_with_several_and_follows_a_rename(
    qtbot: QtBot,
    win: window_module.MainWindow,
    estimates: None,
    typed_name: Callable[[str, bool], None],
) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    _slice_plate(qtbot, win, 1)
    lines = _vp(win).estimates[-1]
    assert lines is not None
    assert lines[0] == "Estimate: Plate 2"
    typed_name("Lid", True)
    win.rename_plate()
    lines = _vp(win).estimates[-1]
    assert lines is not None
    assert lines[0] == "Estimate: Lid"
    win.activate_plate(0)  # not sliced: no box
    assert _vp(win).estimates[-1] is None


def test_unsafe_points_of_the_other_plates_are_passed_on(
    qtbot: QtBot, win: window_module.MainWindow, slicer: _Slicer
) -> None:
    slicer.unsafe = {"b": (1.0, 2.0, 3.0), "a": (4.0, 5.0, 6.0)}
    _load(win, _project(_plate("a"), _plate("b"), _plate("c")))
    win.slice_all()
    _finish(qtbot, win)
    points, others = _vp(win).violation_calls[-1]
    assert points.tolist() == [[4.0, 5.0, 6.0]]
    assert sorted(others) == [1, 2]
    assert others[1].tolist() == [[1.0, 2.0, 3.0]]
    assert others[2].shape == (0, 3)


def test_no_unsafe_points_when_nothing_is_sliced(win: window_module.MainWindow) -> None:
    _load(win, _project(_plate("a"), _plate("b")))
    points, others = _vp(win).violation_calls[-1]
    assert points.shape == (0, 3)
    assert others == {}


# --------------------------------------------------------- the two helper functions
def test_estimate_lines_names_the_plate_cleaned_and_cut() -> None:
    estimate = PrintEstimate(600.0, 1000.0, 400.0, 1.2)
    assert window_module.estimate_lines(estimate)[0] == "Estimate"
    assert window_module.estimate_lines(estimate, "Lid")[0] == "Estimate: Lid"
    dirty = window_module.estimate_lines(estimate, f"Li\x1b[31m{BIDI}\nd")
    assert dirty[0] == "Estimate: Li[31md"
    assert all("\x1b" not in line and BIDI not in line for line in dirty)
    long = window_module.estimate_lines(estimate, "n" * 500)
    assert long[0] == "Estimate: " + "n" * MAX_PLATE_NAME_CHARS
    assert len(window_module.estimate_lines(estimate, "x")) == len(
        window_module.estimate_lines(estimate)
    )


def test_unsafe_points_of_a_slice() -> None:
    nothing = window_module.unsafe_points(None)
    assert nothing.shape == (0, 3)
    assert nothing.dtype == np.float64
    empty = SliceResult(ToolpathBuilder().build(), 0, 0.0)
    assert window_module.unsafe_points(window_module.PlateSlice((), empty)).shape == (0, 3)
    report = SafetyReport(
        (Violation(1, (1.0, 2.0, 3.0), "x"), Violation(5, (4.0, 5.0, 6.0), "y")), 2
    )
    sliced = window_module.PlateSlice((), empty, report)
    assert window_module.unsafe_points(sliced).tolist() == [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]]
