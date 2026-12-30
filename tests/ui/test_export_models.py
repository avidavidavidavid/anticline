"""Export models in the window: the menu entry, the file dialog, what is written and said.

The viewport has no GPU, the file dialog and message boxes are fakes, and STEP export is
replaced by a recorder; STL export is real (it needs no worker).
"""

from __future__ import annotations

import dataclasses
import struct
import threading
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PySide6 import QtWidgets
from pytestqt.qtbot import QtBot

from anticline.io.model_export import ModelExport
from anticline.io.step_mesh import TriMesh
from anticline.model.body import Body, BodyKind, Role, SourceRef, body_from_mesh
from anticline.model.placement import set_position
from anticline.model.project import History, Plate, Project
from anticline.ui import window as window_module
from anticline.ui.startup import load_startup
from anticline.ui.topbar import MODELS_OUTPUT, OUTPUTS

pytestmark = pytest.mark.gui

STEP_FILTER = "STEP, exact shapes (*.step *.stp)"
STL_FILTER = "STL, triangles (*.stl)"
_QUADS = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))


class _FakeViewport:
    def __init__(self, parent: QtWidgets.QWidget, *_args: Any) -> None:
        self.widget = QtWidgets.QWidget(parent)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *_a, **_k: None


class _Screen:
    """The file dialog, the message boxes and the STEP export, as fakes."""

    def __init__(self) -> None:
        self.dialogs: list[tuple[str, str]] = []  # (proposed name, filters)
        self.answer: tuple[str, str] = ("", "")
        self.warned: list[str] = []
        self.informed: list[str] = []
        self.exports: list[tuple[list[Body], dict[str, Path], Path, Path, threading.Event]] = []
        self.outcome: ModelExport | str = ModelExport(1)


def _box(body_id: str, x: float = 90.0, *, source: SourceRef | None = None) -> Body:
    corners = np.array([[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], np.float64)
    tris = [t for a, b, c, d in _QUADS for t in ((a, b, c), (a, c, d))]
    mesh = TriMesh(corners * (10.0, 20.0, 30.0), np.array(tris, dtype=np.int32))
    body = body_from_mesh(body_id, f"part {body_id}", mesh, source=source)
    return set_position(body, x, 90.0, 0.0)


@pytest.fixture
def screen(monkeypatch: pytest.MonkeyPatch) -> _Screen:
    seen = _Screen()

    def dialog(_parent: Any, _title: str, proposed: str, filters: str) -> tuple[str, str]:
        seen.dialogs.append((proposed, filters))
        return seen.answer

    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", staticmethod(dialog))
    monkeypatch.setattr(window_module, "warn", lambda _p, _t, text: seen.warned.append(text))
    monkeypatch.setattr(window_module, "inform", lambda _p, _t, text: seen.informed.append(text))

    def fake_export(
        bodies: list[Body],
        sources: dict[str, Path],
        path: Path,
        work_dir: Path,
        cancel: threading.Event,
    ) -> ModelExport | str:
        seen.exports.append((bodies, sources, path, work_dir, cancel))
        return seen.outcome

    monkeypatch.setattr(window_module, "_export_models_safely", fake_export)
    return seen


@pytest.fixture
def win(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, screen: _Screen
) -> window_module.MainWindow:
    monkeypatch.setattr(window_module, "Viewport", _FakeViewport)
    w = window_module.MainWindow(load_startup(tmp_path, with_models=False), "test GPU")
    qtbot.addWidget(w)
    _load(w, Project(plates=(Plate(bodies=(_box("a"),)),)))
    return w


def _load(w: window_module.MainWindow, project: Project) -> None:
    w.history = History(project)
    w._saved_project = project
    w.selected_id = None
    w._slices.clear()
    w.refresh_project()


def _wait(qtbot: QtBot, w: window_module.MainWindow) -> None:
    qtbot.waitUntil(lambda: w._job is None, timeout=10_000)


def _entries(w: window_module.MainWindow) -> list[bool]:
    return [a.isEnabled() for a in w.top_bar.output_actions]


def _cad(body_id: str, name: str = "cube.step") -> Body:
    return _box(body_id, source=SourceRef(name, 0))


# ------------------------------------------------------------------- the menu and button
def test_the_models_entry_is_index_3_and_between_air_print_and_send() -> None:
    assert MODELS_OUTPUT == 3
    assert OUTPUTS[3][0].startswith("Export models")
    assert OUTPUTS[2][0].startswith("Export air-print")
    assert OUTPUTS[4][0] == "Send to printer"


def test_with_parts_but_no_slice_only_the_models_entry_and_the_button_work(
    win: window_module.MainWindow,
) -> None:
    assert _entries(win) == [False, False, False, True, False]
    assert win.top_bar.output_button.isEnabled()


def test_with_nothing_on_the_plate_everything_is_off(win: window_module.MainWindow) -> None:
    _load(win, Project())
    assert _entries(win) == [False] * 5
    assert not win.top_bar.output_button.isEnabled()


@pytest.mark.parametrize(
    "change",
    [
        {"visible": False},
        {"role": Role.ANCHOR},
        {"role": Role.MODIFIER},
        {"role": Role.KEEPOUT},
        {"kind": BodyKind.SURFACE},
    ],
)
def test_parts_that_slicing_would_not_print_do_not_count(
    win: window_module.MainWindow, change: dict[str, Any]
) -> None:
    _load(win, Project(plates=(Plate(bodies=(dataclasses.replace(_box("a"), **change),)),)))
    assert not win.top_bar.output_actions[MODELS_OUTPUT].isEnabled()
    assert not win.top_bar.output_button.isEnabled()


def test_the_entry_follows_the_active_plate(win: window_module.MainWindow) -> None:
    _load(win, Project(plates=(Plate(bodies=(_box("a"),)), Plate())))
    assert win.top_bar.output_actions[MODELS_OUTPUT].isEnabled()
    win.activate_plate(1)
    assert not win.top_bar.output_actions[MODELS_OUTPUT].isEnabled()


def test_the_click_before_slicing_opens_the_menu_and_exports_nothing(
    win: window_module.MainWindow, screen: _Screen, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[bool] = []
    monkeypatch.setattr(win.top_bar.output_button, "showMenu", lambda: opened.append(True))
    exported: list[bool] = []
    monkeypatch.setattr(win, "export_gcode", lambda *_a, **_k: exported.append(True))
    win._output_clicked()
    assert opened == [True]
    assert exported == []
    assert screen.dialogs == []


def test_the_click_after_slicing_exports_gcode(
    win: window_module.MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    from anticline.slicing.planner import SliceResult
    from anticline.toolpath.ir import ToolpathBuilder
    from anticline.ui.window import PlateSlice

    win._slices.append(
        PlateSlice(win.project.plate.bodies, SliceResult(ToolpathBuilder().build(), 0, 0.0))
    )
    opened: list[bool] = []
    exported: list[bool] = []
    monkeypatch.setattr(win.top_bar.output_button, "showMenu", lambda: opened.append(True))
    monkeypatch.setattr(win, "export_gcode", lambda *_a, **_k: exported.append(True))
    win._output_clicked()
    assert exported == [True]
    assert opened == []


def test_the_models_entry_runs_export_models(
    qtbot: QtBot, win: window_module.MainWindow, screen: _Screen
) -> None:
    screen.answer = ("", "")  # the user cancels the dialog
    win.top_bar.output_actions[MODELS_OUTPUT].trigger()
    assert len(screen.dialogs) == 1


# ---------------------------------------------------------------------------- the dialog
def test_stl_only_is_offered_when_no_part_came_from_cad(
    win: window_module.MainWindow, screen: _Screen
) -> None:
    win.export_models()
    ((proposed, filters),) = screen.dialogs
    assert filters == STL_FILTER
    assert proposed == "plate.stl"


def test_step_is_offered_first_when_a_part_came_from_cad(
    win: window_module.MainWindow, screen: _Screen, tmp_path: Path
) -> None:
    win._sources["cube.step"] = tmp_path / "cube.step"
    _load(win, Project(plates=(Plate(bodies=(_box("m"), _cad("a"))),)))
    win.export_models()
    ((proposed, filters),) = screen.dialogs
    assert filters == f"{STEP_FILTER};;{STL_FILTER}"
    assert proposed == "plate.step"


def test_a_part_from_a_mesh_file_does_not_make_step_the_first_choice(
    win: window_module.MainWindow, screen: _Screen, tmp_path: Path
) -> None:
    win._sources["cube.stl"] = tmp_path / "cube.stl"
    _load(win, Project(plates=(Plate(bodies=(_box("a", source=SourceRef("cube.stl", 0)),)),)))
    win.export_models()
    assert screen.dialogs[0][1] == STL_FILTER


def test_the_proposed_name_follows_the_project_and_the_plate_number(
    win: window_module.MainWindow, screen: _Screen
) -> None:
    win._project_path = win._session_dir / "job.anticline"
    _load(win, Project(plates=(Plate(bodies=(_box("a"),)), Plate(bodies=(_box("b"),))), active=1))
    win.export_models()
    assert screen.dialogs[0][0] == "job-plate-2.stl"
    _load(win, Project(plates=(Plate(bodies=(_box("a"),)),)))
    win.export_models()
    assert screen.dialogs[1][0] == "job.stl"


def test_cancelling_the_dialog_does_nothing(win: window_module.MainWindow, screen: _Screen) -> None:
    screen.answer = ("", "")
    win.export_models()
    assert win._job is None
    assert screen.exports == []
    assert screen.informed == screen.warned == []


# --------------------------------------------------------------------------- the suffix
@pytest.mark.parametrize(
    ("typed", "chosen", "written"),
    [
        ("out", STL_FILTER, "out.stl"),
        ("out", STEP_FILTER, "out.step"),
        ("out.txt", STL_FILTER, "out.txt.stl"),
        ("out.stl", STEP_FILTER, "out.stl"),
        ("out.STEP", STL_FILTER, "out.STEP"),
        ("out.stp", STL_FILTER, "out.stp"),
        ("out.Stl", STL_FILTER, "out.Stl"),
        ("out", "", "out.step"),
    ],
)
def test_the_suffix_is_added_from_the_chosen_filter(
    qtbot: QtBot,
    win: window_module.MainWindow,
    screen: _Screen,
    tmp_path: Path,
    typed: str,
    chosen: str,
    written: str,
) -> None:
    screen.answer = (str(tmp_path / typed), chosen)
    win.export_models()
    _wait(qtbot, win)
    assert [e[2] for e in screen.exports] == [tmp_path / written]


# ----------------------------------------------------------------- what is handed to the job
def test_hidden_parts_anchors_modifiers_and_surfaces_are_left_out(
    qtbot: QtBot, win: window_module.MainWindow, screen: _Screen, tmp_path: Path
) -> None:
    bodies = (
        _box("part"),
        dataclasses.replace(_box("hidden"), visible=False),
        dataclasses.replace(_box("anchor"), role=Role.ANCHOR),
        dataclasses.replace(_box("modifier"), role=Role.MODIFIER),
        dataclasses.replace(_box("keepout"), role=Role.KEEPOUT),
        dataclasses.replace(_box("sheet"), kind=BodyKind.SURFACE),
        _box("second"),
    )
    _load(win, Project(plates=(Plate(bodies=bodies),)))
    screen.answer = (str(tmp_path / "out.stl"), STL_FILTER)
    win.export_models()
    _wait(qtbot, win)
    assert [b.id for b in screen.exports[0][0]] == ["part", "second"]


def test_only_the_active_plates_parts_are_exported(
    qtbot: QtBot, win: window_module.MainWindow, screen: _Screen, tmp_path: Path
) -> None:
    _load(win, Project(plates=(Plate(bodies=(_box("a"),)), Plate(bodies=(_box("b"),))), active=1))
    screen.answer = (str(tmp_path / "out.stl"), STL_FILTER)
    win.export_models()
    _wait(qtbot, win)
    assert [b.id for b in screen.exports[0][0]] == ["b"]


def test_the_sources_the_session_folder_and_the_cancel_event_are_passed(
    qtbot: QtBot, win: window_module.MainWindow, screen: _Screen, tmp_path: Path
) -> None:
    win._sources["cube.step"] = tmp_path / "cube.step"
    screen.answer = (str(tmp_path / "out.stl"), STL_FILTER)
    win.export_models()
    _wait(qtbot, win)
    _bodies, sources, _path, work_dir, cancel = screen.exports[0]
    assert sources == {"cube.step": tmp_path / "cube.step"}
    assert work_dir == win._session_dir
    assert isinstance(cancel, threading.Event)


def test_escape_stops_the_export_through_the_jobs_cancel_event(
    qtbot: QtBot, win: window_module.MainWindow, screen: _Screen, tmp_path: Path
) -> None:
    seen: list[threading.Event] = []
    release = threading.Event()

    def slow(
        bodies: list[Body],
        sources: dict[str, Path],
        path: Path,
        work_dir: Path,
        cancel: threading.Event,
    ) -> ModelExport | str:
        seen.append(cancel)
        release.wait(10)
        return "The export was stopped." if cancel.is_set() else ModelExport(1)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(window_module, "_export_models_safely", slow)
        screen.answer = (str(tmp_path / "out.step"), STEP_FILTER)
        win.export_models()
        qtbot.waitUntil(lambda: bool(seen), timeout=5000)
        win._escape()
        assert seen[0].is_set()
        release.set()
        _wait(qtbot, win)
    assert screen.warned == ["The export was stopped."]


def test_nothing_happens_while_a_job_runs(
    win: window_module.MainWindow, screen: _Screen, tmp_path: Path
) -> None:
    gate = threading.Event()
    assert win._start_job(lambda: gate.wait(10), lambda _r: None, "Working")
    try:
        screen.answer = (str(tmp_path / "out.stl"), STL_FILTER)
        win.export_models()
        assert screen.dialogs == []
        assert screen.exports == []
    finally:
        gate.set()


def test_a_plate_without_printable_parts_says_so_and_asks_nothing(
    win: window_module.MainWindow, screen: _Screen
) -> None:
    _load(win, Project())
    win.export_models()
    assert len(screen.warned) == 1
    assert "no parts" in screen.warned[0]
    assert screen.dialogs == []


# ------------------------------------------------------------------------- the messages
def test_the_message_says_what_was_saved_with_the_right_plural(
    qtbot: QtBot, win: window_module.MainWindow, screen: _Screen, tmp_path: Path
) -> None:
    screen.answer = (str(tmp_path / "out.stl"), STL_FILTER)
    screen.outcome = ModelExport(1)
    win.export_models()
    _wait(qtbot, win)
    assert screen.informed == ["Saved out.stl with 1 part."]
    screen.outcome = ModelExport(3)
    win.export_models()
    _wait(qtbot, win)
    assert screen.informed[1] == "Saved out.stl with 3 parts."
    assert screen.warned == []


def test_the_message_names_the_parts_left_out(
    qtbot: QtBot, win: window_module.MainWindow, screen: _Screen, tmp_path: Path
) -> None:
    screen.answer = (str(tmp_path / "out.step"), STEP_FILTER)
    screen.outcome = ModelExport(1, ("Lid", "Base\x1b[31m\u202e"))
    win.export_models()
    _wait(qtbot, win)
    (text,) = screen.informed
    assert "Lid" in text
    assert "Base" in text
    assert "\x1b" not in text
    assert "\u202e" not in text
    assert "STL" in text


def test_an_error_is_shown_as_a_warning_and_not_as_information(
    qtbot: QtBot, win: window_module.MainWindow, screen: _Screen, tmp_path: Path
) -> None:
    screen.answer = (str(tmp_path / "out.step"), STEP_FILTER)
    screen.outcome = "The STEP file could not be made: broken.step could not be read"
    win.export_models()
    _wait(qtbot, win)
    assert screen.warned == ["The STEP file could not be made: broken.step could not be read"]
    assert screen.informed == []


def test_a_real_stl_export_writes_the_file_with_the_placed_triangles(
    qtbot: QtBot, win: window_module.MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from anticline.io.model_export import export_models

    told: list[str] = []
    monkeypatch.setattr(
        window_module,
        "_export_models_safely",
        lambda bodies, sources, path, work_dir, cancel: export_models(
            bodies, sources, path, work_dir=work_dir, cancel=cancel
        ),
    )
    monkeypatch.setattr(window_module, "inform", lambda _p, _t, text: told.append(text))
    monkeypatch.setattr(
        QtWidgets.QFileDialog,
        "getSaveFileName",
        staticmethod(lambda *_a, **_k: (str(tmp_path / "real"), STL_FILTER)),
    )
    win.export_models()
    _wait(qtbot, win)
    data = (tmp_path / "real.stl").read_bytes()
    assert struct.unpack("<I", data[80:84])[0] == 12
    assert len(data) == 84 + 50 * 12
    assert told == ["Saved real.stl with 1 part."]
