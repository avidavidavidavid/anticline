"""Tests for ``with_unlisted_machines`` and ``load_printers`` (shared by the app and the CLI)."""

from __future__ import annotations

import json
from importlib import resources
from pathlib import Path

import msgspec

from anticline.machine.config import FileExportConnection, MachineEntry
from anticline.machine.configfile import (
    builtin_machine_configs,
    builtin_system_config,
    load_printers,
    with_unlisted_machines,
)


def _tree(root: Path) -> dict[str, bytes]:
    """Every file under ``root`` with its bytes, to prove nothing was written."""
    return {
        str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()
    }


def _builtin_json(name: str) -> dict[str, object]:
    node = resources.files("anticline.machine") / "builtin" / "machine_configs" / name
    data: dict[str, object] = json.loads(node.read_bytes())
    return data


# ------------------------------------------------------------------ with_unlisted_machines


def test_unlisted_machine_gets_a_file_export_entry() -> None:
    configs = builtin_machine_configs()
    system = builtin_system_config(configs)
    first = system.machines[0]
    only_first = msgspec.structs.replace(system, machines=(first,))
    unlisted = sorted(set(configs) - {first.machine_config})
    assert unlisted, "the built-ins have more than one machine config"

    result = with_unlisted_machines(only_first, configs)

    added = result.machines[len(only_first.machines) :]
    assert [e.machine_config for e in added] == unlisted  # sorted by config id
    for entry in added:
        assert entry.id == entry.machine_config
        assert entry.name == configs[entry.machine_config].name
        assert isinstance(entry.connection, FileExportConnection)
    # The listed entries come first and are unchanged; the rest of the document is kept.
    assert result.machines[: len(only_first.machines)] == only_first.machines
    assert result.default_machine == only_first.default_machine


def test_nothing_unlisted_returns_the_same_object() -> None:
    configs = builtin_machine_configs()
    system = with_unlisted_machines(builtin_system_config(configs), configs)
    assert with_unlisted_machines(system, configs) is system


def test_input_system_config_is_not_modified() -> None:
    configs = builtin_machine_configs()
    system = builtin_system_config(configs)
    first = system.machines[0]
    only_first = msgspec.structs.replace(system, machines=(first,))
    with_unlisted_machines(only_first, configs)
    assert only_first.machines == (first,)


def test_an_entry_id_already_taken_is_not_reused() -> None:
    configs = builtin_machine_configs()
    other = sorted(configs)[-1]
    first_config = sorted(set(configs) - {other})[0]
    # An entry whose *id* equals the unlisted config's id, but which points elsewhere.
    squatter = MachineEntry(
        id=other, machine_config=first_config, name="Squatter", connection=FileExportConnection()
    )
    system = msgspec.structs.replace(builtin_system_config(configs), machines=(squatter,))
    result = with_unlisted_machines(system, configs)
    ids = [e.id for e in result.machines]
    assert len(ids) == len(set(ids))


# ------------------------------------------------------------------ load_printers


def test_builtin_only_has_the_shipped_printers_and_no_warnings() -> None:
    library, system, warnings = load_printers(None)
    assert warnings == []
    assert "a1_mini" in {e.id for e in system.machines}
    # Every machine config the library knows is reachable through some entry.
    reachable = {e.machine_config for e in system.machines}
    assert reachable == set(library.configs)


def test_a_missing_user_folder_is_the_same_as_none(tmp_path: Path) -> None:
    library, system, warnings = load_printers(tmp_path / "does-not-exist")
    base_library, base_system, _ = load_printers(None)
    assert warnings == []
    assert set(library.configs) == set(base_library.configs)
    assert [e.id for e in system.machines] == [e.id for e in base_system.machines]


def test_a_user_machine_config_becomes_selectable(tmp_path: Path) -> None:
    doc = _builtin_json("bambu_a1_mini.json")
    doc["id"] = "my_a1"
    doc["name"] = "My tuned A1"
    folder = tmp_path / "machine_configs"
    folder.mkdir()
    (folder / "my_a1.json").write_text(json.dumps(doc), encoding="utf-8")

    library, system, warnings = load_printers(tmp_path)

    assert warnings == []
    assert "my_a1" in library.configs
    entry = next(e for e in system.machines if e.machine_config == "my_a1")
    assert entry.name == "My tuned A1"


def test_invalid_system_config_falls_back_to_builtins_with_a_warning(tmp_path: Path) -> None:
    (tmp_path / "anticline_config.json").write_text("{ this is not json", encoding="utf-8")
    base_library, base_system, _ = load_printers(None)

    library, system, warnings = load_printers(tmp_path)

    assert len(warnings) == 1
    assert "anticline_config.json" in warnings[0]
    assert "built-in" in warnings[0]
    assert set(library.configs) == set(base_library.configs)
    assert [e.id for e in system.machines] == [e.id for e in base_system.machines]


def test_system_config_naming_an_unknown_machine_falls_back(tmp_path: Path) -> None:
    doc = {
        "schema_version": 1,
        "machines": [
            {
                "id": "ghost",
                "machine_config": "no_such_config",
                "name": "Ghost",
                "connection": {"type": "file_export"},
            }
        ],
    }
    (tmp_path / "anticline_config.json").write_text(json.dumps(doc), encoding="utf-8")
    _library, system, warnings = load_printers(tmp_path)
    assert len(warnings) == 1
    assert "ghost" not in {e.id for e in system.machines}


def test_broken_machine_config_is_a_warning_not_an_error(tmp_path: Path) -> None:
    folder = tmp_path / "machine_configs"
    folder.mkdir()
    (folder / "broken.json").write_text("[]", encoding="utf-8")
    library, system, warnings = load_printers(tmp_path)
    assert len(warnings) == 1
    assert warnings[0].startswith("Skipped a machine config")
    assert "a1_mini" in {e.id for e in system.machines}
    assert "bambu_a1_mini" in library.configs


def test_load_printers_never_writes(tmp_path: Path) -> None:
    (tmp_path / "anticline_config.json").write_text("not json", encoding="utf-8")
    folder = tmp_path / "machine_configs"
    folder.mkdir()
    (folder / "broken.json").write_text("{", encoding="utf-8")
    before = _tree(tmp_path)
    load_printers(tmp_path)
    load_printers(tmp_path)
    assert _tree(tmp_path) == before
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "anticline_config.json",
        "machine_configs",
    ]
