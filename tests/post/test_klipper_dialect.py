"""The Klipper dialect (Qidi Plus 4): start/end/layer-change output and the M73 filter."""

from __future__ import annotations

import re

import numpy as np
import pytest

from anticline.io.step_mesh import TriMesh
from anticline.machine.config import MachineConfig
from anticline.machine.configfile import builtin_machine_configs
from anticline.model.body import body_from_mesh
from anticline.model.placement import set_position
from anticline.model.project import Plate
from anticline.post.bambu import (
    GcodeTemplates,
    PostError,
    PostSettings,
    _without_m73,
    generate_gcode,
)
from anticline.settings import BUILTIN_CATALOG, LayerKind
from anticline.settings.library import load_preset_library
from anticline.slicing.planner import SliceSettings, slice_plate
from anticline.toolpath.ir import Toolpath

_QUADS = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))
FORBIDDEN = ("M1006", "M991", "M622", "UNLOAD_FILAMENT")


def _box(x: float, y: float, size: float = 10.0) -> Plate:
    corners = np.array([[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], np.float64)
    tris = [t for a, b, c, d in _QUADS for t in ((a, b, c), (a, c, d))]
    mesh = TriMesh(vertices=corners * size, faces=np.array(tris, dtype=np.int32))
    return Plate(bodies=(set_position(body_from_mesh("box", "box", mesh), x, y, 0.0),))


@pytest.fixture(scope="module")
def toolpath() -> Toolpath:
    return slice_plate(_box(150.0, 150.0), SliceSettings()).toolpath


@pytest.fixture(scope="module")
def asa_settings() -> PostSettings:
    lib = load_preset_library(BUILTIN_CATALOG, None)
    values = lib.flattened(LayerKind.FILAMENT, "Generic ASA").values
    return PostSettings.from_values(values)


@pytest.fixture(scope="module")
def qidi_gcode(toolpath: Toolpath, asa_settings: PostSettings) -> str:
    machine = builtin_machine_configs()["qidi_plus4"]
    return generate_gcode(
        toolpath,
        machine=machine,
        settings=asa_settings,
        plate_type="textured_pei",
        templates=GcodeTemplates.builtin("qidi_plus4"),
    ).text


def _code_lines(text: str) -> list[str]:
    return [ln.split(";")[0].strip() for ln in text.splitlines() if ln.split(";")[0].strip()]


def test_asa_preset_feeds_the_post_settings(asa_settings: PostSettings) -> None:
    assert asa_settings.chamber_temp_c == pytest.approx(55.0, abs=1e-9)


def test_start_calls_print_start_with_asa_temperatures(qidi_gcode: str) -> None:
    assert "PRINT_START BED=90 HOTEND=250 CHAMBER=55 EXTRUDER=0" in qidi_gcode.splitlines()


def test_both_purge_lines_are_present(qidi_gcode: str) -> None:
    assert "G1 X290 Y3 E20 F1500" in _code_lines(qidi_gcode)
    assert "G1 X15 Y4.5 E20 F1500" in _code_lines(qidi_gcode)


def test_no_m73_or_bambu_commands(qidi_gcode: str) -> None:
    code = _code_lines(qidi_gcode)
    assert not any(re.match(r"M73\b", ln) for ln in code)
    for token in FORBIDDEN:
        assert token not in qidi_gcode


def test_one_layer_stats_line_per_layer(qidi_gcode: str, toolpath: Toolpath) -> None:
    numbers = [
        int(m.group(1))
        for m in re.finditer(r"^SET_PRINT_STATS_INFO CURRENT_LAYER=(\d+)$", qidi_gcode, re.M)
    ]
    assert numbers
    assert numbers == list(range(1, len(numbers) + 1))
    total = re.search(r"^SET_PRINT_STATS_INFO TOTAL_LAYER=(\d+)$", qidi_gcode, re.M)
    assert total is not None
    assert int(total.group(1)) == len(numbers)


def test_ends_with_print_end(qidi_gcode: str) -> None:
    assert _code_lines(qidi_gcode)[-1] == "PRINT_END"


def test_header_records_the_chamber_temperature(qidi_gcode: str) -> None:
    assert "; chamber_temp_c = 55.0" in qidi_gcode


def test_bambu_output_keeps_its_m73_lines(toolpath: Toolpath) -> None:
    machine: MachineConfig = builtin_machine_configs()["bambu_a1_mini"]
    text = generate_gcode(
        toolpath, machine=machine, settings=PostSettings(), plate_type="textured_pei"
    ).text
    assert sum(1 for ln in text.splitlines() if ln.startswith("M73 ")) > 1
    assert "PRINT_START" not in text


def test_chamber_default_is_off() -> None:
    assert PostSettings().chamber_temp_c == 0.0


def test_part_over_the_purge_line_is_refused_at_export(asa_settings: PostSettings) -> None:
    machine = builtin_machine_configs()["qidi_plus4"]
    bad = slice_plate(_box(150.0, 12.0), SliceSettings()).toolpath
    with pytest.raises(PostError, match="purge_line"):
        generate_gcode(
            bad,
            machine=machine,
            settings=asa_settings,
            plate_type="textured_pei",
            templates=GcodeTemplates.builtin("qidi_plus4"),
        )


class TestWithoutM73:
    def test_removes_only_whole_m73_lines(self) -> None:
        lines = ["G1 X1", "M73 P5 R10", "M73 P6", "; M73 P1", "M730", "G1 X2 ; M73 P9", "M73"]
        assert _without_m73(lines) == ["G1 X1", "; M73 P1", "M730", "G1 X2 ; M73 P9", "M73"]

    def test_empty_and_untouched(self) -> None:
        assert _without_m73([]) == []
        assert _without_m73(["G28", "M104 S0"]) == ["G28", "M104 S0"]
