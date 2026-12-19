"""Tests for anticline.testprints: S15 slope ramps and thinning lines."""

from __future__ import annotations

import itertools
import math
import re
from pathlib import Path
from typing import Any

import msgspec
import numpy as np
import pytest
from numpy.typing import NDArray

from anticline import testprints
from anticline.machine.config import BuildVolume, MachineConfig
from anticline.machine.configfile import builtin_machine_configs
from anticline.model.anchors import steep_anchor_mask, triangle_slopes
from anticline.model.body import Role
from anticline.model.project import Plate
from anticline.post.bambu import PostSettings
from anticline.post.reader import read_gcode
from anticline.slicing.geometry import Solid
from anticline.slicing.planner import slice_plate
from anticline.testprints import (
    LINE_LENGTH_MM,
    LINE_PITCH_MM,
    LINE_WIDTH_MM,
    LINES,
    PAD_HEIGHT_MM,
    PILLAR_ANCHOR_Z_MM,
    PILLAR_SIZE_MM,
    PLATE_CENTRE,
    RAMP_ANGLES_DEG,
    RAMP_LENGTH_MM,
    RAMP_LOW_MM,
    RAMP_WIDTH_MM,
    WAVE_BEAD_HEIGHT_MM,
    WAVE_BEAD_WIDTH_MM,
    WAVE_RING_SPACING_MM,
    WAVE_SPEED_MM_S,
    WAVE_TRAVEL_MM_S,
    main,
    piece_gcode,
    pillar_plate,
    ramp_body,
    ramp_plate,
    ramps_gcode,
    roof_plate,
    thinning_lines_gcode,
    thinning_lines_toolpath,
    wave_ledge,
    wave_strip_gcode,
    wave_strip_toolpath,
    write_all,
    write_s17,
    write_s24,
)
from anticline.toolpath.flow import FlowSummary
from anticline.toolpath.ir import Feature, Toolpath, ToolpathBuilder

FILAMENT_AREA = math.pi * (PostSettings().filament_diameter_mm / 2.0) ** 2


@pytest.fixture(scope="session")
def machine() -> MachineConfig:
    return builtin_machine_configs()[testprints.MACHINE_ID]


def _ramps_with_path(machine: MachineConfig, direction: str) -> tuple[str, Toolpath]:
    """The ramp G-code and the sliced toolpath it came from, slicing only once."""
    captured: list[Toolpath] = []
    real = slice_plate

    def spy(*args: Any, **kwargs: Any) -> Any:
        result = real(*args, **kwargs)
        captured.append(result.toolpath)
        return result

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("anticline.testprints.slice_plate", spy)
        text = ramps_gcode(machine, direction)
    assert len(captured) == 1
    return text, captured[0]


@pytest.fixture(scope="session")
def ramps_contour_both(machine: MachineConfig) -> tuple[str, Toolpath]:
    return _ramps_with_path(machine, "contour")


@pytest.fixture(scope="session")
def ramps_gradient_both(machine: MachineConfig) -> tuple[str, Toolpath]:
    return _ramps_with_path(machine, "gradient")


@pytest.fixture(scope="session")
def ramps_contour(ramps_contour_both: tuple[str, Toolpath]) -> str:
    return ramps_contour_both[0]


@pytest.fixture(scope="session")
def ramps_gradient(ramps_gradient_both: tuple[str, Toolpath]) -> str:
    return ramps_gradient_both[0]


@pytest.fixture(scope="session")
def lines_text(machine: MachineConfig) -> str:
    return thinning_lines_gcode(machine)


@pytest.fixture(scope="session")
def lines_path() -> Toolpath:
    return thinning_lines_toolpath()


def _ext_rows(path: Toolpath) -> NDArray[np.bool_]:
    """Per row: True where the move ending at that row extrudes (``extruding`` is per move)."""
    return np.concatenate([[False], path.extruding])


def _line_runs(path: Toolpath) -> list[NDArray[np.intp]]:
    """Row indices of each extrusion run on the last layer label, start row included."""
    last = float(np.nanmax(path.layer))
    ext = _ext_rows(path) & (path.layer == np.float32(last))
    idx = np.flatnonzero(ext)
    splits = np.flatnonzero(np.diff(idx) > 1) + 1
    return [np.concatenate([[g[0] - 1], g]) for g in np.split(idx, splits)]


# ---------------------------------------------------------------- ramp_body


@pytest.mark.parametrize("angle", [0.0, 5.0, 8.0, 11.4, 20.0])
def test_ramp_body_volume_and_manifold(angle: float) -> None:
    body = ramp_body(angle, (10.0, 20.0), "r")
    solid = Solid.from_bodies([body])
    w, length, low = RAMP_WIDTH_MM, RAMP_LENGTH_MM, RAMP_LOW_MM
    expected = w * length * (low + length * math.tan(math.radians(angle)) / 2.0)
    assert solid.volume == pytest.approx(expected, rel=1e-5)  # manifold3d is float32
    assert body.volume_mm3() == pytest.approx(expected, abs=1e-6)
    assert body.id == "r"


@pytest.mark.parametrize("angle", [5.0, 8.0, 11.4])
def test_ramp_body_anchor_is_top_with_given_slope(angle: float) -> None:
    body = ramp_body(angle, (0.0, 0.0), "r")
    assert body.anchor_triangles == frozenset({2, 3})
    assert set(np.flatnonzero(body.anchor_mask())) == {2, 3}
    slopes = triangle_slopes(body)
    assert slopes[2] == pytest.approx(angle, abs=1e-6)
    assert slopes[3] == pytest.approx(angle, abs=1e-6)


@pytest.mark.parametrize("angle", [5.0, 11.4])
def test_ramp_body_bounds_and_rise_towards_plus_y(angle: float) -> None:
    ox, oy = 12.5, 33.0
    body = ramp_body(angle, (ox, oy), "r")
    lo, hi = body.world_bounds()
    high = RAMP_LOW_MM + RAMP_LENGTH_MM * math.tan(math.radians(angle))
    assert lo == pytest.approx([ox, oy, 0.0], abs=1e-9)
    assert hi == pytest.approx([ox + RAMP_WIDTH_MM, oy + RAMP_LENGTH_MM, high], abs=1e-9)
    v = body.world_vertices()
    top = v[np.unique(body.mesh.faces[[2, 3]])]
    front = top[top[:, 1] == oy]
    back = top[top[:, 1] == oy + RAMP_LENGTH_MM]
    assert front[:, 2] == pytest.approx(RAMP_LOW_MM, abs=1e-9)
    assert back[:, 2] == pytest.approx(high, abs=1e-9)


# --------------------------------------------------------------- ramp_plate


def test_ramp_plate_layout() -> None:
    plate = ramp_plate()
    assert len(plate.bodies) == 3
    assert len({b.id for b in plate.bodies}) == 3
    boxes = [b.world_bounds() for b in plate.bodies]
    for lo, hi in boxes:
        assert (lo >= 0.0).all()
        assert hi[0] <= 180.0
        assert hi[1] <= 180.0
    ordered = sorted(boxes, key=lambda b: b[0][0])
    for (_, a_hi), (b_lo, _) in itertools.pairwise(ordered):
        assert a_hi[0] < b_lo[0]  # no overlap in x (they sit side by side)
    all_lo = np.min([b[0] for b in boxes], axis=0)
    all_hi = np.max([b[1] for b in boxes], axis=0)
    centre = (all_lo + all_hi) / 2.0
    assert centre[0] == pytest.approx(PLATE_CENTRE[0], abs=1e-6)
    assert centre[1] == pytest.approx(PLATE_CENTRE[1], abs=1e-6)
    assert plate.plate_type == testprints.PLATE_TYPE


def test_ramp_plate_slopes_within_limit() -> None:
    plate = ramp_plate()
    for body, angle in zip(plate.bodies, RAMP_ANGLES_DEG, strict=True):
        assert not steep_anchor_mask(body, 11.5).any()
        assert triangle_slopes(body)[2] == pytest.approx(angle, abs=1e-6)
    Solid.from_bodies(list(plate.bodies))  # still closed and manifold


def test_ramp_plate_custom_angles() -> None:
    assert len(ramp_plate([3.0, 6.0]).bodies) == 2


# ----------------------------------------------------- thinning_lines_toolpath


def test_lines_run_count_positions_and_direction(lines_path: Toolpath) -> None:
    runs = _line_runs(lines_path)
    assert len(runs) == len(LINES)
    y_first = PLATE_CENTRE[1] - (len(LINES) - 1) * LINE_PITCH_MM / 2.0
    assert y_first == pytest.approx(80.0)
    for i, run in enumerate(runs):
        p = lines_path.pos[run]
        assert p[:, 1] == pytest.approx(y_first + 4.0 * i, abs=1e-6)
        assert np.all(np.diff(p[:, 0]) > 0.0)
        assert p[-1, 0] - p[0, 0] == pytest.approx(LINE_LENGTH_MM, abs=1e-6)
        assert p[0, 0] == pytest.approx(PLATE_CENTRE[0] - LINE_LENGTH_MM / 2.0, abs=1e-6)


def test_lines_heights_z_feed_width_segments(lines_path: Toolpath) -> None:
    for spec, run in zip(LINES, _line_runs(lines_path), strict=True):
        p = lines_path.pos[run]
        t = (p[:, 0] - p[0, 0]) / LINE_LENGTH_MM
        expected = spec.start_gap_mm + t * (spec.end_gap_mm - spec.start_gap_mm)
        h = lines_path.height[run].astype(np.float64)
        # height is stored as float32, so allow its rounding on top of 1e-9
        assert h == pytest.approx(expected, abs=1e-6)
        assert p[:, 2] == pytest.approx(PAD_HEIGHT_MM + expected, abs=1e-9)
        body = run[1:]
        assert lines_path.feed[body] == pytest.approx(spec.speed_mm_s)
        assert lines_path.width[run] == pytest.approx(LINE_WIDTH_MM, abs=1e-6)
        seg = np.linalg.norm(np.diff(p, axis=0), axis=1)
        # chords are split at 1 mm in plan; the height change adds ~2e-6 mm in 3D
        assert np.diff(p[:, :2], axis=0).max() <= 1.0 + 1e-9
        assert seg.max() <= 1.001


def test_lines_pad_is_two_flat_layers(lines_path: Toolpath) -> None:
    last = float(np.nanmax(lines_path.layer))
    below = _ext_rows(lines_path) & (lines_path.layer < np.float32(last))
    assert below.any()
    z = lines_path.pos[below, 2]
    assert sorted({round(float(v), 6) for v in z}) == [0.2, 0.4]
    assert last > float(np.nanmin(lines_path.layer[below]))


def test_lines_custom_spec_subset() -> None:
    path = thinning_lines_toolpath(LINES[:2])
    assert len(_line_runs(path)) == 2


# ------------------------------------------------------------------ G-code


def _check_gcode(text: str, path: Toolpath | None, flow_ratio: float, max_z: float) -> None:
    assert "MACHINE_START_GCODE_END" in text
    assert "MACHINE_END_GCODE_START" in text
    result = read_gcode(text.splitlines())
    assert result.warnings == ()
    e_pos = float(result.e_mm[result.e_mm > 0.0].sum())
    if path is not None:
        expected = path.deposited_volume() * flow_ratio / FILAMENT_AREA
        assert e_pos == pytest.approx(expected, rel=0.01)
    tp = result.toolpath
    ext_z = tp.pos[_ext_rows(tp), 2]
    assert float(ext_z.max()) == pytest.approx(max_z, abs=0.05)


@pytest.mark.slow  # slices the ramps (about 3 s per direction, once per session)
@pytest.mark.parametrize(("which", "max_z"), [("contour", 6.0), ("gradient", 6.0)])
def test_ramps_gcode(
    which: str,
    max_z: float,
    ramps_contour_both: tuple[str, Toolpath],
    ramps_gradient_both: tuple[str, Toolpath],
) -> None:
    text, path = ramps_contour_both if which == "contour" else ramps_gradient_both
    _check_gcode(text, path, PostSettings().flow_ratio, max_z)


@pytest.mark.slow  # needs both ramp slices
def test_ramps_gcode_differ_by_direction(ramps_contour: str, ramps_gradient: str) -> None:
    assert ramps_contour != ramps_gradient


def test_thinning_lines_gcode(lines_text: str, lines_path: Toolpath) -> None:
    _check_gcode(lines_text, lines_path, PostSettings().flow_ratio, 0.6)


def test_thinning_lines_feeds_not_slowed(lines_text: str) -> None:
    feeds = {int(m) for m in re.findall(r"^G1 [^;\n]*?F(\d+)", lines_text, re.M)}
    assert {3000, 9000} <= feeds
    result = read_gcode(lines_text.splitlines())
    tp = result.toolpath
    line_rows = _ext_rows(tp) & (tp.pos[:, 2] > 0.41)
    assert set(np.unique(np.round(tp.feed[line_rows]))) == {50.0, 150.0}


# --------------------------------------------------------- write_all / main


@pytest.fixture
def stubbed_gcode(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace the slicing generators with fixed text: these tests are about names and CLI."""
    stub = "; stub\nMACHINE_START_GCODE_END\n"
    monkeypatch.setattr(testprints, "ramps_gcode", lambda machine, direction: stub)
    monkeypatch.setattr(testprints, "thinning_lines_gcode", lambda machine: stub)


def test_write_all_names(tmp_path: Path, machine: MachineConfig, stubbed_gcode: None) -> None:
    out = tmp_path / "new" / "dir"
    written = write_all(out, machine)
    assert sorted(p.name for p in written) == [
        "s15_ramps_contour.gcode",
        "s15_ramps_up_slope.gcode",
        "s15_thinning_lines.gcode",
    ]
    assert sorted(p.name for p in out.iterdir()) == sorted(p.name for p in written)
    for p in written:
        assert "MACHINE_START_GCODE_END" in p.read_text(encoding="utf-8")


def test_main_returns_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], stubbed_gcode: None
) -> None:
    assert main(["--out", str(tmp_path)]) == 0
    printed = capsys.readouterr().out.splitlines()
    assert len(printed) == 3
    assert len(list(tmp_path.glob("*.gcode"))) == 3


# ----------------------------------------------------------------- the gate


def test_gate_failure_raises(machine: MachineConfig) -> None:
    tiny = msgspec.structs.replace(machine, build_volume=BuildVolume(x_mm=20, y_mm=20, z_mm=20))
    with pytest.raises(testprints.TestPrintError, match="export gate"):
        thinning_lines_gcode(tiny)
    with pytest.raises(testprints.TestPrintError):
        ramps_gcode(tiny, "contour")
    with pytest.raises(testprints.TestPrintError):
        write_all(Path("unused-never-written"), tiny)


# ------------------------------------------------------------ S17 test pieces


@pytest.fixture(scope="module")
def roof() -> Plate:
    return roof_plate()


def test_roof_plate_is_one_body_centred_on_the_bed_with_anchor_faces(roof: Plate) -> None:
    assert len(roof.bodies) == 1
    assert roof.plate_type == testprints.PLATE_TYPE
    body = roof.bodies[0]
    lo, hi = body.world_bounds()
    assert lo[2] == pytest.approx(0.0, abs=1e-6)  # on the bed
    assert (lo[0] + hi[0]) / 2.0 == pytest.approx(PLATE_CENTRE[0], abs=1e-6)
    assert (lo[1] + hi[1]) / 2.0 == pytest.approx(PLATE_CENTRE[1], abs=1e-6)
    assert body.has_anchors
    assert body.anchor_mask().any()
    assert body.role is Role.PART


def test_roof_anchor_heights_run_from_4_125_to_5(roof: Plate) -> None:
    body = roof.bodies[0]
    vertices = body.world_vertices()
    anchor_vertices = np.unique(body.mesh.faces[body.anchor_mask()])
    z = vertices[anchor_vertices, 2]
    assert float(z.min()) == pytest.approx(4.125, abs=1e-3)
    assert float(z.max()) == pytest.approx(5.0, abs=1e-3)


def test_pillar_plate_has_a_centred_pillar_and_a_free_anchor() -> None:
    plate = pillar_plate("angled_surface")
    assert plate.plate_type == testprints.PLATE_TYPE
    pillar = next(b for b in plate.bodies if b.role is Role.PART)
    anchors = [b for b in plate.bodies if b.role is Role.ANCHOR]
    assert len(plate.bodies) == 2
    assert len(anchors) == 1
    lo, hi = pillar.world_bounds()
    assert hi - lo == pytest.approx(PILLAR_SIZE_MM, abs=1e-6)
    assert lo[2] == pytest.approx(0.0, abs=1e-9)
    assert (lo[0] + hi[0]) / 2.0 == pytest.approx(PLATE_CENTRE[0], abs=1e-6)
    assert (lo[1] + hi[1]) / 2.0 == pytest.approx(PLATE_CENTRE[1], abs=1e-6)
    anchor = anchors[0]
    assert anchor.id == "angled_surface"
    a_lo, a_hi = anchor.world_bounds()
    assert a_lo[2] < PILLAR_ANCHOR_Z_MM < a_hi[2]  # the surface passes through z = 10
    assert a_hi[2] - a_lo[2] < PILLAR_SIZE_MM[2]
    assert pytest.approx(10.0) == PILLAR_ANCHOR_Z_MM


def test_pillar_plate_with_the_wave_surface() -> None:
    plate = pillar_plate("wave_surface")
    assert sum(b.role is Role.ANCHOR for b in plate.bodies) == 1


@pytest.fixture(scope="module")
def roof_piece(machine: MachineConfig, roof: Plate) -> tuple[str, int, FlowSummary | None]:
    return piece_gcode(machine, roof)


@pytest.mark.slow  # slices the roof piece (a few seconds)
def test_piece_gcode_of_the_roof(roof_piece: tuple[str, int, FlowSummary | None]) -> None:
    text, layers, summary = roof_piece
    assert "MACHINE_START_GCODE_END" in text
    assert "MACHINE_END_GCODE_START" in text
    assert layers == 25
    assert summary is not None
    assert summary.step_max_share <= 0.03
    assert summary.height_min_mm > 0.0
    assert summary.height_max_mm <= 0.2 + 1e-6  # nominal layer height is the maximum
    assert summary.flow_min_mm3_s <= summary.flow_max_mm3_s


@pytest.fixture
def stubbed_s17(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Stub the (slow) slicing; record which plates were exported."""
    exported: list[str] = []
    summary = FlowSummary(0.1, 0.2, 3.0, 9.0, 0.025, 7)

    def stub(machine: MachineConfig, plate: Plate) -> tuple[str, int, FlowSummary | None]:
        exported.append(",".join(b.id for b in plate.bodies))
        return "; stub\nMACHINE_START_GCODE_END\n", 12, summary

    monkeypatch.setattr(testprints, "piece_gcode", stub)
    return exported


def test_write_s17_writes_three_gcode_files_and_the_summary(
    tmp_path: Path, machine: MachineConfig, stubbed_s17: list[str]
) -> None:
    out = tmp_path / "s17"
    written = write_s17(out, machine)
    assert [p.name for p in written] == [
        "s17_roof.gcode",
        "s17_pillar_angled.gcode",
        "s17_pillar_wave.gcode",
        "s17_summary.txt",
    ]
    assert sorted(p.name for p in out.iterdir()) == sorted(p.name for p in written)
    assert len(stubbed_s17) == 3
    for p in written[:3]:
        assert "MACHINE_START_GCODE_END" in p.read_text(encoding="utf-8")
    report = written[3].read_text(encoding="utf-8")
    assert "s17_roof: 12 layers" in report
    assert "s17_pillar_angled: 12 layers" in report
    assert "s17_pillar_wave: 12 layers" in report
    assert report.count("Bead height") == 3
    assert report.isascii()


def test_write_s17_notes_a_piece_with_nothing_extruded(
    tmp_path: Path, machine: MachineConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(testprints, "piece_gcode", lambda m, p: ("; x\n", 0, None))
    written = write_s17(tmp_path, machine)
    assert "(nothing extruded)" in written[-1].read_text(encoding="utf-8")


def test_main_stage_s17_prints_the_paths_and_the_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], stubbed_s17: list[str]
) -> None:
    assert main(["--stage", "s17", "--out", str(tmp_path)]) == 0
    printed = capsys.readouterr().out
    assert "s17_summary.txt" in printed
    assert "s17_roof.gcode" in printed
    assert "Bead height" in printed
    assert len(list(tmp_path.glob("*.gcode"))) == 3
    assert (tmp_path / "s17_summary.txt").exists()


def test_main_without_a_stage_still_writes_the_s15_files(
    tmp_path: Path, stubbed_gcode: None
) -> None:
    assert main(["--out", str(tmp_path)]) == 0
    assert sorted(p.name for p in tmp_path.glob("*.gcode")) == [
        "s15_ramps_contour.gcode",
        "s15_ramps_up_slope.gcode",
        "s15_thinning_lines.gcode",
    ]
    assert not (tmp_path / "s17_summary.txt").exists()


def test_main_rejects_an_unknown_stage(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        main(["--stage", "s99", "--out", str(tmp_path)])


# ------------------------------------------------------- S24 wave-overhang strip

# The model is where the numbers come from, so these are measured, not invented:
# the leg tops out at 5.0 mm, its free edge is y = 92.29, and the arm reaches
# y = 97.29 between x = 85.21 and x = 94.79.
LEG_YMAX_MM = 92.29
ARM_YMAX_MM = 97.29
ARM_X_MIN_MM = 85.21
ARM_X_MAX_MM = 94.79
FIRST_LAYER = 25.0  # z = 5.2 mm, the arm's first layer
SECOND_LAYER = 26.0  # z = 5.4 mm, where the wave bead's top sits


@pytest.fixture(scope="module")
def wave_both() -> tuple[Toolpath, Toolpath]:
    """The wave strip's toolpath and the full slice it was cut from, slicing once."""
    captured: list[Toolpath] = []
    real = slice_plate

    def spy(*args: Any, **kwargs: Any) -> Any:
        result = real(*args, **kwargs)
        captured.append(result.toolpath)
        return result

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("anticline.testprints.slice_plate", spy)
        path = wave_strip_toolpath()
    assert len(captured) == 1
    return path, captured[0]


@pytest.fixture(scope="module")
def wave_path(wave_both: tuple[Toolpath, Toolpath]) -> Toolpath:
    return wave_both[0]


@pytest.mark.slow  # slices the 5 mm test piece once per session
def test_wave_ledge_finds_the_arm(wave_both: tuple[Toolpath, Toolpath]) -> None:
    ledge = wave_ledge(wave_both[1])
    assert ledge.first_label == FIRST_LAYER
    assert ledge.second_label == SECOND_LAYER
    assert ledge.bead_z == pytest.approx(5.4, abs=1e-6)
    assert ledge.leg_ymax == pytest.approx(LEG_YMAX_MM, abs=0.01)
    assert ledge.arm_ymax == pytest.approx(ARM_YMAX_MM, abs=0.01)
    assert ledge.x_min == pytest.approx(ARM_X_MIN_MM, abs=0.01)
    assert ledge.x_max == pytest.approx(ARM_X_MAX_MM, abs=0.01)


def test_wave_ledge_needs_a_step() -> None:
    """A bar that is the same width all the way up has no arm to find."""
    builder = ToolpathBuilder()
    for layer in (0.0, 1.0):
        z = 0.2 * (layer + 1.0)
        builder.extrude(
            np.array([[85.0, 85.0, z], [95.0, 85.0, z], [95.0, 95.0, z]]),
            width=0.42,
            height=0.2,
            feed=50.0,
            feature=Feature.SOLID_INFILL,
            layer=layer,
        )
    with pytest.raises(testprints.TestPrintError, match="wave strip: no layer overhangs"):
        wave_ledge(builder.build())


@pytest.mark.slow  # same slice as above
def test_wave_strip_is_the_leg_then_one_band(wave_path: Toolpath) -> None:
    layers = sorted(np.unique(wave_path.layer).tolist())
    assert layers == [float(n) for n in range(25)] + [SECOND_LAYER]
    assert FIRST_LAYER not in layers


@pytest.mark.slow
def test_wave_band_ring_spacing_and_size(wave_path: Toolpath) -> None:
    band = wave_path.layer == SECOND_LAYER
    bead = band & (wave_path.height > 0.0)
    ys = np.unique(np.round(wave_path.pos[bead, 1], 3))
    assert len(ys) == 14
    assert ys[0] == pytest.approx(LEG_YMAX_MM + 0.2, abs=1e-3)
    assert np.diff(ys) == pytest.approx(WAVE_RING_SPACING_MM, abs=1e-6)
    assert ys[-1] <= ARM_YMAX_MM - 0.2 + 1e-6
    assert set(np.unique(np.round(wave_path.pos[bead, 2], 6))) == {5.4}
    assert np.unique(wave_path.width[bead]) == pytest.approx([WAVE_BEAD_WIDTH_MM])
    assert np.unique(wave_path.height[bead]) == pytest.approx([WAVE_BEAD_HEIGHT_MM])
    xs = wave_path.pos[bead, 0]
    assert xs.min() == pytest.approx(ARM_X_MIN_MM + 0.2, abs=1e-3)
    assert xs.max() == pytest.approx(ARM_X_MAX_MM - 0.2, abs=1e-3)


@pytest.mark.slow
def test_wave_band_travels_faster_than_it_prints(wave_path: Toolpath) -> None:
    band = wave_path.layer == SECOND_LAYER
    assert np.unique(wave_path.feed[band]) == pytest.approx([WAVE_SPEED_MM_S, WAVE_TRAVEL_MM_S])
    print_rows = band & (wave_path.feed == WAVE_SPEED_MM_S)
    travel_rows = band & (wave_path.feed == WAVE_TRAVEL_MM_S)
    assert int(print_rows.sum()) == 14
    # Three travel rows per ring: up to the hop height, across, and down again.
    assert int(travel_rows.sum()) == 3 * 14


@pytest.mark.slow
def test_wave_strip_gcode(wave_path: Toolpath, machine: MachineConfig) -> None:
    text = wave_strip_gcode(machine, 195.0)
    _check_gcode(text, wave_path, PostSettings().flow_ratio, 5.4)
    assert "M109 S195" in text
    assert "M140 S60" in text
    assert "M106 S255" in text
    assert "F120" in text  # 2 mm/s
    assert "F2400" in text  # 40 mm/s
    other = wave_strip_gcode(machine, 205.0)
    assert "M109 S205" in other
    assert "M109 S195" not in other


def test_write_s24_names(
    tmp_path: Path, machine: MachineConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub = "; stub\nMACHINE_START_GCODE_END\n"
    monkeypatch.setattr(testprints, "wave_strip_gcode", lambda m, temp: stub)
    out = tmp_path / "spikes"
    written = write_s24(out, machine)
    assert sorted(p.name for p in written) == [
        "s24_wave_overhang_195.gcode",
        "s24_wave_overhang_205.gcode",
    ]
    assert sorted(p.name for p in out.iterdir()) == sorted(p.name for p in written)


def test_main_writes_the_wave_spikes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stub = "; stub\nMACHINE_START_GCODE_END\n"
    monkeypatch.setattr(testprints, "wave_strip_gcode", lambda m, temp: stub)
    assert main(["--stage", "s24", "--out", str(tmp_path)]) == 0
    assert sorted(p.name for p in tmp_path.glob("*.gcode")) == [
        "s24_wave_overhang_195.gcode",
        "s24_wave_overhang_205.gcode",
    ]
