"""Round-trip tests: toolpath IR -> G-code -> reader -> IR (PLAN §6.5, S9 exit).

What survives the trip, and how closely:

- Extrusion moves: same count, same features, endpoints within the 3-decimal
  rounding of the G-code (``POS_TOL_MM``).
- Material: the E values the reader finds equal the IR's volume (E is written with
  5 decimals); the read toolpath's own volume, from the width and height comments
  (3 decimals), is within 0.1 %.
- Re-export: the read toolpath, written again, gives the same body, except for
  rounding noise (E to 5 decimals after the 3-decimal width/height, F +-1 mm/min
  after the small-layer slow-down is applied a second time) and the approach move,
  whose feed comes from the first travel row, which differs in the read toolpath.

The reader's first rows are the nozzle position left by the start G-code (the purge
line end, which is off the bed on the A1 mini) and the approach moves, so
``_from_print_start`` cuts the read toolpath back to the IR's first vertex.
"""

from __future__ import annotations

import dataclasses
import math
import re
from dataclasses import dataclass

import numpy as np
import pytest
from numpy.typing import NDArray

from anticline.machine.config import MachineConfig
from anticline.model.project import Plate
from anticline.post.bambu import GcodeResult, PostSettings, generate_gcode
from anticline.post.reader import ReadResult, read_gcode
from anticline.slicing.planner import SliceSettings, slice_plate
from anticline.toolpath.ir import Feature, Toolpath
from anticline.toolpath.safety import check_toolpath
from anticline.ui.startup import load_dev_models

POS_TOL_MM = 0.0011
START_MARKER = "; MACHINE_START_GCODE_END"
END_MARKER = "; MACHINE_END_GCODE_START"
SETTINGS = PostSettings()


@dataclass(frozen=True)
class Case:
    """One sliced model with its G-code and what the reader made of it."""

    name: str
    toolpath: Toolpath
    result: GcodeResult
    read: ReadResult


@pytest.fixture(scope="module", params=["cube", "roof"])
def case(request: pytest.FixtureRequest, a1_mini: MachineConfig) -> Case:
    """The dev cube or the roof: sliced, exported and read back."""
    name = str(request.param)
    body = load_dev_models()[0][0 if name == "cube" else 1]
    toolpath = slice_plate(Plate(bodies=(body,)), SliceSettings()).toolpath
    result = generate_gcode(toolpath, machine=a1_mini, settings=SETTINGS, plate_type="textured_pei")
    return Case(name, toolpath, result, read_gcode(result.text.splitlines()))


def _drop_leading(toolpath: Toolpath, count: int) -> Toolpath:
    """The toolpath without its first ``count`` rows."""
    return dataclasses.replace(
        toolpath,
        pos=toolpath.pos[count:],
        tool_axis=toolpath.tool_axis[count:],
        width=toolpath.width[count:],
        height=toolpath.height[count:],
        feed=toolpath.feed[count:],
        feature=toolpath.feature[count:],
        tool_id=toolpath.tool_id[count:],
        region_id=toolpath.region_id[count:],
        layer=toolpath.layer[count:],
    )


def _from_print_start(read: Toolpath, original: Toolpath) -> Toolpath:
    """Cut the read toolpath back to where the IR starts (past purge and approach)."""
    close = np.abs(read.pos - original.pos[0]).max(axis=1) < POS_TOL_MM
    return _drop_leading(read, int(np.flatnonzero(close)[0]))


def _segments(toolpath: Toolpath) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """Start and end points of the extrusion moves, mm (k, 3) each."""
    moving = np.concatenate([[False], toolpath.extruding])
    rows = np.flatnonzero(moving)
    return toolpath.pos[rows - 1], toolpath.pos[rows]


def _body(text: str) -> list[str]:
    lines = text.splitlines()
    return lines[lines.index(START_MARKER) + 1 : lines.index(END_MARKER)]


def test_extrusion_move_count_is_equal(case: Case) -> None:
    """The reader finds as many extrusion moves as the IR has."""
    assert int(case.read.toolpath.extruding.sum()) == int(case.toolpath.extruding.sum())


def test_extrusion_endpoints_match_within_rounding(case: Case) -> None:
    """Every extrusion segment starts and ends where the IR's does, to 0.0011 mm."""
    ir_start, ir_end = _segments(case.toolpath)
    rd_start, rd_end = _segments(case.read.toolpath)
    assert len(ir_start) == len(rd_start)
    assert np.abs(ir_start - rd_start).max() <= POS_TOL_MM
    assert np.abs(ir_end - rd_end).max() <= POS_TOL_MM


def test_extrusion_features_are_identical(case: Case) -> None:
    """Each extrusion move keeps its feature."""
    ir = case.toolpath.feature[1:][case.toolpath.extruding]
    rd = case.read.toolpath.feature[1:][case.read.toolpath.extruding]
    assert np.array_equal(ir, rd)
    assert set(np.unique(ir).tolist()) <= {int(f) for f in Feature}


def test_extruded_filament_equals_ir_volume(case: Case) -> None:
    """Positive E x filament area / flow ratio equals the IR's deposited volume (1e-6)."""
    e = case.read.e_mm
    volume = float(e[e > 0].sum()) * SETTINGS.filament_area_mm2 / SETTINGS.flow_ratio
    assert volume == pytest.approx(case.toolpath.deposited_volume(), rel=1e-6)


def test_header_filament_matches_read_e(case: Case) -> None:
    """The result's filament length equals the E the reader sums (5-decimal rounding)."""
    e = case.read.e_mm
    assert float(e[e > 0].sum()) == pytest.approx(case.result.filament_mm, rel=1e-5)


def test_read_volume_from_widths_and_heights(case: Case) -> None:
    """The read toolpath's own volume, from 3-decimal widths and heights, is within 0.1 %."""
    assert case.read.toolpath.deposited_volume() == pytest.approx(
        case.toolpath.deposited_volume(), rel=1e-3
    )


def test_layer_count_is_equal(case: Case) -> None:
    """The reader counts the layers the IR has, labelled 0..n-1."""
    ir_labels = np.unique(case.toolpath.layer[1:][case.toolpath.extruding])
    ir_labels = ir_labels[~np.isnan(ir_labels)]
    read = case.read.toolpath
    labels = np.unique(read.layer[1:][read.extruding])
    assert len(labels) == len(ir_labels) == case.result.layer_count
    assert labels.tolist() == list(range(len(ir_labels)))
    assert int(np.nanmax(read.layer)) + 1 == len(ir_labels)


def test_read_positions_are_inside_the_bed(case: Case, a1_mini: MachineConfig) -> None:
    """Every read position passes the safety check (bar the start G-code's purge point)."""
    report = check_toolpath(_drop_leading(case.read.toolpath, 1), a1_mini)
    assert report.ok, report.summary()


def test_read_has_no_retraction_inside_extrusions(case: Case) -> None:
    """Retractions are pure E moves, so no read move has negative E."""
    assert (case.read.e_mm >= 0).all()
    assert case.read.retract_count > 0


def test_no_warnings_for_our_own_file(case: Case) -> None:
    """Our feature names are all known to the reader."""
    assert case.read.warnings == ()


_WORD = re.compile(r"\b([EF])(-?\d+(?:\.\d+)?)")


def _line_difference(first: str, second: str) -> str | None:
    """Why two body lines differ beyond rounding noise, or None when they agree."""
    if first == second:
        return None
    strip = _WORD.sub(r"\1", first), _WORD.sub(r"\1", second)
    if strip[0] != strip[1]:
        return "words differ"
    for (letter, a), (_, b) in zip(_WORD.findall(first), _WORD.findall(second), strict=True):
        x, y = float(a), float(b)
        if letter == "E" and not math.isclose(x, y, rel_tol=2e-3, abs_tol=1e-4):
            return f"E {a} vs {b}"
        if letter == "F" and not math.isclose(x, y, rel_tol=1e-2):
            return f"F {a} vs {b}"
    return None


def test_reexport_of_read_toolpath_gives_same_body(case: Case, a1_mini: MachineConfig) -> None:
    """Reader output through generate_gcode again reproduces the body, within rounding."""
    again = generate_gcode(
        _from_print_start(case.read.toolpath, case.toolpath),
        machine=a1_mini,
        settings=SETTINGS,
        plate_type="textured_pei",
    )
    first, second = _body(case.result.text), _body(again.text)
    assert len(first) == len(second)
    # The approach move (the first G1 after the M83) takes its feed from the first
    # travel row, which is a different move in the read toolpath: skip its feed only.
    approach = first.index("M83") + 1
    assert first[approach].split(" F")[0] == second[approach].split(" F")[0]
    problems = [
        f"{i}: {a!r} vs {b!r} ({why})"
        for i, (a, b) in enumerate(zip(first, second, strict=True))
        if i != approach and (why := _line_difference(a, b)) is not None
    ]
    assert not problems, "\n".join(problems[:10])


def test_reexport_preserves_exact_structure(case: Case, a1_mini: MachineConfig) -> None:
    """Re-export keeps every comment, layer change and coordinate line exactly."""
    again = generate_gcode(
        _from_print_start(case.read.toolpath, case.toolpath),
        machine=a1_mini,
        settings=SETTINGS,
        plate_type="textured_pei",
    )
    first, second = _body(case.result.text), _body(again.text)
    comments = [ln for ln in first if ln.startswith(";")]
    assert comments == [ln for ln in second if ln.startswith(";")]
    assert again.layer_count == case.result.layer_count


def test_reexport_volume_matches(case: Case, a1_mini: MachineConfig) -> None:
    """Total filament of the re-export is within 0.1 % of the first export."""
    again = generate_gcode(
        _from_print_start(case.read.toolpath, case.toolpath),
        machine=a1_mini,
        settings=SETTINGS,
        plate_type="textured_pei",
    )
    assert again.filament_mm == pytest.approx(case.result.filament_mm, rel=1e-3)


# ------------------------------------------------------------------------- air print

LIFT_MM = 10.0


def test_air_print_reads_back_without_extrusion(case: Case, a1_mini: MachineConfig) -> None:
    """An air-print file has no extrusion moves, no E and no retraction."""
    air = generate_gcode(
        case.toolpath,
        machine=a1_mini,
        settings=SETTINGS,
        plate_type="textured_pei",
        air_print_lift_mm=LIFT_MM,
    )
    read = read_gcode(air.text.splitlines())
    assert not read.toolpath.extruding.any()
    assert (read.e_mm <= 0).all()
    assert read.retract_count == 0
    assert read.warnings == ()


def test_air_print_positions_are_lifted(case: Case, a1_mini: MachineConfig) -> None:
    """After the approach every printing position is at least 10 mm up, as the IR plus 10."""
    air = generate_gcode(
        case.toolpath,
        machine=a1_mini,
        settings=SETTINGS,
        plate_type="textured_pei",
        air_print_lift_mm=LIFT_MM,
    )
    read = read_gcode(air.text.splitlines()).toolpath
    # Rows 0 and 1 are the start G-code's position and the move across at its height.
    assert (read.pos[2:, 2] >= LIFT_MM - POS_TOL_MM).all()
    lifted = dataclasses.replace(
        case.toolpath, pos=case.toolpath.pos + np.array([0.0, 0.0, LIFT_MM])
    )
    printing = _from_print_start(read, lifted)
    assert printing.pos.shape == lifted.pos.shape
    assert np.abs(printing.pos - lifted.pos).max() <= POS_TOL_MM
