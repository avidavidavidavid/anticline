"""Tests for ``anticline.machine.configfile``: validation, loading and the library."""

from __future__ import annotations

import json
from collections.abc import Callable
from importlib import resources
from pathlib import Path
from typing import Any

import msgspec
import pytest

from anticline.core.jsonfile import JsonFileError
from anticline.machine.config import MachineConfig, SystemConfig
from anticline.machine.configfile import (
    BUILTIN_SOURCE,
    MAX_CONFIG_BYTES,
    ConfigFileError,
    builtin_machine_configs,
    builtin_system_config,
    decode_machine_config,
    decode_system_config,
    default_machine_id,
    entry_for,
    load_machine_config,
    load_machine_library,
    load_system_config,
    machine_for,
    validate_machine_config,
)

Doc = dict[str, Any]


def _read(*parts: str) -> bytes:
    node = resources.files("anticline.machine")
    for part in parts:
        node = node / part
    return node.read_bytes()


@pytest.fixture
def machine_doc() -> Doc:
    """A fresh, mutable dict of the built-in A1 mini machine config."""
    doc = json.loads(_read("builtin", "machine_configs", "bambu_a1_mini.json"))
    assert isinstance(doc, dict)
    return doc


BUILTIN_IDS: frozenset[str] = frozenset({"bambu_a1_mini", "bambu_h2d", "bambu_p1s", "qidi_plus4"})
"""The machine configs shipped with Anticline (P1S 2026-12-06, Qidi Plus 4 2026-12-11)."""


@pytest.fixture
def system_doc() -> Doc:
    """A fresh, mutable dict of the built-in system config."""
    doc = json.loads(_read("builtin", "anticline_config.json"))
    assert isinstance(doc, dict)
    # The tests below work on a one-machine system (its first entry, the A1 mini).
    doc["machines"] = doc["machines"][:1]
    return doc


def enc(doc: Doc) -> bytes:
    return json.dumps(doc).encode()


def _keepout(name: str = "box") -> Doc:
    return {"name": name, "min_mm": [0, 0, 0], "max_mm": [1, 1, 1]}


def _axis(doc: Doc, name: str) -> Doc:
    axis: Doc = next(a for a in doc["axes"] if a["name"] == name)
    return axis


# ---------------------------------------------------------------- happy paths


def test_error_is_json_file_error() -> None:
    assert issubclass(ConfigFileError, JsonFileError)


def test_builtin_document_decodes(machine_doc: Doc) -> None:
    cfg = decode_machine_config(enc(machine_doc), source="mem")
    assert cfg == builtin_machine_configs()["bambu_a1_mini"]


def test_bom_accepted(machine_doc: Doc) -> None:
    cfg = decode_machine_config(b"\xef\xbb\xbf" + enc(machine_doc))
    assert cfg.id == "bambu_a1_mini"


def test_missing_toolhead_type_is_accepted(machine_doc: Doc) -> None:
    # Tolerated only while ExtruderToolhead is the union's sole member; adding a second
    # member needs a schema_version bump and a migration (see config.Toolhead).
    del machine_doc["toolheads"][0]["type"]
    assert decode_machine_config(enc(machine_doc)).toolheads[0].name == "T0"


def test_extensions_preserved(machine_doc: Doc) -> None:
    machine_doc["extensions"] = {"anything": [1, {"a": 2}]}
    assert decode_machine_config(enc(machine_doc)).extensions == {"anything": [1, {"a": 2}]}


def test_io_point_accepted(machine_doc: Doc) -> None:
    machine_doc["io"] = [{"name": "probe_z", "kind": "probe", "axis": "z"}]
    assert decode_machine_config(enc(machine_doc)).io[0].name == "probe_z"


def test_valid_keepout_accepted(machine_doc: Doc) -> None:
    machine_doc["keepouts"] = [_keepout()]
    assert decode_machine_config(enc(machine_doc)).keepouts[0].name == "box"


def test_round_trip(machine_doc: Doc) -> None:
    cfg = decode_machine_config(enc(machine_doc))
    again = decode_machine_config(msgspec.json.encode(cfg))
    assert again == cfg


def test_validate_machine_config_accepts_builtin() -> None:
    validate_machine_config(builtin_machine_configs()["bambu_a1_mini"])


def test_validate_machine_config_default_source_label(machine_doc: Doc) -> None:
    cfg = decode_machine_config(enc(machine_doc))
    bad = msgspec.structs.replace(
        cfg, layer_height=msgspec.structs.replace(cfg.layer_height, max_mm=0.4)
    )
    with pytest.raises(ConfigFileError) as info:
        validate_machine_config(bad)
    assert info.value.source == "<memory>"
    assert "$.layer_height.max_mm" in info.value.message


# ------------------------------------------------------- cross-field rejection


def _missing_axis(d: Doc) -> None:
    d["axes"] = [a for a in d["axes"] if a["name"] != "z"]


def _duplicate_axis(d: Doc) -> None:
    d["axes"].append(dict(_axis(d, "x")))


def _e_with_travel(d: Doc) -> None:
    e = _axis(d, "e")
    e["travel_min_mm"] = 0.0
    e["travel_max_mm"] = 10.0


def _x_without_travel(d: Doc) -> None:
    del _axis(d, "x")["travel_min_mm"]
    del _axis(d, "x")["travel_max_mm"]


def _x_one_sided_travel(d: Doc) -> None:
    del _axis(d, "x")["travel_max_mm"]


def _travel_equal(d: Doc) -> None:
    _axis(d, "y")["travel_min_mm"] = 0.0
    _axis(d, "y")["travel_max_mm"] = 0.0


def _travel_reversed(d: Doc) -> None:
    ax = _axis(d, "z")
    ax["travel_min_mm"], ax["travel_max_mm"] = -10.0, -20.0


def _volume_exceeds_max(d: Doc) -> None:
    d["build_volume"]["y_mm"] = 200.0


def _volume_below_min(d: Doc) -> None:
    _axis(d, "z")["travel_min_mm"] = 5.0


def _dup_toolhead(d: Doc) -> None:
    d["toolheads"].append(dict(d["toolheads"][0]))


def _dup_plate(d: Doc) -> None:
    d["plates"].append(dict(d["plates"][0]))


def _dup_keepout(d: Doc) -> None:
    d["keepouts"] = [_keepout("a"), _keepout("a")]


def _dup_io(d: Doc) -> None:
    pt = {"name": "sw", "kind": "endstop", "axis": "x"}
    d["io"] = [pt, dict(pt)]


def _keepout_flat(d: Doc) -> None:
    d["keepouts"] = [{"name": "k", "min_mm": [0, 0, 0], "max_mm": [1, 0, 1]}]


def _keepout_reversed(d: Doc) -> None:
    d["keepouts"] = [{"name": "k", "min_mm": [5, 0, 0], "max_mm": [1, 1, 1]}]


def _layer_min_gt_max(d: Doc) -> None:
    d["layer_height"] = {"min_mm": 0.2, "max_mm": 0.1}


def _layer_max_eq_nozzle(d: Doc) -> None:
    d["layer_height"]["max_mm"] = 0.4


def _layer_max_gt_nozzle(d: Doc) -> None:
    d["layer_height"]["max_mm"] = 0.5


CROSS_FIELD_CASES: list[tuple[str, Callable[[Doc], None], str]] = [
    ("missing_axis", _missing_axis, "$.axes"),
    ("duplicate_axis", _duplicate_axis, "$.axes"),
    ("e_with_travel", _e_with_travel, "$.axes[3]"),
    ("x_without_travel", _x_without_travel, "$.axes[0]"),
    ("x_one_sided_travel", _x_one_sided_travel, "$.axes[0]"),
    ("travel_equal", _travel_equal, "$.axes[1]"),
    ("travel_reversed", _travel_reversed, "$.axes[2]"),
    ("volume_exceeds_max", _volume_exceeds_max, "$.build_volume.y_mm"),
    ("volume_below_min", _volume_below_min, "$.build_volume.z_mm"),
    ("dup_toolhead", _dup_toolhead, "$.toolheads[1].name"),
    ("dup_plate", _dup_plate, "$.plates[2].name"),
    ("dup_keepout", _dup_keepout, "$.keepouts[1].name"),
    ("dup_io", _dup_io, "$.io[1].name"),
    ("keepout_flat", _keepout_flat, "$.keepouts[0]"),
    ("keepout_reversed", _keepout_reversed, "$.keepouts[0]"),
    ("layer_min_gt_max", _layer_min_gt_max, "$.layer_height"),
    ("layer_max_eq_nozzle", _layer_max_eq_nozzle, "$.layer_height.max_mm"),
    ("layer_max_gt_nozzle", _layer_max_gt_nozzle, "$.layer_height.max_mm"),
]


@pytest.mark.parametrize(
    ("mutate", "path"),
    [pytest.param(m, p, id=i) for i, m, p in CROSS_FIELD_CASES],
)
def test_cross_field_rejections(machine_doc: Doc, mutate: Callable[[Doc], None], path: str) -> None:
    mutate(machine_doc)
    with pytest.raises(ConfigFileError) as info:
        decode_machine_config(enc(machine_doc), source="m.json")
    assert info.value.source == "m.json"
    assert path in info.value.message


def test_layer_max_checks_smallest_nozzle(machine_doc: Doc) -> None:
    second = json.loads(json.dumps(machine_doc["toolheads"][0]))
    second["name"] = "T1"
    second["nozzle_diameter_mm"] = 0.25
    machine_doc["toolheads"].append(second)
    with pytest.raises(ConfigFileError) as info:
        decode_machine_config(enc(machine_doc))
    assert "$.layer_height.max_mm" in info.value.message


def test_layer_min_equal_max_is_allowed(machine_doc: Doc) -> None:
    machine_doc["layer_height"] = {"min_mm": 0.2, "max_mm": 0.2}
    assert decode_machine_config(enc(machine_doc)).layer_height.min_mm == 0.2


def test_travel_may_exceed_build_volume(machine_doc: Doc) -> None:
    _axis(machine_doc, "x")["travel_min_mm"] = -5.0
    _axis(machine_doc, "x")["travel_max_mm"] = 200.0
    assert decode_machine_config(enc(machine_doc)).axes[0].travel_max_mm == 200.0


# -------------------------------------------------------- schema-level rejection


def _unknown_top(d: Doc) -> None:
    d["bogus"] = 1


def _unknown_nested(d: Doc) -> None:
    d["build_volume"]["bogus"] = 1


def _unknown_in_list(d: Doc) -> None:
    d["axes"][1]["bogus"] = 1


def _bad_id_upper(d: Doc) -> None:
    d["id"] = "Bad-Id"


def _bad_id_digit_first(d: Doc) -> None:
    d["id"] = "1abc"


def _bad_id_empty(d: Doc) -> None:
    d["id"] = ""


def _bad_id_long(d: Doc) -> None:
    d["id"] = "a" * 65


def _neg_volume(d: Doc) -> None:
    d["build_volume"]["x_mm"] = -1.0


def _zero_volume(d: Doc) -> None:
    d["build_volume"]["z_mm"] = 0.0


def _zero_speed(d: Doc) -> None:
    d["axes"][0]["max_speed_mm_s"] = 0.0


def _neg_clearance(d: Doc) -> None:
    d["toolheads"][0]["clearance"]["radius_mm"] = -3.0


def _zero_nozzle(d: Doc) -> None:
    d["toolheads"][0]["nozzle_diameter_mm"] = 0.0


def _wrong_tag(d: Doc) -> None:
    d["toolheads"][0]["type"] = "laser"


def _empty_toolheads(d: Doc) -> None:
    d["toolheads"] = []


def _empty_plates(d: Doc) -> None:
    d["plates"] = []


def _bad_dialect(d: Doc) -> None:
    d["post_processor"]["dialect"] = "reprap_unknown"


def _bad_kinematics(d: Doc) -> None:
    d["kinematics"] = "delta"


def _missing_field(d: Doc) -> None:
    del d["post_processor"]


def _wrong_type(d: Doc) -> None:
    d["name"] = 5


def _empty_name(d: Doc) -> None:
    d["name"] = ""


def _bad_plate_name(d: Doc) -> None:
    d["plates"][0]["name"] = "Textured PEI"


SCHEMA_CASES: list[tuple[str, Callable[[Doc], None], str]] = [
    ("unknown_top", _unknown_top, "bogus"),
    ("unknown_nested", _unknown_nested, "$.build_volume"),
    ("unknown_in_list", _unknown_in_list, "$.axes[1]"),
    ("bad_id_upper", _bad_id_upper, "$.id"),
    ("bad_id_digit_first", _bad_id_digit_first, "$.id"),
    ("bad_id_empty", _bad_id_empty, "$.id"),
    ("bad_id_long", _bad_id_long, "$.id"),
    ("neg_volume", _neg_volume, "$.build_volume.x_mm"),
    ("zero_volume", _zero_volume, "$.build_volume.z_mm"),
    ("zero_speed", _zero_speed, "$.axes[0].max_speed_mm_s"),
    ("neg_clearance", _neg_clearance, "$.toolheads[0].clearance.radius_mm"),
    ("zero_nozzle", _zero_nozzle, "$.toolheads[0].nozzle_diameter_mm"),
    ("wrong_tag", _wrong_tag, "$.toolheads[0].type"),
    ("empty_toolheads", _empty_toolheads, "$.toolheads"),
    ("empty_plates", _empty_plates, "$.plates"),
    ("bad_dialect", _bad_dialect, "$.post_processor.dialect"),
    ("bad_kinematics", _bad_kinematics, "$.kinematics"),
    ("missing_field", _missing_field, "post_processor"),
    ("wrong_type", _wrong_type, "$.name"),
    ("empty_name", _empty_name, "$.name"),
    ("bad_plate_name", _bad_plate_name, "$.plates[0].name"),
]


@pytest.mark.parametrize(
    ("mutate", "path"),
    [pytest.param(m, p, id=i) for i, m, p in SCHEMA_CASES],
)
def test_schema_rejections(machine_doc: Doc, mutate: Callable[[Doc], None], path: str) -> None:
    mutate(machine_doc)
    with pytest.raises(ConfigFileError) as info:
        decode_machine_config(enc(machine_doc), source="m.json")
    assert info.value.source == "m.json"
    assert path in info.value.message


def test_unknown_field_name_is_reported(machine_doc: Doc) -> None:
    machine_doc["bogus_field"] = 1
    with pytest.raises(ConfigFileError) as info:
        decode_machine_config(enc(machine_doc))
    assert "bogus_field" in info.value.message


# ------------------------------------------------------------ version / size


def test_newer_schema_version(machine_doc: Doc) -> None:
    machine_doc["schema_version"] = 2
    with pytest.raises(ConfigFileError) as info:
        decode_machine_config(enc(machine_doc))
    assert "newer" in info.value.message


@pytest.mark.parametrize("version", [0, -1])
def test_invalid_schema_version(machine_doc: Doc, version: int) -> None:
    machine_doc["schema_version"] = version
    with pytest.raises(ConfigFileError) as info:
        decode_machine_config(enc(machine_doc))
    assert "schema_version" in info.value.message


def test_missing_schema_version(machine_doc: Doc) -> None:
    del machine_doc["schema_version"]
    with pytest.raises(ConfigFileError):
        decode_machine_config(enc(machine_doc))


@pytest.mark.parametrize("data", [b"", b"not json", b"[]", b"null", b'{"schema_version": "1"}'])
def test_not_a_config(data: bytes) -> None:
    with pytest.raises(ConfigFileError):
        decode_machine_config(data)


def test_oversize(machine_doc: Doc) -> None:
    data = enc(machine_doc) + b" " * MAX_CONFIG_BYTES
    with pytest.raises(ConfigFileError) as info:
        decode_machine_config(data, source="big.json")
    assert info.value.source == "big.json"
    assert str(MAX_CONFIG_BYTES) in info.value.message


def test_exactly_max_size_accepted(machine_doc: Doc) -> None:
    body = enc(machine_doc)
    data = body + b" " * (MAX_CONFIG_BYTES - len(body))
    assert len(data) == MAX_CONFIG_BYTES
    assert decode_machine_config(data).id == "bambu_a1_mini"


def test_deep_nesting(machine_doc: Doc) -> None:
    deep = b"[" * 100_000 + b"]" * 100_000
    data = b'{"schema_version": 1, "extensions": ' + deep + b"}"
    with pytest.raises(ConfigFileError):
        decode_machine_config(data)


def test_deep_nesting_in_extensions_of_valid_doc(machine_doc: Doc) -> None:
    deep = b"[" * 100_000 + b"]" * 100_000
    text = enc(machine_doc)[:-1] + b', "extensions": ' + deep + b"}"
    with pytest.raises(ConfigFileError):
        decode_machine_config(text)


# ---------------------------------------------------------- load_machine_config


def test_load_machine_config_ok(tmp_path: Path, machine_doc: Doc) -> None:
    p = tmp_path / "bambu_a1_mini.json"
    p.write_bytes(enc(machine_doc))
    assert load_machine_config(p).id == "bambu_a1_mini"


def test_load_machine_config_id_must_match_stem(tmp_path: Path, machine_doc: Doc) -> None:
    p = tmp_path / "other_name.json"
    p.write_bytes(enc(machine_doc))
    with pytest.raises(ConfigFileError) as info:
        load_machine_config(p)
    assert "$.id" in info.value.message
    assert info.value.source == str(p)


def test_load_machine_config_missing(tmp_path: Path) -> None:
    with pytest.raises(ConfigFileError) as info:
        load_machine_config(tmp_path / "gone.json")
    assert "not found" in info.value.message


def test_load_machine_config_invalid_names_file(tmp_path: Path) -> None:
    p = tmp_path / "x.json"
    p.write_bytes(b"{")
    with pytest.raises(ConfigFileError) as info:
        load_machine_config(p)
    assert info.value.source == str(p)


def test_load_machine_config_oversize_file(tmp_path: Path) -> None:
    p = tmp_path / "bambu_a1_mini.json"
    p.write_bytes(b" " * (MAX_CONFIG_BYTES + 5))
    with pytest.raises(ConfigFileError):
        load_machine_config(p)


# ----------------------------------------------------------- load_machine_library


def _write_user(user: Path, file_stem: str, doc: Doc, *, id_: str | None = None) -> Path:
    folder = user / "machine_configs"
    folder.mkdir(parents=True, exist_ok=True)
    d = json.loads(json.dumps(doc))
    d["id"] = id_ if id_ is not None else file_stem
    path = folder / f"{file_stem}.json"
    path.write_bytes(enc(d))
    return path


def test_library_none_is_builtins_only() -> None:
    lib = load_machine_library(None)
    assert set(lib.configs) == BUILTIN_IDS
    assert dict(lib.sources) == dict.fromkeys(BUILTIN_IDS, BUILTIN_SOURCE)
    assert lib.errors == ()


def test_library_missing_folder_is_builtins_only(tmp_path: Path) -> None:
    lib = load_machine_library(tmp_path)
    assert set(lib.configs) == BUILTIN_IDS
    assert lib.errors == ()


def test_library_missing_user_dir(tmp_path: Path) -> None:
    lib = load_machine_library(tmp_path / "nope")
    assert set(lib.configs) == BUILTIN_IDS


def test_library_adds_new_id(tmp_path: Path, machine_doc: Doc) -> None:
    p = _write_user(tmp_path, "my_printer", machine_doc)
    lib = load_machine_library(tmp_path)
    assert set(lib.configs) == BUILTIN_IDS | {"my_printer"}
    assert lib.sources["my_printer"] == str(p)
    assert lib.sources["bambu_a1_mini"] == BUILTIN_SOURCE
    assert lib.errors == ()


def test_library_user_file_never_replaces_a_builtin(tmp_path: Path, machine_doc: Doc) -> None:
    """Built-ins are permanent (owner, 2026-12-06; audit F3): a differing user file with
    a built-in's id is ignored and reported; edits are moved to a copy at start-up."""
    machine_doc["name"] = "My tuned A1 mini"
    p = _write_user(tmp_path, "bambu_a1_mini", machine_doc)
    lib = load_machine_library(tmp_path)
    assert lib.configs["bambu_a1_mini"].name == "Bambu Lab A1 mini"
    assert lib.sources["bambu_a1_mini"] == BUILTIN_SOURCE
    assert set(lib.configs) == BUILTIN_IDS
    assert len(lib.errors) == 1
    assert lib.errors[0].source == str(p)
    assert "can't be replaced" in lib.errors[0].message


def test_library_invalid_files_skipped_and_reported(tmp_path: Path, machine_doc: Doc) -> None:
    good = _write_user(tmp_path, "good_one", machine_doc)
    folder = tmp_path / "machine_configs"
    broken = folder / "broken.json"
    broken.write_bytes(b"{not json")
    bad_rule = json.loads(json.dumps(machine_doc))
    bad_rule["id"] = "bad_rule"
    bad_rule["layer_height"]["max_mm"] = 9.0
    rule = folder / "bad_rule.json"
    rule.write_bytes(enc(bad_rule))
    mismatch = _write_user(tmp_path, "mismatch", machine_doc, id_="something_else")

    lib = load_machine_library(tmp_path)

    assert set(lib.configs) == BUILTIN_IDS | {"good_one"}
    assert lib.sources["good_one"] == str(good)
    assert {e.source for e in lib.errors} == {str(broken), str(rule), str(mismatch)}
    assert all(isinstance(e, ConfigFileError) for e in lib.errors)


def test_library_non_json_files_ignored(tmp_path: Path, machine_doc: Doc) -> None:
    folder = tmp_path / "machine_configs"
    folder.mkdir()
    (folder / "notes.txt").write_text("hello")
    (folder / "bambu_a1_mini.json.bak").write_bytes(b"garbage")
    (folder / "README").write_text("x")
    lib = load_machine_library(tmp_path)
    assert set(lib.configs) == BUILTIN_IDS
    assert lib.errors == ()


def test_library_bad_user_file_does_not_replace_builtin(tmp_path: Path, machine_doc: Doc) -> None:
    machine_doc["layer_height"]["max_mm"] = 9.0
    _write_user(tmp_path, "bambu_a1_mini", machine_doc)
    lib = load_machine_library(tmp_path)
    assert lib.configs["bambu_a1_mini"] == builtin_machine_configs()["bambu_a1_mini"]
    assert lib.sources["bambu_a1_mini"] == BUILTIN_SOURCE
    assert len(lib.errors) == 1


def test_library_is_read_only(tmp_path: Path) -> None:
    lib = load_machine_library(None)
    with pytest.raises(TypeError):
        lib.configs["x"] = builtin_machine_configs()["bambu_a1_mini"]  # type: ignore[index]


def test_library_directory_named_json_is_reported_not_fatal(
    tmp_path: Path, machine_doc: Doc
) -> None:
    (tmp_path / "machine_configs" / "dir.json").mkdir(parents=True)
    _write_user(tmp_path, "fine", machine_doc)
    lib = load_machine_library(tmp_path)
    assert "fine" in lib.configs
    assert len(lib.errors) == 1


# ------------------------------------------------------------------ system config


MACHINES = builtin_machine_configs()


def test_builtin_system_config_round_trip() -> None:
    system = builtin_system_config(MACHINES)
    assert decode_system_config(msgspec.json.encode(system), MACHINES) == system


def test_system_duplicate_machine_ids(system_doc: Doc) -> None:
    system_doc["machines"].append(dict(system_doc["machines"][0]))
    with pytest.raises(ConfigFileError) as info:
        decode_system_config(enc(system_doc), MACHINES, source="s.json")
    assert "$.machines[1].id" in info.value.message
    assert info.value.source == "s.json"


def test_system_unknown_machine_config(system_doc: Doc) -> None:
    system_doc["machines"][0]["machine_config"] = "does_not_exist"
    with pytest.raises(ConfigFileError) as info:
        decode_system_config(enc(system_doc), MACHINES)
    assert "$.machines[0].machine_config" in info.value.message


def test_system_default_machine_not_found(system_doc: Doc) -> None:
    system_doc["default_machine"] = "ghost"
    with pytest.raises(ConfigFileError) as info:
        decode_system_config(enc(system_doc), MACHINES)
    assert "$.default_machine" in info.value.message


def test_system_default_machine_null_ok(system_doc: Doc) -> None:
    system_doc["default_machine"] = None
    assert decode_system_config(enc(system_doc), MACHINES).default_machine is None


def test_system_two_machines_same_config(system_doc: Doc) -> None:
    second = json.loads(json.dumps(system_doc["machines"][0]))
    second["id"] = "a1_mini_two"
    system_doc["machines"].append(second)
    cfg = decode_system_config(enc(system_doc), MACHINES)
    assert [m.id for m in cfg.machines] == ["a1_mini", "a1_mini_two"]


def test_system_unknown_field(system_doc: Doc) -> None:
    system_doc["bogus"] = 1
    with pytest.raises(ConfigFileError) as info:
        decode_system_config(enc(system_doc), MACHINES)
    assert "bogus" in info.value.message


def test_system_empty_machines(system_doc: Doc) -> None:
    system_doc["machines"] = []
    system_doc["default_machine"] = None
    with pytest.raises(ConfigFileError) as info:
        decode_system_config(enc(system_doc), MACHINES)
    assert "$.machines" in info.value.message


def test_system_bad_connection_tag(system_doc: Doc) -> None:
    system_doc["machines"][0]["connection"] = {"type": "ftp"}
    with pytest.raises(ConfigFileError) as info:
        decode_system_config(enc(system_doc), MACHINES)
    assert "$.machines[0].connection.type" in info.value.message


def test_system_bad_machine_id_pattern(system_doc: Doc) -> None:
    system_doc["machines"][0]["id"] = "Bad Id"
    with pytest.raises(ConfigFileError) as info:
        decode_system_config(enc(system_doc), MACHINES)
    assert "$.machines[0].id" in info.value.message


@pytest.mark.parametrize("version", [2, 0])
def test_system_bad_version(system_doc: Doc, version: int) -> None:
    system_doc["schema_version"] = version
    with pytest.raises(ConfigFileError):
        decode_system_config(enc(system_doc), MACHINES)


def test_system_oversize(system_doc: Doc) -> None:
    with pytest.raises(ConfigFileError):
        decode_system_config(enc(system_doc) + b" " * MAX_CONFIG_BYTES, MACHINES)


def test_system_deep_nesting() -> None:
    data = b'{"schema_version": 1, "extensions": ' + b"[" * 100_000 + b"]" * 100_000 + b"}"
    with pytest.raises(ConfigFileError):
        decode_system_config(data, MACHINES)


def test_load_system_config_none_is_builtin() -> None:
    assert load_system_config(None, MACHINES) == builtin_system_config(MACHINES)


def test_load_system_config_missing_file_is_builtin(tmp_path: Path) -> None:
    assert load_system_config(tmp_path, MACHINES) == builtin_system_config(MACHINES)


def test_load_system_config_user_file(tmp_path: Path, system_doc: Doc) -> None:
    system_doc["machines"][0]["name"] = "Shop printer"
    (tmp_path / "anticline_config.json").write_bytes(enc(system_doc))
    cfg: SystemConfig = load_system_config(tmp_path, MACHINES)
    assert cfg.machines[0].name == "Shop printer"


def test_load_system_config_invalid_user_file(tmp_path: Path) -> None:
    p = tmp_path / "anticline_config.json"
    p.write_bytes(b"{broken")
    with pytest.raises(ConfigFileError) as info:
        load_system_config(tmp_path, MACHINES)
    assert info.value.source == str(p)


def test_load_system_config_dangling_reference_in_user_file(
    tmp_path: Path, system_doc: Doc
) -> None:
    system_doc["machines"][0]["machine_config"] = "nope"
    (tmp_path / "anticline_config.json").write_bytes(enc(system_doc))
    with pytest.raises(ConfigFileError) as info:
        load_system_config(tmp_path, MACHINES)
    assert "$.machines[0].machine_config" in info.value.message


def test_load_system_config_directory_in_place_of_file(tmp_path: Path) -> None:
    (tmp_path / "anticline_config.json").mkdir()
    with pytest.raises(ConfigFileError):
        load_system_config(tmp_path, MACHINES)


def test_user_machine_usable_in_system_config(tmp_path: Path, machine_doc: Doc) -> None:
    _write_user(tmp_path, "my_printer", machine_doc)
    lib = load_machine_library(tmp_path)
    doc: Doc = {
        "schema_version": 1,
        "machines": [
            {
                "id": "p1",
                "machine_config": "my_printer",
                "name": "P1",
                "connection": {"type": "file_export", "default_dir": "C:/gcode"},
            }
        ],
    }
    system = decode_system_config(enc(doc), lib.configs)
    assert machine_for(system, None, lib.configs).id == "my_printer"
    assert isinstance(lib.configs["my_printer"], MachineConfig)


def test_library_file_cap_is_reported(
    tmp_path: Path, machine_doc: Doc, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Shrink the cap instead of writing 257 files.
    monkeypatch.setattr("anticline.machine.configfile.MAX_USER_CONFIGS", 2)
    folder = tmp_path / "machine_configs"
    folder.mkdir()
    for i in range(3):
        doc = dict(machine_doc, id=f"user_{i}")
        (folder / f"user_{i}.json").write_bytes(enc(doc))
    lib = load_machine_library(tmp_path)
    assert {"user_0", "user_1"} <= set(lib.configs)
    assert "user_2" not in lib.configs
    assert any("only the first 2 of 3" in str(e) for e in lib.errors)


# ------------------------------------------------------------- review fixes (S4 step 2)


def test_unreadable_user_folder_falls_back_to_builtins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "machine_configs"
    folder.mkdir()
    real_iterdir = Path.iterdir

    def refuse(self: Path) -> object:
        if self == folder:
            raise PermissionError(13, "Access is denied")
        return real_iterdir(self)

    monkeypatch.setattr(Path, "iterdir", refuse)
    lib = load_machine_library(tmp_path)
    assert set(lib.configs) == BUILTIN_IDS
    assert len(lib.errors) == 1
    assert "cannot list folder: Access is denied" in str(lib.errors[0])


def test_upper_case_extension_is_read(tmp_path: Path, machine_doc: Doc) -> None:
    folder = tmp_path / "machine_configs"
    folder.mkdir()
    (folder / "mine.JSON").write_bytes(enc(dict(machine_doc, id="mine")))
    assert "mine" in load_machine_library(tmp_path).configs


@pytest.mark.parametrize(
    "bad", [r"\\host\share", "//host/share", r"\\?\C:\x", r"\\.\pipe\x", r"\/mixed"]
)
def test_network_export_dir_rejected(system_doc: Doc, bad: str) -> None:
    system_doc["machines"][0]["connection"]["default_dir"] = bad
    with pytest.raises(ConfigFileError, match=r"\$\.machines\[0\]\.connection\.default_dir"):
        decode_system_config(enc(system_doc), builtin_machine_configs())


@pytest.mark.parametrize("good", [r"C:\Users\me\gcode", "D:/prints", "/home/me/gcode", "relative"])
def test_local_export_dir_accepted(system_doc: Doc, good: str) -> None:
    system_doc["machines"][0]["connection"]["default_dir"] = good
    cfg = decode_system_config(enc(system_doc), builtin_machine_configs())
    assert cfg.machines[0].connection.default_dir == good


def test_default_machine_id_and_entry_for(system_doc: Doc) -> None:
    machines = builtin_machine_configs()
    system = decode_system_config(enc(system_doc), machines)
    assert default_machine_id(system) == "a1_mini"
    entry = entry_for(system)
    assert entry.id == "a1_mini"
    assert entry.connection.default_dir is None
    del system_doc["default_machine"]
    assert default_machine_id(decode_system_config(enc(system_doc), machines)) == "a1_mini"
    with pytest.raises(KeyError):
        entry_for(system, "nope")


def test_builtin_name_must_match_id(
    tmp_path: Path, machine_doc: Doc, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "builtin" / "machine_configs"
    folder.mkdir(parents=True)
    (folder / "wrong_name.json").write_bytes(enc(machine_doc))
    monkeypatch.setattr("anticline.machine.configfile.resources.files", lambda _pkg: tmp_path)
    with pytest.raises(ConfigFileError, match="must match the file name"):
        builtin_machine_configs()


def test_configs_are_immutable_and_hashable() -> None:
    cfg = builtin_machine_configs()["bambu_a1_mini"]
    assert isinstance(cfg.toolheads, tuple)
    assert isinstance(cfg.axes, tuple)
    assert hash(cfg.build_volume) == hash(cfg.build_volume)


# ----------------------------------------------------------- S6: clearance cone fields


def test_clearance_cone_fields_load(machine_doc: Doc) -> None:
    """The built-in file carries the measured cone: 12 deg, 0.5 deg margin, 0.2 mm start."""
    clearance = decode_machine_config(enc(machine_doc)).toolheads[0].clearance
    assert clearance.relief_angle_deg == 12.0
    assert clearance.relief_margin_deg == 0.5
    assert clearance.cone_start_radius_mm == pytest.approx(0.2, abs=1e-9)


def test_clearance_cone_fields_are_optional(machine_doc: Doc) -> None:
    """A toolhead without the cone fields loads, with defaults None / 0.5 / None."""
    clearance = machine_doc["toolheads"][0]["clearance"]
    for key in ("relief_angle_deg", "relief_margin_deg", "cone_start_radius_mm"):
        clearance.pop(key, None)
    loaded = decode_machine_config(enc(machine_doc)).toolheads[0].clearance
    assert loaded.relief_angle_deg is None
    assert loaded.relief_margin_deg == 0.5
    assert loaded.cone_start_radius_mm is None


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("relief_angle_deg", 0),
        ("relief_angle_deg", 90),
        ("relief_margin_deg", -1),
        ("cone_start_radius_mm", -1),
    ],
)
def test_clearance_cone_out_of_range_refused(machine_doc: Doc, key: str, value: float) -> None:
    """Out-of-range cone values are refused, naming the JSON path."""
    machine_doc["toolheads"][0]["clearance"][key] = value
    with pytest.raises(ConfigFileError) as info:
        decode_machine_config(enc(machine_doc), source="m.json")
    assert f"$.toolheads[0].clearance.{key}" in info.value.message
