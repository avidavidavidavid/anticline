"""Tests for ``anticline.core.jsonfile``: bounded reads, safe decode, atomic writes."""

from __future__ import annotations

import codecs
import copy
import json
import os
from pathlib import Path
from typing import Any

import msgspec
import pytest

from anticline.core.jsonfile import (
    JsonFileError,
    decode_json,
    encode_pretty,
    read_bounded,
    write_atomic,
)


class _SubError(JsonFileError):
    """A caller-defined subclass, like ConfigFileError."""


_ANY = msgspec.json.Decoder(Any)
_INTS = msgspec.json.Decoder(dict[str, int])


class TestJsonFileError:
    def test_attributes_and_text(self) -> None:
        err = JsonFileError("a.json", "bad thing")
        assert err.source == "a.json"
        assert err.message == "bad thing"
        assert str(err) == "a.json: bad thing"

    def test_is_value_error(self) -> None:
        assert isinstance(JsonFileError("s", "m"), ValueError)

    @pytest.mark.parametrize("clone", [copy.copy, copy.deepcopy])
    @pytest.mark.parametrize("cls", [JsonFileError, _SubError])
    def test_survives_copy(self, cls: type[JsonFileError], clone: Any) -> None:
        err = cls("src", "msg")
        out = clone(err)
        assert type(out) is cls
        assert (out.source, out.message) == ("src", "msg")
        assert str(out) == str(err)


class TestDecodeJson:
    def test_decodes(self) -> None:
        assert _INTS.decode(b'{"a": 1}') == {"a": 1}
        assert decode_json(_INTS, b'{"a": 1}', source="s", max_bytes=100) == {"a": 1}

    def test_exactly_max_bytes_accepted(self) -> None:
        data = b'{"a": 1}'
        assert decode_json(_INTS, data, source="s", max_bytes=len(data)) == {"a": 1}

    def test_over_max_bytes_rejected(self) -> None:
        data = b'{"a": 1}'
        with pytest.raises(JsonFileError) as info:
            decode_json(_INTS, data, source="big.json", max_bytes=len(data) - 1)
        assert info.value.source == "big.json"
        assert str(len(data)) in info.value.message
        assert str(len(data) - 1) in info.value.message

    def test_oversize_uses_given_error_class(self) -> None:
        with pytest.raises(_SubError):
            decode_json(_ANY, b"[1, 2, 3]", source="s", max_bytes=2, error=_SubError)

    def test_bom_stripped(self) -> None:
        data = codecs.BOM_UTF8 + b'{"a": 1}'
        assert decode_json(_INTS, data, source="s", max_bytes=100) == {"a": 1}

    def test_bom_counts_towards_size_cap(self) -> None:
        data = codecs.BOM_UTF8 + b"[]"
        with pytest.raises(JsonFileError):
            decode_json(_ANY, data, source="s", max_bytes=len(data) - 1)

    def test_not_json(self) -> None:
        with pytest.raises(_SubError) as info:
            decode_json(
                _ANY,
                b"{nope",
                source="x.json",
                max_bytes=100,
                error=_SubError,
                what="not a thing: ",
            )
        assert info.value.source == "x.json"
        assert info.value.message.startswith("not a thing: ")

    def test_empty_input_is_an_error(self) -> None:
        with pytest.raises(JsonFileError):
            decode_json(_ANY, b"", source="s", max_bytes=10)

    def test_wrong_shape_message_has_json_path(self) -> None:
        with pytest.raises(JsonFileError) as info:
            decode_json(
                msgspec.json.Decoder(list[int]), b'[1, "x"]', source="s", max_bytes=100, what="w: "
            )
        assert info.value.message.startswith("w: ")
        assert "$[1]" in info.value.message

    def test_deep_nesting_mapped(self) -> None:
        data = b"[" * 100_000 + b"]" * 100_000
        with pytest.raises(_SubError) as info:
            decode_json(
                _ANY, data, source="deep.json", max_bytes=1 << 20, error=_SubError, what="pre: "
            )
        assert info.value.source == "deep.json"
        assert info.value.message.startswith("pre: ")

    def test_deep_nesting_unterminated_mapped(self) -> None:
        data = b"[" * 100_000
        with pytest.raises(_SubError):
            decode_json(_ANY, data, source="s", max_bytes=1 << 20, error=_SubError)

    def test_deep_nesting_in_typed_decoder_mapped(self) -> None:
        data = b'{"a":' * 50_000 + b"1" + b"}" * 50_000
        with pytest.raises(JsonFileError):
            decode_json(_ANY, data, source="s", max_bytes=1 << 20)


class TestReadBounded:
    def test_reads_file(self, tmp_path: Path) -> None:
        p = tmp_path / "a.json"
        p.write_bytes(b"hello")
        assert read_bounded(p, max_bytes=100) == b"hello"

    def test_missing(self, tmp_path: Path) -> None:
        with pytest.raises(_SubError) as info:
            read_bounded(tmp_path / "nope.json", max_bytes=10, error=_SubError)
        assert info.value.message == "file not found"
        assert info.value.source == str(tmp_path / "nope.json")

    def test_directory(self, tmp_path: Path) -> None:
        with pytest.raises(JsonFileError) as info:
            read_bounded(tmp_path, max_bytes=10)
        assert info.value.message == "not a regular file"

    def test_reads_at_most_cap_plus_one(self, tmp_path: Path) -> None:
        p = tmp_path / "big.bin"
        p.write_bytes(b"x" * 1000)
        assert read_bounded(p, max_bytes=10) == b"x" * 11

    def test_exactly_cap_not_truncated(self, tmp_path: Path) -> None:
        p = tmp_path / "a.bin"
        p.write_bytes(b"x" * 10)
        assert read_bounded(p, max_bytes=10) == b"x" * 10

    def test_oserror_on_open(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        p = tmp_path / "a.json"
        p.write_bytes(b"{}")

        def boom(self: Path, *args: Any, **kwargs: Any) -> Any:
            raise PermissionError(13, "Permission denied")

        monkeypatch.setattr(Path, "open", boom)
        with pytest.raises(_SubError) as info:
            read_bounded(p, max_bytes=10, error=_SubError)
        assert info.value.message.startswith("cannot read file")
        assert "Permission denied" in info.value.message
        assert isinstance(info.value.__cause__, PermissionError)


class TestWriteAtomic:
    def test_writes_new_file(self, tmp_path: Path) -> None:
        p = tmp_path / "out.json"
        write_atomic(p, b"data")
        assert p.read_bytes() == b"data"

    def test_overwrites(self, tmp_path: Path) -> None:
        p = tmp_path / "out.json"
        p.write_bytes(b"old content that is longer")
        write_atomic(p, b"new")
        assert p.read_bytes() == b"new"

    def test_empty_data(self, tmp_path: Path) -> None:
        p = tmp_path / "out.json"
        write_atomic(p, b"")
        assert p.read_bytes() == b""

    def test_no_temp_files_left(self, tmp_path: Path) -> None:
        p = tmp_path / "out.json"
        write_atomic(p, b"1")
        write_atomic(p, b"2")
        assert [f.name for f in tmp_path.iterdir()] == ["out.json"]

    def test_failed_replace_keeps_old_and_cleans_up(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        p = tmp_path / "out.json"
        p.write_bytes(b"old")

        def boom(src: Any, dst: Any) -> None:
            raise PermissionError(13, "in use")

        monkeypatch.setattr("anticline.core.jsonfile.os.replace", boom)
        with pytest.raises(_SubError) as info:
            write_atomic(p, b"new", error=_SubError)
        assert info.value.message.startswith("cannot write file")
        assert "in use" in info.value.message
        assert info.value.source == str(p)
        assert p.read_bytes() == b"old"
        assert [f.name for f in tmp_path.iterdir()] == ["out.json"]

    def test_missing_directory(self, tmp_path: Path) -> None:
        with pytest.raises(JsonFileError) as info:
            write_atomic(tmp_path / "no_such_dir" / "out.json", b"x")
        assert info.value.message.startswith("cannot write file")

    def test_real_replace_is_used(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        calls: list[tuple[str, str]] = []
        real = os.replace

        def spy(src: Any, dst: Any) -> None:
            calls.append((str(src), str(dst)))
            real(src, dst)

        monkeypatch.setattr("anticline.core.jsonfile.os.replace", spy)
        p = tmp_path / "out.json"
        write_atomic(p, b"x")
        assert len(calls) == 1
        assert calls[0][1] == str(p)
        assert Path(calls[0][0]).parent == tmp_path


class TestEncodePretty:
    def test_indented_sorted_trailing_newline(self) -> None:
        out = encode_pretty({"b": 1, "a": [1, 2]})
        assert out.endswith(b"\n")
        assert not out.endswith(b"\n\n")
        text = out.decode()
        assert text.index('"a"') < text.index('"b"')
        assert '\n  "a": [' in text
        assert json.loads(text) == {"a": [1, 2], "b": 1}

    def test_nested_keys_sorted(self) -> None:
        text = encode_pretty({"o": {"z": 1, "y": 2}}).decode()
        assert text.index('"y"') < text.index('"z"')

    def test_deterministic(self) -> None:
        a = encode_pretty({"x": 1, "y": {"b": 1, "a": 2}})
        b = encode_pretty({"y": {"a": 2, "b": 1}, "x": 1})
        assert a == b

    def test_struct_keeps_field_order(self) -> None:
        class S(msgspec.Struct):
            zed: int
            alpha: int

        text = encode_pretty(S(zed=1, alpha=2)).decode()
        assert text.index("zed") < text.index("alpha")

    def test_round_trip(self) -> None:
        obj = {"k": [1, 2.5, None, True, "é"]}
        assert msgspec.json.decode(encode_pretty(obj)) == obj
