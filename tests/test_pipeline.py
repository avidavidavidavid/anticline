"""Tests for ``anticline.pipeline``: machine limits, slice-and-check, G-code export."""

from __future__ import annotations

import dataclasses
from pathlib import Path, PurePosixPath

import msgspec
import numpy as np
import pytest
import trimesh
from hypothesis import given
from hypothesis import strategies as st

from anticline.io.step_mesh import TriMesh
from anticline.machine.configfile import builtin_machine_configs
from anticline.model.body import Body, body_from_mesh
from anticline.model.placement import set_position
from anticline.model.project import Plate
from anticline.pipeline import (
    MAX_NAMED_PARTS,
    MachineLimits,
    balance_message,
    build_gcode,
    export_gcode_file,
    machine_limits,
    plate_gcode_path,
    skipped_parts_message,
    slice_and_check,
    slice_warnings,
)
from anticline.post.bambu import PostError, PostSettings
from anticline.settings.catalog import BUILTIN_CATALOG
from anticline.settings.library import load_preset_library
from anticline.settings.presets import LayerKind
from anticline.settings.session import SettingsSession
from anticline.sim.collision import machine_cone
from anticline.slicing.planner import SliceCancelled, SliceError, SliceResult, SliceSettings
from anticline.toolpath.ir import Feature, ToolpathBuilder

A1 = builtin_machine_configs()["bambu_a1_mini"]


def _cube(size_mm: float = 10.0, x: float = 90.0, y: float = 90.0) -> Body:
    """A closed cube standing on the bed (z 0..size) centred at (x, y)."""
    box = trimesh.creation.box(extents=(size_mm, size_mm, size_mm))
    mesh = TriMesh(
        vertices=np.asarray(box.vertices, dtype=np.float64),
        faces=np.asarray(box.faces, dtype=np.int32),
    )
    return set_position(body_from_mesh("body-1", "cube", mesh), x, y, 0.0)


def _settings() -> tuple[SliceSettings, PostSettings]:
    session = SettingsSession(BUILTIN_CATALOG, load_preset_library(BUILTIN_CATALOG, None))
    # Generic ASA sorts first now, but its 90 C bed is over the A1 mini's limit: use PLA.
    session.select(LayerKind.FILAMENT, "Generic PLA")
    values = session.resolved().values
    return SliceSettings.from_values(values), PostSettings.from_values(values)


# ------------------------------------------------------------------ machine_limits


def test_machine_limits_match_the_a1_mini_config() -> None:
    limits = machine_limits(A1)
    volume = A1.build_volume
    assert limits.bed_mm == (volume.x_mm, volume.y_mm, volume.z_mm)
    assert limits.bed_mm == (180.0, 180.0, 180.0)
    assert limits.min_layer_mm == pytest.approx(A1.layer_height.min_mm, abs=1e-9)
    cone = machine_cone(A1)
    assert cone is not None
    assert limits.slope_limit_deg == pytest.approx(cone.max_layer_slope_deg, abs=1e-9)
    assert limits.slope_limit_deg == pytest.approx(11.5, abs=1e-6)  # PLAN: 12 deg less 0.5 margin


@pytest.mark.parametrize("config_id", sorted(builtin_machine_configs()))
def test_machine_limits_are_consistent_for_every_builtin(config_id: str) -> None:
    machine = builtin_machine_configs()[config_id]
    limits = machine_limits(machine)
    assert isinstance(limits, MachineLimits)
    assert all(v > 0 for v in limits.bed_mm)
    assert limits.min_layer_mm > 0
    assert limits.slope_limit_deg is None or 0.0 < limits.slope_limit_deg < 90.0


def test_machine_limits_without_a_cone_has_no_slope_limit() -> None:
    head = A1.toolheads[0]
    no_cone = msgspec.structs.replace(
        A1,
        toolheads=(
            msgspec.structs.replace(
                head, clearance=msgspec.structs.replace(head.clearance, relief_angle_deg=None)
            ),
        ),
    )
    assert machine_limits(no_cone).slope_limit_deg is None


# ------------------------------------------------------------------ slice_and_check


def test_slice_and_check_a_cube_is_clean() -> None:
    slice_settings, _post = _settings()
    result, report = slice_and_check(Plate(bodies=(_cube(),)), slice_settings, A1)
    assert len(result.toolpath) > 0
    assert report.total == 0


def test_slice_and_check_is_deterministic() -> None:
    slice_settings, _post = _settings()
    plate = Plate(bodies=(_cube(),))
    first, _ = slice_and_check(plate, slice_settings, A1)
    second, _ = slice_and_check(plate, slice_settings, A1)
    np.testing.assert_array_equal(first.toolpath.pos, second.toolpath.pos)


def test_a_cancel_that_is_already_true_raises() -> None:
    slice_settings, _post = _settings()
    with pytest.raises(SliceCancelled):
        slice_and_check(Plate(bodies=(_cube(),)), slice_settings, A1, cancel=lambda: True)


def test_cancel_after_the_last_layer_still_raises() -> None:
    slice_settings, _post = _settings()
    plate = Plate(bodies=(_cube(),))
    polls = 0

    def cancel_late() -> bool:
        # False while slicing (the first polls), True for the final check.
        nonlocal polls
        polls += 1
        return polls > 1_000_000

    # Establish how often the slicer polls, then cancel only on the very last poll.
    slice_and_check(plate, slice_settings, A1, cancel=cancel_late)
    total = polls
    polls = 0

    def cancel_last() -> bool:
        nonlocal polls
        polls += 1
        return polls == total

    # The last poll is the one slice_and_check makes itself, after the final layer.
    with pytest.raises(SliceCancelled):
        slice_and_check(plate, slice_settings, A1, cancel=cancel_last)


def test_a_cancel_that_stays_false_changes_nothing() -> None:
    slice_settings, _post = _settings()
    plate = Plate(bodies=(_cube(),))
    plain, _ = slice_and_check(plate, slice_settings, A1)
    polled, _ = slice_and_check(plate, slice_settings, A1, cancel=lambda: False)
    np.testing.assert_array_equal(plain.toolpath.pos, polled.toolpath.pos)


def test_an_empty_plate_is_a_slice_error() -> None:
    slice_settings, _post = _settings()
    with pytest.raises(SliceError):
        slice_and_check(Plate(), slice_settings, A1)


def test_a_part_off_the_bed_is_a_slice_error() -> None:
    slice_settings, _post = _settings()
    far = Plate(bodies=(_cube(x=500.0, y=500.0),))
    with pytest.raises(SliceError):
        slice_and_check(far, slice_settings, A1)


# ------------------------------------------------------------------ export_gcode_file


def test_export_writes_the_text_it_returns(tmp_path: Path) -> None:
    slice_settings, post = _settings()
    result, _ = slice_and_check(Plate(bodies=(_cube(),)), slice_settings, A1)
    out = tmp_path / "cube.gcode"
    gcode = export_gcode_file(result.toolpath, A1, post, "textured_pei", out)
    assert out.read_bytes() == gcode.text.encode("ascii", errors="replace")
    assert gcode.layer_count > 0
    assert gcode.filament_g > 0
    assert gcode.max_z_mm == pytest.approx(10.0, abs=0.3)
    # Only the G-code is left in the folder (no temporary files).
    assert [p.name for p in out.parent.iterdir()] == ["cube.gcode"]


def test_build_gcode_returns_the_text_export_writes(tmp_path: Path) -> None:
    slice_settings, post = _settings()
    result, _ = slice_and_check(Plate(bodies=(_cube(),)), slice_settings, A1)
    built = build_gcode(result.toolpath, A1, post, "textured_pei")
    out = tmp_path / "cube.gcode"
    exported = export_gcode_file(result.toolpath, A1, post, "textured_pei", out)
    assert built == exported
    assert out.read_bytes() == built.text.encode("ascii", errors="replace")
    assert "\r" not in built.text
    assert built.layer_count > 0
    assert list(tmp_path.iterdir()) == [out]  # build_gcode itself wrote nothing


def test_build_gcode_writes_no_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    slice_settings, post = _settings()
    result, _ = slice_and_check(Plate(bodies=(_cube(),)), slice_settings, A1)
    monkeypatch.chdir(tmp_path)
    build_gcode(result.toolpath, A1, post, "textured_pei")
    assert list(tmp_path.iterdir()) == []


def test_build_gcode_goes_through_generate_gcode(monkeypatch: pytest.MonkeyPatch) -> None:
    import anticline.pipeline as pipeline_module

    sentinel = object()
    seen: list[dict[str, object]] = []

    def fake_generate(toolpath: object, **kwargs: object) -> object:
        seen.append({"toolpath": toolpath, **kwargs})
        return sentinel

    monkeypatch.setattr(pipeline_module, "generate_gcode", fake_generate)
    _slice, post = _settings()
    marker = object()
    got = build_gcode(marker, A1, post, "smooth_pei")  # type: ignore[arg-type]
    assert got is sentinel
    assert seen[0]["toolpath"] is marker
    assert seen[0]["plate_type"] == "smooth_pei"
    assert seen[0]["machine"] is A1


def test_build_gcode_refuses_an_unsafe_toolpath() -> None:
    builder = ToolpathBuilder()
    # X = 200 mm is off the A1 mini's 180 mm bed: the export gate must refuse it.
    builder.extrude(
        [[100.0, 100.0, 0.2], [200.0, 100.0, 0.2]],
        width=0.42,
        height=0.2,
        feed=50,
        feature=Feature.OUTER_WALL,
        layer=0,
    )
    _slice, post = _settings()
    with pytest.raises(PostError, match="export blocked"):
        build_gcode(builder.build(), A1, post, "textured_pei")


def test_export_replaces_an_existing_file(tmp_path: Path) -> None:
    slice_settings, post = _settings()
    result, _ = slice_and_check(Plate(bodies=(_cube(),)), slice_settings, A1)
    out = tmp_path / "cube.gcode"
    out.write_text("old", encoding="ascii")
    gcode = export_gcode_file(result.toolpath, A1, post, "textured_pei", out)
    assert out.read_text(encoding="ascii") == gcode.text


def test_skipped_parts_message_empty_for_none() -> None:
    """No left-out parts, no message."""
    assert skipped_parts_message(()) == ""


def test_skipped_parts_message_singular_and_plural() -> None:
    """One part reads "1 part is", several read "N parts are"; names are listed."""
    one = skipped_parts_message(["Lid"])
    assert "1 part is" in one
    assert "Lid" in one
    two = skipped_parts_message(["Lid", "Base"])
    assert "2 parts are" in two
    assert "Lid" in two
    assert "Base" in two


def test_skipped_parts_message_caps_the_names() -> None:
    """At most MAX_NAMED_PARTS names appear, then "and N more"."""
    names = [f"part{i}" for i in range(MAX_NAMED_PARTS + 3)]
    text = skipped_parts_message(names)
    assert "and 3 more" in text
    assert f"part{MAX_NAMED_PARTS - 1}" in text
    assert f"part{MAX_NAMED_PARTS}" not in text
    assert "more" not in skipped_parts_message(names[:MAX_NAMED_PARTS])


def test_slice_and_check_reports_the_skipped_part() -> None:
    """A part beside the bed is left out of the slice and named in the result."""
    far = dataclasses.replace(_cube(x=400.0), id="far", name="far cube")
    result, _report = slice_and_check(Plate(bodies=(_cube(), far)), SliceSettings(), A1)
    assert result.skipped_parts == ("far cube",)


# ------------------------------------------------------ balance warnings (ADR-0030)
def _result(
    skipped_parts: tuple[str, ...] = (),
    lost_balance: tuple[str, ...] = (),
    old_balance: tuple[str, ...] = (),
) -> SliceResult:
    return SliceResult(
        toolpath=ToolpathBuilder().build(),
        layer_count=0,
        part_volume_mm3=0.0,
        skipped_parts=skipped_parts,
        lost_balance=lost_balance,
        old_balance=old_balance,
    )


def test_balance_message_is_empty_when_nothing_is_wrong() -> None:
    assert balance_message(_result()) == ""


def test_balance_message_names_parts_that_lost_their_balance() -> None:
    text = balance_message(_result(lost_balance=("Drum",)))
    assert "Drum" in text
    assert "not balanced any more" in text
    assert "balance it again" not in text


def test_balance_message_names_parts_that_are_out_of_date() -> None:
    text = balance_message(_result(old_balance=("Gear",)))
    assert "Gear" in text
    assert "balance it again" in text
    assert "not balanced any more" not in text


def test_balance_message_says_both_in_one_text() -> None:
    text = balance_message(_result(lost_balance=("Drum",), old_balance=("Gear",)))
    assert "Drum" in text
    assert "Gear" in text
    assert text.index("Drum") < text.index("Gear")
    assert "\n" not in text


def test_balance_message_caps_the_names() -> None:
    names = tuple(f"part{i}" for i in range(MAX_NAMED_PARTS + 3))
    for result in (_result(lost_balance=names), _result(old_balance=names)):
        text = balance_message(result)
        assert "and 3 more" in text
        assert f"part{MAX_NAMED_PARTS}" not in text
        assert f"part{MAX_NAMED_PARTS - 1}" in text


def test_slice_warnings_is_empty_for_a_clean_slice() -> None:
    assert slice_warnings(_result()) == []


def test_slice_warnings_has_one_message_per_kind_in_a_fixed_order() -> None:
    result = _result(skipped_parts=("Lid",), lost_balance=("Drum",), old_balance=("Gear",))
    messages = slice_warnings(result)
    assert len(messages) == 2
    assert messages[0] == skipped_parts_message(["Lid"])
    assert messages[1] == balance_message(result)


def test_slice_warnings_with_only_a_balance_problem() -> None:
    assert slice_warnings(_result(old_balance=("Gear",))) == [
        balance_message(_result(old_balance=("Gear",)))
    ]


def test_slice_and_check_leaves_old_balance_empty_for_parts_without_one() -> None:
    result, _report = slice_and_check(Plate(bodies=(_cube(),)), SliceSettings(), A1)
    assert result.old_balance == ()
    assert result.lost_balance == ()
    assert slice_warnings(result) == []


def _balanced_cube(**more: float) -> Body:
    from anticline.model.balance import Balance, BalanceGoal, WidthField
    from anticline.model.transform import Transform

    body = _cube(**more)
    widths = WidthField(np.zeros(3), 100.0, np.ones((2, 2, 2)))
    balance = Balance(
        home=body.transform,
        axis_point=np.zeros(3),
        axis_direction=np.array([0.0, 0.0, 1.0]),
        goal=BalanceGoal.EITHER,
        widths=widths,
        fingerprint="0" * 64,  # of something else
    )
    del Transform
    return dataclasses.replace(body, balance=balance)


def test_slice_and_check_marks_a_balance_made_for_something_else_as_old() -> None:
    plate = Plate(bodies=(_balanced_cube(),))
    result, _report = slice_and_check(plate, SliceSettings(), A1)
    assert result.old_balance == ("cube",)
    assert result.lost_balance == ()
    (message,) = slice_warnings(result)
    assert "cube" in message


def test_slice_and_check_has_no_old_balance_when_the_fingerprint_matches() -> None:
    from anticline.balance.part import fingerprint

    machine_settings = SliceSettings().with_machine_limits(A1.layer_height.min_mm)
    body = _balanced_cube()
    assert body.balance is not None
    fresh = dataclasses.replace(
        body,
        balance=dataclasses.replace(
            body.balance, fingerprint=fingerprint(Plate(bodies=(body,)), body, machine_settings)
        ),
    )
    result, _report = slice_and_check(Plate(bodies=(fresh,)), SliceSettings(), A1)
    assert result.old_balance == ()


def test_a_part_that_lost_its_balance_is_not_also_called_old() -> None:
    scaled = dataclasses.replace(
        _balanced_cube(),
        transform=_balanced_cube().transform.__class__.from_parts(
            (90.0, 90.0, 0.0), (0.0, 0.0, 0.0), (1.2, 1.2, 1.2)
        ),
    )
    result, _report = slice_and_check(Plate(bodies=(scaled,)), SliceSettings(), A1)
    assert result.lost_balance == ("cube",)
    assert result.old_balance == ()


def test_a_skipped_part_is_not_called_old() -> None:
    far = dataclasses.replace(_balanced_cube(x=400.0), id="far", name="far cube")
    result, _report = slice_and_check(Plate(bodies=(_cube(), far)), SliceSettings(), A1)
    assert result.skipped_parts == ("far cube",)
    assert result.old_balance == ()


# ----------------------------------------------------------- plate_gcode_path (ADR-0027)
def test_plate_gcode_path_is_unchanged_for_one_plate() -> None:
    path = Path("out") / "part.gcode"
    assert plate_gcode_path(path, 0, 1) == path


def test_plate_gcode_path_numbers_plates_from_1() -> None:
    path = Path("out") / "part.gcode"
    assert plate_gcode_path(path, 0, 3) == Path("out") / "part-plate-1.gcode"
    assert plate_gcode_path(path, 1, 3) == Path("out") / "part-plate-2.gcode"
    assert plate_gcode_path(path, 2, 3) == Path("out") / "part-plate-3.gcode"


def test_plate_gcode_path_only_changes_the_last_suffix() -> None:
    assert plate_gcode_path(Path("a.b.gcode"), 1, 2) == Path("a.b-plate-2.gcode")
    assert plate_gcode_path(Path("job"), 1, 2) == Path("job-plate-2")
    assert plate_gcode_path(Path("x.3mf"), 0, 2) == Path("x-plate-1.3mf")


def test_plate_gcode_path_keeps_the_folder() -> None:
    path = Path("some") / "deep folder" / "p.gcode"
    assert plate_gcode_path(path, 1, 2).parent == path.parent


@given(count=st.integers(2, 36), name=st.from_regex(r"[A-Za-z0-9_]{1,12}", fullmatch=True))
def test_plate_gcode_path_never_gives_two_plates_the_same_file(count: int, name: str) -> None:
    """Numbered names are all different, and none is the unnumbered name."""
    path = Path("d") / f"{name}.gcode"
    names = [plate_gcode_path(path, i, count) for i in range(count)]
    assert len(set(names)) == count
    assert path not in names
    assert all(PurePosixPath(n.name).suffix == ".gcode" for n in names)
