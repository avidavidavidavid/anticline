"""Tests for the built-in A1 mini G-code templates against their verbatim references (S9)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from anticline.machine.config import MachineConfig
from anticline.post.bambu import (
    BUILTIN_DIR,
    PostSettings,
    _template_variables,
    generate_gcode,
)
from anticline.post.template import render
from anticline.toolpath.ir import Toolpath

FOLDER = BUILTIN_DIR / "bambu_a1_mini"
REFERENCE = FOLDER / "reference"
OUR_COMMENT = "; anticline:"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _kept_lines(text: str) -> list[str]:
    """Stripped lines that are neither blank nor one of our own ``; anticline:`` notes."""
    stripped = (line.strip() for line in text.splitlines())
    return [s for s in stripped if s and not s.startswith(OUR_COMMENT)]


def _is_subsequence(needle: list[str], haystack: list[str]) -> tuple[bool, str]:
    """Whether ``needle`` occurs in ``haystack`` in order; on failure, the first culprit."""
    it = iter(haystack)
    for line in needle:
        if not any(line == other for other in it):
            return False, line
    return True, ""


@pytest.mark.parametrize(
    ("ours", "reference"),
    [("start.gcode", "machine_start_gcode.gcode"), ("end.gcode", "machine_end_gcode.gcode")],
)
def test_kept_lines_are_verbatim_and_in_order(ours: str, reference: str) -> None:
    """Every kept line of the trimmed template is in the reference, in the same order."""
    ok, culprit = _is_subsequence(
        _kept_lines(_read(FOLDER / ours)),
        [s.strip() for s in _read(REFERENCE / reference).splitlines()],
    )
    assert ok, f"{ours}: line not verbatim (or out of order): {culprit!r}"


def test_layer_change_equals_reference() -> None:
    """The layer-change template is the reference, unchanged."""
    assert _read(FOLDER / "layer_change.gcode") == _read(REFERENCE / "layer_change_gcode.gcode")


@pytest.mark.parametrize(
    "token",
    [
        "M1006",
        "M620",
        "M621",
        "judge_flag",
        "M622",
        "M623",
        "G39.4",
        "M620.3",
        "M983",
        "M984",
        "G28 T145",
    ],
)
def test_start_has_removed_blocks_gone(token: str) -> None:
    """The sound, AMS, flag-gated and calibration blocks are absent from the start template."""
    # Digit boundaries: "M9833.2" (kept) is a different command from "M983" (removed).
    assert not re.search(rf"(?<![\w.]){re.escape(token)}(?!\d)", _read(FOLDER / "start.gcode"))


def test_references_still_contain_removed_blocks() -> None:
    """Sanity: the verbatim start does contain what we trimmed (the removal test is meaningful)."""
    reference = _read(REFERENCE / "machine_start_gcode.gcode")
    assert "M1006" in reference
    assert "M620" in reference


def test_levelling_is_kept_unconditionally() -> None:
    """``G29 A1`` is present and not inside any ``{if}`` block."""
    depth = 0
    found_at_depth: list[int] = []
    for raw in _read(FOLDER / "start.gcode").splitlines():
        line = raw.strip()
        if line.startswith("G29 A1"):
            found_at_depth.append(depth)
        depth += len(re.findall(r"\{if\b", line))
        depth -= len(re.findall(r"\{endif\}", line))
    assert found_at_depth == [0]


@pytest.mark.parametrize("token", ["M971", "M991 S0 P-1", "M620 S255", "T255", "M1006"])
def test_end_has_no_removed_blocks(token: str) -> None:
    """Timelapse, AMS unload and sound are absent from the end template."""
    assert token not in _read(FOLDER / "end.gcode")


@pytest.mark.parametrize("plate", ["textured_pei", "smooth_pei"])
def test_templates_render_with_cube_variables(cube_toolpath: Toolpath, plate: str) -> None:
    """All three templates render with the variables the writer builds for the cube."""
    variables = _template_variables(cube_toolpath, PostSettings(), plate, 10.0, 50)
    for name in ("start.gcode", "end.gcode", "layer_change.gcode"):
        out = render(_read(FOLDER / name), variables)
        assert out.strip()
        assert "{" not in out
        assert "[" not in out


def test_templates_render_through_generate_gcode(
    cube_result: object, cube_toolpath: Toolpath, a1_mini: MachineConfig
) -> None:
    """Rendering via ``generate_gcode`` leaves no unexpanded placeholders."""
    result = generate_gcode(
        cube_toolpath, machine=a1_mini, settings=PostSettings(), plate_type="smooth_pei"
    )
    code = [ln for ln in result.text.splitlines() if not ln.startswith(";")]
    assert not any("{" in ln or "}" in ln for ln in code)
