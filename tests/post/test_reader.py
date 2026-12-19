"""Tests for the G-code reader (``anticline.post.reader``, S9) on small hand-written G-code."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

from anticline.post import reader
from anticline.post.reader import (
    FEATURE_BY_NAME,
    GcodeReadError,
    ReadResult,
    read_gcode,
    read_gcode_file,
)
from anticline.toolpath.ir import Feature

TOL = 1e-9
START = "; MACHINE_START_GCODE_END"
END = "; MACHINE_END_GCODE_START"


def _xyz(result: ReadResult) -> list[tuple[float, float, float]]:
    return [(float(p[0]), float(p[1]), float(p[2])) for p in result.toolpath.pos]


# ---------------------------------------------------------------------- positioning


def test_empty_input_gives_empty_toolpath() -> None:
    """No lines give an empty toolpath and no moves."""
    result = read_gcode([])
    assert len(result.toolpath) == 0
    assert len(result.e_mm) == 0
    assert result.retract_count == 0
    assert result.warnings == ()


def test_absolute_moves_and_start_row() -> None:
    """G90 moves record the targets, with row 0 at the starting position."""
    result = read_gcode(["G90", "G1 X10 Y5", "G1 Z2"])
    assert _xyz(result) == [(0, 0, 0), (10, 5, 0), (10, 5, 2)]
    assert result.toolpath.feature[0] == Feature.TRAVEL


def test_relative_moves_accumulate() -> None:
    """G91 moves are offsets from the current position."""
    result = read_gcode(["G91", "G1 X1 Y2", "G1 X1 Z0.5", "G90", "G1 X0"])
    assert _xyz(result) == [(0, 0, 0), (1, 2, 0), (2, 2, 0.5), (0, 2, 0.5)]


def test_g0_behaves_like_g1() -> None:
    """G0 and G1 produce the same rows."""
    a = read_gcode(["G0 X3 Y4 F3000", "G0 X5 E0.2"])
    b = read_gcode(["G1 X3 Y4 F3000", "G1 X5 E0.2"])
    assert _xyz(a) == _xyz(b)
    assert np.array_equal(a.toolpath.feature, b.toolpath.feature)
    assert np.array_equal(a.e_mm, b.e_mm)


def test_moves_without_xyz_change_add_no_row() -> None:
    """A move that leaves X, Y and Z unchanged records nothing."""
    result = read_gcode(["G1 X5", "G1 X5 F1200", "G1 E0.5", "G1 X5 Y0 Z0"])
    assert _xyz(result) == [(0, 0, 0), (5, 0, 0)]
    assert len(result.e_mm) == 1


def test_comments_blank_and_unknown_commands_are_skipped() -> None:
    """Comments, blank lines and unrelated codes change nothing."""
    result = read_gcode(["", "M104 S220", "M106 S255", "; just a note", "G1 X1 ; trailing", "  "])
    assert _xyz(result) == [(0, 0, 0), (1, 0, 0)]


def test_g92_sets_axes_without_moving() -> None:
    """G92 redefines the current position and adds no row."""
    result = read_gcode(["G92 X10 Y20 Z5", "G1 X11"])
    assert _xyz(result) == [(10, 20, 5), (11, 20, 5)]


def test_g28_without_axes_zeroes_all() -> None:
    """A bare G28 homes X, Y and Z to 0."""
    result = read_gcode(["G92 X5 Y6 Z7", "G28", "G1 Z1"])
    assert _xyz(result) == [(0, 0, 0), (0, 0, 1)]


def test_g28_with_axes_zeroes_only_those() -> None:
    """G28 X Y leaves Z alone."""
    result = read_gcode(["G92 X5 Y6 Z7", "G28 X Y", "G1 Z8"])
    assert _xyz(result) == [(0, 0, 7), (0, 0, 8)]


def test_g28_single_axis() -> None:
    """G28 Z homes only Z."""
    result = read_gcode(["G92 X5 Y6 Z7", "G28 Z", "G1 X6"])
    assert _xyz(result) == [(5, 6, 0), (6, 6, 0)]


# ---------------------------------------------------------------------------- extrusion


def test_absolute_e_becomes_deltas() -> None:
    """With M82 (the default) E is a running total, so rows get the differences."""
    result = read_gcode(["M82", "G1 X1 E1", "G1 X2 E3.5", "G1 X3 E3.5"])
    assert result.e_mm == pytest.approx([1.0, 2.5, 0.0], abs=TOL)


def test_relative_e_is_taken_as_is() -> None:
    """With M83 each E is already the amount for that move."""
    result = read_gcode(["M83", "G1 X1 E1", "G1 X2 E1", "G1 X3 E0.25"])
    assert result.e_mm == pytest.approx([1.0, 1.0, 0.25], abs=TOL)


def test_m82_after_m83_switches_back() -> None:
    """Switching modes mid-file is honoured."""
    result = read_gcode(["M83", "G1 X1 E1", "M82", "G92 E0", "G1 X2 E2", "G1 X3 E3"])
    assert result.e_mm == pytest.approx([1.0, 2.0, 1.0], abs=TOL)


def test_g92_e_resets_absolute_e() -> None:
    """G92 E0 restarts the absolute count."""
    result = read_gcode(["M82", "G1 X1 E5", "G92 E0", "G1 X2 E1"])
    assert result.e_mm == pytest.approx([5.0, 1.0], abs=TOL)


def test_extrusion_and_travel_features() -> None:
    """E > 0 makes an extrusion of the current feature; other moves are travel."""
    result = read_gcode(
        ["M83", "; FEATURE: Outer wall", "G1 X1", "G1 X2 E0.1", "G1 X3 E-0.5", "G1 X4 E0"]
    )
    feature = result.toolpath.feature.tolist()
    assert feature == [
        Feature.TRAVEL,
        Feature.TRAVEL,
        Feature.OUTER_WALL,
        Feature.TRAVEL,
        Feature.TRAVEL,
    ]
    assert result.e_mm == pytest.approx([0.0, 0.1, -0.5, 0.0], abs=TOL)


def test_pure_negative_e_counts_as_retraction() -> None:
    """A move with only negative E adds no row and increments retract_count."""
    result = read_gcode(["M83", "G1 X1", "G1 E-0.8 F1800", "G1 X5", "G1 E0.8", "G1 E-0.8"])
    assert result.retract_count == 2
    assert len(result.toolpath) == 3


def test_negative_e_with_motion_is_not_a_retract_count() -> None:
    """Retraction combined with a move is a row with negative e_mm, not counted."""
    result = read_gcode(["M83", "G1 X1 E-0.4"])
    assert result.retract_count == 0
    assert result.e_mm == pytest.approx([-0.4], abs=TOL)


def test_pure_positive_e_is_not_counted() -> None:
    """An unretract adds no row and is not a retraction."""
    result = read_gcode(["M83", "G1 E0.8"])
    assert result.retract_count == 0
    assert len(result.toolpath) == 0


# ----------------------------------------------------------------------------- feed


def test_feed_is_modal_and_in_mm_per_second() -> None:
    """F is mm/min, persists across moves, and is stored as mm/s."""
    result = read_gcode(["G1 X1 F6000", "G1 X2", "G0 X3 F1200", "G1 X4"])
    assert result.toolpath.feed[1:].tolist() == pytest.approx([100.0, 100.0, 20.0, 20.0])


def test_feed_given_on_pure_e_move_applies_later() -> None:
    """The F of a retract is modal for the next move too."""
    result = read_gcode(["M83", "G1 F6000 X1", "G1 E-1 F1800", "G1 X2"])
    assert result.toolpath.feed[-1] == pytest.approx(30.0)


# --------------------------------------------------------------------------- features


@pytest.mark.parametrize("name", sorted(FEATURE_BY_NAME))
def test_feature_names_map_case_insensitively(name: str) -> None:
    """Every known role name (any case) maps through FEATURE_BY_NAME."""
    for text in (name, name.upper(), name.title()):
        result = read_gcode(["M83", f"; FEATURE: {text}", "G1 X1 E0.1"])
        assert result.toolpath.feature[1] == FEATURE_BY_NAME[name]
        assert result.warnings == ()


def test_unknown_feature_warns_once_with_names() -> None:
    """Unknown names become SOLID_INFILL and one warning lists all of them."""
    result = read_gcode(
        [
            "M83",
            "; FEATURE: Gap infill",
            "G1 X1 E0.1",
            "; FEATURE: Wipe",
            "G1 X2 E0.1",
            "; FEATURE: gap infill",
            "G1 X3 E0.1",
        ]
    )
    assert result.toolpath.feature[1:].tolist() == [Feature.SOLID_INFILL] * 3
    assert len(result.warnings) == 1
    assert "gap infill" in result.warnings[0]
    assert "wipe" in result.warnings[0]


def test_feature_is_sticky_between_moves() -> None:
    """A feature applies to every following extrusion until changed."""
    result = read_gcode(
        [
            "M83",
            "; FEATURE: Inner wall",
            "G1 X1 E0.1",
            "G1 X2 E0.1",
            "; FEATURE: Bridge",
            "G1 X3 E0.1",
        ]
    )
    assert result.toolpath.feature[1:].tolist() == [
        Feature.INNER_WALL,
        Feature.INNER_WALL,
        Feature.BRIDGE,
    ]


# ------------------------------------------------------------------------ bead sizes


def test_width_and_height_apply_to_extrusion_rows_only() -> None:
    """Extrusion rows get the comment sizes; travel rows have 0."""
    result = read_gcode(
        [
            "M83",
            "; LINE_WIDTH: 0.45",
            "; LAYER_HEIGHT: 0.2",
            "G1 X1 E0.1",
            "G1 X2",
            "G1 X3",
            "G1 X4 E0.1",
        ]
    )
    tp = result.toolpath
    assert tp.width[1] == pytest.approx(0.45)
    assert tp.height[1] == pytest.approx(0.2)
    assert tp.width[2] == 0.0
    assert tp.height[2] == 0.0


def test_extrusion_start_vertex_carries_bead_size() -> None:
    """The vertex a travel ends at, where an extrusion starts, has the bead size (IR rule)."""
    result = read_gcode(
        ["M83", "; LINE_WIDTH: 0.45", "; LAYER_HEIGHT: 0.2", "G1 X1", "G1 X2 E0.1", "G1 X3"]
    )
    tp = result.toolpath
    assert tp.feature.tolist() == [0, 0, Feature.SOLID_INFILL, 0]
    assert tp.width.tolist() == pytest.approx([0.0, 0.45, 0.45, 0.0])
    assert tp.height.tolist() == pytest.approx([0.0, 0.2, 0.2, 0.0])


def test_single_extrusion_volume_matches_ir_rule() -> None:
    """A 10 mm bead of 0.42 x 0.2 deposits length x stadium area."""
    result = read_gcode(["M83", "; LINE_WIDTH: 0.42", "; LAYER_HEIGHT: 0.2", "G1 X0", "G1 X10 E1"])
    area = 0.2 * (0.42 - 0.2 * (1 - math.pi / 4))
    assert result.toolpath.deposited_volume() == pytest.approx(10 * area, rel=1e-5)


def test_width_change_applies_to_later_moves() -> None:
    """A new LINE_WIDTH affects following extrusions only."""
    result = read_gcode(
        [
            "M83",
            "; LAYER_HEIGHT: 0.2",
            "; LINE_WIDTH: 0.4",
            "G1 X1 E0.1",
            "; LINE_WIDTH: 0.5",
            "G1 X2 E0.1",
        ]
    )
    assert result.toolpath.width[1:].tolist() == pytest.approx([0.4, 0.5])


# --------------------------------------------------------------------------- layers


def test_layers_count_from_zero_and_nan_before_first() -> None:
    """CHANGE_LAYER numbers layers from 0; earlier rows are NaN."""
    result = read_gcode(
        [
            "G1 X1",
            "; CHANGE_LAYER",
            "G1 X2",
            "G1 X3",
            "; CHANGE_LAYER",
            "G1 X4",
            "; CHANGE_LAYER",
            "G1 X5",
        ]
    )
    layer = result.toolpath.layer
    assert math.isnan(float(layer[0]))
    assert math.isnan(float(layer[1]))
    assert layer[2:].tolist() == [0.0, 0.0, 1.0, 2.0]


def test_no_layer_comments_gives_all_nan() -> None:
    """Without CHANGE_LAYER every label is NaN."""
    result = read_gcode(["G1 X1", "G1 X2"])
    assert np.isnan(result.toolpath.layer).all()


# --------------------------------------------------------------------------- body_only


def _framed() -> list[str]:
    return [
        "G1 X5 Y5 Z1 F6000",
        "M83",
        START,
        "G1 X6 E0.1",
        "G1 X7 E0.1",
        END,
        "G1 X100 Y100",
    ]


def test_body_only_records_between_markers() -> None:
    """Only the moves between the two markers become rows."""
    result = read_gcode(_framed())
    assert _xyz(result) == [(5, 5, 1), (6, 5, 1), (7, 5, 1)]
    assert len(result.e_mm) == 2


def test_body_only_first_row_is_actual_nozzle_position() -> None:
    """Start-gcode moves still update the position, so row 0 is where the nozzle was."""
    result = read_gcode(_framed())
    assert _xyz(result)[0] == (5, 5, 1)
    assert result.toolpath.feature[0] == Feature.TRAVEL


def test_body_only_false_records_everything() -> None:
    """body_only=False records the start and end code as well."""
    result = read_gcode(_framed(), body_only=False)
    assert _xyz(result)[-1] == (100, 100, 1)
    assert _xyz(result)[0] == (0, 0, 0)
    assert len(result.toolpath) == 5


def test_markers_missing_records_everything() -> None:
    """With no markers (or only one) the whole file is recorded."""
    plain = ["G1 X1", "G1 X2"]
    assert len(read_gcode(plain).toolpath) == 3
    only_start = ["G1 X1", START, "G1 X2"]
    assert len(read_gcode(only_start).toolpath) == 3
    only_end = ["G1 X1", END, "G1 X2"]
    assert len(read_gcode(only_end).toolpath) == 3


def test_feature_comments_before_marker_still_apply() -> None:
    """State from the start code (feature, widths) carries into the body."""
    result = read_gcode(["M83", "; FEATURE: Bridge", "; LINE_WIDTH: 0.5", START, "G1 X1 E0.1", END])
    assert result.toolpath.feature[1] == Feature.BRIDGE
    assert result.toolpath.width[1] == pytest.approx(0.5)


# ------------------------------------------------------------------------------ arcs


def _arc_points(result: ReadResult, centre: tuple[float, float]) -> np.ndarray:
    pos = result.toolpath.pos
    return np.asarray(np.hypot(pos[:, 0] - centre[0], pos[:, 1] - centre[1]))


def test_quarter_arc_ccw_ends_exactly_at_target() -> None:
    """A G3 quarter circle ends exactly at the target."""
    result = read_gcode(["G1 X10 Y0", "G3 X0 Y10 I-10 J0"])
    assert tuple(result.toolpath.pos[-1]) == (0.0, 10.0, 0.0)
    assert len(result.toolpath) > 3


def test_arc_points_lie_on_the_circle() -> None:
    """Every vertex of an arc is at the radius from the centre."""
    result = read_gcode(["G1 X10 Y0", "G3 X0 Y10 I-10 J0"])
    assert _arc_points(result, (0.0, 0.0))[1:] == pytest.approx(10.0, abs=1e-9)


def test_arc_chord_sag_is_small() -> None:
    """Segments are short enough that the chord sag stays near ARC_CHORD_MM."""
    result = read_gcode(["G1 X10 Y0", "G3 X0 Y10 I-10 J0"])
    pos = result.toolpath.pos[1:]
    chords = np.linalg.norm(np.diff(pos, axis=0), axis=1)
    sag = 10.0 - np.sqrt(100.0 - (chords / 2.0) ** 2)
    assert sag.max() <= reader.ARC_CHORD_MM + 1e-6


def test_arc_e_is_shared_out_and_sums() -> None:
    """The arc's E is divided over its segments; the total is preserved."""
    result = read_gcode(["M83", "G1 X10 Y0", "G3 X0 Y10 I-10 J0 E2.5"])
    e = result.e_mm[1:]
    assert len(e) > 1
    assert e.sum() == pytest.approx(2.5, abs=1e-9)
    assert e == pytest.approx(e[0], abs=1e-12)
    assert (result.toolpath.feature[2:] != Feature.TRAVEL).all()


def test_arc_absolute_e_is_a_delta() -> None:
    """With absolute E an arc's E is the difference from the previous total."""
    result = read_gcode(["M82", "G1 X10 Y0 E1", "G3 X0 Y10 I-10 J0 E3"])
    assert result.e_mm[1:].sum() == pytest.approx(2.0, abs=1e-9)


def test_ccw_arc_sweeps_counter_clockwise() -> None:
    """G3 from (10,0) to (0,10) stays in y >= 0 (the short way round)."""
    result = read_gcode(["G1 X10 Y0", "G3 X0 Y10 I-10 J0"])
    pos = result.toolpath.pos
    assert (pos[1:, 1] >= -1e-9).all()
    assert (pos[1:, 0] >= -1e-9).all()


def test_cw_arc_sweeps_clockwise() -> None:
    """G2 from (10,0) to (0,-10) stays in y <= 0 (the short way round)."""
    result = read_gcode(["G1 X10 Y0", "G2 X0 Y-10 I-10 J0"])
    pos = result.toolpath.pos
    assert (pos[1:, 1] <= 1e-9).all()
    assert tuple(pos[-1]) == (0.0, -10.0, 0.0)


def test_cw_arc_the_long_way_round() -> None:
    """G2 from (10,0) to (0,10) goes 270 degrees through negative y."""
    result = read_gcode(["G1 X10 Y0", "G2 X0 Y10 I-10 J0"])
    pos = result.toolpath.pos
    assert pos[:, 1].min() == pytest.approx(-10.0, abs=0.05)
    assert pos[:, 0].min() == pytest.approx(-10.0, abs=0.05)


def test_ccw_arc_the_long_way_round() -> None:
    """G3 from (10,0) to (0,-10) goes 270 degrees through positive y."""
    result = read_gcode(["G1 X10 Y0", "G3 X0 Y-10 I-10 J0"])
    assert result.toolpath.pos[:, 1].max() == pytest.approx(10.0, abs=0.05)


@pytest.mark.parametrize("code", ["G2", "G3"])
def test_full_circle_when_target_equals_start(code: str) -> None:
    """A target equal to the start gives a 360 degree sweep."""
    result = read_gcode(["G1 X10 Y0", f"{code} X10 Y0 I-10 J0 "])
    pos = result.toolpath.pos
    assert tuple(pos[-1]) == (10.0, 0.0, 0.0)
    assert pos[:, 0].min() == pytest.approx(-10.0, abs=0.05)
    assert pos[:, 1].min() == pytest.approx(-10.0, abs=0.05)
    assert pos[:, 1].max() == pytest.approx(10.0, abs=0.05)
    angles = np.unwrap(np.arctan2(pos[1:, 1], pos[1:, 0]))
    assert abs(angles[-1] - angles[0]) == pytest.approx(2 * math.pi, abs=1e-6)
    assert (np.sign(np.diff(angles)) == (1 if code == "G3" else -1)).all()


def test_arc_with_z_interpolates_linearly() -> None:
    """A helical arc moves Z evenly from start to target."""
    result = read_gcode(["G1 X10 Y0 Z1", "G3 X0 Y10 Z2 I-10 J0"])
    z = result.toolpath.pos[1:, 2]
    assert z[0] == pytest.approx(1.0)
    assert z[-1] == pytest.approx(2.0)
    assert (np.diff(z) > 0).all()


def test_arc_updates_position_for_later_moves() -> None:
    """After an arc the nozzle is at the target."""
    result = read_gcode(["G1 X10 Y0", "G3 X0 Y10 I-10 J0", "G1 X0 Y20"])
    assert _xyz(result)[-1] == (0, 20, 0)


def test_arc_feed_applies() -> None:
    """F on a G2/G3 line sets the feed of its segments."""
    result = read_gcode(["G1 X10 Y0", "G3 X0 Y10 I-10 J0 F3000"])
    assert result.toolpath.feed[2:].tolist() == pytest.approx([50.0] * (len(result.toolpath) - 2))


def test_arc_r_form_is_refused() -> None:
    """The R form is not supported and says so with the line number."""
    with pytest.raises(GcodeReadError, match="line 2"):
        read_gcode(["G1 X10 Y0", "G3 X0 Y10 R10"])


def test_arc_without_centre_is_refused() -> None:
    """An arc with neither I nor J cannot be followed."""
    with pytest.raises(GcodeReadError, match="line 1"):
        read_gcode(["G2 X5 Y5"])


def test_arc_zero_radius_is_refused() -> None:
    """A centre at the start point gives a zero radius."""
    with pytest.raises(GcodeReadError, match="line 2"):
        read_gcode(["G1 X10 Y0", "G3 X0 Y10 I0 J0"])


# ----------------------------------------------------------------------------- errors


def test_overlong_line_is_refused_with_line_number(monkeypatch: pytest.MonkeyPatch) -> None:
    """A line over MAX_LINE_CHARS raises and names its number."""
    monkeypatch.setattr(reader, "MAX_LINE_CHARS", 10)
    with pytest.raises(GcodeReadError, match="line 2"):
        read_gcode(["G1 X1", "G1 X1 Y1 Z1 E1 F1000"])


def test_overlong_comment_line_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """The cap applies to comments too."""
    monkeypatch.setattr(reader, "MAX_LINE_CHARS", 10)
    with pytest.raises(GcodeReadError, match="line 1"):
        read_gcode(["; " + "x" * 20])


def test_line_at_the_cap_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    """A line exactly MAX_LINE_CHARS long is fine."""
    monkeypatch.setattr(reader, "MAX_LINE_CHARS", 6)
    assert len(read_gcode(["G1 X10"]).toolpath) == 2


def test_non_number_in_comment_value_names_line() -> None:
    """A LINE_WIDTH that is not a number raises with the line number."""
    with pytest.raises(GcodeReadError, match="line 3"):
        read_gcode(["G1 X1", "G1 X2", "; LINE_WIDTH: abc"])


def test_non_number_layer_height_names_line() -> None:
    """A LAYER_HEIGHT that is not a number raises with the line number."""
    with pytest.raises(GcodeReadError, match="line 1"):
        read_gcode(["; LAYER_HEIGHT: tall"])


@pytest.mark.parametrize("word", ["X1e999", "X-1e999", "Y1e999", "E1e999", "F1e999"])
def test_non_finite_value_is_refused(word: str) -> None:
    """Numbers that overflow to infinity raise with the line number."""
    with pytest.raises(GcodeReadError, match="line 3"):
        read_gcode(["G1 X1", "G1 X2", f"G1 {word}"])


def test_non_finite_comment_value_is_refused() -> None:
    """LINE_WIDTH of nan or inf is refused too."""
    for text in ("nan", "inf"):
        with pytest.raises(GcodeReadError, match="line 1"):
            read_gcode([f"; LINE_WIDTH: {text}"])


@pytest.mark.parametrize("code", ["G0", "G1", "G2", "G3"])
def test_zero_feed_is_refused(code: str) -> None:
    """F0 on a move raises with the line number."""
    with pytest.raises(GcodeReadError, match="line 2"):
        read_gcode(["G1 X1", f"{code} X2 I-1 J0 F0"])


def test_negative_feed_is_refused() -> None:
    """A negative F is not a speed."""
    with pytest.raises(GcodeReadError, match="line 1"):
        read_gcode(["G1 X1 F-100"])


def test_error_is_a_value_error() -> None:
    """GcodeReadError can be caught as ValueError."""
    assert issubclass(GcodeReadError, ValueError)


# ------------------------------------------------------------------------------- files


def test_read_gcode_file_reads_a_file(tmp_path: Path) -> None:
    """A file is read and parsed like its lines."""
    path = tmp_path / "a.gcode"
    path.write_text("M83\n; FEATURE: Outer wall\nG1 X1 E0.1 F600\r\nG1 X2\n", encoding="utf-8")
    result = read_gcode_file(path)
    assert _xyz(result) == [(0, 0, 0), (1, 0, 0), (2, 0, 0)]
    assert result.toolpath.feature[1] == Feature.OUTER_WALL
    assert result.toolpath.feed[1] == pytest.approx(10.0)


def test_read_gcode_file_honours_body_only(tmp_path: Path) -> None:
    """The body_only flag is passed through."""
    path = tmp_path / "a.gcode"
    path.write_text("\n".join(_framed()), encoding="utf-8")
    assert len(read_gcode_file(path).toolpath) == 3
    assert len(read_gcode_file(path, body_only=False).toolpath) == 5


def test_read_gcode_file_tolerates_bad_utf8(tmp_path: Path) -> None:
    """Undecodable bytes in a comment do not stop the read."""
    path = tmp_path / "a.gcode"
    path.write_bytes(b"; caf\xe9\nG1 X1\n")
    assert len(read_gcode_file(path).toolpath) == 2


def test_read_gcode_file_refuses_oversize(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A file over MAX_GCODE_BYTES raises."""
    monkeypatch.setattr(reader, "MAX_GCODE_BYTES", 16)
    path = tmp_path / "big.gcode"
    path.write_text("G1 X1\n" * 10, encoding="utf-8")
    with pytest.raises(GcodeReadError, match="larger than"):
        read_gcode_file(path)


def test_read_gcode_file_accepts_exactly_the_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file of exactly MAX_GCODE_BYTES is accepted."""
    monkeypatch.setattr(reader, "MAX_GCODE_BYTES", 6)
    path = tmp_path / "ok.gcode"
    path.write_bytes(b"G1 X1" + b"\n")
    assert len(read_gcode_file(path).toolpath) == 2


def test_read_gcode_file_missing_raises(tmp_path: Path) -> None:
    """A missing file raises GcodeReadError, not OSError."""
    with pytest.raises(GcodeReadError, match="cannot read"):
        read_gcode_file(tmp_path / "nope.gcode")


def test_read_gcode_file_directory_raises(tmp_path: Path) -> None:
    """A directory is not a G-code file."""
    with pytest.raises(GcodeReadError):
        read_gcode_file(tmp_path)
