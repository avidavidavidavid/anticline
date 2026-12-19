"""Tests for ``anticline.settings.files``: preset JSON encode, decode, load and save."""

from __future__ import annotations

import codecs
import contextlib
import copy
import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from anticline.settings import (
    BUILTIN_CATALOG,
    MAX_PRESET_BYTES,
    PRESET_SCHEMA_VERSION,
    LayerKind,
    Preset,
    Scope,
    SettingDef,
    SettingError,
    SettingsFileError,
    decode_preset,
    encode_preset,
    load_preset,
    save_preset,
    validate_preset,
)

CAT = BUILTIN_CATALOG


def doc(**over: Any) -> bytes:
    """A minimal valid preset document as JSON bytes, with fields overridden."""
    d: dict[str, Any] = {
        "schema_version": 1,
        "name": "Test",
        "kind": "process",
        "values": {"wall_loops": 3},
    }
    d.update(over)
    return json.dumps(d).encode()


def pre(values: dict[str, Any] | None = None, **kw: Any) -> Preset:
    return Preset(
        schema_version=PRESET_SCHEMA_VERSION,
        name=kw.pop("name", "Test"),
        kind=kw.pop("kind", LayerKind.PROCESS),
        values=values or {},
        **kw,
    )


def value_strategy(d: SettingDef) -> st.SearchStrategy[Any]:
    if isinstance(d.default, bool):
        return st.booleans()
    if isinstance(d.default, str):
        return st.sampled_from(d.choices)
    lo, hi = d.minimum, d.maximum
    assert lo is not None
    assert hi is not None
    if isinstance(d.default, int):
        return st.integers(int(lo), int(hi))
    return st.one_of(
        st.floats(lo, hi, allow_nan=False, allow_infinity=False),
        st.integers(int(lo) + 1, int(hi) - 1) if hi - lo > 2 else st.nothing(),
    )


@st.composite
def process_value_dicts(draw: st.DrawFn) -> dict[str, Any]:
    defs = CAT.in_scope(Scope.PROCESS)
    chosen = draw(st.lists(st.sampled_from(defs), unique_by=lambda d: d.key, max_size=len(defs)))
    return {d.key: draw(value_strategy(d)) for d in chosen}


_CHARS = st.characters(exclude_categories=["Cs"])
BIDI = "\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
json_leaf = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(-(2**53), 2**53),
    st.floats(allow_nan=False, allow_infinity=False, width=32),
    st.text(alphabet=_CHARS, max_size=8),
)
json_value = st.recursive(
    json_leaf,
    lambda c: st.one_of(
        st.lists(c, max_size=3),
        st.dictionaries(st.text(alphabet=_CHARS, max_size=5), c, max_size=3),
    ),
    max_leaves=8,
)
# Names follow the preset-name policy (SEC-011): no surrounding spaces, no control chars.
names = st.text(alphabet=_CHARS, min_size=1, max_size=20).filter(
    lambda s: (
        s.strip() == s
        and s != ""
        and not any(ord(c) < 32 or 127 <= ord(c) < 160 or c in BIDI for c in s)
    )
)


@st.composite
def process_presets(draw: st.DrawFn) -> Preset:
    return Preset(
        schema_version=PRESET_SCHEMA_VERSION,
        name=draw(names),
        kind=draw(st.sampled_from([LayerKind.PROCESS, LayerKind.PROJECT, LayerKind.OBJECT])),
        inherits=draw(st.none() | names),
        values=draw(process_value_dicts()),
        extensions=draw(
            st.dictionaries(st.text(max_size=5, alphabet="abcxyz_"), json_value, max_size=3)
        ),
    )


class TestRoundTrip:
    @given(process_presets())
    def test_decode_encode_equals_validate(self, p: Preset) -> None:
        assert decode_preset(encode_preset(p), CAT) == validate_preset(p, CAT)

    @given(process_presets())
    def test_encode_is_deterministic_and_stable(self, p: Preset) -> None:
        once = encode_preset(p)
        assert encode_preset(p) == once
        assert encode_preset(decode_preset(once, CAT)) == encode_preset(validate_preset(p, CAT))

    def test_extensions_preserved(self) -> None:
        ext = {"vendor": {"nested": [1, 2.5, "x", None, True], "k": {}}, "n": 3}
        p = pre({"wall_loops": 3}, extensions=ext)
        assert decode_preset(encode_preset(p), CAT).extensions == ext

    def test_unknown_keys_inside_extensions_ok(self) -> None:
        out = decode_preset(doc(extensions={"anything": {"goes": [1]}}), CAT)
        assert out.extensions == {"anything": {"goes": [1]}}

    def test_inherits_round_trip(self) -> None:
        p = pre(inherits="0.20mm Standard")
        assert decode_preset(encode_preset(p), CAT).inherits == "0.20mm Standard"

    def test_int_for_float_canonicalized_on_decode(self) -> None:
        out = decode_preset(doc(values={"sparse_infill_density_pct": 20}), CAT)
        assert isinstance(out.values["sparse_infill_density_pct"], float)

    def test_unicode_name(self) -> None:
        p = pre(name="Düse 0,4 ✓")
        assert decode_preset(encode_preset(p), CAT).name == "Düse 0,4 ✓"


class TestEncode:
    def test_trailing_newline(self) -> None:
        data = encode_preset(pre())
        assert data.endswith(b"\n")
        assert not data.endswith(b"\n\n")

    def test_valid_json_object(self) -> None:
        parsed = json.loads(encode_preset(pre({"wall_loops": 3})))
        assert parsed["schema_version"] == PRESET_SCHEMA_VERSION
        assert parsed["kind"] == "process"
        assert parsed["values"] == {"wall_loops": 3}

    def test_value_keys_sorted(self) -> None:
        a = encode_preset(pre({"wall_loops": 3, "top_shell_layers": 4, "line_width_mm": 0.4}))
        b = encode_preset(pre({"line_width_mm": 0.4, "top_shell_layers": 4, "wall_loops": 3}))
        assert a == b
        keys = list(json.loads(a)["values"])
        assert keys == sorted(keys)

    def test_extension_keys_sorted(self) -> None:
        a = encode_preset(pre(extensions={"b": 1, "a": {"z": 1, "y": 2}}))
        keys = list(json.loads(a)["extensions"])
        assert keys == ["a", "b"]
        assert list(json.loads(a)["extensions"]["a"]) == ["y", "z"]

    def test_indented(self) -> None:
        assert b"\n  " in encode_preset(pre({"wall_loops": 3}))

    def test_does_not_validate(self) -> None:
        # Documented: callers validate first; encode just serializes.
        assert b"bogus" in encode_preset(pre({"bogus": 1}))


class TestDecodeErrors:
    def test_oversize(self) -> None:
        with pytest.raises(SettingsFileError, match="limited"):
            decode_preset(b" " * (MAX_PRESET_BYTES + 1), CAT)

    @pytest.mark.parametrize("key", ["layer_height_mm", "wall_loops"])
    @pytest.mark.parametrize("digits", [400, 5000])
    def test_huge_integer_value_is_a_clean_error(self, key: str, digits: int) -> None:
        # SEC-006: a crafted file with a huge integer must not leak OverflowError or
        # ValueError (int-to-str digit limit) out of decode_preset.
        data = (
            b'{"schema_version": 1, "name": "x", "kind": "process", "values": {"'
            + key.encode()
            + b'": '
            + b"9" * digits
            + b"}}"
        )
        # msgspec itself rejects integers that are too long ("$.values[...]"); shorter
        # ones reach SettingDef.coerce, which names the key.
        with pytest.raises(SettingsFileError, match=r"\$\.values"):
            decode_preset(data, CAT)

    def test_bom_counts_towards_size_cap(self) -> None:
        # Review finding (S4 step 2): the BOM must not buy three extra bytes.
        data = doc()
        data = codecs.BOM_UTF8 + data + b" " * (MAX_PRESET_BYTES - len(data))
        assert len(data) == MAX_PRESET_BYTES + 3
        with pytest.raises(SettingsFileError, match="limited"):
            decode_preset(data, CAT)

    def test_exactly_max_size_not_rejected_for_size(self) -> None:
        data = doc()
        data = data + b" " * (MAX_PRESET_BYTES - len(data))
        assert len(data) == MAX_PRESET_BYTES
        assert decode_preset(data, CAT).name == "Test"

    @pytest.mark.parametrize("data", [b"", b"not json", b"{", b"\xff\xfe", b"null", b"42", b'"s"'])
    def test_not_json_or_not_object(self, data: bytes) -> None:
        with pytest.raises(SettingsFileError):
            decode_preset(data, CAT)

    def test_json_array(self) -> None:
        with pytest.raises(SettingsFileError):
            decode_preset(b"[1, 2]", CAT)

    def test_missing_schema_version(self) -> None:
        with pytest.raises(SettingsFileError):
            decode_preset(json.dumps({"name": "x", "kind": "process"}).encode(), CAT)

    def test_unknown_top_level_field(self) -> None:
        with pytest.raises(SettingsFileError, match="bogus"):
            decode_preset(doc(bogus=1), CAT)

    @pytest.mark.parametrize("version", [0, -1])
    def test_version_too_low(self, version: int) -> None:
        with pytest.raises(SettingsFileError, match="schema_version"):
            decode_preset(doc(schema_version=version), CAT)

    def test_version_newer(self) -> None:
        with pytest.raises(SettingsFileError, match="newer"):
            decode_preset(doc(schema_version=PRESET_SCHEMA_VERSION + 1), CAT)

    def test_version_newer_even_with_unknown_fields(self) -> None:
        # A future format may add fields; the version message must win.
        with pytest.raises(SettingsFileError, match="newer"):
            decode_preset(doc(schema_version=99, future_field=1), CAT)

    @pytest.mark.parametrize("version", ["1", 1.5, None, True])
    def test_version_wrong_type(self, version: object) -> None:
        with pytest.raises(SettingsFileError):
            decode_preset(doc(schema_version=version), CAT)

    def test_bad_kind(self) -> None:
        with pytest.raises(SettingsFileError):
            decode_preset(doc(kind="nonsense"), CAT)

    def test_invalid_value_message_has_json_path(self) -> None:
        with pytest.raises(SettingsFileError, match=r"\$\.values\.wall_loops"):
            decode_preset(doc(values={"wall_loops": 2.5}), CAT)

    def test_unknown_setting_key_has_json_path(self) -> None:
        with pytest.raises(SettingsFileError, match=r"\$\.values\.bogus"):
            decode_preset(doc(values={"bogus": 1}), CAT)

    def test_out_of_range_has_json_path(self) -> None:
        with pytest.raises(SettingsFileError, match=r"\$\.values\.line_width_mm"):
            decode_preset(doc(values={"line_width_mm": 99.0}), CAT)

    def test_wrong_scope(self) -> None:
        with pytest.raises(SettingsFileError, match=r"\$\.values\.z_hop_mm"):
            decode_preset(doc(values={"z_hop_mm": 0.4}), CAT)

    def test_blank_name(self) -> None:
        with pytest.raises(SettingsFileError, match=r"\$\.name"):
            decode_preset(doc(name="  "), CAT)

    def test_nan_literal_rejected(self) -> None:
        with pytest.raises(SettingsFileError):
            decode_preset(
                b'{"schema_version":1,"name":"x","kind":"process","values":{"line_width_mm":NaN}}',
                CAT,
            )

    def test_source_in_message_and_attribute(self) -> None:
        with pytest.raises(SettingsFileError, match=r"my\.json") as ei:
            decode_preset(b"nope", CAT, source="my.json")
        assert ei.value.source == "my.json"

    def test_default_source_label(self) -> None:
        with pytest.raises(SettingsFileError) as ei:
            decode_preset(b"nope", CAT)
        assert ei.value.source == "<memory>"

    def test_is_value_error(self) -> None:
        assert issubclass(SettingsFileError, ValueError)

    @given(st.binary(max_size=200))
    def test_arbitrary_bytes_never_raise_other_errors(self, data: bytes) -> None:
        with contextlib.suppress(SettingsFileError):
            decode_preset(data, CAT)


class TestHostileInput:
    """Crafted files must only ever raise SettingsFileError (SEC-006, SEC-007)."""

    @pytest.mark.parametrize("where", ["extensions", "values"])
    @pytest.mark.parametrize(("opener", "closer"), [(b"[", b"]"), (b'{"a":', b"}")])
    def test_deep_nesting_is_a_clean_error(self, where: str, opener: bytes, closer: bytes) -> None:
        depth = 100_000  # deep enough to exhaust recursion, small enough for the size cap
        inner = opener * depth + (b"1" if opener != b"[" else b"") + closer * depth
        field = (
            b'"extensions": {"x": ' + inner + b"}"
            if where == "extensions"
            else b'"values": {"wall_loops": ' + inner + b"}"
        )
        data = b'{"schema_version": 1, "name": "x", "kind": "process", ' + field + b"}"
        assert len(data) <= MAX_PRESET_BYTES
        with pytest.raises(SettingsFileError):
            decode_preset(data, CAT)

    @pytest.mark.parametrize("bad", ["null", "[1]", "{}", '"3"', "1e400"])
    def test_wrong_type_names_the_key(self, bad: str) -> None:
        data = doc(values={}).replace(
            b'"values": {}', b'"values": {"layer_height_mm": ' + bad.encode() + b"}"
        )
        with pytest.raises(SettingsFileError, match=r"\$\.values\.layer_height_mm"):
            decode_preset(data, CAT)

    def test_utf8_bom_is_accepted(self) -> None:
        assert decode_preset(codecs.BOM_UTF8 + doc(), CAT).values == {"wall_loops": 3}

    def test_errors_survive_copy(self) -> None:
        err = SettingsFileError("my.json", "bad")
        # copy uses the same __reduce__ hook that multiprocessing's pickling uses.
        for clone in (copy.copy(err), copy.deepcopy(err)):
            assert isinstance(clone, SettingsFileError)
            assert (clone.source, clone.message, str(clone)) == ("my.json", "bad", str(err))


class TestLoad:
    def test_load(self, tmp_path: Path) -> None:
        f = tmp_path / "p.json"
        f.write_bytes(doc())
        assert load_preset(f, CAT).values == {"wall_loops": 3}

    def test_missing_file(self, tmp_path: Path) -> None:
        f = tmp_path / "missing.json"
        with pytest.raises(SettingsFileError, match="file not found") as ei:
            load_preset(f, CAT)
        assert str(f) in str(ei.value)

    def test_directory(self, tmp_path: Path) -> None:
        with pytest.raises(SettingsFileError):
            load_preset(tmp_path, CAT)

    def test_oversize_file(self, tmp_path: Path) -> None:
        f = tmp_path / "big.json"
        f.write_bytes(b" " * (MAX_PRESET_BYTES + 1))
        with pytest.raises(SettingsFileError, match="limited") as ei:
            load_preset(f, CAT)
        assert ei.value.source == str(f)

    def test_invalid_content_names_file_and_path(self, tmp_path: Path) -> None:
        f = tmp_path / "bad.json"
        f.write_bytes(doc(values={"wall_loops": "x"}))
        with pytest.raises(SettingsFileError, match=r"bad\.json.*\$\.values\.wall_loops"):
            load_preset(f, CAT)

    def test_unreadable_file(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        f = tmp_path / "p.json"
        f.write_bytes(doc())

        def refuse(self: Path, *args: object, **kwargs: object) -> None:
            raise PermissionError(13, "Permission denied")

        monkeypatch.setattr(Path, "open", refuse)
        with pytest.raises(SettingsFileError, match="cannot read file: Permission denied"):
            load_preset(f, CAT)


class TestSave:
    def test_save_then_load(self, tmp_path: Path) -> None:
        f = tmp_path / "p.json"
        p = pre({"wall_loops": 3, "sparse_infill_density_pct": 20}, extensions={"a": [1]})
        save_preset(p, f, CAT)
        assert load_preset(f, CAT) == validate_preset(p, CAT)

    def test_file_is_encoded_canonical(self, tmp_path: Path) -> None:
        f = tmp_path / "p.json"
        p = pre({"wall_loops": 3})
        save_preset(p, f, CAT)
        assert f.read_bytes() == encode_preset(validate_preset(p, CAT))

    def test_no_leftover_tmp_files(self, tmp_path: Path) -> None:
        f = tmp_path / "p.json"
        save_preset(pre({"wall_loops": 3}), f, CAT)
        save_preset(pre({"wall_loops": 4}), f, CAT)
        assert [x.name for x in tmp_path.iterdir()] == ["p.json"]

    def test_overwrites(self, tmp_path: Path) -> None:
        f = tmp_path / "p.json"
        save_preset(pre({"wall_loops": 3}), f, CAT)
        save_preset(pre({"wall_loops": 4}), f, CAT)
        assert load_preset(f, CAT).values == {"wall_loops": 4}

    @pytest.mark.parametrize("version", [0, 7, 99])
    def test_schema_version_forced(self, tmp_path: Path, version: int) -> None:
        f = tmp_path / "p.json"
        p = Preset(schema_version=version, name="x", kind=LayerKind.PROCESS)
        save_preset(p, f, CAT)
        assert json.loads(f.read_bytes())["schema_version"] == PRESET_SCHEMA_VERSION

    def test_invalid_preset_raises_and_leaves_no_file(self, tmp_path: Path) -> None:
        f = tmp_path / "p.json"
        with pytest.raises(SettingError) as ei:
            save_preset(pre({"wall_loops": 2.5}), f, CAT)
        assert ei.value.json_path == "$.values.wall_loops"
        assert list(tmp_path.iterdir()) == []

    def test_invalid_preset_keeps_existing_file(self, tmp_path: Path) -> None:
        f = tmp_path / "p.json"
        save_preset(pre({"wall_loops": 3}), f, CAT)
        before = f.read_bytes()
        with pytest.raises(SettingError):
            save_preset(pre({"bogus": 1}), f, CAT)
        assert f.read_bytes() == before
        assert [x.name for x in tmp_path.iterdir()] == ["p.json"]

    def test_missing_directory(self, tmp_path: Path) -> None:
        f = tmp_path / "nodir" / "p.json"
        with pytest.raises(SettingsFileError):
            save_preset(pre(), f, CAT)
        assert not (tmp_path / "nodir").exists()

    def test_does_not_mutate_preset(self, tmp_path: Path) -> None:
        p = Preset(schema_version=0, name="x", kind=LayerKind.PROCESS)
        save_preset(p, tmp_path / "p.json", CAT)
        assert p.schema_version == 0

    def test_failed_rename_keeps_old_file_and_cleans_up(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Windows: os.replace fails while another program holds the target open.
        target = tmp_path / "p.json"
        save_preset(pre({"wall_loops": 3}), target, CAT)
        before = target.read_bytes()

        def refuse(src: object, dst: object) -> None:
            raise PermissionError(13, "in use")

        monkeypatch.setattr("anticline.core.jsonfile.os.replace", refuse)
        with pytest.raises(SettingsFileError, match="cannot write"):
            save_preset(pre({"wall_loops": 4}), target, CAT)
        assert target.read_bytes() == before
        assert [f.name for f in tmp_path.iterdir()] == ["p.json"]

    def test_target_is_a_directory(self, tmp_path: Path) -> None:
        target = tmp_path / "p.json"
        target.mkdir()
        with pytest.raises(SettingsFileError):
            save_preset(pre({"wall_loops": 3}), target, CAT)
        assert sorted(f.name for f in tmp_path.iterdir()) == ["p.json"]
