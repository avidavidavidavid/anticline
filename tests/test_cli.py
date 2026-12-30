"""Tests for ``anticline slice`` (``anticline.cli``) and the ``__main__`` dispatcher.

Most tests replace the three slow steps (opening the project in the import worker,
slicing, G-code export) with fakes so the option handling, messages and exit codes can
be checked quickly. The ``slow`` tests at the end run the real chain end to end.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import subprocess
import sys
import types
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
import trimesh

from anticline import __main__ as entry
from anticline import cli
from anticline.cli import (
    EXIT_FAILED,
    EXIT_INTERRUPTED,
    EXIT_OK,
    EXIT_PIPE_CLOSED,
    EXIT_USAGE,
    CliError,
    apply_overrides,
    build_parser,
    clean_lines,
    split_override,
    typed_value,
)
from anticline.io.project_codec import OpenedProject, open_project_file, save_project_file
from anticline.io.project_file import SettingsDoc
from anticline.io.step_mesh import TriMesh
from anticline.machine.configfile import load_printers, machine_for
from anticline.model.body import Body, SourceRef, body_from_mesh
from anticline.model.placement import set_position
from anticline.model.project import Plate, Project
from anticline.pipeline import export_gcode_file, slice_and_check
from anticline.post.bambu import GcodeResult, PostError, PostSettings, format_duration
from anticline.settings.catalog import BUILTIN_CATALOG
from anticline.settings.library import load_preset_library
from anticline.settings.session import SettingsSession
from anticline.slicing.planner import SliceError, SliceSettings

ESC = "\x1b[31m"
BIDI = "‮"


@pytest.fixture(autouse=True)
def _private_user_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the per-user folder at an empty temp folder so no real settings leak in."""
    monkeypatch.setenv("ANTICLINE_HOME", str(tmp_path / "anticline-home"))


# ------------------------------------------------------------------ builders


def _cube(name: str = "cube", source: str = "cube.stl", body_id: str = "body-1") -> Body:
    """A 10 mm cube standing on the bed at (90, 90)."""
    box = trimesh.creation.box(extents=(10.0, 10.0, 10.0))
    mesh = TriMesh(
        vertices=np.asarray(box.vertices, dtype=np.float64),
        faces=np.asarray(box.faces, dtype=np.int32),
    )
    body = body_from_mesh(body_id, name, mesh, source=SourceRef(source, 0))
    return set_position(body, 90.0, 90.0, 0.0)


def _project(
    *,
    machine_id: str = "a1_mini",
    plate_type: str = "textured_pei",
    empty: bool = False,
    name: str = "cube",
) -> Project:
    bodies = () if empty else (_cube(name),)
    return Project(plates=(Plate(bodies=bodies, plate_type=plate_type),), machine_id=machine_id)


def _write_real_project(
    folder: Path, project: Project, settings: SettingsDoc | None = None
) -> Path:
    """Save ``project`` as an ``.anticline`` file with a real STL source."""
    folder.mkdir(parents=True, exist_ok=True)
    stl = folder / "cube.stl"
    trimesh.creation.box(extents=(10.0, 10.0, 10.0)).export(stl)
    path = folder / "plate.anticline"
    save_project_file(path, project, {"cube.stl": stl}, settings or SettingsDoc())
    return path


class Recorder:
    """What the fake slice and export steps were called with."""

    def __init__(self) -> None:
        self.slice_settings: list[SliceSettings] = []
        self.post_settings: list[PostSettings] = []
        self.plate_types: list[str] = []
        self.machines: list[str] = []
        self.outputs: list[Path] = []
        self.sliced_plates: list[int] = []
        """Index of each plate the fake slicer got, in order (found by identity)."""


Fakes = Callable[..., Recorder]


@pytest.fixture
def fakes(monkeypatch: pytest.MonkeyPatch) -> Fakes:
    """Install fake open / slice / export steps; returns the installer."""

    def install(
        project: Project | None = None,
        settings: SettingsDoc | None = None,
        skipped: tuple[str, ...] = (),
        skipped_by_plate: dict[int, tuple[str, ...]] | None = None,
        fail_plate: int | None = None,
        lost_balance: tuple[str, ...] = (),
        old_balance: tuple[str, ...] = (),
    ) -> Recorder:
        rec = Recorder()
        shown = project if project is not None else _project()
        opened = OpenedProject(
            project=shown,
            sources={},
            settings=settings or SettingsDoc(),
            warnings=(),
        )
        monkeypatch.setattr(cli, "open_project_file", lambda path, folder: opened)

        def fake_slice(plate: Plate, settings: SliceSettings, machine: Any) -> tuple[Any, Any]:
            rec.slice_settings.append(settings)
            rec.machines.append(machine.id)
            # A test that swaps in its own opener passes plates this project doesn't have.
            index = next((i for i, p in enumerate(shown.plates) if p is plate), 0)
            rec.sliced_plates.append(index)
            if index == fail_plate:
                raise SliceError("the layer field failed")
            return (
                SimpleNamespace(
                    toolpath=[0, 1, 2],
                    skipped_parts=(skipped_by_plate or {}).get(index, skipped),
                    lost_balance=lost_balance,
                    old_balance=old_balance,
                ),
                SimpleNamespace(total=0),
            )

        def fake_export(
            toolpath: Any, machine: Any, settings: PostSettings, plate_type: str, path: Path
        ) -> GcodeResult:
            rec.post_settings.append(settings)
            rec.plate_types.append(plate_type)
            rec.outputs.append(path)
            path.write_text("; fake\n", encoding="ascii")
            return GcodeResult("; fake\n", 5, 1000.0, 2400.0, 3.0, 125.0, 10.0)

        monkeypatch.setattr(cli, "slice_and_check", fake_slice)
        monkeypatch.setattr(cli, "export_gcode_file", fake_export)
        return rec

    return install


def _placeholder(tmp_path: Path) -> Path:
    """A project path for tests whose opener is faked."""
    path = tmp_path / "plate.anticline"
    path.write_bytes(b"placeholder")
    return path


def _run(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    out = io.StringIO()
    code = cli.main(argv, out=out)
    return code, out.getvalue(), capsys.readouterr().err


# ------------------------------------------------------------------ pure helpers


def test_parser_defaults_and_flags() -> None:
    ns = build_parser().parse_args(["p.anticline"])
    assert ns.project == Path("p.anticline")
    assert ns.output is None
    assert ns.machine is None
    assert ns.plate_type is None
    assert ns.overrides == []
    assert not ns.builtin_only
    assert not ns.json
    assert not ns.quiet


def test_parser_reads_every_option() -> None:
    ns = build_parser().parse_args(
        [
            "p.anticline",
            "-o",
            "out.gcode",
            "--machine",
            "p1s",
            "--plate-type",
            "smooth_pei",
            "--set",
            "a=1",
            "--set",
            "b=2",
            "--builtin-only",
            "--json",
            "-q",
        ]
    )
    assert ns.output == Path("out.gcode")
    assert ns.machine == "p1s"
    assert ns.plate_type == "smooth_pei"
    assert ns.overrides == ["a=1", "b=2"]
    assert ns.builtin_only
    assert ns.json
    assert ns.quiet


def test_parser_project_is_optional_for_list_settings() -> None:
    # The project is optional at parse time (``--list-settings`` needs none); a missing
    # project is reported by ``run_slice`` as a usage error (tested below).
    ns = build_parser().parse_args(["--list-settings"])
    assert ns.project is None
    assert ns.list_settings
    assert build_parser().parse_args(["-"]).project == Path("-")


def test_main_with_bad_options_exits_2_through_argparse(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as info:
        cli.main(["--no-such-option"], out=io.StringIO())
    assert info.value.code == 2
    assert capsys.readouterr().err


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("layer_height_mm=0.16", ("layer_height_mm", "0.16")),
        ("  key = value  ", ("key", "value")),
        ("a=b=c", ("a", "b=c")),
        ("empty=", ("empty", "")),
    ],
)
def test_split_override(text: str, expected: tuple[str, str]) -> None:
    assert split_override(text) == expected


@pytest.mark.parametrize("text", ["novalue", "=1", "  =1", ""])
def test_split_override_rejects_bad_text(text: str) -> None:
    with pytest.raises(CliError) as info:
        split_override(text)
    assert info.value.code == EXIT_USAGE


@pytest.mark.parametrize("raw", ["true", "yes", "on", "1", "TRUE", "Yes", "On"])
def test_typed_value_true_spellings(raw: str) -> None:
    assert typed_value(BUILTIN_CATALOG["wipe"], raw) is True


@pytest.mark.parametrize("raw", ["false", "no", "off", "0", "FALSE", "No", "OFF"])
def test_typed_value_false_spellings(raw: str) -> None:
    assert typed_value(BUILTIN_CATALOG["wipe"], raw) is False


@pytest.mark.parametrize("raw", ["maybe", "2", "", "tru", "truee"])
def test_typed_value_bad_bool(raw: str) -> None:
    with pytest.raises(CliError) as info:
        typed_value(BUILTIN_CATALOG["wipe"], raw)
    assert info.value.code == EXIT_USAGE


def test_typed_value_numbers_and_text() -> None:
    assert typed_value(BUILTIN_CATALOG["wall_loops"], "3") == 3
    assert isinstance(typed_value(BUILTIN_CATALOG["wall_loops"], "3"), int)
    assert typed_value(BUILTIN_CATALOG["layer_height_mm"], "0.16") == pytest.approx(0.16, abs=1e-12)
    assert typed_value(BUILTIN_CATALOG["layer_height_mm"], "1") == 1.0
    assert typed_value(BUILTIN_CATALOG["sparse_infill_pattern"], "gyroid") == "gyroid"


@pytest.mark.parametrize(
    ("key", "raw"),
    [
        ("layer_height_mm", "thin"),
        ("layer_height_mm", ""),
        ("wall_loops", "2.5"),
        ("wall_loops", "many"),
    ],
)
def test_typed_value_not_a_number(key: str, raw: str) -> None:
    with pytest.raises(CliError) as info:
        typed_value(BUILTIN_CATALOG[key], raw)
    assert info.value.code == EXIT_USAGE


def _session() -> SettingsSession:
    return SettingsSession(BUILTIN_CATALOG, load_preset_library(BUILTIN_CATALOG, None))


def test_apply_overrides_sets_values_in_order() -> None:
    session = _session()
    apply_overrides(session, ["wall_loops=4", "layer_height_mm=0.16", "wall_loops=5", "wipe=off"])
    assert session.value("wall_loops") == 5
    assert session.value("layer_height_mm") == pytest.approx(0.16, abs=1e-12)
    assert session.value("wipe") is False


def test_apply_overrides_unknown_key_suggests_a_close_one() -> None:
    session = _session()
    with pytest.raises(CliError) as info:
        apply_overrides(session, ["layer_height=0.16"])
    assert info.value.code == EXIT_USAGE
    assert "did you mean" in str(info.value)
    assert "layer_height_mm" in str(info.value)


def test_apply_overrides_unknown_key_without_a_match_has_no_hint() -> None:
    session = _session()
    with pytest.raises(CliError) as info:
        apply_overrides(session, ["zzzzzzzzzzzzzzzz=1"])
    assert info.value.code == EXIT_USAGE
    assert "did you mean" not in str(info.value)


@pytest.mark.parametrize(
    "text",
    [
        "layer_height_mm=5",  # above the maximum
        "layer_height_mm=0",  # below the minimum
        "layer_height_mm=-0.2",
        "layer_height_mm=nan",
        "layer_height_mm=inf",
        "layer_height_mm=abc",
        "wall_loops=-1",
        "wipe=maybe",
        "sparse_infill_pattern=spiral",
        "no-equals-sign",
    ],
)
def test_apply_overrides_rejects_bad_values_as_usage_errors(text: str) -> None:
    session = _session()
    with pytest.raises(CliError) as info:
        apply_overrides(session, [text])
    assert info.value.code == EXIT_USAGE


def test_apply_overrides_stops_at_the_first_error() -> None:
    session = _session()
    with pytest.raises(CliError):
        apply_overrides(session, ["wall_loops=5", "bogus=1", "wall_loops=6"])
    assert session.value("wall_loops") == 5


def test_apply_overrides_message_is_cleaned() -> None:
    session = _session()
    with pytest.raises(CliError) as info:
        apply_overrides(session, [f"{ESC}k{BIDI}ey=1"])
    assert "\x1b" not in str(info.value)
    assert BIDI not in str(info.value)


def test_clean_lines_keeps_line_breaks_and_drops_controls() -> None:
    cleaned = clean_lines(f"first {ESC}line{BIDI}\n\nsecond\r\nthird\ttab")
    assert "\x1b" not in cleaned
    assert BIDI not in cleaned
    assert "\t" not in cleaned
    assert "\r" not in cleaned
    lines = cleaned.split("\n")
    assert len(lines) == 3  # blank line dropped
    assert lines[0].startswith("first ")
    assert [ln.strip() for ln in lines[1:]] == ["second", "thirdtab"]
    assert all(ln.startswith("  ") for ln in lines[1:])  # indented under the first


def test_clean_lines_empty_and_limit() -> None:
    assert clean_lines("") == ""
    assert clean_lines("\n \n") == ""
    assert len(clean_lines("x" * 5000)) <= cli.MESSAGE_CHARS
    assert len(clean_lines("a\nb\nc\nd", limit=5)) <= 5


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (0, "0 s"),
        (0.4, "0 s"),
        (40, "40 s"),
        (59, "59 s"),
        (60, "1 min 0 s"),
        (725, "12 min 5 s"),
        (3599, "59 min 59 s"),
        (3600, "1 h 0 min"),
        (4980, "1 h 23 min"),
        (-1, "0 s"),
        (-1e9, "0 s"),
        (float("nan"), "unknown"),
        (float("inf"), "unknown"),
        (float("-inf"), "unknown"),
    ],
)
def test_format_duration(seconds: float, expected: str) -> None:
    assert format_duration(seconds) == expected


def test_exit_codes() -> None:
    assert (EXIT_OK, EXIT_FAILED, EXIT_USAGE, EXIT_INTERRUPTED) == (0, 1, 2, 130)
    assert CliError("x").code == EXIT_FAILED
    assert CliError("x", EXIT_USAGE).code == EXIT_USAGE


# ------------------------------------------------------------------ errors that need no slicing


def test_missing_project_is_exit_1(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = _run([str(tmp_path / "nope.anticline"), "--builtin-only"], capsys)
    assert code == EXIT_FAILED
    assert out == ""
    assert "anticline slice: error:" in err
    assert not (tmp_path / "nope.gcode").exists()


def test_a_file_that_is_not_a_project_is_exit_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad = tmp_path / "bad.anticline"
    bad.write_text("this is not a zip file", encoding="utf-8")
    code, _out, err = _run([str(bad), "--builtin-only"], capsys)
    assert code == EXIT_FAILED
    assert "anticline slice: error:" in err
    assert "Traceback" not in err
    assert not (tmp_path / "bad.gcode").exists()


def test_output_over_the_project_is_refused_and_leaves_it_alone(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = tmp_path / "plate.anticline"
    project.write_bytes(b"precious bytes")
    code, _out, err = _run([str(project), "-o", str(project), "--builtin-only"], capsys)
    assert code == EXIT_USAGE
    assert "overwrite" in err
    assert project.read_bytes() == b"precious bytes"


def test_output_over_the_project_through_another_spelling(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = tmp_path / "plate.anticline"
    project.write_bytes(b"precious bytes")
    sneaky = tmp_path / "sub" / ".." / "plate.anticline"
    (tmp_path / "sub").mkdir()
    code, _out, _err = _run([str(project), "-o", str(sneaky), "--builtin-only"], capsys)
    assert code == EXIT_USAGE
    assert project.read_bytes() == b"precious bytes"


def test_keyboard_interrupt_is_exit_130(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def interrupted(args: argparse.Namespace, out: Any, err: Any, *rest: Any) -> int:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "run_slice", interrupted)
    code, out, err = _run([str(tmp_path / "p.anticline")], capsys)
    assert code == EXIT_INTERRUPTED
    assert out == ""
    assert "Traceback" not in err


def test_unexpected_error_is_one_clean_line_and_exit_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(args: argparse.Namespace, out: Any, err: Any, *rest: Any) -> int:
        raise RuntimeError(f"boom{ESC}")

    monkeypatch.setattr(cli, "run_slice", broken)
    code, out, err = _run([str(tmp_path / "p.anticline")], capsys)
    assert code == EXIT_FAILED
    assert out == ""
    assert "\x1b" not in err
    assert "Traceback" not in err
    lines = [ln for ln in err.splitlines() if ln.strip()]
    assert len(lines) == 1
    assert lines[0].startswith("anticline slice: error: unexpected failure: RuntimeError: boom")


def test_unexpected_error_from_the_slicer_is_clean(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fakes: Fakes,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fakes()

    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError(f"boom{ESC}\nsecond line")

    monkeypatch.setattr(cli, "slice_and_check", boom)
    code, out, err = _run([str(_placeholder(tmp_path)), "--builtin-only"], capsys)
    assert code == EXIT_FAILED
    assert out == ""
    assert "\x1b" not in err
    assert "Traceback" not in err
    assert "unexpected failure: RuntimeError: boom" in err
    assert not (tmp_path / "plate.gcode").exists()


def test_pipeline_level_failure_is_clean_too(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fakes: Fakes,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fakes()
    import anticline.pipeline as pipeline_module

    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError(f"boom{ESC}")

    monkeypatch.setattr(pipeline_module, "slice_and_check", boom)
    monkeypatch.setattr(cli, "slice_and_check", boom)
    code, _out, err = _run([str(_placeholder(tmp_path)), "--builtin-only"], capsys)
    assert code == EXIT_FAILED
    assert "\x1b" not in err


# ------------------------------------------------------------------ option handling (fake steps)


def test_default_output_is_the_project_name_with_gcode(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes()
    code, out, _err = _run([str(_placeholder(tmp_path)), "--builtin-only"], capsys)
    assert code == EXIT_OK
    assert rec.outputs == [tmp_path / "plate.gcode"]
    assert (tmp_path / "plate.gcode").is_file()
    assert "plate.gcode" in out


def test_explicit_output_path_is_used(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes()
    target = tmp_path / "elsewhere.gcode"
    code, _out, _err = _run(
        [str(_placeholder(tmp_path)), "-o", str(target), "--builtin-only"], capsys
    )
    assert code == EXIT_OK
    assert rec.outputs == [target]
    assert not (tmp_path / "plate.gcode").exists()


def test_text_summary_and_quiet(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    fakes()
    code, out, _err = _run([str(_placeholder(tmp_path)), "--builtin-only"], capsys)
    assert code == EXIT_OK
    assert "5 layers" in out
    assert "2 min 5 s" in out  # 125 s
    quiet_code, quiet_out, quiet_err = _run(
        [str(_placeholder(tmp_path)), "--builtin-only", "-q"], capsys
    )
    assert quiet_code == EXIT_OK
    assert quiet_out == ""
    assert quiet_err == ""


def test_unknown_machine_option_is_usage_error_listing_the_choices(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes()
    code, out, err = _run(
        [str(_placeholder(tmp_path)), "--machine", "nope", "--builtin-only"], capsys
    )
    assert code == EXIT_USAGE
    assert out == ""
    assert "nope" in err
    assert "a1_mini" in err  # the available ids
    assert rec.outputs == []
    assert not (tmp_path / "plate.gcode").exists()


def test_machine_option_overrides_the_saved_printer(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes(_project(machine_id="ghost"))
    code, _out, _err = _run(
        [str(_placeholder(tmp_path)), "--machine", "a1_mini", "--builtin-only"], capsys
    )
    assert code == EXIT_OK
    assert rec.machines == ["bambu_a1_mini"]


def test_unknown_saved_machine_without_the_option_is_exit_1(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes(_project(machine_id="ghost"))
    code, _out, err = _run([str(_placeholder(tmp_path)), "--builtin-only"], capsys)
    assert code == EXIT_FAILED
    assert "ghost" in err
    assert "--machine" in err
    assert rec.outputs == []


def test_unknown_plate_type_option_is_usage_error(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes()
    code, _out, err = _run(
        [str(_placeholder(tmp_path)), "--plate-type", "gold_sheet", "--builtin-only"], capsys
    )
    assert code == EXIT_USAGE
    assert "gold_sheet" in err
    assert "textured_pei" in err  # what is available
    assert rec.outputs == []


def test_plate_type_option_is_passed_to_the_export(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes()
    code, _out, _err = _run(
        [str(_placeholder(tmp_path)), "--plate-type", "smooth_pei", "--builtin-only"], capsys
    )
    assert code == EXIT_OK
    assert rec.plate_types == ["smooth_pei"]


def test_saved_plate_the_machine_lacks_warns_and_uses_the_first(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes(_project(plate_type="gold_sheet"))
    code, _out, err = _run([str(_placeholder(tmp_path)), "--builtin-only"], capsys)
    assert code == EXIT_OK
    assert rec.plate_types == ["textured_pei"]
    assert "warning:" in err
    assert "gold_sheet" in err


def test_the_warning_is_hidden_by_quiet_but_kept_in_json(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    fakes(_project(plate_type="gold_sheet"))
    code, out, err = _run([str(_placeholder(tmp_path)), "--builtin-only", "-q", "--json"], capsys)
    assert code == EXIT_OK
    assert err == ""
    summary = json.loads(out)
    assert summary["plate_type"] == "textured_pei"
    assert any("gold_sheet" in w for w in summary["warnings"])


def test_skipped_parts_warn_on_stderr_and_exit_ok(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    """Left-out parts give a stderr warning, and the exit code stays 0."""
    fakes(skipped=("Lid",))
    code, _out, err = _run([str(_placeholder(tmp_path)), "--builtin-only"], capsys)
    assert code == EXIT_OK
    assert "warning:" in err
    assert "Lid" in err


def test_skipped_parts_in_json_and_warnings(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    """--json lists skipped_parts and repeats the message in warnings; -q hides stderr."""
    fakes(skipped=("Lid", "Base"))
    code, out, err = _run([str(_placeholder(tmp_path)), "--builtin-only", "--json", "-q"], capsys)
    assert code == EXIT_OK
    assert err == ""
    summary = json.loads(out)
    assert summary["skipped_parts"] == ["Lid", "Base"]
    assert any("Lid" in w for w in summary["warnings"])


def test_skipped_part_name_control_characters_never_reach_the_console(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    """Escape sequences in a part name are removed from the stderr line."""
    fakes(skipped=(f"Lid{ESC}{BIDI}x",))
    _code, _out, err = _run([str(_placeholder(tmp_path)), "--builtin-only"], capsys)
    assert "\x1b" not in err
    assert BIDI not in err
    assert "Lid" in err


def test_a_part_balanced_with_other_settings_warns_on_stderr_and_exits_ok(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    """ADR-0030: an out-of-date balance is said out loud; it never stops the slice."""
    fakes(old_balance=("Drum",))
    code, _out, err = _run([str(_placeholder(tmp_path)), "--builtin-only"], capsys)
    assert code == EXIT_OK
    assert "warning:" in err
    assert "balance it again" in err
    assert "Drum" in err


def test_a_tilted_balanced_part_warns_and_is_in_the_json_warnings(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    fakes(lost_balance=("Drum",), old_balance=("Gear",))
    code, out, err = _run([str(_placeholder(tmp_path)), "--builtin-only", "--json", "-q"], capsys)
    assert code == EXIT_OK
    assert err == ""
    warnings = json.loads(out)["warnings"]
    assert any("Drum" in w and "not balanced any more" in w for w in warnings)
    assert any("Gear" in w for w in warnings)


def test_balanced_part_names_never_bring_control_characters_to_the_console(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    fakes(old_balance=(f"Drum{ESC}{BIDI}x",))
    _code, _out, err = _run([str(_placeholder(tmp_path)), "--builtin-only"], capsys)
    assert "\x1b" not in err
    assert BIDI not in err
    assert "Drum" in err


def test_no_balance_problem_means_no_balance_warning(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    fakes()
    _code, _out, err = _run([str(_placeholder(tmp_path)), "--builtin-only"], capsys)
    assert "balance" not in err


def test_nothing_skipped_means_empty_list_and_no_warning(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    """With every part on the bed the list is empty and stderr is quiet."""
    fakes()
    _code, out, err = _run([str(_placeholder(tmp_path)), "--builtin-only", "--json"], capsys)
    assert json.loads(out)["skipped_parts"] == []
    assert "not fully on the bed" not in err


def test_empty_plate_is_exit_1(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes(_project(empty=True))
    code, _out, err = _run([str(_placeholder(tmp_path)), "--builtin-only"], capsys)
    assert code == EXIT_FAILED
    assert "nothing on its plate" in err
    assert rec.outputs == []
    assert not (tmp_path / "plate.gcode").exists()


def test_set_overrides_reach_the_slicer_after_the_project_edits(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes(settings=SettingsDoc(edits={"process": {"wall_loops": 3, "layer_height_mm": 0.12}}))
    code, _out, _err = _run(
        [
            str(_placeholder(tmp_path)),
            "--builtin-only",
            "--set",
            "layer_height_mm=0.16",
            "--set",
            "wall_loops=5",
        ],
        capsys,
    )
    assert code == EXIT_OK
    (used,) = rec.slice_settings
    assert used.layer_height_mm == pytest.approx(0.16, abs=1e-9)  # override beats the project
    assert used.wall_loops == 5


def test_project_edits_apply_without_overrides(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes(settings=SettingsDoc(edits={"process": {"wall_loops": 3}}))
    _run([str(_placeholder(tmp_path)), "--builtin-only"], capsys)
    assert rec.slice_settings[0].wall_loops == 3


@pytest.mark.parametrize(
    "override",
    [
        "layer_height=0.16",  # unknown key
        "layer_height_mm=abc",  # not a number
        "layer_height_mm=9",  # out of range
        "wipe=maybe",  # bad bool
        "wall_loops=2.5",  # not a whole number
        "missing-equals",
    ],
)
def test_bad_set_is_exit_2_and_nothing_is_written(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str], override: str
) -> None:
    rec = fakes()
    code, out, err = _run(
        [str(_placeholder(tmp_path)), "--builtin-only", "--set", override], capsys
    )
    assert code == EXIT_USAGE
    assert out == ""
    assert "anticline slice: error:" in err
    assert rec.outputs == []
    assert not (tmp_path / "plate.gcode").exists()


def test_unknown_key_message_has_a_did_you_mean_hint(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    fakes()
    _code, _out, err = _run(
        [str(_placeholder(tmp_path)), "--builtin-only", "--set", "layer_height=0.16"], capsys
    )
    assert "did you mean" in err
    assert "layer_height_mm" in err


@pytest.mark.parametrize(
    ("spelling", "expected"),
    [(w, True) for w in ("true", "yes", "on", "1")]
    + [(w, False) for w in ("false", "no", "off", "0")],
)
def test_bool_spellings_through_the_cli(
    tmp_path: Path,
    fakes: Fakes,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    spelling: str,
    expected: bool,
) -> None:
    fakes()
    seen: list[object] = []
    original = SettingsSession.set_value

    def spy(self: SettingsSession, key: str, raw: object) -> object:
        if key == "wipe":
            seen.append(raw)
        return original(self, key, raw)

    monkeypatch.setattr(SettingsSession, "set_value", spy)
    code, _out, _err = _run(
        [str(_placeholder(tmp_path)), "--builtin-only", "--set", f"wipe={spelling}"], capsys
    )
    assert code == EXIT_OK
    assert seen == [expected]


def test_json_output_is_one_object_with_the_documented_keys(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    fakes()
    code, out, err = _run([str(_placeholder(tmp_path)), "--builtin-only", "--json"], capsys)
    assert code == EXIT_OK
    assert err == ""
    assert out.count("\n") == 1
    summary = json.loads(out)
    assert set(summary) == {
        "project",
        "plate",
        "output",
        "printer",
        "plate_type",
        "layers",
        "moves",
        "unsafe_moves",
        "estimated_time_s",
        "filament_g",
        "filament_mm",
        "filament_mm3",
        "max_z_mm",
        "skipped_parts",
        "slice_s",
        "total_s",
        "warnings",
    }
    assert summary["plate"] == 1
    assert summary["layers"] == 5
    assert summary["moves"] == 3
    assert summary["printer"] == "bambu_a1_mini"
    assert summary["warnings"] == []


def test_json_refuses_nan_instead_of_printing_it(
    tmp_path: Path,
    fakes: Fakes,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rec = fakes()

    def nan_export(
        toolpath: Any, machine: Any, settings: PostSettings, plate_type: str, path: Path
    ) -> GcodeResult:
        rec.outputs.append(path)
        return GcodeResult("", 1, 1.0, 1.0, float("nan"), float("inf"), 1.0)

    monkeypatch.setattr(cli, "export_gcode_file", nan_export)
    code, out, err = _run([str(_placeholder(tmp_path)), "--builtin-only", "--json"], capsys)
    assert "NaN" not in out
    assert "Infinity" not in out
    assert code == EXIT_FAILED  # strict JSON: allow_nan=False raises, reported as a failure
    assert "anticline slice: error:" in err


def test_text_summary_survives_a_nan_time(
    tmp_path: Path,
    fakes: Fakes,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fakes()

    def nan_export(
        toolpath: Any, machine: Any, settings: PostSettings, plate_type: str, path: Path
    ) -> GcodeResult:
        return GcodeResult("", 1, 1.0, 1.0, 1.0, float("nan"), 1.0)

    monkeypatch.setattr(cli, "export_gcode_file", nan_export)
    code, out, _err = _run([str(_placeholder(tmp_path)), "--builtin-only"], capsys)
    assert code == EXIT_OK
    assert "unknown" in out


def test_messages_that_quote_file_content_are_terminal_safe(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    nasty = f"{ESC}Evil{BIDI}Name"
    settings = SettingsDoc(
        presets={"process": nasty},
        edits={"process": {nasty: 1, "wall_loops": -4}},
    )
    fakes(_project(plate_type=nasty, name=nasty), settings)
    for extra in ([], ["--json"]):
        code, out, err = _run([str(_placeholder(tmp_path)), "--builtin-only", *extra], capsys)
        assert code == EXIT_OK
        for stream in (out, err):
            assert "\x1b" not in stream
            assert BIDI not in stream
        assert "Evil" in err or "Evil" in out  # the text is shown, just cleaned
        assert "not installed" in err or "not installed" in out


def test_error_messages_about_file_content_are_terminal_safe(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    fakes(_project(machine_id=f"{ESC}ghost{BIDI}"))
    code, out, err = _run([str(_placeholder(tmp_path)), "--builtin-only"], capsys)
    assert code == EXIT_FAILED
    for stream in (out, err):
        assert "\x1b" not in stream
        assert BIDI not in stream
    assert "ghost" in err


# ------------------------------------------------------------------ several plates (ADR-0027)


def _plates(
    *types: str, empty: tuple[int, ...] = (), active: int = 0, names: dict[int, str] | None = None
) -> Project:
    """A project with one plate per plate type; plates in ``empty`` have no parts."""
    plates = tuple(
        Plate(
            bodies=()
            if i in empty
            else (_cube((names or {}).get(i, f"part{i + 1}"), "cube.stl", f"body-{i + 1}"),),
            plate_type=plate_type,
        )
        for i, plate_type in enumerate(types)
    )
    return Project(plates=plates, active=active)


def _three(**kw: Any) -> Project:
    return _plates("textured_pei", "textured_pei", "textured_pei", **kw)


def _names(rec: Recorder) -> list[str]:
    return [p.name for p in rec.outputs]


def test_parser_reads_plate_and_all_plates() -> None:
    parser = build_parser()
    assert parser.parse_args(["p.anticline"]).plate is None
    assert not parser.parse_args(["p.anticline"]).all_plates
    assert parser.parse_args(["p.anticline", "--plate", "2"]).plate == 2
    assert parser.parse_args(["p.anticline", "--all-plates"]).all_plates


def test_plate_and_all_plates_together_are_refused_by_argparse(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as info:
        cli.main(["p.anticline", "--plate", "1", "--all-plates"], out=io.StringIO())
    assert info.value.code == 2
    assert "not allowed with" in capsys.readouterr().err


def test_plate_option_slices_that_plate_counted_from_1(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    project = _three(active=0)
    rec = fakes(project)
    code, _out, err = _run([str(_placeholder(tmp_path)), "--builtin-only", "--plate", "2"], capsys)
    assert code == EXIT_OK
    assert rec.sliced_plates == [1]
    assert _names(rec) == ["plate-plate-2.gcode"]
    assert "plates; slicing" not in err  # the user chose, so there is nothing to point out


@pytest.mark.parametrize("number", ["0", "4", "-1", "99"])
def test_no_such_plate_is_a_usage_error(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str], number: str
) -> None:
    rec = fakes(_three())
    argv = [str(_placeholder(tmp_path)), "--builtin-only", f"--plate={number}"]
    code, out, err = _run(argv, capsys)
    assert code == EXIT_USAGE
    assert out == ""
    assert number.lstrip("-") in err
    assert "3 plates" in err
    assert rec.outputs == []
    assert rec.sliced_plates == []


def test_no_such_plate_in_a_one_plate_project(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes()
    code, _out, err = _run([str(_placeholder(tmp_path)), "--builtin-only", "--plate", "2"], capsys)
    assert code == EXIT_USAGE
    assert "1 plate" in err
    assert rec.outputs == []


def test_plate_1_of_a_one_plate_project_is_fine(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes()
    code, _out, _err = _run([str(_placeholder(tmp_path)), "--builtin-only", "--plate", "1"], capsys)
    assert code == EXIT_OK
    assert _names(rec) == ["plate.gcode"]


def test_an_empty_plate_is_exit_1_and_names_the_plate(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes(_three(empty=(1,)))
    code, _out, err = _run([str(_placeholder(tmp_path)), "--builtin-only", "--plate", "2"], capsys)
    assert code == EXIT_FAILED
    assert "plate 2" in err
    assert "nothing" in err
    assert rec.outputs == []


def test_an_empty_active_plate_is_exit_1_and_names_the_plate(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes(_three(empty=(2,), active=2))
    code, _out, err = _run([str(_placeholder(tmp_path)), "--builtin-only"], capsys)
    assert code == EXIT_FAILED
    assert "plate 3" in err
    assert rec.outputs == []


def test_all_plates_empty_is_exit_1(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes(_three(empty=(0, 1, 2)))
    code, _out, err = _run([str(_placeholder(tmp_path)), "--builtin-only", "--all-plates"], capsys)
    assert code == EXIT_FAILED
    assert "nothing" in err
    assert rec.outputs == []
    assert list(tmp_path.glob("*.gcode")) == []


def test_all_plates_with_stdout_is_a_usage_error(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes(_three())
    argv = [str(_placeholder(tmp_path)), "--builtin-only", "--all-plates", "-o", "-"]
    code, out, err = _run(argv, capsys)
    assert code == EXIT_USAGE
    assert out == ""
    assert "--all-plates" in err
    assert rec.sliced_plates == []


@pytest.mark.parametrize("options", [[], ["--all-plates"]])
def test_an_output_without_a_file_name_is_a_usage_error(
    options: list[str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = [str(_placeholder(tmp_path)), "--builtin-only", *options, "-o", "."]
    code, _out, err = _run(argv, capsys)
    assert code == EXIT_USAGE
    assert "file name" in err


def test_without_options_the_active_plate_is_sliced_with_a_warning(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes(_three(active=1))
    code, _out, err = _run([str(_placeholder(tmp_path)), "--builtin-only"], capsys)
    assert code == EXIT_OK
    assert rec.sliced_plates == [1]
    assert "warning:" in err
    assert "3 plates" in err
    assert "plate 2" in err
    assert "--all-plates" in err


def test_the_several_plates_warning_is_in_json_and_hidden_by_quiet(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    fakes(_three(active=1))
    code, out, err = _run([str(_placeholder(tmp_path)), "--builtin-only", "--json", "-q"], capsys)
    assert code == EXIT_OK
    assert err == ""
    summary = json.loads(out)
    assert summary["plate"] == 2
    assert any("3 plates" in w for w in summary["warnings"])


def test_one_plate_gives_no_plates_warning(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    fakes()
    code, _out, err = _run([str(_placeholder(tmp_path)), "--builtin-only"], capsys)
    assert code == EXIT_OK
    assert "plates" not in err
    assert "warning" not in err


def test_all_plates_slices_every_filled_plate_in_order(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes(_three(empty=(1,)))
    code, out, err = _run([str(_placeholder(tmp_path)), "--builtin-only", "--all-plates"], capsys)
    assert code == EXIT_OK
    assert rec.sliced_plates == [0, 2]
    assert "plates; slicing" not in err
    assert "plate-plate-1.gcode" in out
    assert "plate-plate-3.gcode" in out


def test_one_plate_project_writes_the_plain_name(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes()
    _run([str(_placeholder(tmp_path)), "--builtin-only"], capsys)
    assert rec.outputs == [tmp_path / "plate.gcode"]


def test_several_plates_default_to_numbered_names_next_to_the_project(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes(_three(active=1))
    _run([str(_placeholder(tmp_path)), "--builtin-only"], capsys)
    assert rec.outputs == [tmp_path / "plate-plate-2.gcode"]


def test_an_explicit_output_with_one_chosen_plate_is_used_as_it_is(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes(_three())
    target = tmp_path / "mine.gcode"
    for extra in (["--plate", "3"], []):
        _run([str(_placeholder(tmp_path)), "--builtin-only", "-o", str(target), *extra], capsys)
    assert rec.outputs == [target, target]


def test_all_plates_with_output_numbers_the_files_and_keeps_numbers_of_empty_ones(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes(_three(empty=(1,)))
    target = tmp_path / "x.gcode"
    code, _out, _err = _run(
        [str(_placeholder(tmp_path)), "--builtin-only", "--all-plates", "-o", str(target)], capsys
    )
    assert code == EXIT_OK
    assert rec.outputs == [tmp_path / "x-plate-1.gcode", tmp_path / "x-plate-3.gcode"]
    assert not (tmp_path / "x-plate-2.gcode").exists()
    assert not target.exists()


def test_all_plates_of_a_one_plate_project_writes_a_file_without_a_number(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    """Spec ambiguity: ``plate_gcode_path`` keeps the plain name for one plate."""
    rec = fakes()
    code, _out, _err = _run([str(_placeholder(tmp_path)), "--builtin-only", "--all-plates"], capsys)
    assert code == EXIT_OK
    assert rec.outputs == [tmp_path / "plate.gcode"]


def test_the_project_is_not_overwritten_by_a_numbered_name(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes(_three())
    project = tmp_path / "job-plate-2.anticline"
    project.write_bytes(b"precious bytes")
    code, _out, err = _run(
        [str(project), "--builtin-only", "--all-plates", "-o", str(tmp_path / "job.anticline")],
        capsys,
    )
    assert code == EXIT_USAGE
    assert "overwrite" in err
    assert project.read_bytes() == b"precious bytes"
    assert project not in rec.outputs


def test_the_project_is_not_overwritten_by_a_chosen_plate_name(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes(_three())
    project = tmp_path / "job-plate-2.anticline"
    project.write_bytes(b"precious bytes")
    code, _out, _err = _run(
        [str(project), "--builtin-only", "--plate", "2", "-o", str(project)], capsys
    )
    assert code == EXIT_USAGE
    assert project.read_bytes() == b"precious bytes"
    assert rec.outputs == []


def test_each_plate_is_exported_with_its_own_plate_type(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes(_plates("textured_pei", "smooth_pei", "textured_pei"))
    _run([str(_placeholder(tmp_path)), "--builtin-only", "--all-plates"], capsys)
    assert rec.plate_types == ["textured_pei", "smooth_pei", "textured_pei"]


def test_the_plate_type_option_applies_to_every_plate(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes(_plates("textured_pei", "smooth_pei"))
    argv = [str(_placeholder(tmp_path)), "--builtin-only", "--all-plates", "--plate-type"]
    _run([*argv, "smooth_pei"], capsys)
    assert rec.plate_types == ["smooth_pei", "smooth_pei"]


def test_a_fallback_plate_type_warns_once_for_all_plates_with_it(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes(_plates("gold_sheet", "gold_sheet", "textured_pei"))
    code, out, err = _run(
        [str(_placeholder(tmp_path)), "--builtin-only", "--all-plates", "--json"], capsys
    )
    assert code == EXIT_OK
    assert rec.plate_types == ["textured_pei"] * 3
    assert err.count("gold_sheet") == 1
    assert sum("gold_sheet" in w for w in json.loads(out)["warnings"]) == 1


def test_each_distinct_fallback_plate_type_gets_its_own_warning(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    fakes(_plates("gold_sheet", "silver_sheet"))
    code, _out, err = _run([str(_placeholder(tmp_path)), "--builtin-only", "--all-plates"], capsys)
    assert code == EXIT_OK
    assert err.count("gold_sheet") == 1
    assert err.count("silver_sheet") == 1


def test_a_plate_that_is_not_sliced_gives_no_fallback_warning(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    fakes(_plates("textured_pei", "gold_sheet"), skipped=())
    code, _out, err = _run([str(_placeholder(tmp_path)), "--builtin-only", "--plate", "1"], capsys)
    assert code == EXIT_OK
    assert "gold_sheet" not in err


def test_json_for_all_plates_is_one_line_with_a_plates_list(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    fakes(_three(empty=(1,)))
    code, out, err = _run(
        [str(_placeholder(tmp_path)), "--builtin-only", "--all-plates", "--json"], capsys
    )
    assert code == EXIT_OK
    assert out.count("\n") == 1
    summary = json.loads(out)
    assert summary["project"] == "plate.anticline"
    assert summary["printer"] == "bambu_a1_mini"
    assert [p["plate"] for p in summary["plates"]] == [1, 3]
    assert [Path(p["output"]).name for p in summary["plates"]] == [
        "plate-plate-1.gcode",
        "plate-plate-3.gcode",
    ]
    for plate_entry in summary["plates"]:
        assert plate_entry["layers"] == 5
        assert plate_entry["moves"] == 3
        assert plate_entry["plate_type"] == "textured_pei"
        assert plate_entry["skipped_parts"] == []
    assert "total_s" in summary
    assert summary["warnings"] == []
    assert err == ""


def test_json_all_plates_lists_skipped_parts_per_plate_and_names_the_plate(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    fakes(_three(), skipped_by_plate={0: ("Lid",), 2: ("Base", "Rim")})
    code, out, err = _run(
        [str(_placeholder(tmp_path)), "--builtin-only", "--all-plates", "--json"], capsys
    )
    assert code == EXIT_OK
    summary = json.loads(out)
    assert [p["skipped_parts"] for p in summary["plates"]] == [["Lid"], [], ["Base", "Rim"]]
    warnings = summary["warnings"]
    assert len(warnings) == 2
    assert "plate 1" in warnings[0]
    assert "Lid" in warnings[0]
    assert "plate 3" in warnings[1]
    assert "Base" in warnings[1]
    assert "plate 1" in err
    assert "plate 3" in err


def test_json_for_one_plate_has_the_plate_number(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    fakes(_three())
    _code, out, _err = _run(
        [str(_placeholder(tmp_path)), "--builtin-only", "--plate", "3", "--json"], capsys
    )
    summary = json.loads(out)
    assert summary["plate"] == 3
    assert "plates" not in summary
    assert Path(summary["output"]).name == "plate-plate-3.gcode"


def test_skipped_parts_of_a_one_plate_project_are_not_prefixed_with_a_plate(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    fakes(skipped=("Lid",))
    _code, _out, err = _run([str(_placeholder(tmp_path)), "--builtin-only"], capsys)
    assert "plate 1" not in err


def test_a_slicing_error_on_plate_2_names_it_and_keeps_the_file_of_plate_1(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    rec = fakes(_three(), fail_plate=1)
    code, _out, err = _run([str(_placeholder(tmp_path)), "--builtin-only", "--all-plates"], capsys)
    assert code == EXIT_FAILED
    assert "plate 2" in err
    assert "slicing failed" in err
    assert rec.sliced_plates == [0, 1]
    assert (tmp_path / "plate-plate-1.gcode").is_file()
    assert not (tmp_path / "plate-plate-2.gcode").exists()
    assert not (tmp_path / "plate-plate-3.gcode").exists()


def test_a_slicing_error_in_a_one_plate_project_names_no_plate(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    fakes(fail_plate=0)
    code, _out, err = _run([str(_placeholder(tmp_path)), "--builtin-only"], capsys)
    assert code == EXIT_FAILED
    assert "slicing failed" in err
    assert "plate 1" not in err


def test_an_export_refusal_on_plate_2_names_it(
    tmp_path: Path,
    fakes: Fakes,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rec = fakes(_three())
    real = vars(cli)["export_gcode_file"]

    def refuse_second(*args: Any) -> GcodeResult:
        if len(rec.outputs) == 1:
            raise PostError("toolpath leaves the bed")
        result: GcodeResult = real(*args)
        return result

    monkeypatch.setattr(cli, "export_gcode_file", refuse_second)
    code, _out, err = _run([str(_placeholder(tmp_path)), "--builtin-only", "--all-plates"], capsys)
    assert code == EXIT_FAILED
    assert "plate 2" in err
    assert "export refused" in err
    assert (tmp_path / "plate-plate-1.gcode").is_file()


def test_the_console_summary_names_each_plate_and_file(
    tmp_path: Path, fakes: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    fakes(_three())
    code, out, _err = _run([str(_placeholder(tmp_path)), "--builtin-only", "--all-plates"], capsys)
    assert code == EXIT_OK
    for number in (1, 2, 3):
        assert f"plate-plate-{number}.gcode" in out
    assert out.count("Wrote ") == 3


def test_stdout_output_with_a_chosen_plate_writes_the_gcode_to_stdout(
    tmp_path: Path,
    fakes: Fakes,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fakes(_three())
    seen: list[str] = []

    def fake_build(toolpath: Any, machine: Any, settings: Any, plate_type: str) -> GcodeResult:
        seen.append(plate_type)
        return GcodeResult("; gcode\n", 5, 1000.0, 2400.0, 3.0, 125.0, 10.0)

    monkeypatch.setattr(cli, "build_gcode", fake_build)
    sink = io.BytesIO()
    out = io.StringIO()
    code = cli.main(
        [str(_placeholder(tmp_path)), "--builtin-only", "--plate", "2", "-o", "-"],
        out=out,
        gcode_out=sink,
    )
    assert code == EXIT_OK
    assert sink.getvalue() == b"; gcode\n"
    assert seen == ["textured_pei"]
    capsys.readouterr()


# ------------------------------------------------------------------ __main__ dispatch


def test_main_sends_slice_to_the_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    got: list[list[str]] = []

    def fake_cli(argv: list[str]) -> int:
        got.append(list(argv))
        return 7

    def forbidden_ui(argv: list[str]) -> int:  # pragma: no cover - must not run
        raise AssertionError("the UI must not start")

    monkeypatch.setattr(cli, "main", fake_cli)
    fake_app = types.ModuleType("anticline.ui.app")
    fake_app.main = forbidden_ui  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "anticline.ui.app", fake_app)

    assert entry.main(["slice", "a.anticline", "-o", "b.gcode"]) == 7
    assert got == [["a.anticline", "-o", "b.gcode"]]


@pytest.mark.parametrize(
    "argv", [[], ["--no-models"], ["--smoke", "3"], ["slicer"], ["x", "slice"]]
)
def test_main_sends_everything_else_to_the_ui(
    monkeypatch: pytest.MonkeyPatch, argv: list[str]
) -> None:
    got: list[list[str]] = []

    def fake_ui(args: list[str]) -> int:
        got.append(list(args))
        return 3

    def forbidden_cli(args: list[str]) -> int:  # pragma: no cover - must not run
        raise AssertionError("the CLI must not run")

    monkeypatch.setattr(cli, "main", forbidden_cli)
    fake_app = types.ModuleType("anticline.ui.app")
    fake_app.main = fake_ui  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "anticline.ui.app", fake_app)

    assert entry.main(argv) == 3
    assert got == [argv]


def test_main_defaults_to_sys_argv(monkeypatch: pytest.MonkeyPatch) -> None:
    got: list[list[str]] = []

    def fake_cli(argv: list[str]) -> int:
        got.append(list(argv))
        return 0

    monkeypatch.setattr(cli, "main", fake_cli)
    monkeypatch.setattr(sys, "argv", ["anticline", "slice", "p.anticline"])
    assert entry.main() == 0
    assert got == [["p.anticline"]]


def test_cli_and_pipeline_import_without_ui_libraries() -> None:
    code = (
        "import sys, anticline.cli, anticline.pipeline;"
        "bad = sorted(m for m in sys.modules"
        " if m.split('.')[0] in {'PySide6', 'pygfx', 'wgpu', 'rendercanvas'});"
        "print(bad)"
    )
    result = subprocess.run(  # noqa: S603  # our own interpreter, fixed code
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=120, check=True
    )
    assert result.stdout.strip() == "[]"


def test_unexpected_error_on_the_real_console_path(tmp_path: Path) -> None:
    """No pytest log handlers here: the traceback must not reach stderr (SEC-039/042)."""
    script = tmp_path / "crash.py"
    script.write_text(
        "import sys\n"
        "from anticline import cli\n"
        "\n"
        "def broken(args, out, err, *rest):\n"
        '    raise RuntimeError("boom" + chr(27) + "[31m red")\n'
        "\n"
        "cli.run_slice = broken\n"
        'sys.exit(cli.main(["x.anticline"]))\n',
        encoding="utf-8",
    )
    result = subprocess.run(  # noqa: S603  # our own interpreter and a script we wrote
        [sys.executable, "-I", str(script)],
        capture_output=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == EXIT_FAILED
    assert b"\x1b" not in result.stderr
    assert b"Traceback" not in result.stderr
    lines = [
        ln
        for ln in result.stderr.decode("utf-8", "replace").splitlines()
        if ln.startswith("anticline slice: error: unexpected failure: RuntimeError: boom")
    ]
    assert len(lines) == 1


# ------------------------------------------------------------------ real chain (slow)


@pytest.fixture(scope="module")
def real_project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _write_real_project(tmp_path_factory.mktemp("real"), _project())


@pytest.fixture(scope="module")
def real_run(
    real_project: Path, tmp_path_factory: pytest.TempPathFactory
) -> tuple[int, dict[str, Any], Path]:
    """One real ``--json`` slice of the cube project (shared by the slow tests)."""
    import os

    os.environ["ANTICLINE_HOME"] = str(tmp_path_factory.mktemp("home"))
    out_path = tmp_path_factory.mktemp("gcode") / "cube.gcode"
    out = io.StringIO()
    code = cli.main([str(real_project), "-o", str(out_path), "--builtin-only", "--json"], out=out)
    return code, json.loads(out.getvalue()), out_path


@pytest.mark.slow
def test_end_to_end_json_summary(real_run: tuple[int, dict[str, Any], Path]) -> None:
    code, summary, out_path = real_run
    assert code == EXIT_OK
    assert out_path.is_file()
    assert summary["layers"] > 0
    assert summary["moves"] > 0
    assert summary["filament_g"] > 0
    assert summary["unsafe_moves"] == 0
    assert summary["max_z_mm"] == pytest.approx(10.0, abs=0.3)
    assert summary["printer"] == "bambu_a1_mini"
    assert summary["output"] == str(out_path)
    assert summary["warnings"] == []


@pytest.mark.slow
def test_end_to_end_gcode_matches_the_shared_pipeline(
    real_project: Path,
    real_run: tuple[int, dict[str, Any], Path],
    tmp_path: Path,
) -> None:
    _code, _summary, cli_path = real_run

    library, system, _warnings = load_printers(None)
    machine = machine_for(system, "a1_mini", library.configs)
    presets = load_preset_library(BUILTIN_CATALOG, None)
    (tmp_path / "extracted").mkdir()
    opened = open_project_file(real_project, tmp_path / "extracted")
    session = SettingsSession(BUILTIN_CATALOG, presets)
    from anticline.io.project_codec import apply_settings

    assert apply_settings(session, opened.settings) == []
    values = session.resolved().values
    sliced, report = slice_and_check(
        opened.project.plate, SliceSettings.from_values(values), machine
    )
    assert report.total == 0
    expected_path = tmp_path / "expected.gcode"
    export_gcode_file(
        sliced.toolpath, machine, PostSettings.from_values(values), "textured_pei", expected_path
    )
    assert cli_path.read_bytes() == expected_path.read_bytes()


@pytest.mark.slow
def test_end_to_end_gcode_looks_like_our_gcode(real_run: tuple[int, dict[str, Any], Path]) -> None:
    _code, _summary, path = real_run
    text = path.read_text(encoding="ascii")
    lines = text.splitlines()
    assert lines[0].startswith(";")
    assert "G1" in text
    assert "\r" not in text


@pytest.mark.slow
def test_end_to_end_default_output_name(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project = _write_real_project(tmp_path / "job", _project())
    code, out, _err = _run([str(project), "--builtin-only"], capsys)
    assert code == EXIT_OK
    assert (tmp_path / "job" / "plate.gcode").is_file()
    assert "Wrote" in out


@pytest.mark.slow
def test_end_to_end_all_plates_writes_a_file_per_filled_plate(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two plates sharing one embedded source; the empty one in between is skipped."""
    second = Plate(
        bodies=(_cube("second", "cube.stl", "body-2"),), plate_type="smooth_pei", name="Second"
    )
    project = Project(
        plates=(_project().plates[0], Plate(), second), active=2, machine_id="a1_mini"
    )
    path = _write_real_project(tmp_path / "job", project)
    code, out, err = _run([str(path), "--builtin-only", "--all-plates", "--json"], capsys)
    assert code == EXIT_OK, err
    summary = json.loads(out)
    assert [p["plate"] for p in summary["plates"]] == [1, 3]
    assert [p["plate_type"] for p in summary["plates"]] == ["textured_pei", "smooth_pei"]
    assert (tmp_path / "job" / "plate-plate-1.gcode").is_file()
    assert not (tmp_path / "job" / "plate-plate-2.gcode").exists()
    assert (tmp_path / "job" / "plate-plate-3.gcode").is_file()


@pytest.mark.slow
def test_end_to_end_thinner_layers_give_more_layers(
    real_project: Path,
    real_run: tuple[int, dict[str, Any], Path],
    tmp_path: Path,
) -> None:
    _code, base, _path = real_run
    out = io.StringIO()
    code = cli.main(
        [
            str(real_project),
            "-o",
            str(tmp_path / "fine.gcode"),
            "--builtin-only",
            "--json",
            "--set",
            "layer_height_mm=0.16",
        ],
        out=out,
    )
    assert code == EXIT_OK
    assert json.loads(out.getvalue())["layers"] > base["layers"]


@pytest.mark.slow
def test_end_to_end_unknown_saved_machine_is_exit_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = _write_real_project(tmp_path, _project(machine_id="ghost"))
    code, _out, err = _run([str(project), "--builtin-only"], capsys)
    assert code == EXIT_FAILED
    assert "ghost" in err
    code, _out, _err = _run([str(project), "--builtin-only", "--machine", "a1_mini"], capsys)
    assert code == EXIT_OK


@pytest.mark.slow
def test_end_to_end_empty_plate_is_exit_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = _write_real_project(tmp_path, _project(empty=True))
    code, _out, err = _run([str(project), "--builtin-only"], capsys)
    assert code == EXIT_FAILED
    assert "nothing on its plate" in err
    assert not (tmp_path / "plate.gcode").exists()


@pytest.mark.slow
def test_end_to_end_hostile_names_never_reach_the_terminal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    nasty = f"{ESC}Evil{BIDI}Name"
    project = _write_real_project(
        tmp_path,
        _project(name=nasty),  # (the file format itself refuses odd plate types)
        SettingsDoc(presets={"process": nasty}, edits={"process": {nasty: 1}}),
    )
    code, out, err = _run([str(project), "--builtin-only"], capsys)
    assert code == EXIT_OK, err
    for stream in (out, err):
        assert "\x1b" not in stream
        assert BIDI not in stream
    assert "warning:" in err


# ------------------------------------------------------------------ help screen


def _help_output(flag: str, capsys: pytest.CaptureFixture[str]) -> str:
    with pytest.raises(SystemExit) as info:
        cli.main([flag], out=io.StringIO())
    assert info.value.code == 0
    return capsys.readouterr().out


@pytest.mark.parametrize("flag", ["-h", "--help", "-help", "--h"])
def test_every_help_spelling_prints_the_help_and_exits_0(
    flag: str, capsys: pytest.CaptureFixture[str]
) -> None:
    out = _help_output(flag, capsys)
    assert "A N T I C L I N E" in out
    for line in cli.LOGO.splitlines():
        if line.strip():
            assert line.rstrip() in out
    for heading in ("examples:", "piping:", "exit codes:"):
        assert heading in out
    assert "usage: anticline slice" in out


def test_all_help_spellings_print_the_same_text(capsys: pytest.CaptureFixture[str]) -> None:
    texts = {_help_output(flag, capsys) for flag in ("-h", "--help", "-help", "--h")}
    assert len(texts) == 1


@pytest.mark.parametrize("text", [cli.LOGO, cli.EXAMPLES])
def test_logo_and_examples_are_plain_ascii_without_tabs(text: str) -> None:
    assert text.isascii()
    assert "\t" not in text
    # Newlines are the only control characters (no escapes, no carriage returns).
    assert all(ch == "\n" or ch.isprintable() for ch in text)


def test_the_whole_help_screen_is_ascii(capsys: pytest.CaptureFixture[str]) -> None:
    assert _help_output("--help", capsys).isascii()


def test_every_option_has_help_text() -> None:
    parser = build_parser()
    actions = parser._actions  # argparse offers no public list
    assert len(actions) >= 10
    for action in actions:
        assert action.help, action.dest
        assert action.help.strip()


def test_help_describes_each_option_name(capsys: pytest.CaptureFixture[str]) -> None:
    out = _help_output("--help", capsys)
    for name in (
        "--output",
        "--machine",
        "--plate-type",
        "--set",
        "--list-settings",
        "--builtin-only",
        "--json",
        "--quiet",
        "--version",
    ):
        assert name in out


# ------------------------------------------------------------------ --list-settings


def test_settings_listing_has_one_sorted_line_per_catalog_key() -> None:
    text = cli.settings_listing()
    assert text.endswith("\n")
    lines = text.splitlines()
    assert len(lines) == len(BUILTIN_CATALOG)
    assert [line.split()[0] for line in lines] == sorted(BUILTIN_CATALOG)


def test_settings_listing_lines_show_type_default_range_and_label() -> None:
    by_key = {line.split()[0]: line for line in cli.settings_listing().splitlines()}
    for key, definition in BUILTIN_CATALOG.items():
        line = by_key[key]
        assert definition.label in line
        assert f"default {definition.default}" in line
    height = BUILTIN_CATALOG["layer_height_mm"]
    assert height.minimum is not None
    assert height.maximum is not None
    assert "number" in by_key["layer_height_mm"]
    assert f"{height.minimum:g}..{height.maximum:g}" in by_key["layer_height_mm"]
    assert "whole" in by_key["wall_loops"]
    assert "on/off" in by_key["wipe"]
    choices = BUILTIN_CATALOG["sparse_infill_pattern"].choices
    assert choices
    assert "|".join(choices) in by_key["sparse_infill_pattern"]


def test_list_settings_writes_the_listing_to_out_and_needs_no_project() -> None:
    args = build_parser().parse_args(["--list-settings"])
    out, err = io.StringIO(), io.StringIO()
    assert cli.run_slice(args, out, err) == EXIT_OK
    assert out.getvalue() == cli.settings_listing()
    assert err.getvalue() == ""


def test_list_settings_through_main(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    code, out, err = _run(["--list-settings"], capsys)
    assert code == EXIT_OK
    assert out == cli.settings_listing()
    assert err == ""
    assert list(tmp_path.iterdir()) == []


# ------------------------------------------------------------------ no project


def test_no_project_and_no_list_settings_is_exit_2(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = _run([], capsys)
    assert code == EXIT_USAGE
    assert out == ""
    assert "anticline slice: error:" in err


# ------------------------------------------------------------------ project from stdin


class _Tty(io.BytesIO):
    """A stdin that looks like an interactive terminal (nothing piped in)."""

    def isatty(self) -> bool:
        return True


class _ClosedPipe(io.BytesIO):
    """A stdout whose reader has gone away."""

    def write(self, data: Any, /) -> int:
        raise BrokenPipeError

    def flush(self) -> None:
        return None


def _run_io(
    argv: list[str],
    capsys: pytest.CaptureFixture[str],
    stdin: io.BytesIO | None = None,
    gcode_out: io.BytesIO | None = None,
) -> tuple[int, str, str]:
    out = io.StringIO()
    code = cli.main(argv, out=out, stdin=stdin, gcode_out=gcode_out)
    return code, out.getvalue(), capsys.readouterr().err


def test_read_stdin_project_copies_the_bytes(tmp_path: Path) -> None:
    data = bytes(range(256)) * 5
    copy = cli.read_stdin_project(io.BytesIO(data), tmp_path)
    assert copy.parent == tmp_path
    assert copy.read_bytes() == data


def test_read_stdin_project_refuses_a_terminal(tmp_path: Path) -> None:
    with pytest.raises(CliError) as info:
        cli.read_stdin_project(_Tty(b"data"), tmp_path)
    assert info.value.code == EXIT_USAGE
    assert "piped" in str(info.value)


def test_read_stdin_project_refuses_empty_input(tmp_path: Path) -> None:
    with pytest.raises(CliError) as info:
        cli.read_stdin_project(io.BytesIO(b""), tmp_path)
    assert info.value.code == EXIT_FAILED
    assert "empty" in str(info.value)


def test_read_stdin_project_refuses_input_over_the_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "MAX_PROJECT_BYTES", 10)
    with pytest.raises(CliError) as info:
        cli.read_stdin_project(io.BytesIO(b"x" * 11), tmp_path)
    assert info.value.code == EXIT_FAILED
    assert "larger" in str(info.value)


def test_read_stdin_project_accepts_exactly_the_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "MAX_PROJECT_BYTES", 10)
    assert cli.read_stdin_project(io.BytesIO(b"x" * 10), tmp_path).read_bytes() == b"x" * 10


def test_stdin_project_without_output_is_exit_2(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = _run_io(["-", "--builtin-only"], capsys, stdin=io.BytesIO(b"data"))
    assert code == EXIT_USAGE
    assert out == ""
    assert "-o" in err


def test_stdin_that_is_a_terminal_is_exit_2_through_main(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _out, err = _run_io(
        ["-", "-o", str(tmp_path / "o.gcode"), "--builtin-only"], capsys, stdin=_Tty(b"x")
    )
    assert code == EXIT_USAGE
    assert "piped" in err
    assert not (tmp_path / "o.gcode").exists()


def test_empty_stdin_is_exit_1_through_main(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _out, err = _run_io(
        ["-", "-o", str(tmp_path / "o.gcode"), "--builtin-only"], capsys, stdin=io.BytesIO(b"")
    )
    assert code == EXIT_FAILED
    assert "empty" in err
    assert not (tmp_path / "o.gcode").exists()


def test_oversized_stdin_is_exit_1_through_main(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "MAX_PROJECT_BYTES", 8)
    code, _out, err = _run_io(
        ["-", "-o", str(tmp_path / "o.gcode"), "--builtin-only"],
        capsys,
        stdin=io.BytesIO(b"x" * 9),
    )
    assert code == EXIT_FAILED
    assert "larger" in err
    assert not (tmp_path / "o.gcode").exists()


def test_stdin_bytes_reach_the_opener_and_the_copy_is_removed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fakes: Fakes,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rec = fakes()
    seen: list[tuple[Path, bytes]] = []
    opened = OpenedProject(project=_project(), sources={}, settings=SettingsDoc(), warnings=())

    def spy_open(path: Path, folder: Path) -> OpenedProject:
        seen.append((path, path.read_bytes()))
        return opened

    monkeypatch.setattr(cli, "open_project_file", spy_open)
    target = tmp_path / "o.gcode"
    code, out, _err = _run_io(
        ["-", "-o", str(target), "--builtin-only"], capsys, stdin=io.BytesIO(b"piped project")
    )
    assert code == EXIT_OK
    assert rec.outputs == [target]
    assert "stdin" in out
    ((path, content),) = seen
    assert content == b"piped project"
    assert not path.exists()  # our temp copy is gone


# ------------------------------------------------------------------ -o - (G-code on stdout)


def _fake_build(monkeypatch: pytest.MonkeyPatch, text: str = "; fake\nG1 X1\n") -> list[Any]:
    """Replace ``build_gcode`` in the CLI; returns the list of its calls' positional args."""
    calls: list[Any] = []

    def fake(*args: Any, **kwargs: Any) -> GcodeResult:
        calls.append(args)
        return GcodeResult(text, 5, 1000.0, 2400.0, 3.0, 125.0, 10.0)

    monkeypatch.setattr(cli, "build_gcode", fake)
    return calls


def test_output_dash_writes_the_gcode_bytes_to_gcode_out(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fakes: Fakes,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rec = fakes()
    calls = _fake_build(monkeypatch)
    monkeypatch.chdir(tmp_path)
    stream = io.BytesIO()
    code, out, err = _run_io(
        [str(_placeholder(tmp_path)), "-o", "-", "--builtin-only"], capsys, None, stream
    )
    assert code == EXIT_OK
    assert stream.getvalue() == b"; fake\nG1 X1\n"
    assert len(calls) == 1
    assert calls[0][3] == "textured_pei"  # the plate type reaches build_gcode
    assert rec.outputs == []  # no file was exported
    assert out == ""  # stdout carries only G-code
    assert "Sliced" in err  # the summary moved to stderr
    assert "stdout" in err
    assert not (tmp_path / "-").exists()
    assert not (tmp_path / "plate.gcode").exists()


def test_output_dash_quiet_prints_no_summary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fakes: Fakes,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fakes()
    _fake_build(monkeypatch)
    stream = io.BytesIO()
    code, out, err = _run_io(
        [str(_placeholder(tmp_path)), "-o", "-", "--builtin-only", "-q"], capsys, None, stream
    )
    assert code == EXIT_OK
    assert (out, err) == ("", "")
    assert stream.getvalue()


def test_output_dash_is_ascii_with_lf_endings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fakes: Fakes,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fakes()
    _fake_build(monkeypatch, "; café\nG1 X1\n")
    stream = io.BytesIO()
    code, _out, _err = _run_io(
        [str(_placeholder(tmp_path)), "-o", "-", "--builtin-only"], capsys, None, stream
    )
    assert code == EXIT_OK
    data = stream.getvalue()
    data.decode("ascii")  # must not raise
    assert b"\r" not in data
    assert data == "; caf?\nG1 X1\n".encode("ascii")  # same replacement as the file path


def test_output_dash_with_json_is_exit_2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fakes: Fakes,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fakes()
    calls = _fake_build(monkeypatch)
    stream = io.BytesIO()
    code, out, err = _run_io(
        [str(_placeholder(tmp_path)), "-o", "-", "--json", "--builtin-only"], capsys, None, stream
    )
    assert code == EXIT_USAGE
    assert out == ""
    assert "--json" in err
    assert stream.getvalue() == b""
    assert calls == []


def test_output_dash_with_an_unsafe_toolpath_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fakes: Fakes,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fakes()

    def refuse(*args: Any, **kwargs: Any) -> GcodeResult:
        raise PostError("export blocked: 3 moves leave the bed")

    monkeypatch.setattr(cli, "build_gcode", refuse)
    stream = io.BytesIO()
    code, _out, err = _run_io(
        [str(_placeholder(tmp_path)), "-o", "-", "--builtin-only"], capsys, None, stream
    )
    assert code == EXIT_FAILED
    assert "export refused" in err
    assert "leave the bed" in err
    assert stream.getvalue() == b""  # nothing half-written to stdout


@pytest.mark.parametrize("project_dash", [False, True])
def test_a_closed_pipe_exits_141_quietly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fakes: Fakes,
    capsys: pytest.CaptureFixture[str],
    project_dash: bool,
) -> None:
    fakes()
    _fake_build(monkeypatch)
    redirected: list[tuple[int, int]] = []

    def fake_dup2(src: int, dst: int, *args: object, **kwargs: object) -> int:
        redirected.append((src, dst))
        return dst

    # Never really redirect the test runner's stdout.
    monkeypatch.setattr(os, "dup2", fake_dup2)
    argv = ["-" if project_dash else str(_placeholder(tmp_path)), "-o", "-", "--builtin-only"]
    code, out, err = _run_io(
        argv, capsys, io.BytesIO(b"project") if project_dash else None, _ClosedPipe()
    )
    assert code == EXIT_PIPE_CLOSED == 141
    assert out == ""
    assert "unexpected failure" not in err
    assert "Traceback" not in err
    assert "error" not in err


# ------------------------------------------------------------------ real chain: pipes (slow)


@pytest.mark.slow
def test_end_to_end_project_on_stdin_gives_identical_gcode(
    real_project: Path,
    real_run: tuple[int, dict[str, Any], Path],
    tmp_path: Path,
) -> None:
    _code, _summary, by_path = real_run
    target = tmp_path / "piped.gcode"
    out = io.StringIO()
    code = cli.main(
        ["-", "-o", str(target), "--builtin-only", "--json"],
        out=out,
        stdin=io.BytesIO(real_project.read_bytes()),
    )
    assert code == EXIT_OK
    assert json.loads(out.getvalue())["project"] == "stdin"
    assert target.read_bytes() == by_path.read_bytes()


@pytest.mark.slow
def test_end_to_end_gcode_on_stdout_is_identical_to_the_file(
    real_project: Path,
    real_run: tuple[int, dict[str, Any], Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    _code, _summary, by_path = real_run
    stream = io.BytesIO()
    code, out, err = _run_io([str(real_project), "-o", "-", "--builtin-only"], capsys, None, stream)
    assert code == EXIT_OK
    assert out == ""
    assert "Sliced" in err
    data = stream.getvalue()
    assert data == by_path.read_bytes()
    data.decode("ascii")
    assert b"\r" not in data


@pytest.mark.slow
def test_end_to_end_stdin_to_stdout(
    real_project: Path,
    real_run: tuple[int, dict[str, Any], Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    _code, _summary, by_path = real_run
    stream = io.BytesIO()
    code, _out, _err = _run_io(
        ["-", "-o", "-", "--builtin-only"],
        capsys,
        io.BytesIO(real_project.read_bytes()),
        stream,
    )
    assert code == EXIT_OK
    assert stream.getvalue() == by_path.read_bytes()
