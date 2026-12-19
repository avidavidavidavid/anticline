"""Tests for the end-of-print retract and wipe (print-quality issue Q-04).

Spec: ``docs/test-prints/print-quality.md`` (Q-04) and the docstring of
``anticline.post.bambu._end_retract_and_wipe``. When retraction is on and the print's last
move is an extrusion, the body ends with::

    ; end of printing: ...
    ; WIPE_START
    G1 E-<retraction_length> F<retraction_speed * 60>
    G1 X.. Y.. Z.. F3000        (walk back along the last extrusions, wipe_distance_mm of XY)
    ; WIPE_END

right before ``; MACHINE_END_GCODE_START``. The reader skips what is between the two WIPE
markers, so re-reading our G-code gives back the printed toolpath.

Coordinates are written with 3 decimals, so positions are compared to ``TOL_MM``.
"""

from __future__ import annotations

import dataclasses
import re

import numpy as np
import pytest
from numpy.typing import NDArray

from anticline.machine.config import MachineConfig
from anticline.post.bambu import GcodeResult, PostSettings, generate_gcode
from anticline.post.reader import read_gcode
from anticline.toolpath.ir import Feature, Toolpath, ToolpathBuilder

START_END = "; MACHINE_START_GCODE_END"
END_START = "; MACHINE_END_GCODE_START"
TOL_MM = 1e-3
NUM = r"(-?\d+(?:\.\d+)?)"
WIPE_FEED = 3000  # END_WIPE_SPEED_MM_S (50) * 60

Point = tuple[float, float, float]


# ---------------------------------------------------------------------------- helpers


def _export(
    a1_mini: MachineConfig,
    lines: list[list[Point]],
    settings: PostSettings | None = None,
    *,
    air_print_lift_mm: float | None = None,
) -> GcodeResult:
    """Export a toolpath made of the given extruded polylines (travelling between them)."""
    b = ToolpathBuilder()
    for pts in lines:
        b.extrude(
            [list(p) for p in pts],
            width=0.42,
            height=0.2,
            feed=50,
            feature=Feature.OUTER_WALL,
            layer=0,
        )
    return generate_gcode(
        b.build(),
        machine=a1_mini,
        settings=settings or PostSettings(),
        plate_type="textured_pei",
        air_print_lift_mm=air_print_lift_mm,
    )


def _body(result: GcodeResult) -> list[str]:
    lines = result.text.splitlines()
    return lines[lines.index(START_END) + 1 : lines.index(END_START)]


def _block(result: GcodeResult) -> list[str]:
    """The end block: from the ``; end of printing`` comment to ``; WIPE_END``."""
    body = _body(result)
    start = next(i for i, ln in enumerate(body) if ln.startswith("; end of printing"))
    return body[start:]


def _wipe_points(result: GcodeResult) -> list[Point]:
    """XYZ of the wipe moves (between the WIPE markers, retraction excluded)."""
    block = _block(result)
    inside = block[block.index("; WIPE_START") + 1 : block.index("; WIPE_END")]
    points: list[Point] = []
    for line in inside:
        m = {k: float(v) for k, v in re.findall(rf"\b([XYZ]){NUM}", line)}
        if m:
            points.append((m["X"], m["Y"], m["Z"]))
    return points


def _xy_path_length(start: Point, points: list[Point]) -> float:
    path = np.array([start, *points])
    return float(np.hypot(*np.diff(path[:, :2], axis=0).T).sum())


def _dist_to_segment_xy(
    p: NDArray[np.float64], a: NDArray[np.float64], b: NDArray[np.float64]
) -> float:
    ab = b[:2] - a[:2]
    t = float(np.clip(np.dot(p[:2] - a[:2], ab) / np.dot(ab, ab), 0.0, 1.0))
    return float(np.linalg.norm(p[:2] - (a[:2] + t * ab)))


LINE_A: list[Point] = [(50.0, 50.0, 0.2), (60.0, 50.0, 0.2)]
LONG_LAST: list[Point] = [(60.0, 55.0, 0.2), (50.0, 55.0, 0.2)]  # 10 mm, ends at x=50


# ---------------------------------------------------------------------------- block layout


def test_block_order_and_position(a1_mini: MachineConfig) -> None:
    """Comment, WIPE_START, retraction, wipe moves, WIPE_END, then the end template."""
    result = _export(a1_mini, [LINE_A, LONG_LAST])
    lines = result.text.splitlines()
    block = _block(result)
    assert block[0].startswith("; end of printing")
    assert block[1] == "; WIPE_START"
    assert re.fullmatch(r"G1 E-0\.8 F1800", block[2])
    assert all(ln.startswith("G1 X") for ln in block[3:-1])
    assert len(block) > 4
    assert block[-1] == "; WIPE_END"
    # Immediately before the end template marker.
    assert lines[lines.index(END_START) - 1] == "; WIPE_END"
    assert result.text.count("; WIPE_START") == 1
    assert result.text.count("; WIPE_END") == 1


def test_wipe_moves_use_wipe_feed(a1_mini: MachineConfig) -> None:
    """Wipe moves run at 50 mm/s (F3000) and carry no E."""
    block = _block(_export(a1_mini, [LINE_A, LONG_LAST]))
    moves = block[3:-1]
    assert moves
    for line in moves:
        assert re.fullmatch(rf"G1 X{NUM} Y{NUM} Z{NUM} F{WIPE_FEED}", line), line


def test_retraction_follows_settings(a1_mini: MachineConfig) -> None:
    """Length and speed of the end retraction come from the settings."""
    settings = PostSettings(retraction_length_mm=1.5, retraction_speed_mm_s=45.0)
    block = _block(_export(a1_mini, [LINE_A, LONG_LAST], settings))
    assert block[2] == "G1 E-1.5 F2700"


# ---------------------------------------------------------------------------- wipe geometry


def test_wipe_length_equals_distance_on_long_last_line(a1_mini: MachineConfig) -> None:
    """A 10 mm last line and the 2 mm default: one move, 2 mm back from the line's end."""
    result = _export(a1_mini, [LINE_A, LONG_LAST])
    points = _wipe_points(result)
    assert len(points) == 1
    assert _xy_path_length(LONG_LAST[1], points) == pytest.approx(2.0, abs=TOL_MM)
    assert points[0] == pytest.approx((52.0, 55.0, 0.2), abs=TOL_MM)


@pytest.mark.parametrize("distance", [0.5, 2.0, 3.5, 9.0])
def test_wipe_length_follows_setting(a1_mini: MachineConfig, distance: float) -> None:
    """The wipe's XY length is ``wipe_distance_mm`` and ends on the last line."""
    result = _export(a1_mini, [LINE_A, LONG_LAST], PostSettings(wipe_distance_mm=distance))
    points = _wipe_points(result)
    assert _xy_path_length(LONG_LAST[1], points) == pytest.approx(distance, abs=TOL_MM)
    assert points[-1][0] == pytest.approx(50.0 + distance, abs=TOL_MM)
    assert points[-1][1] == pytest.approx(55.0, abs=TOL_MM)


def test_short_last_line_stops_at_its_start(a1_mini: MachineConfig) -> None:
    """A 0.5 mm last line: the wipe goes to its start and never back over the travel."""
    short: list[Point] = [(60.0, 55.0, 0.2), (60.5, 55.0, 0.2)]
    result = _export(a1_mini, [LINE_A, short])
    points = _wipe_points(result)
    assert points[-1] == pytest.approx((60.0, 55.0, 0.2), abs=TOL_MM)
    assert _xy_path_length(short[1], points) == pytest.approx(0.5, abs=TOL_MM)
    # Nothing on the travel from (60, 50) to (60, 55) (the y < 55 side) nor on line A.
    assert all(p[1] >= 55.0 - TOL_MM for p in points)


def test_wipe_follows_polyline_over_short_segments(a1_mini: MachineConfig) -> None:
    """Several short segments: the wipe retraces each vertex back, then cuts the last one."""
    poly: list[Point] = [
        (60.0, 55.0, 0.2),
        (60.0, 56.0, 0.2),
        (61.0, 56.0, 0.2),
        (61.0, 57.0, 0.2),
        (62.0, 57.0, 0.2),
    ]
    result = _export(a1_mini, [LINE_A, poly], PostSettings(wipe_distance_mm=2.5))
    points = _wipe_points(result)
    # Walking back from (62, 57): to (61, 57) [1.0], to (61, 56) [2.0], then 0.5 toward (60, 56).
    assert len(points) == 3
    assert points[0] == pytest.approx((61.0, 57.0, 0.2), abs=TOL_MM)
    assert points[1] == pytest.approx((61.0, 56.0, 0.2), abs=TOL_MM)
    assert points[2] == pytest.approx((60.5, 56.0, 0.2), abs=TOL_MM)
    assert _xy_path_length(poly[-1], points) == pytest.approx(2.5, abs=TOL_MM)


def test_wipe_stops_at_start_of_whole_polyline(a1_mini: MachineConfig) -> None:
    """A distance longer than the whole last extrusion run stops at the run's start."""
    poly: list[Point] = [(60.0, 55.0, 0.2), (60.0, 56.0, 0.2), (61.0, 56.0, 0.2)]
    result = _export(a1_mini, [LINE_A, poly], PostSettings(wipe_distance_mm=50.0))
    points = _wipe_points(result)
    assert points[-1] == pytest.approx((60.0, 55.0, 0.2), abs=TOL_MM)
    assert _xy_path_length(poly[-1], points) == pytest.approx(2.0, abs=TOL_MM)


def test_sloped_last_line_interpolates_z(a1_mini: MachineConfig) -> None:
    """A last line rising 1 mm over 10 mm: the wipe's end point has Z interpolated linearly."""
    sloped: list[Point] = [(60.0, 55.0, 0.2), (50.0, 55.0, 1.2)]
    result = _export(a1_mini, [LINE_A, sloped], PostSettings(wipe_distance_mm=4.0))
    points = _wipe_points(result)
    assert len(points) == 1
    # 4 mm of 10 back from the end (z = 1.2): z = 1.2 - 0.4.
    assert points[0] == pytest.approx((54.0, 55.0, 0.8), abs=TOL_MM)


def test_wipe_points_lie_on_last_extrusion_segments(a1_mini: MachineConfig) -> None:
    """Every wipe XY is on an already-printed segment of the last extrusion run."""
    poly: list[Point] = [
        (60.0, 55.0, 0.2),
        (62.0, 56.0, 0.2),
        (63.0, 58.0, 0.2),
        (66.0, 58.5, 0.2),
    ]
    result = _export(a1_mini, [LINE_A, poly], PostSettings(wipe_distance_mm=4.0))
    arr = np.array(poly, dtype=np.float64)
    points = _wipe_points(result)
    assert points
    for p in points:
        nearest = min(
            _dist_to_segment_xy(np.array(p), arr[i], arr[i + 1]) for i in range(len(arr) - 1)
        )
        assert nearest <= TOL_MM, p


# ---------------------------------------------------------------------------- off switches


def test_zero_wipe_distance_keeps_retraction_without_moves(a1_mini: MachineConfig) -> None:
    """``wipe_distance_mm=0``: the block retracts and has no wipe moves."""
    result = _export(a1_mini, [LINE_A, LONG_LAST], PostSettings(wipe_distance_mm=0.0))
    block = _block(result)
    assert block[1:] == ["; WIPE_START", "G1 E-0.8 F1800", "; WIPE_END"]
    assert _wipe_points(result) == []


def test_no_retraction_means_no_block(a1_mini: MachineConfig) -> None:
    """``retraction_length_mm=0``: no end block, no markers."""
    result = _export(a1_mini, [LINE_A, LONG_LAST], PostSettings(retraction_length_mm=0.0))
    assert "WIPE_START" not in result.text
    assert "WIPE_END" not in result.text
    assert not any(ln.startswith("; end of printing") for ln in _body(result))


def test_air_print_has_no_block(a1_mini: MachineConfig) -> None:
    """The air print does not extrude, so it gets no retract and wipe."""
    result = _export(a1_mini, [LINE_A, LONG_LAST], air_print_lift_mm=10.0)
    assert "WIPE_START" not in result.text
    assert "WIPE_END" not in result.text


def test_cube_export_has_the_block(cube_result: GcodeResult) -> None:
    """A real sliced cube ends with the block right before the end template."""
    lines = cube_result.text.splitlines()
    assert lines[lines.index(END_START) - 1] == "; WIPE_END"
    assert lines.count("; WIPE_START") == 1


# ---------------------------------------------------------------------------- settings


def test_wipe_distance_from_values() -> None:
    """The catalog's ``wipe_distance_mm`` reaches ``PostSettings``; the default is 2 mm."""
    assert PostSettings.from_values({"wipe_distance_mm": 3.5}).wipe_distance_mm == 3.5
    assert PostSettings.from_values({}).wipe_distance_mm == 2.0
    assert PostSettings().wipe_distance_mm == 2.0


# ---------------------------------------------------------------------------- reader


def _strip_block(lines: list[str]) -> list[str]:
    """The lines without WIPE_START..WIPE_END (inclusive)."""
    out: list[str] = []
    skipping = False
    for line in lines:
        if line == "; WIPE_START":
            skipping = True
        if not skipping:
            out.append(line)
        if line == "; WIPE_END":
            skipping = False
    return out


def test_reader_ignores_wipe_block_rows(a1_mini: MachineConfig) -> None:
    """Reading G-code with the block gives the same rows as without it."""
    lines = _export(a1_mini, [LINE_A, LONG_LAST]).text.splitlines()
    stripped = _strip_block(lines)
    assert len(stripped) < len(lines)
    with_block = read_gcode(lines)
    without = read_gcode(stripped)
    assert len(with_block.toolpath.pos) == len(without.toolpath.pos)
    assert np.array_equal(with_block.toolpath.pos, without.toolpath.pos)
    assert np.array_equal(with_block.toolpath.feature, without.toolpath.feature)
    assert np.array_equal(with_block.e_mm, without.e_mm)


def test_reader_retraction_count_ignores_block(a1_mini: MachineConfig) -> None:
    """The block's retraction is not counted; the travel retractions are."""
    for gap_line in (LONG_LAST, [(60.0, 52.0, 0.2), (50.0, 52.0, 0.2)]):
        result = _export(a1_mini, [LINE_A, gap_line])
        lines = result.text.splitlines()
        read = read_gcode(lines)
        body = _body(result)
        end = next(i for i, ln in enumerate(body) if ln.startswith("; end of printing"))
        expected = sum(1 for ln in body[:end] if re.fullmatch(r"G1 E-[\d.]+ F\d+", ln))
        assert read.retract_count == expected
        assert read.retract_count == read_gcode(_strip_block(lines)).retract_count


def test_reader_retraction_count_on_cube(cube_result: GcodeResult) -> None:
    """On the cube the reader's retract count excludes exactly the end block's one."""
    lines = cube_result.text.splitlines()
    body = lines[lines.index(START_END) + 1 : lines.index(END_START)]
    all_retracts = sum(1 for ln in body if re.fullmatch(r"G1 E-[\d.]+ F\d+", ln))
    assert read_gcode(lines).retract_count == all_retracts - 1


def test_cube_round_trip_gives_same_body(
    cube_result: GcodeResult, cube_toolpath: Toolpath, a1_mini: MachineConfig
) -> None:
    """Our cube G-code read back and exported again has the same body (as test_roundtrip)."""
    read = read_gcode(cube_result.text.splitlines()).toolpath
    close = np.abs(read.pos - cube_toolpath.pos[0]).max(axis=1) < 0.0011
    first = int(np.flatnonzero(close)[0])
    trimmed = dataclasses.replace(
        read,
        pos=read.pos[first:],
        tool_axis=read.tool_axis[first:],
        width=read.width[first:],
        height=read.height[first:],
        feed=read.feed[first:],
        feature=read.feature[first:],
        tool_id=read.tool_id[first:],
        region_id=read.region_id[first:],
        layer=read.layer[first:],
    )
    again = generate_gcode(
        trimmed, machine=a1_mini, settings=PostSettings(), plate_type="textured_pei"
    )
    original = _body(cube_result)
    rewritten = _body(again)
    assert len(original) == len(rewritten)
    # The end block is regenerated from the same last line, so it is identical too.
    assert _block(again)[:2] == _block(cube_result)[:2]
    assert np.array(_wipe_points(again)) == pytest.approx(
        np.array(_wipe_points(cube_result)), abs=TOL_MM
    )
    assert [ln for ln in original if ln.startswith(";")] == [
        ln for ln in rewritten if ln.startswith(";")
    ]
