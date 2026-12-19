"""Tests for ``anticline.settings.library``: built-in plus user preset library."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from anticline.settings import (
    BUILTIN_CATALOG,
    PRESET_SCHEMA_VERSION,
    LayerKind,
    Preset,
    SettingError,
)
from anticline.settings.library import (
    BUILTIN_SOURCE,
    PRESET_KINDS,
    PresetLibrary,
    load_preset_library,
    safe_filename,
    save_user_preset,
)

CAT = BUILTIN_CATALOG
BUILTINS = {
    LayerKind.MACHINE: "Bambu Lab A1 mini 0.4 nozzle",
    LayerKind.FILAMENT: "Generic PLA",
    LayerKind.PROCESS: "0.20mm Standard",
}
# Every built-in preset per kind, sorted by name (the order PresetLibrary.names returns).
ALL_BUILTIN_NAMES = {
    LayerKind.MACHINE: ("Bambu Lab A1 mini 0.4 nozzle", "Qidi Plus 4 0.4 nozzle"),
    LayerKind.FILAMENT: ("Generic ASA", "Generic PLA"),
    LayerKind.PROCESS: ("0.20mm Standard",),
}


def write_preset(
    user: Path,
    kind: str,
    filename: str,
    *,
    name: str,
    folder_kind: str | None = None,
    **over: Any,
) -> Path:
    folder = user / "presets" / (folder_kind or kind)
    folder.mkdir(parents=True, exist_ok=True)
    doc: dict[str, Any] = {"schema_version": 1, "name": name, "kind": kind, "values": {}}
    doc.update(over)
    path = folder / filename
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def make(kind: LayerKind, name: str, **kw: Any) -> Preset:
    return Preset(schema_version=PRESET_SCHEMA_VERSION, name=name, kind=kind, **kw)


# ------------------------------------------------------------------ built-ins
def test_builtins_present_for_each_kind() -> None:
    lib = load_preset_library(CAT, None)
    assert lib.errors == ()
    for kind, name in BUILTINS.items():
        assert lib.names(kind) == ALL_BUILTIN_NAMES[kind]
        assert name in lib.names(kind)
        for each in ALL_BUILTIN_NAMES[kind]:
            assert lib.entry(kind, each).builtin
            assert lib.entry(kind, each).source == BUILTIN_SOURCE


def test_preset_kinds_exclude_project_and_object() -> None:
    assert set(PRESET_KINDS) == set(BUILTINS)


def test_names_of_kind_without_presets_is_empty() -> None:
    lib = load_preset_library(CAT, None)
    assert lib.names(LayerKind.PROJECT) == ()


def test_entry_unknown_raises_keyerror() -> None:
    lib = load_preset_library(CAT, None)
    with pytest.raises(KeyError):
        lib.entry(LayerKind.PROCESS, "nope")
    with pytest.raises(KeyError):
        lib.flattened(LayerKind.PROCESS, "nope")


def test_missing_user_dir_is_fine(tmp_path: Path) -> None:
    lib = load_preset_library(CAT, tmp_path / "does_not_exist")
    assert lib.errors == ()
    assert len(lib.names(LayerKind.PROCESS)) == 1


# ------------------------------------------------------------------ user presets
def test_user_presets_after_builtins_sorted_case_insensitively(tmp_path: Path) -> None:
    for i, n in enumerate(["banana", "Apple", "cherry", "apple2"]):
        write_preset(tmp_path, "process", f"f{i}.json", name=n)
    lib = load_preset_library(CAT, tmp_path)
    assert lib.errors == ()
    assert lib.names(LayerKind.PROCESS) == (
        "0.20mm Standard",
        "Apple",
        "apple2",
        "banana",
        "cherry",
    )
    assert not lib.entry(LayerKind.PROCESS, "Apple").builtin
    assert lib.entry(LayerKind.PROCESS, "Apple").source.endswith("f1.json")


def test_bad_user_files_skipped_and_reported(tmp_path: Path) -> None:
    write_preset(tmp_path, "process", "good.json", name="Good")
    write_preset(tmp_path, "process", "builtin_name.json", name="0.20mm Standard")
    # a filament preset sitting in the process folder
    write_preset(tmp_path, "filament", "w.json", name="W", folder_kind="process")
    write_preset(tmp_path, "process", "dup1.json", name="Dup")
    write_preset(tmp_path, "process", "dup2.json", name="Dup")
    (tmp_path / "presets" / "process" / "broken.json").write_text("{nope")
    (tmp_path / "presets" / "process" / "ignored.txt").write_text("hello")
    write_preset(tmp_path, "filament", "fgood.json", name="FGood")
    lib = load_preset_library(CAT, tmp_path)
    names = lib.names(LayerKind.PROCESS)
    assert names[0] == "0.20mm Standard"
    assert lib.entry(LayerKind.PROCESS, "0.20mm Standard").builtin
    assert set(names[1:]) == {"Good", "Dup"}
    assert "FGood" in lib.names(LayerKind.FILAMENT)
    # builtin-name, wrong kind in folder (w.json), dup second, broken
    assert len(lib.errors) == 4


def test_invalid_value_in_user_file_is_error(tmp_path: Path) -> None:
    write_preset(tmp_path, "process", "x.json", name="X", values={"wall_loops": -5})
    lib = load_preset_library(CAT, tmp_path)
    assert len(lib.errors) == 1
    assert lib.names(LayerKind.PROCESS) == ("0.20mm Standard",)


def test_flattened_expands_inherits(tmp_path: Path) -> None:
    write_preset(tmp_path, "process", "p.json", name="Parent", values={"wall_loops": 4})
    write_preset(
        tmp_path,
        "process",
        "c.json",
        name="Child",
        inherits="Parent",
        values={"top_shell_layers": 7},
    )
    lib = load_preset_library(CAT, tmp_path)
    assert lib.errors == ()
    flat = lib.flattened(LayerKind.PROCESS, "Child")
    assert flat.values["wall_loops"] == 4
    assert flat.values["top_shell_layers"] == 7
    assert flat.inherits is None


def test_flattened_missing_parent_raises(tmp_path: Path) -> None:
    write_preset(tmp_path, "process", "c.json", name="Orphan", inherits="Nobody")
    lib = load_preset_library(CAT, tmp_path)
    if lib.errors:  # the loader may reject it up front instead
        assert "Orphan" not in lib.names(LayerKind.PROCESS)
    else:
        with pytest.raises(SettingError):
            lib.flattened(LayerKind.PROCESS, "Orphan")


# ------------------------------------------------------------------ save
def test_save_user_preset_writes_under_kind_folder(tmp_path: Path) -> None:
    lib = load_preset_library(CAT, tmp_path)
    p = make(LayerKind.FILAMENT, "My PLA", inherits="Generic PLA", values={"nozzle_temp_c": 215.0})
    path = save_user_preset(p, tmp_path, CAT, lib)
    assert path == tmp_path / "presets" / "filament" / safe_filename("My PLA")
    assert path.is_file()
    lib2 = load_preset_library(CAT, tmp_path)
    assert lib2.errors == ()
    assert lib2.names(LayerKind.FILAMENT) == ("Generic ASA", "Generic PLA", "My PLA")
    assert lib2.flattened(LayerKind.FILAMENT, "My PLA").values["nozzle_temp_c"] == 215.0


def test_save_uses_safe_filename_for_odd_names(tmp_path: Path) -> None:
    lib = load_preset_library(CAT, tmp_path)
    path = save_user_preset(make(LayerKind.PROCESS, "../evil/name?"), tmp_path, CAT, lib)
    assert path.parent == tmp_path / "presets" / "process"
    assert path.is_file()
    assert load_preset_library(CAT, tmp_path).names(LayerKind.PROCESS)[-1] == "../evil/name?"


@pytest.mark.parametrize("kind", list(BUILTINS))
def test_save_refuses_builtin_names(tmp_path: Path, kind: LayerKind) -> None:
    lib = load_preset_library(CAT, tmp_path)
    with pytest.raises(ValueError, match="built-in"):
        save_user_preset(make(kind, BUILTINS[kind]), tmp_path, CAT, lib)
    assert not (tmp_path / "presets" / kind.value).exists() or not list(
        (tmp_path / "presets" / kind.value).iterdir()
    )


@pytest.mark.parametrize("kind", [LayerKind.PROJECT, LayerKind.OBJECT])
def test_save_refuses_project_and_object_kinds(tmp_path: Path, kind: LayerKind) -> None:
    lib = load_preset_library(CAT, tmp_path)
    with pytest.raises(ValueError, match="presets"):
        save_user_preset(make(kind, "Anything"), tmp_path, CAT, lib)
    assert not (tmp_path / "presets").exists()


def test_save_invalid_preset_writes_nothing(tmp_path: Path) -> None:
    lib = load_preset_library(CAT, tmp_path)
    bad = make(LayerKind.PROCESS, "Bad", values={"wall_loops": -1})
    with pytest.raises(SettingError):
        save_user_preset(bad, tmp_path, CAT, lib)
    folder = tmp_path / "presets" / "process"
    assert not folder.exists() or not list(folder.glob("*.json"))


def test_save_replaces_existing_user_preset_file_in_place(tmp_path: Path) -> None:
    original = write_preset(tmp_path, "process", "custom_filename.json", name="Mine")
    lib = load_preset_library(CAT, tmp_path)
    path = save_user_preset(
        make(LayerKind.PROCESS, "Mine", values={"wall_loops": 6}), tmp_path, CAT, lib
    )
    assert path == Path(lib.entry(LayerKind.PROCESS, "Mine").source)
    assert path == original
    assert sorted(p.name for p in path.parent.iterdir()) == ["custom_filename.json"]
    lib2 = load_preset_library(CAT, tmp_path)
    assert lib2.flattened(LayerKind.PROCESS, "Mine").values["wall_loops"] == 6


def test_save_same_name_twice_keeps_one_file(tmp_path: Path) -> None:
    lib = load_preset_library(CAT, tmp_path)
    save_user_preset(make(LayerKind.PROCESS, "Twice"), tmp_path, CAT, lib)
    lib = load_preset_library(CAT, tmp_path)
    save_user_preset(make(LayerKind.PROCESS, "Twice", values={"wall_loops": 3}), tmp_path, CAT, lib)
    assert len(list((tmp_path / "presets" / "process").glob("*.json"))) == 1


# ------------------------------------------------------------------ safe_filename
@pytest.mark.parametrize(
    "name",
    ["a/b", "a\\b", "..\\..\\x", "../../etc/passwd", 'we:ird*"<>|?', "tab\tnew\nline", "ünï"],
)
def test_safe_filename_is_a_plain_name(name: str) -> None:
    out = safe_filename(name)
    assert out.endswith(".json")
    for ch in '/\\:*?"<>|\t\n':
        assert ch not in out
    assert Path(out).name == out
    assert not out.startswith(".")


def test_safe_filename_keeps_ordinary_names() -> None:
    assert safe_filename("Generic PLA") == "Generic PLA.json"
    assert safe_filename("0.20mm Standard (fast)") == "0.20mm Standard (fast).json"


@pytest.mark.parametrize("name", ["", " ", ".", "..", "...", " . "])
def test_safe_filename_empty_or_dots(name: str) -> None:
    out = safe_filename(name)
    assert out.endswith(".json")
    assert out.removesuffix(".json").strip(" .") != ""


@pytest.mark.parametrize(
    "name", ["CON", "con", "nul.json", "NUL", "COM1", "lpt9", "AUX", "PRN", "com1.txt"]
)
def test_safe_filename_prefixes_reserved_names(name: str) -> None:
    out = safe_filename(name)
    assert out.startswith("_")
    assert out.endswith(".json")


@pytest.mark.parametrize("name", ["CONSOLE", "COM10", "nullable", "COM0"])
def test_safe_filename_does_not_prefix_lookalikes(name: str) -> None:
    assert not safe_filename(name).startswith("_")


def test_safe_filename_caps_length() -> None:
    out = safe_filename("a" * 1000)
    assert len(out) <= 100 + len(".json")
    assert out.endswith(".json")


def test_safe_filename_deterministic() -> None:
    assert safe_filename("x/y") == safe_filename("x/y")


def test_library_is_a_snapshot_type() -> None:
    lib = load_preset_library(CAT, None)
    assert isinstance(lib, PresetLibrary)


# ------------------------------------------------------- security fixes (SEC-010, SEC-012)


def _user_preset(name: str, wall_loops: int = 3) -> Preset:
    return Preset(
        schema_version=1,
        name=name,
        kind=LayerKind.PROCESS,
        inherits="0.20mm Standard",
        values={"wall_loops": wall_loops},
    )


@pytest.mark.parametrize(("first", "second"), [("foo", "Foo"), ("Foo?", "Foo_"), ("A/B", "A_B")])
def test_new_preset_never_overwrites_another_file(tmp_path: Path, first: str, second: str) -> None:
    # Different names that map to the same file name (case, unsafe characters).
    lib = load_preset_library(CAT, tmp_path)
    p1 = save_user_preset(_user_preset(first, 3), tmp_path, CAT, lib)
    lib = load_preset_library(CAT, tmp_path)
    p2 = save_user_preset(_user_preset(second, 4), tmp_path, CAT, lib)
    assert p1 != p2
    lib = load_preset_library(CAT, tmp_path)
    assert {first, second} <= set(lib.names(LayerKind.PROCESS))


def test_file_named_like_new_preset_is_not_taken_over(tmp_path: Path) -> None:
    folder = tmp_path / "presets" / "process"
    folder.mkdir(parents=True)
    (folder / "strong.json").write_bytes(
        b'{"schema_version": 1, "name": "Weak PLA", "kind": "process", "values": {}}'
    )
    lib = load_preset_library(CAT, tmp_path)
    path = save_user_preset(_user_preset("strong"), tmp_path, CAT, lib)
    assert path.name == "strong (2).json"
    assert "Weak PLA" in load_preset_library(CAT, tmp_path).names(LayerKind.PROCESS)


def test_links_are_skipped(tmp_path: Path) -> None:
    folder = tmp_path / "presets" / "process"
    folder.mkdir(parents=True)
    target = tmp_path / "elsewhere.json"
    target.write_bytes(b'{"schema_version": 1, "name": "Linked", "kind": "process", "values": {}}')
    try:
        (folder / "linked.json").symlink_to(target)
    except OSError:
        pytest.skip("creating symlinks needs developer mode or admin rights here")
    lib = load_preset_library(CAT, tmp_path)
    assert "Linked" not in lib.names(LayerKind.PROCESS)
    assert any("links are not followed" in str(e) for e in lib.errors)


@pytest.mark.parametrize("name", ["CON .x", "nul.tar", "COM9", "con"])
def test_reserved_names_with_spaces_or_extensions(name: str) -> None:
    assert safe_filename(name).startswith("_")
