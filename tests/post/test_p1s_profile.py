"""The built-in Bambu P1S profile: machine config, G-code templates and their references."""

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
from anticline.post.bambu import BUILTIN_DIR, GcodeTemplates, PostSettings, generate_gcode
from anticline.sim.collision import check_print
from anticline.slicing.planner import SliceSettings, slice_plate
from anticline.toolpath.ir import Toolpath

REFERENCE = BUILTIN_DIR / "bambu_p1s" / "reference"
OUR_COMMENT = "; anticline:"
_QUADS = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))


def _box(x: float, y: float, size: float = 10.0) -> Plate:
    corners = np.array([[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], np.float64)
    tris = [t for a, b, c, d in _QUADS for t in ((a, b, c), (a, c, d))]
    mesh = TriMesh(vertices=corners * size, faces=np.array(tris, dtype=np.int32))
    body = set_position(body_from_mesh("box", "box", mesh), x, y, 0.0)
    return Plate(bodies=(body,))


@pytest.fixture(scope="module")
def p1s() -> MachineConfig:
    return builtin_machine_configs()["bambu_p1s"]


@pytest.fixture(scope="module")
def p1s_toolpath() -> Toolpath:
    return slice_plate(_box(128.0, 128.0), SliceSettings()).toolpath


def test_machine_config_loads(p1s: MachineConfig) -> None:
    assert (p1s.build_volume.x_mm, p1s.build_volume.y_mm, p1s.build_volume.z_mm) == (
        256.0,
        256.0,
        250.0,
    )
    assert p1s.kinematics == "corexy"
    assert [k.name for k in p1s.keepouts] == ["bed_exclude_area", "load_line"]
    assert p1s.toolheads[0].clearance.relief_angle_deg == 6.0


@pytest.fixture(scope="module")
def p1s_gcode(p1s: MachineConfig, p1s_toolpath: Toolpath) -> str:
    return generate_gcode(
        p1s_toolpath,
        machine=p1s,
        settings=PostSettings(),
        plate_type="textured_pei",
        templates=GcodeTemplates.builtin("bambu_p1s"),
    ).text


def test_rendered_gcode_has_no_placeholders(p1s_gcode: str) -> None:
    code = [ln.split(";")[0] for ln in p1s_gcode.splitlines()]
    assert not any("{" in ln or "}" in ln for ln in code)
    assert not re.search(r"\[[a-z_]+\]", "\n".join(code))


def test_start_part(p1s_gcode: str) -> None:
    start, end_marker, _ = p1s_gcode.partition("; MACHINE_START_GCODE_END")
    assert end_marker
    assert "G29 A X" in start
    assert "G0 X240 E15" in start
    assert not re.search(r"^M620 S", start, re.MULTILINE)
    lines = [ln.strip() for ln in start.splitlines() if ln.strip()]
    code = [ln for ln in lines if not ln.startswith(";")]
    assert code[-1].startswith("G1 Z5 F1200")


def test_end_has_no_timelapse(p1s_gcode: str) -> None:
    end = p1s_gcode.partition("; MACHINE_END_GCODE_START")[2]
    assert end
    assert "timelapse_record_flag" not in end
    assert "timelapse_record_flag" not in p1s_gcode


def test_part_over_the_load_line_is_blocked(p1s: MachineConfig) -> None:
    toolpath = slice_plate(_box(128.0, 12.0), SliceSettings()).toolpath
    report = check_print(toolpath, p1s)
    assert not report.ok
    assert any("load_line" in v.reason for v in report.violations)


def test_part_clear_of_keepouts_passes(p1s: MachineConfig, p1s_toolpath: Toolpath) -> None:
    assert check_print(p1s_toolpath, p1s).ok


def _kept(text: str) -> list[str]:
    return [
        s for s in (ln.strip() for ln in text.splitlines()) if s and not s.startswith(OUR_COMMENT)
    ]


@pytest.mark.parametrize(
    ("ours", "reference", "extra"),
    [
        ("start.gcode", "machine_start_gcode.gcode", {"G1 Z5 F1200"}),
        ("end.gcode", "machine_end_gcode.gcode", set()),
    ],
)
def test_trimmed_templates_differ_from_reference_only_by_removals(
    ours: str, reference: str, extra: set[str]
) -> None:
    """Every kept line is verbatim in the reference (apart from the one added lift)."""
    ref_text = (REFERENCE / reference).read_text(encoding="utf-8")
    ref_lines = {ln.strip() for ln in ref_text.splitlines()}
    text = (BUILTIN_DIR / "bambu_p1s" / ours).read_text(encoding="utf-8")
    missing = [ln for ln in _kept(text) if ln not in ref_lines and ln not in extra]
    assert missing == []
    # The single added line really is present, exactly once.
    for added in extra:
        assert _kept(text).count(added) == 1
    # And the trim is a real trim: something was removed.
    assert len(_kept(text)) < len([ln for ln in ref_text.splitlines() if ln.strip()])
