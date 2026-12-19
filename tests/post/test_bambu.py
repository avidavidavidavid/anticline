"""Tests for the Bambu A1 mini G-code writer (``anticline.post.bambu``, S9)."""

from __future__ import annotations

import dataclasses
import math
import re
from pathlib import Path

import numpy as np
import pytest
from numpy.typing import NDArray

from anticline.machine.config import MachineConfig
from anticline.post.bambu import (
    GcodeResult,
    GcodeTemplates,
    PostError,
    PostSettings,
    _fan_percent,
    _slow_small_layers,
    generate_gcode,
    write_gcode_file,
)
from anticline.post.reader import read_gcode
from anticline.settings import BUILTIN_CATALOG
from anticline.toolpath.ir import Feature, Toolpath, ToolpathBuilder

START_END = "; MACHINE_START_GCODE_END"
END_START = "; MACHINE_END_GCODE_START"
# The G-code rounds coordinates to 0.001 mm and F to whole mm/min, so a short move's direction
# (and axis speed) can differ from the planned one by a fraction of a percent.
SLACK = 1.01
NUM = r"(-?\d+(?:\.\d+)?)"


# ---------------------------------------------------------------------------- helpers


def _lines(result: GcodeResult) -> list[str]:
    return result.text.splitlines()


def _body(result: GcodeResult) -> list[str]:
    """Lines strictly between the start-template end marker and the end-template marker."""
    lines = _lines(result)
    return lines[lines.index(START_END) + 1 : lines.index(END_START)]


def _words(line: str) -> dict[str, float]:
    """Axis/E/F words of a G1 line, e.g. ``{"X": 1.0, "F": 600.0}``."""
    code = line.split(";", 1)[0]
    return {m.group(1): float(m.group(2)) for m in re.finditer(rf"\b([XYZEF]){NUM}", code)}


def _is_printing(line: str) -> bool:
    w = _words(line)
    return line.startswith("G1 ") and w.get("E", 0.0) > 0 and bool({"X", "Y", "Z"} & w.keys())


def _layers(body: list[str]) -> list[list[str]]:
    """Body lines split at ``; CHANGE_LAYER`` (the prelude before the first is dropped)."""
    out: list[list[str]] = []
    for line in body:
        if line == "; CHANGE_LAYER":
            out.append([])
        elif out:
            out[-1].append(line)
    return out


def _walk(body: list[str]) -> list[tuple[float, tuple[float, float, float], dict[str, float]]]:
    """Moves with fully known start and end positions: (length, vector, words) with F in mm/s."""
    pos: dict[str, float] = {}
    feed = 0.0
    moves = []
    for line in body:
        if not line.startswith("G1 "):
            continue
        w = _words(line)
        feed = w.get("F", feed * 60.0) / 60.0
        new = {**pos, **{k: v for k, v in w.items() if k in "XYZ"}}
        if len(pos) == 3 and "X" in new:
            d = (new["X"] - pos["X"], new["Y"] - pos["Y"], new["Z"] - pos["Z"])
            length = math.sqrt(sum(c * c for c in d))
            if length > 0:
                moves.append((length, d, {**w, "F": feed}))
        pos = new
    return moves


# ---------------------------------------------------------------------------- file structure


def test_block_markers_in_order(cube_result: GcodeResult) -> None:
    """Header, config and executable block markers appear once each, in order."""
    markers = [
        "; HEADER_BLOCK_START",
        "; HEADER_BLOCK_END",
        "; CONFIG_BLOCK_START",
        "; CONFIG_BLOCK_END",
        "; EXECUTABLE_BLOCK_START",
        START_END,
        END_START,
        "M73 P100 R0",
        "; EXECUTABLE_BLOCK_END",
    ]
    lines = _lines(cube_result)
    for marker in markers:
        assert lines.count(marker) == 1, marker
    indices = [lines.index(m) for m in markers]
    assert indices == sorted(indices)
    assert lines[-1] == "; EXECUTABLE_BLOCK_END"
    assert cube_result.text.endswith("\n")
    assert "\r" not in cube_result.text


def test_first_executable_line_is_progress_zero(cube_result: GcodeResult) -> None:
    """The first line after EXECUTABLE_BLOCK_START is ``M73 P0 R<n>``."""
    lines = _lines(cube_result)
    first = lines[lines.index("; EXECUTABLE_BLOCK_START") + 1]
    assert re.fullmatch(r"M73 P0 R\d+", first)


def test_no_legal_or_studio_header_lines(cube_result: GcodeResult) -> None:
    """The header and config blocks carry no Bambu legal notice or Bambu Studio identifier."""
    lines = _lines(cube_result)
    head = "\n".join(lines[: lines.index("; EXECUTABLE_BLOCK_START")])
    assert "Legal" not in head
    assert "Bambu Studio" not in head
    body = "\n".join(_body(cube_result))
    assert "Bambu" not in body
    assert "legal" not in cube_result.text.lower()


def test_text_is_ascii(cube_result: GcodeResult) -> None:
    """The file is plain ASCII, so the printer's reader never chokes."""
    cube_result.text.encode("ascii")


def test_header_numbers_match_result(cube_result: GcodeResult) -> None:
    """The header lines repeat the result's layer count and filament length."""
    text = cube_result.text
    assert f"; total layer number: {cube_result.layer_count}" in text
    assert f"; total filament length [mm] : {cube_result.filament_mm:.2f}" in text
    assert f"; max_z_height: {cube_result.max_z_mm:.2f}" in text


# ---------------------------------------------------------------------------- levelling


def test_bed_levelling_uses_first_layer_footprint(
    cube_result: GcodeResult, cube_toolpath: Toolpath
) -> None:
    """``G29 A1`` covers the bounding box of the first layer's extrusion."""
    tp = cube_toolpath
    extruding = np.concatenate([[False], tp.extruding])
    first = extruding & (tp.layer == np.nanmin(tp.layer[extruding]))
    lo, hi = tp.pos[first, :2].min(axis=0), tp.pos[first, :2].max(axis=0)
    lines = [ln for ln in _lines(cube_result) if ln.strip().startswith("G29 A1")]
    assert len(lines) == 1
    m = re.fullmatch(rf"\s*G29 A1 X{NUM} Y{NUM} I{NUM} J{NUM}", lines[0])
    assert m is not None, lines[0]
    x, y, i, j = (float(g) for g in m.groups())
    assert x == pytest.approx(lo[0], abs=1e-5)
    assert y == pytest.approx(lo[1], abs=1e-5)
    assert i == pytest.approx(hi[0] - lo[0], abs=1e-5)
    assert j == pytest.approx(hi[1] - lo[1], abs=1e-5)


def test_textured_pei_offset_present(cube_result: GcodeResult) -> None:
    """The textured PEI plate gets the ``G29.1 Z-0.02`` offset."""
    assert any(ln.split(";")[0].strip() == "G29.1 Z-0.02" for ln in _lines(cube_result))


def test_smooth_pei_has_no_offset(cube_toolpath: Toolpath, a1_mini: MachineConfig) -> None:
    """The smooth PEI plate does not emit ``G29.1``."""
    result = generate_gcode(
        cube_toolpath, machine=a1_mini, settings=PostSettings(), plate_type="smooth_pei"
    )
    assert not any(ln.startswith("G29.1") for ln in _lines(result))
    assert any(ln.strip().startswith("G29 A1") for ln in _lines(result))


# ---------------------------------------------------------------------------- extrusion


def test_layer_count(cube_result: GcodeResult) -> None:
    """The layer count equals the CHANGE_LAYER lines and is 50 for the 10 mm cube."""
    assert cube_result.layer_count == _lines(cube_result).count("; CHANGE_LAYER") == 50


def test_layer_numbers_run_one_to_fifty(cube_result: GcodeResult) -> None:
    """``M73 L`` runs 1..50 in order."""
    values = [int(m.group(1)) for m in re.finditer(r"^M73 L(\d+)", cube_result.text, re.M)]
    assert values == list(range(1, 51))


def test_layer_z_heights_increase(cube_result: GcodeResult) -> None:
    """Each layer's ``; Z_HEIGHT`` rises and the last equals the max Z."""
    z = [float(v) for v in re.findall(r"^; Z_HEIGHT: (\S+)", cube_result.text, re.M)]
    assert z == sorted(z)
    assert len(set(z)) == len(z)
    assert z[-1] == pytest.approx(cube_result.max_z_mm, abs=1e-3)


def test_extruded_volume_matches_toolpath(
    cube_result: GcodeResult, cube_toolpath: Toolpath
) -> None:
    """Printing E values sum to deposited volume x flow ratio / filament area (1e-3 relative)."""
    settings = PostSettings()
    total_e = sum(_words(ln)["E"] for ln in _body(cube_result) if _is_printing(ln))
    expected = cube_toolpath.deposited_volume() * settings.flow_ratio / settings.filament_area_mm2
    assert total_e == pytest.approx(expected, rel=1e-3)


def test_retractions_are_balanced(cube_result: GcodeResult) -> None:
    """Retract and deretract lengths cancel (the final retract may stay open)."""
    body = _body(cube_result)
    out = sum(1 for ln in body if ln.startswith("G1 E-0.8 "))
    back = sum(1 for ln in body if re.match(r"G1 E0\.8 ", ln))
    assert out >= 1
    assert out - back in (0, 1)


def test_result_filament_consistency(cube_result: GcodeResult) -> None:
    """Filament mm, mm3 and g agree with each other and with the 1.75 mm / 1.24 g/cm3 settings."""
    s = PostSettings()
    assert cube_result.filament_mm * s.filament_area_mm2 == pytest.approx(
        cube_result.filament_mm3, rel=1e-9
    )
    assert cube_result.filament_g == pytest.approx(
        cube_result.filament_mm3 / 1000.0 * s.filament_density_g_cm3, rel=1e-9
    )
    assert cube_result.filament_mm3 > 0


def test_result_numbers_are_plausible(cube_result: GcodeResult, cube_toolpath: Toolpath) -> None:
    """Volume equals the toolpath's deposit x flow ratio; time and max Z are positive and sane."""
    assert cube_result.filament_mm3 == pytest.approx(
        cube_toolpath.deposited_volume() * PostSettings().flow_ratio, rel=1e-9
    )
    assert cube_result.estimated_time_s > 0
    assert cube_result.max_z_mm == pytest.approx(10.0, abs=1e-3)


# ---------------------------------------------------------------------------- feeds and moves


def test_axis_speed_limits_respected(cube_result: GcodeResult) -> None:
    """Per move, the X/Y component is <= 500 mm/s and the Z component <= 30 mm/s."""
    moves = _walk(_body(cube_result))
    assert len(moves) > 1000
    for length, (dx, dy, dz), words in moves:
        feed = words["F"]
        assert abs(dz) / length * feed <= 30.0 * SLACK
        assert abs(dx) / length * feed <= 500.0 * SLACK
        assert abs(dy) / length * feed <= 500.0 * SLACK


def test_body_moves_stay_on_the_bed(cube_result: GcodeResult) -> None:
    """No body coordinate leaves X 0..180, Y 0..180, Z 0..180."""
    for line in _body(cube_result):
        if not line.startswith("G1 "):
            continue
        for axis, value in _words(line).items():
            if axis in "XYZ":
                assert 0.0 <= value <= 180.0, line


def test_first_moves_go_across_then_down(cube_result: GcodeResult) -> None:
    """The first two body moves are ``G1 X Y`` at the start height, then ``G1 Z``."""
    moves = [ln for ln in _body(cube_result) if ln.startswith("G1 ")]
    assert re.match(r"G1 X\S+ Y\S+ F\d+$", moves[0])
    assert re.match(r"G1 Z\S+ F\d+$", moves[1])
    assert _words(moves[1])["Z"] <= 5.0


def test_feed_at_first_approach_is_within_limits(cube_result: GcodeResult) -> None:
    """The first move across is at most the slower of the X and Y limits (500 mm/s)."""
    first = next(ln for ln in _body(cube_result) if ln.startswith("G1 "))
    assert _words(first)["F"] / 60.0 <= 500.0 + 1e-6


# ---------------------------------------------------------------------------- retraction


def test_retraction_always_undone_before_printing(cube_result: GcodeResult) -> None:
    """Every ``G1 E-0.8`` is followed by ``G1 E0.8`` before the next printing move."""
    pending = False
    for line in _body(cube_result):
        if line.startswith("G1 E-0.8 "):
            assert not pending, "double retract"
            pending = True
        elif re.match(r"G1 E0\.8 ", line):
            assert pending, "deretract without retract"
            pending = False
        elif _is_printing(line):
            assert not pending, f"printing while retracted: {line}"


def test_short_travels_are_not_retracted(cube_result: GcodeResult) -> None:
    """A retract only precedes a travel run of at least 1 mm (XY)."""
    pos: dict[str, float] = {}
    run = 0.0
    retracted_in_run = False
    checked = 0
    for line in _body(cube_result):
        if not line.startswith("G1 "):
            continue
        w = _words(line)
        if "E" in w and w["E"] < 0:
            retracted_in_run = True
            continue
        if "E" in w:  # deretract or printing ends the run
            if retracted_in_run:
                assert run >= 1.0 - 1e-3
                checked += 1
            run, retracted_in_run = 0.0, False
        else:
            if len(pos) == 3 and "X" in pos:
                nx, ny = w.get("X", pos["X"]), w.get("Y", pos["Y"])
                run += math.hypot(nx - pos["X"], ny - pos["Y"])
        pos.update({k: v for k, v in w.items() if k in "XYZ"})
        if "E" in w:
            continue
    assert checked > 0


def test_travel_below_one_mm_not_retracted(a1_mini: MachineConfig) -> None:
    """A synthetic 0.5 mm hop between two beads has no retract; a 5 mm one does."""
    for gap, expect in ((0.5, False), (5.0, True)):
        b = ToolpathBuilder()
        b.extrude(
            [[50, 50, 0.2], [60, 50, 0.2]],
            width=0.42,
            height=0.2,
            feed=50,
            feature=Feature.OUTER_WALL,
            layer=0,
        )
        b.extrude(
            [[60, 50 + gap, 0.2], [50, 50 + gap, 0.2]],
            width=0.42,
            height=0.2,
            feed=50,
            feature=Feature.OUTER_WALL,
            layer=0,
        )
        result = generate_gcode(
            b.build(), machine=a1_mini, settings=PostSettings(), plate_type="textured_pei"
        )
        body = _body(result)
        # The end-of-print retract and wipe (Q-04) is a retraction too: count only the
        # ones before it, which are the travel retractions this test is about.
        end = next(i for i, ln in enumerate(body) if ln.startswith("; end of printing"))
        assert "; WIPE_START" in body[end:]
        has_retract = any(ln.startswith("G1 E-0.8 ") for ln in body[:end])
        assert has_retract is expect, gap


# Regression: retract/deretract set the modal F, so the next move must restate its own.
def test_printing_feed_survives_retraction(a1_mini: MachineConfig) -> None:
    """After a retract/deretract (which set F themselves) printing runs at its planned feed."""
    b = ToolpathBuilder()
    for y in (50.0, 60.0):  # travel feed == print feed, so no new F is needed on the travel
        b.extrude(
            [[50, y, 0.2], [60, y, 0.2]],
            width=0.42,
            height=0.2,
            feed=50,
            feature=Feature.OUTER_WALL,
            layer=0,
            travel_feed=50,
        )
    result = generate_gcode(
        b.build(),
        machine=a1_mini,
        settings=dataclasses.replace(PostSettings(), slow_down_layer_time_s=0.0),
        plate_type="textured_pei",
    )
    feed = 0.0  # modal F, mm/min, as the printer sees it
    printing_feeds = []
    for line in _body(result):
        if not line.startswith("G1 "):
            continue
        feed = _words(line).get("F", feed)
        if _is_printing(line):
            printing_feeds.append(feed)
    assert printing_feeds
    assert printing_feeds == [pytest.approx(3000.0, abs=1.0)] * len(printing_feeds)


# ---------------------------------------------------------------------------- fan, temp, accel


def test_fan_off_on_first_layer_only(cube_result: GcodeResult) -> None:
    """Layer 1 has ``M106 S0``; every later layer sets a non-zero fan."""
    layers = _layers(_body(cube_result))
    assert len(layers) == 50
    assert "M106 S0" in layers[0]
    for layer in layers[1:]:
        speeds = [int(m.group(1)) for ln in layer if (m := re.fullmatch(r"M106 S(\d+)", ln))]
        assert speeds
        assert speeds[0] > 0


def test_wave_overhang_gets_full_fan(a1_mini: MachineConfig) -> None:
    """A wave-overhang move prints at 100 % fan, then the layer's fan comes back."""
    b = ToolpathBuilder()
    b.extrude(
        [[50, 50, 0.2], [60, 50, 0.2]],
        width=0.42,
        height=0.2,
        feed=50,
        feature=Feature.OUTER_WALL,
        layer=0,
    )
    b.travel_to([[60, 55, 0.4]], feed=100, layer=0)
    b.extrude(
        [[60, 55, 0.4], [70, 55, 0.4]],
        width=0.46,
        height=0.4,
        feed=2,
        feature=Feature.WAVE_OVERHANG,
        layer=0,
    )
    b.travel_to([[70, 60, 0.4]], feed=100, layer=0)
    b.extrude(
        [[70, 60, 0.4], [80, 60, 0.4]],
        width=0.42,
        height=0.2,
        feed=50,
        feature=Feature.SOLID_INFILL,
        layer=0,
    )
    result = generate_gcode(
        b.build(), machine=a1_mini, settings=PostSettings(), plate_type="textured_pei"
    )
    body = _body(result)
    first = body.index("; FEATURE: Wave overhang")
    assert "M106 S255" in body[max(first - 5, 0) : first]
    assert "M106 S0" in body[first:]  # layer 0's fan is off; restored after the waves


def test_support_wall_feature_round_trips(a1_mini: MachineConfig) -> None:
    """An export names the support wall, and the reader maps it back (acceptance)."""
    b = ToolpathBuilder()
    b.extrude(
        [[50, 50, 0.2], [60, 50, 0.2]],
        width=0.42,
        height=0.2,
        feed=50,
        feature=Feature.SUPPORT_WALL,
        layer=0,
    )
    result = generate_gcode(
        b.build(), machine=a1_mini, settings=PostSettings(), plate_type="textured_pei"
    )
    assert "; FEATURE: Support wall" in result.text
    read = read_gcode(result.text.splitlines())
    assert (read.toolpath.feature == Feature.SUPPORT_WALL).any()
    assert read.warnings == ()


def test_second_layer_temperatures_and_acceleration(cube_result: GcodeResult) -> None:
    """The second layer sets nozzle 220, bed 65 and acceleration 6000; the first does not."""
    layers = _layers(_body(cube_result))
    for line in ("M104 S220", "M140 S65", "M204 S6000"):
        assert line in layers[1]
        assert line not in layers[0]
        assert not any(line in layer for layer in layers[2:])


def test_first_layer_prelude(cube_result: GcodeResult) -> None:
    """Before the first layer: first-layer acceleration and a wait for the nozzle."""
    body = _body(cube_result)
    prelude = body[: body.index("; CHANGE_LAYER")]
    assert "M204 S500" in prelude
    assert "M109 S220" in prelude


def test_layer_change_template_per_layer(cube_result: GcodeResult) -> None:
    """Each layer has the M991 notify line with its zero-based index."""
    found = re.findall(r"^M991 S0 P(\d+)", cube_result.text, re.M)
    assert [int(v) for v in found] == list(range(50))


def test_progress_is_monotonic(cube_result: GcodeResult) -> None:
    """``M73 P`` percentages never decrease and end at 100."""
    p = [int(m.group(1)) for m in re.finditer(r"^M73 P(\d+) R", cube_result.text, re.M)]
    assert p == sorted(p)
    assert p[0] == 0
    assert p[-1] == 100


# ---------------------------------------------------------------------------- slow-down


def test_small_cube_layers_take_at_least_the_minimum_time(cube_result: GcodeResult) -> None:
    """Each layer's printing time is >= 8 s, unless its extrusion feeds sit at the 20 mm/s floor."""
    s = PostSettings()
    for layer in _layers(_body(cube_result)):
        total = 0.0
        speeds = []
        for length, _d, words in _walk(layer_with_context(layer)):
            if words.get("E", 0.0) > 0:
                total += length / words["F"]
                speeds.append(words["F"])
        # rounding of F to whole mm/min and E-less tiny segments: 1 % slack
        floor_hit = bool(speeds) and min(speeds) <= s.slow_down_min_speed_mm_s + 1e-2
        assert total >= s.slow_down_layer_time_s * 0.99 or floor_hit


def layer_with_context(layer: list[str]) -> list[str]:
    """A layer's lines, preceded by a synthetic start position so ``_walk`` has a baseline.

    The first printing line of a layer does not repeat every axis, and the previous layer's
    position is not known here, so only moves from the second absolute position on are timed.
    """
    return ["G1 X0 Y0 Z0 F600", *layer]


def _slow_inputs(
    feeds: list[float], lengths: list[float], extruding: list[bool], labels: list[float]
) -> tuple[NDArray[np.float64], NDArray[np.float64], NDArray[np.bool_], NDArray[np.float64]]:
    return (
        np.array(feeds, dtype=np.float64),
        np.array(lengths, dtype=np.float64),
        np.array(extruding, dtype=np.bool_),
        np.array(labels, dtype=np.float64),
    )


def test_slow_small_layers_scales_to_target_time() -> None:
    """A 4 s layer is slowed proportionally to 8 s."""
    args = _slow_inputs([50, 50], [100, 100], [True, True], [0, 0])
    out = _slow_small_layers(*args, PostSettings())
    assert out.tolist() == pytest.approx([25.0, 25.0], abs=1e-9)


def test_slow_small_layers_respects_minimum_speed() -> None:
    """Very short layers are slowed only down to the 20 mm/s floor."""
    args = _slow_inputs([50, 50], [10, 10], [True, True], [0, 0])
    out = _slow_small_layers(*args, PostSettings())
    assert out.tolist() == pytest.approx([20.0, 20.0], abs=1e-9)


def test_slow_small_layers_never_speeds_up() -> None:
    """A move already below the floor keeps its feed."""
    args = _slow_inputs([10, 50], [5, 5], [True, True], [0, 0])
    out = _slow_small_layers(*args, PostSettings())
    assert out[0] == pytest.approx(10.0)
    assert out[1] == pytest.approx(20.0)


def test_slow_small_layers_leaves_travel_and_long_layers() -> None:
    """Travel moves keep their feed; a layer already >= 8 s is untouched."""
    args = _slow_inputs([300, 50, 50], [10, 10, 1000], [False, True, True], [0, 0, 1])
    out = _slow_small_layers(*args, PostSettings())
    assert out[0] == pytest.approx(300.0)
    assert out[1] == pytest.approx(20.0)  # layer 0 (10 mm / 50) is short
    assert out[2] == pytest.approx(50.0)  # layer 1 takes 20 s


def test_slow_small_layers_disabled_and_pure() -> None:
    """A target of 0 changes nothing, and the input array is never modified."""
    args = _slow_inputs([50, 50], [10, 10], [True, True], [0, 0])
    before = args[0].copy()
    out = _slow_small_layers(*args, dataclasses.replace(PostSettings(), slow_down_layer_time_s=0.0))
    assert out.tolist() == before.tolist()
    _slow_small_layers(*args, PostSettings())
    assert args[0].tolist() == before.tolist()


@pytest.mark.parametrize(
    ("index", "seconds", "expected"),
    [
        (0, 1.0, 0.0),  # first layer: off
        (0, 100.0, 0.0),
        (1, 1.0, 80.0),  # fast layer: max
        (1, 8.0, 80.0),  # boundary: max
        (1, 44.0, 70.0),  # halfway between 8 s and 80 s: halfway between 80 % and 60 %
        (1, 80.0, 60.0),  # boundary: min
        (1, 500.0, 60.0),  # slow layer: min
        (7, 26.0, 75.0),  # a quarter of the way
    ],
)
def test_fan_percent_rule(index: int, seconds: float, expected: float) -> None:
    """The fan follows the documented off / max / linear / min rule."""
    assert _fan_percent(index, seconds, PostSettings()) == pytest.approx(expected, abs=1e-9)


def test_fan_percent_off_first_layers_and_degenerate_range() -> None:
    """``fan_off_first_layers`` is honoured, and slow <= fast gives the max speed."""
    s = dataclasses.replace(PostSettings(), fan_off_first_layers=2)
    assert _fan_percent(1, 1.0, s) == 0.0
    assert _fan_percent(2, 1.0, s) == 80.0
    flat = dataclasses.replace(PostSettings(), fan_cooling_layer_time_s=8.0)
    assert _fan_percent(1, 100.0, flat) == 80.0


# ---------------------------------------------------------------------------- PostSettings


def test_from_values_with_catalog_defaults_equals_defaults() -> None:
    """Catalog defaults reproduce ``PostSettings()`` for every field the catalog has."""
    values = {key: BUILTIN_CATALOG[key].default for key in BUILTIN_CATALOG}
    built = PostSettings.from_values(values)
    default = PostSettings()
    shared = [f.name for f in dataclasses.fields(PostSettings) if f.name in BUILTIN_CATALOG]
    assert len(shared) >= 10
    for name in shared:
        assert getattr(built, name) == pytest.approx(getattr(default, name)), name


def test_from_values_empty_and_unknown_keys() -> None:
    """Missing keys keep defaults; unknown keys are ignored."""
    assert PostSettings.from_values({}) == PostSettings()
    assert PostSettings.from_values({"no_such_setting": 3}) == PostSettings()


def test_from_values_converts_types() -> None:
    """Ints become floats, except ``fan_off_first_layers`` which stays an int."""
    s = PostSettings.from_values({"nozzle_temp_c": 230, "fan_off_first_layers": 3.0})
    assert s.nozzle_temp_c == 230.0
    assert isinstance(s.nozzle_temp_c, float)
    assert s.fan_off_first_layers == 3
    assert isinstance(s.fan_off_first_layers, int)


@pytest.mark.parametrize("bad", [True, "220", [220], (220,)])
def test_from_values_rejects_wrong_value_types(bad: object) -> None:
    """A bool, str or other non-number value raises ``TypeError``."""
    with pytest.raises(TypeError):
        PostSettings.from_values({"nozzle_temp_c": bad})


@pytest.mark.parametrize("bad", [None, 5, "abc", [("nozzle_temp_c", 1)]])
def test_from_values_rejects_non_mapping(bad: object) -> None:
    """A non-mapping raises ``TypeError``."""
    with pytest.raises(TypeError):
        PostSettings.from_values(bad)


def test_filament_area() -> None:
    """The 1.75 mm filament has a cross-section of pi * 0.875^2 mm2."""
    assert PostSettings().filament_area_mm2 == pytest.approx(math.pi * 0.875**2, abs=1e-9)


# ---------------------------------------------------------------------------- errors


def _bead(b: ToolpathBuilder, pts: list[list[float]]) -> None:
    b.extrude(pts, width=0.42, height=0.2, feed=50, feature=Feature.OUTER_WALL, layer=0)


def test_vertex_off_the_bed_is_blocked(a1_mini: MachineConfig) -> None:
    """A vertex at X=200 raises ``PostError`` mentioning 'export blocked'."""
    b = ToolpathBuilder()
    _bead(b, [[100, 100, 0.2], [200, 100, 0.2]])
    with pytest.raises(PostError, match="export blocked"):
        generate_gcode(
            b.build(), machine=a1_mini, settings=PostSettings(), plate_type="textured_pei"
        )


def test_travel_only_toolpath_has_nothing_to_print(a1_mini: MachineConfig) -> None:
    """A toolpath with no extrusion raises ``PostError`` saying there is nothing to print."""
    b = ToolpathBuilder()
    b.travel_to([[10, 10, 5], [50, 50, 5]], feed=100)
    with pytest.raises(PostError, match="nothing to print"):
        generate_gcode(
            b.build(), machine=a1_mini, settings=PostSettings(), plate_type="textured_pei"
        )


def test_empty_toolpath_has_nothing_to_print(a1_mini: MachineConfig) -> None:
    """An empty toolpath raises ``PostError``."""
    with pytest.raises(PostError):
        generate_gcode(
            Toolpath.empty(), machine=a1_mini, settings=PostSettings(), plate_type="textured_pei"
        )


def test_unknown_machine_templates_raise() -> None:
    """Built-in templates for an unknown machine id raise ``PostError``."""
    with pytest.raises(PostError, match="nope"):
        GcodeTemplates.builtin("nope")


def test_builtin_templates_load() -> None:
    """The A1 mini templates load as non-empty text."""
    t = GcodeTemplates.builtin("bambu_a1_mini")
    assert t.start.strip()
    assert t.end.strip()
    assert t.layer_change.strip()


@pytest.mark.parametrize(
    "templates",
    [
        GcodeTemplates(start="M1 S{no_such_variable}", end="", layer_change=""),
        GcodeTemplates(start="", end="[no_such_variable]", layer_change=""),
        GcodeTemplates(start="", end="", layer_change="M73 L{no_such_variable}"),
        GcodeTemplates(start="{if layer_num}", end="", layer_change=""),
    ],
)
def test_bad_template_is_a_post_error(
    cube_toolpath: Toolpath, a1_mini: MachineConfig, templates: GcodeTemplates
) -> None:
    """An unknown variable or malformed template is reported as ``PostError``."""
    with pytest.raises(PostError, match="template"):
        generate_gcode(
            cube_toolpath,
            machine=a1_mini,
            settings=PostSettings(),
            plate_type="textured_pei",
            templates=templates,
        )


def test_custom_templates_are_used(cube_toolpath: Toolpath, a1_mini: MachineConfig) -> None:
    """Custom templates replace the built-in ones, and variables are filled in."""
    templates = GcodeTemplates(
        start="; custom start T{nozzle_temperature[0]}",
        end="; custom end",
        layer_change="; layer {layer_num}",
    )
    result = generate_gcode(
        cube_toolpath,
        machine=a1_mini,
        settings=PostSettings(),
        plate_type="textured_pei",
        templates=templates,
    )
    lines = _lines(result)
    assert "; custom start T220" in lines
    assert "; custom end" in lines
    assert "; layer 49" in lines
    assert "G29 A1" not in result.text


# ---------------------------------------------------------------------------- write_gcode_file


def test_write_gcode_file_exact_ascii(tmp_path: Path, cube_result: GcodeResult) -> None:
    """The file holds exactly the text as ASCII and no temp file is left behind."""
    path = tmp_path / "cube.gcode"
    write_gcode_file(path, cube_result)
    assert path.read_bytes() == cube_result.text.encode("ascii")
    assert [p.name for p in tmp_path.iterdir()] == ["cube.gcode"]


def test_write_gcode_file_replaces_existing(tmp_path: Path, cube_result: GcodeResult) -> None:
    """Writing over an existing file replaces it completely, leaving no temp file."""
    path = tmp_path / "cube.gcode"
    path.write_text("old" * 100_000)
    write_gcode_file(path, cube_result)
    assert path.read_bytes() == cube_result.text.encode("ascii")
    assert len(list(tmp_path.iterdir())) == 1


def test_write_gcode_file_replaces_non_ascii(tmp_path: Path) -> None:
    """Characters outside ASCII are written as ``?`` rather than failing."""
    result = GcodeResult("; caf\u00e9\n", 1, 0.0, 0.0, 0.0, 0.0, 0.0)
    path = tmp_path / "x.gcode"
    write_gcode_file(path, result)
    assert path.read_bytes() == b"; caf?\n"


def test_write_gcode_file_unwritable_location(tmp_path: Path, cube_result: GcodeResult) -> None:
    """A path under a regular file raises ``PostError`` (and mentions the file name)."""
    blocker = tmp_path / "blocker"
    blocker.write_text("x")
    with pytest.raises(PostError, match=r"out\.gcode"):
        write_gcode_file(blocker / "out.gcode", cube_result)


# ------------------------------------------------------- S10: collisions block export


def _through_tower_toolpath() -> Toolpath:
    """A 10 x 10 x 5 mm tower, then a travel at z=2 straight through it."""
    b = ToolpathBuilder()
    for k, z in enumerate(np.arange(0.2, 5.0 + 1e-9, 0.2)):
        b.extrude(
            [[50, 50, z], [60, 50, z], [60, 60, z], [50, 60, z], [50, 50, z]],
            width=0.42,
            height=0.2,
            feed=50,
            feature=Feature.OUTER_WALL,
            layer=float(k),
        )
    b.travel_to([[30, 55, 6.0], [30, 55, 2.0], [75, 55, 2.0]], feed=100, layer=1000.0)
    return b.build()


def test_export_is_blocked_when_a_travel_hits_printed_material(a1_mini: MachineConfig) -> None:
    """A travel through a printed tower stops the export with a readable reason (S10)."""
    with pytest.raises(PostError, match="export blocked") as excinfo:
        generate_gcode(
            _through_tower_toolpath(),
            machine=a1_mini,
            settings=PostSettings(),
            plate_type="textured_pei",
        )
    assert "hit printed material" in str(excinfo.value)


# ---------------------------------------------------------------------------- end-of-print tune


def _end_block(result: GcodeResult) -> list[str]:
    """Lines from the end-template marker to the end of the file."""
    lines = _lines(result)
    return lines[lines.index(END_START) :]


def test_tune_after_end_template_before_progress_100(cube_result: GcodeResult) -> None:
    """The default tune sits between the end template and ``M73 P100 R0``.

    It is wrapped as in Bambu's own end G-code: the A1 mini plays notes through
    its stepper motors, which the end template has already turned off, so the
    tune turns them on (``M17``), waits, plays, waits and turns them off again.
    """
    block = _end_block(cube_result)
    idx = [i for i, ln in enumerate(block) if ln.startswith("M1006")]
    assert len(idx) == 6  # S1, four steps, W
    assert block[idx[0]] == "M1006 S1"
    assert block[idx[-1]] == "M1006 W"
    assert idx == list(range(idx[0], idx[-1] + 1))
    assert block[idx[0] - 2 : idx[0]] == ["M17", "M400 S1"]
    assert block[idx[-1] + 1 : idx[-1] + 4] == ["M400 S1", "M18 X Y Z", "M73 P100 R0"]
    assert idx[0] > 3  # the end template precedes the tune


def test_empty_tune_writes_no_m1006(
    cube_toolpath: Toolpath, a1_mini: MachineConfig, cube_result: GcodeResult
) -> None:
    """An empty ``end_tune`` leaves no M1006 line in the end block."""
    result = generate_gcode(
        cube_toolpath,
        machine=a1_mini,
        settings=PostSettings(end_tune=""),
        plate_type="textured_pei",
    )
    block = _end_block(result)
    assert not any("M1006" in ln for ln in block)
    assert "M73 P100 R0" in block
    assert len(result.text) < len(cube_result.text)


def test_from_values_end_tune() -> None:
    """``end_tune`` is taken from values, defaulted when missing, and must be text."""
    assert PostSettings.from_values({"end_tune": "1/2"}).end_tune == "1/2"
    assert PostSettings.from_values({"end_tune": ""}).end_tune == ""
    assert PostSettings.from_values({}).end_tune == PostSettings().end_tune


@pytest.mark.parametrize("bad", [5, 1.5, True, ["1/2"]])
def test_from_values_end_tune_must_be_text(bad: object) -> None:
    with pytest.raises(TypeError):
        PostSettings.from_values({"end_tune": bad})


@pytest.mark.parametrize("bad", ["37/7\nG28", "M112", "200/7", "37/0"])
def test_invalid_tune_is_a_post_error(
    cube_toolpath: Toolpath, a1_mini: MachineConfig, bad: str
) -> None:
    """A tune that doesn't parse stops export with a message naming the tune."""
    with pytest.raises(PostError, match="tune"):
        generate_gcode(
            cube_toolpath,
            machine=a1_mini,
            settings=PostSettings(end_tune=bad),
            plate_type="textured_pei",
        )


def test_custom_gcode_review_fixes() -> None:
    """SEC-045: heater limits, control characters and template blowups."""
    from anticline.machine.configfile import builtin_machine_configs
    from anticline.model.project import Plate
    from anticline.post.bambu import PostError, PostSettings, generate_gcode
    from anticline.settings.catalog import BUILTIN_CATALOG
    from anticline.settings.schema import SettingError
    from anticline.slicing.planner import SliceSettings, slice_plate
    from anticline.ui.startup import load_dev_models

    d = BUILTIN_CATALOG["machine_start_gcode"]
    for bad in ("a\x1bb", "a\x9bb", "a\u202eb"):
        with pytest.raises(SettingError):
            d.coerce(bad)
    tp = slice_plate(Plate(bodies=(load_dev_models()[0][0],)), SliceSettings()).toolpath
    machine = builtin_machine_configs()["bambu_a1_mini"]
    for text in ("M104 S400\n", "{" + "!" * 5000 + "1}\n"):
        with pytest.raises(PostError):
            generate_gcode(
                tp,
                machine=machine,
                settings=PostSettings(machine_start_gcode=text),
                plate_type="textured_pei",
            )
