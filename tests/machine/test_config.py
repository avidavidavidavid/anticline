"""Tests for ``anticline.machine.config`` schema types and the built-in A1 mini values."""

from __future__ import annotations

import copy
from typing import Any

import msgspec
import pytest

from anticline.machine.config import (
    MACHINE_CONFIG_SCHEMA_VERSION,
    SYSTEM_CONFIG_SCHEMA_VERSION,
    Axis,
    ExtruderToolhead,
    FileExportConnection,
    Kinematics,
    MachineConfig,
    SystemConfig,
)
from anticline.machine.configfile import (
    builtin_machine_configs,
    builtin_system_config,
    machine_for,
)


@pytest.fixture(scope="module")
def a1() -> MachineConfig:
    return builtin_machine_configs()["bambu_a1_mini"]


def _axis(cfg: MachineConfig, name: str) -> Axis:
    (axis,) = (a for a in cfg.axes if a.name == name)
    return axis


def test_schema_versions() -> None:
    assert MACHINE_CONFIG_SCHEMA_VERSION == 1
    assert SYSTEM_CONFIG_SCHEMA_VERSION == 1


def test_builtin_machines_are_the_a1_mini_p1s_h2d_and_qidi_plus4() -> None:
    assert set(builtin_machine_configs()) == {
        "bambu_a1_mini",
        "bambu_h2d",
        "bambu_p1s",
        "qidi_plus4",
    }


class TestA1MiniValues:
    """Values per docs/research/bambu-a1-mini.md sections 1.2-1.3."""

    def test_identity(self, a1: MachineConfig) -> None:
        assert a1.id == "bambu_a1_mini"
        assert a1.schema_version == 1
        assert a1.name == "Bambu Lab A1 mini"
        assert a1.kinematics is Kinematics.BED_SLINGER

    def test_build_volume(self, a1: MachineConfig) -> None:
        assert (a1.build_volume.x_mm, a1.build_volume.y_mm, a1.build_volume.z_mm) == (
            180.0,
            180.0,
            180.0,
        )

    @pytest.mark.parametrize(
        ("name", "speed", "accel", "jerk"),
        [
            ("x", 500.0, 20000.0, 9.0),
            ("y", 500.0, 20000.0, 9.0),
            ("z", 30.0, 1500.0, 5.0),
            ("e", 30.0, 5000.0, 3.0),
        ],
    )
    def test_axis_limits(
        self, a1: MachineConfig, name: str, speed: float, accel: float, jerk: float
    ) -> None:
        axis = _axis(a1, name)
        assert axis.max_speed_mm_s == pytest.approx(speed, abs=1e-9)
        assert axis.max_accel_mm_s2 == pytest.approx(accel, abs=1e-9)
        assert axis.max_jerk_mm_s == pytest.approx(jerk, abs=1e-9)

    def test_axis_names_each_once(self, a1: MachineConfig) -> None:
        assert sorted(a.name for a in a1.axes) == ["e", "x", "y", "z"]

    @pytest.mark.parametrize(
        ("name", "lo", "hi"),
        # Smallest ranges containing every absolute move in Bambu's start/end
        # templates (X-13.5, Y-4, Y185); unverified (research/bambu-a1-mini.md 1.3).
        [("x", -13.5, 180.0), ("y", -4.0, 185.0), ("z", 0.0, 180.0)],
    )
    def test_travel(self, a1: MachineConfig, name: str, lo: float, hi: float) -> None:
        axis = _axis(a1, name)
        assert axis.travel_min_mm == pytest.approx(lo, abs=1e-9)
        assert axis.travel_max_mm == pytest.approx(hi, abs=1e-9)

    def test_heated_bed_limit(self, a1: MachineConfig) -> None:
        assert a1.bed.max_temp_c == pytest.approx(80.0)  # owner-confirmed spec

    def test_hot_end_limit(self, a1: MachineConfig) -> None:
        assert a1.toolheads[0].max_nozzle_temp_c == pytest.approx(300.0)  # owner-confirmed

    def test_extruder_axis_has_no_travel(self, a1: MachineConfig) -> None:
        e = _axis(a1, "e")
        assert e.travel_min_mm is None
        assert e.travel_max_mm is None

    def test_toolhead(self, a1: MachineConfig) -> None:
        (head,) = a1.toolheads
        assert isinstance(head, ExtruderToolhead)
        assert head.name == "T0"
        assert head.nozzle_diameter_mm == pytest.approx(0.4, abs=1e-9)
        assert head.nozzle_height_mm == pytest.approx(4.76, abs=1e-9)
        assert head.clearance.radius_mm == pytest.approx(57.0, abs=1e-9)
        assert head.clearance.height_to_rod_mm == pytest.approx(25.0, abs=1e-9)
        assert head.clearance.dist_to_rod_mm == pytest.approx(56.5, abs=1e-9)
        assert head.offset_mm == (0.0, 0.0, 0.0)

    def test_layer_height(self, a1: MachineConfig) -> None:
        assert a1.layer_height.min_mm == pytest.approx(0.08, abs=1e-9)
        assert a1.layer_height.max_mm == pytest.approx(0.28, abs=1e-9)

    def test_plates_default_first(self, a1: MachineConfig) -> None:
        assert [p.name for p in a1.plates] == ["textured_pei", "smooth_pei"]

    def test_dialect(self, a1: MachineConfig) -> None:
        assert a1.post_processor.dialect == "bambu_marlin"

    def test_no_keepouts_or_io(self, a1: MachineConfig) -> None:
        assert a1.keepouts == ()
        assert a1.io == ()


class TestBuiltinSystem:
    def test_contents(self) -> None:
        machines = builtin_machine_configs()
        system = builtin_system_config(machines)
        assert [m.id for m in system.machines] == ["a1_mini", "p1s", "h2d", "qidi_plus4"]
        entry = system.machines[0]
        assert entry.id == "a1_mini"
        assert entry.machine_config == "bambu_a1_mini"
        assert isinstance(entry.connection, FileExportConnection)
        assert entry.connection.default_dir is None
        assert system.default_machine == "a1_mini"

    def test_machine_for_none_is_a1_mini(self) -> None:
        machines = builtin_machine_configs()
        system = builtin_system_config(machines)
        assert machine_for(system, None, machines) is machines["bambu_a1_mini"]

    def test_machine_for_explicit_id(self) -> None:
        machines = builtin_machine_configs()
        system = builtin_system_config(machines)
        assert machine_for(system, "a1_mini", machines).id == "bambu_a1_mini"

    def test_machine_for_unknown_id(self) -> None:
        machines = builtin_machine_configs()
        system = builtin_system_config(machines)
        with pytest.raises(KeyError):
            machine_for(system, "nope", machines)

    def test_machine_for_none_without_default_uses_first(self) -> None:
        machines = builtin_machine_configs()
        system = builtin_system_config(machines)
        no_default = msgspec.structs.replace(system, default_machine=None)
        assert machine_for(no_default, None, machines).id == "bambu_a1_mini"

    def test_machine_for_resolves_entry_id_not_config_id(self) -> None:
        machines = builtin_machine_configs()
        system = builtin_system_config(machines)
        with pytest.raises(KeyError):
            machine_for(system, "bambu_a1_mini", machines)


class TestStructInvariants:
    def test_frozen(self, a1: MachineConfig) -> None:
        with pytest.raises(AttributeError):
            a1.id = "other"  # type: ignore[misc]

    def test_round_trip_machine(self, a1: MachineConfig) -> None:
        again = msgspec.json.decode(msgspec.json.encode(a1), type=MachineConfig)
        assert again == a1

    def test_round_trip_system(self) -> None:
        system = builtin_system_config(builtin_machine_configs())
        again = msgspec.json.decode(msgspec.json.encode(system), type=SystemConfig)
        assert again == system

    def test_toolhead_encodes_type_tag(self, a1: MachineConfig) -> None:
        raw: Any = msgspec.json.decode(msgspec.json.encode(a1))
        assert raw["toolheads"][0]["type"] == "extruder"

    def test_deepcopy_equal(self, a1: MachineConfig) -> None:
        assert copy.deepcopy(a1) == a1
