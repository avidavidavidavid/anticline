"""Tests for ``anticline.settings.presets``: validation, inheritance and layering."""

from __future__ import annotations

from typing import Any

import pytest

from anticline.settings import (
    ALLOWED_SCOPES,
    BUILTIN_CATALOG,
    PRESET_SCHEMA_VERSION,
    LayerKind,
    Preset,
    Scope,
    SettingError,
    flatten,
    resolve,
    validate_preset,
)
from anticline.settings.presets import MAX_INHERIT_DEPTH, MAX_KEY_CHARS

CAT = BUILTIN_CATALOG

# One example key per scope.
KEY_FOR_SCOPE = {
    Scope.MACHINE: ("z_hop_mm", 0.6),
    Scope.FILAMENT: ("nozzle_temp_c", 230.0),
    Scope.PROCESS: ("wall_loops", 4),
}


def pre(
    name: str = "p",
    kind: LayerKind = LayerKind.PROCESS,
    values: dict[str, Any] | None = None,
    inherits: str | None = None,
    **kw: Any,
) -> Preset:
    return Preset(
        schema_version=PRESET_SCHEMA_VERSION,
        name=name,
        kind=kind,
        inherits=inherits,
        values=values or {},
        **kw,
    )


class TestAllowedScopes:
    def test_mapping(self) -> None:
        assert ALLOWED_SCOPES[LayerKind.MACHINE] == {Scope.MACHINE}
        assert ALLOWED_SCOPES[LayerKind.FILAMENT] == {Scope.FILAMENT}
        for kind in (LayerKind.PROCESS, LayerKind.PROJECT, LayerKind.OBJECT):
            assert ALLOWED_SCOPES[kind] == {Scope.PROCESS}

    def test_layer_kind_order(self) -> None:
        assert [k.value for k in LayerKind] == [
            "machine",
            "filament",
            "process",
            "project",
            "object",
        ]


class TestValidatePreset:
    def test_valid_returns_equal(self) -> None:
        p = pre(values={"wall_loops": 3})
        assert validate_preset(p, CAT) == p

    @pytest.mark.parametrize("name", ["", " ", "\t\n"])
    def test_blank_name(self, name: str) -> None:
        with pytest.raises(SettingError) as ei:
            validate_preset(pre(name=name), CAT)
        assert ei.value.json_path == "$.name"

    def test_unknown_key(self) -> None:
        with pytest.raises(SettingError) as ei:
            validate_preset(pre(values={"bogus": 1}), CAT)
        assert ei.value.json_path == "$.values.bogus"

    @pytest.mark.parametrize("kind", list(LayerKind))
    @pytest.mark.parametrize("scope", list(Scope))
    def test_scope_enforcement(self, kind: LayerKind, scope: Scope) -> None:
        key, value = KEY_FOR_SCOPE[scope]
        p = pre(kind=kind, values={key: value})
        if scope in ALLOWED_SCOPES[kind]:
            assert validate_preset(p, CAT).values == {key: value}
        else:
            with pytest.raises(SettingError) as ei:
                validate_preset(p, CAT)
            assert ei.value.json_path == f"$.values.{key}"

    def test_bad_value_path(self) -> None:
        with pytest.raises(SettingError) as ei:
            validate_preset(pre(values={"wall_loops": 2.5}), CAT)
        assert ei.value.json_path == "$.values.wall_loops"
        assert "$.values.wall_loops" in str(ei.value)

    def test_out_of_bounds(self) -> None:
        with pytest.raises(SettingError):
            validate_preset(pre(values={"wall_loops": 1000}), CAT)

    def test_canonicalizes_int_to_float(self) -> None:
        out = validate_preset(pre(values={"sparse_infill_density_pct": 20}), CAT)
        v = out.values["sparse_infill_density_pct"]
        assert v == 20.0
        assert isinstance(v, float)

    def test_does_not_mutate_input(self) -> None:
        p = pre(values={"sparse_infill_density_pct": 20})
        validate_preset(p, CAT)
        assert type(p.values["sparse_infill_density_pct"]) is int

    def test_keeps_other_fields(self) -> None:
        p = pre(name="n", inherits="base", extensions={"x": [1, {"y": None}]})
        out = validate_preset(p, CAT)
        assert (out.name, out.kind, out.inherits, out.extensions) == (
            "n",
            LayerKind.PROCESS,
            "base",
            {"x": [1, {"y": None}]},
        )

    def test_bool_not_number(self) -> None:
        with pytest.raises(SettingError):
            validate_preset(pre(values={"wall_loops": True}), CAT)


class TestFlatten:
    def test_no_parent(self) -> None:
        p = pre(values={"wall_loops": 3})
        out = flatten(p, {})
        assert out == p
        assert out.inherits is None

    def test_child_wins_chain(self) -> None:
        root = pre("root", values={"wall_loops": 1, "top_shell_layers": 1, "wipe_x": 0})
        mid = pre("mid", inherits="root", values={"wall_loops": 2, "top_shell_layers": 2})
        leaf = pre("leaf", inherits="mid", values={"wall_loops": 3})
        out = flatten(leaf, {"root": root, "mid": mid, "leaf": leaf})
        assert out.values == {"wall_loops": 3, "top_shell_layers": 2, "wipe_x": 0}
        assert out.name == "leaf"
        assert out.kind is LayerKind.PROCESS
        assert out.inherits is None

    def test_extensions_from_child_only(self) -> None:
        root = pre("root", extensions={"r": 1})
        leaf = pre("leaf", inherits="root", extensions={"l": 2})
        assert flatten(leaf, {"root": root}).extensions == {"l": 2}

    def test_does_not_mutate(self) -> None:
        root = pre("root", values={"wall_loops": 1})
        leaf = pre("leaf", inherits="root", values={"top_shell_layers": 2})
        flatten(leaf, {"root": root})
        assert root.values == {"wall_loops": 1}
        assert leaf.values == {"top_shell_layers": 2}
        assert leaf.inherits == "root"

    def test_missing_parent(self) -> None:
        with pytest.raises(SettingError, match="nope"):
            flatten(pre(inherits="nope"), {})

    def test_kind_mismatch(self) -> None:
        parent = pre("par", kind=LayerKind.FILAMENT)
        with pytest.raises(SettingError):
            flatten(pre("kid", inherits="par"), {"par": parent})

    def test_kind_mismatch_further_up_chain(self) -> None:
        top = pre("top", kind=LayerKind.FILAMENT)
        mid = pre("mid", inherits="top")
        with pytest.raises(SettingError):
            flatten(pre("kid", inherits="mid"), {"top": top, "mid": mid})

    def test_self_loop(self) -> None:
        p = pre("a", inherits="a")
        with pytest.raises(SettingError, match="loop"):
            flatten(p, {"a": p})

    def test_two_cycle(self) -> None:
        a = pre("a", inherits="b")
        b = pre("b", inherits="a")
        with pytest.raises(SettingError, match="loop"):
            flatten(a, {"a": a, "b": b})

    def test_cycle_not_including_start(self) -> None:
        start = pre("s", inherits="a")
        a = pre("a", inherits="b")
        b = pre("b", inherits="a")
        with pytest.raises(SettingError):
            flatten(start, {"a": a, "b": b})

    @staticmethod
    def _chain(n: int) -> tuple[Preset, dict[str, Preset]]:
        """A chain of n presets: p0 inherits p1 ... p(n-1) is the root."""
        lib = {
            f"p{i}": pre(f"p{i}", inherits=f"p{i + 1}" if i < n - 1 else None, values={})
            for i in range(n)
        }
        return lib["p0"], lib

    def test_depth_at_limit_ok(self) -> None:
        start, lib = self._chain(MAX_INHERIT_DEPTH)
        assert flatten(start, lib).inherits is None

    def test_depth_over_limit(self) -> None:
        start, lib = self._chain(MAX_INHERIT_DEPTH + 1)
        with pytest.raises(SettingError, match="deeper"):
            flatten(start, lib)

    def test_error_json_path(self) -> None:
        with pytest.raises(SettingError) as ei:
            flatten(pre(inherits="nope"), {})
        assert ei.value.json_path == "$.inherits"


class TestResolve:
    def test_empty_layers_equal_defaults(self) -> None:
        r = resolve(CAT, [])
        assert dict(r.values) == dict(CAT.defaults())
        assert all(s is None for s in r.sources.values())
        assert not any(r.is_overridden(k) for k in CAT)

    def test_covers_every_key(self) -> None:
        layers = [
            pre("m", LayerKind.MACHINE, {"z_hop_mm": 0.5}),
            pre("pr", LayerKind.PROCESS, {"wall_loops": 3}),
        ]
        r = resolve(CAT, layers)
        assert set(r.values) == set(CAT)
        assert set(r.sources) == set(CAT)

    def test_sources_and_overridden(self) -> None:
        layers = [
            pre("mach", LayerKind.MACHINE, {"z_hop_mm": 0.5}),
            pre("fil", LayerKind.FILAMENT, {"nozzle_temp_c": 210}),
            pre("proc", LayerKind.PROCESS, {"wall_loops": 3}),
        ]
        r = resolve(CAT, layers)
        assert r["z_hop_mm"] == 0.5
        assert r.sources["z_hop_mm"] is LayerKind.MACHINE
        assert r["nozzle_temp_c"] == 210.0
        assert isinstance(r["nozzle_temp_c"], float)
        assert r.sources["nozzle_temp_c"] is LayerKind.FILAMENT
        assert r["wall_loops"] == 3
        assert r.is_overridden("wall_loops")
        assert not r.is_overridden("top_shell_layers")
        assert r.sources["top_shell_layers"] is None

    def test_later_layers_win(self) -> None:
        layers = [
            pre("proc", LayerKind.PROCESS, {"wall_loops": 3, "top_shell_layers": 4}),
            pre("proj", LayerKind.PROJECT, {"wall_loops": 5}),
            pre("obj", LayerKind.OBJECT, {"wall_loops": 6}),
        ]
        r = resolve(CAT, layers)
        assert r["wall_loops"] == 6
        assert r.sources["wall_loops"] is LayerKind.OBJECT
        assert r["top_shell_layers"] == 4
        assert r.sources["top_shell_layers"] is LayerKind.PROCESS

    def test_override_with_default_value_still_overridden(self) -> None:
        r = resolve(CAT, [pre("proc", values={"wall_loops": 2})])
        assert r.is_overridden("wall_loops")

    def test_kinds_may_be_absent(self) -> None:
        r = resolve(CAT, [pre("obj", LayerKind.OBJECT, {"wall_loops": 9})])
        assert r["wall_loops"] == 9

    def test_out_of_order(self) -> None:
        layers = [pre("proc", LayerKind.PROCESS), pre("fil", LayerKind.FILAMENT)]
        with pytest.raises(ValueError, match="out of order"):
            resolve(CAT, layers)

    def test_repeated_kind(self) -> None:
        layers = [pre("a", LayerKind.PROCESS), pre("b", LayerKind.PROCESS)]
        with pytest.raises(ValueError, match="out of order"):
            resolve(CAT, layers)

    def test_unflattened(self) -> None:
        with pytest.raises(ValueError, match="flatten"):
            resolve(CAT, [pre("a", inherits="b")])

    def test_invalid_values_raise_setting_error(self) -> None:
        with pytest.raises(SettingError):
            resolve(CAT, [pre("a", values={"wall_loops": -1})])
        with pytest.raises(SettingError):
            resolve(CAT, [pre("a", LayerKind.FILAMENT, {"wall_loops": 2})])

    def test_result_is_read_only(self) -> None:
        r = resolve(CAT, [])
        with pytest.raises(TypeError):
            r.values["wall_loops"] = 9  # type: ignore[index]
        with pytest.raises(TypeError):
            r.sources["wall_loops"] = None  # type: ignore[index]
        with pytest.raises(TypeError):
            r.history["wall_loops"] = ()  # type: ignore[index]

    def test_does_not_alias_catalog_defaults(self) -> None:
        resolve(CAT, [pre("a", values={"wall_loops": 9})])
        assert CAT.defaults()["wall_loops"] == 2

    def test_flatten_then_resolve(self) -> None:
        base = pre("base", values={"wall_loops": 3, "top_shell_layers": 6})
        child = pre("child", inherits="base", values={"wall_loops": 4})
        r = resolve(CAT, [flatten(child, {"base": base})])
        assert (r["wall_loops"], r["top_shell_layers"]) == (4, 6)
        assert r.sources["top_shell_layers"] is LayerKind.PROCESS

    def test_provenance_ignores_display_names(self) -> None:
        # Review finding: names can collide (even with "built-in"); kinds cannot.
        layers = [
            pre("built-in", LayerKind.PROCESS, {"wall_loops": 4}),
            pre("built-in", LayerKind.OBJECT, {"top_shell_layers": 7}),
        ]
        r = resolve(CAT, layers)
        assert r.is_overridden("wall_loops")
        assert r.sources["wall_loops"] is LayerKind.PROCESS
        assert r.sources["top_shell_layers"] is LayerKind.OBJECT

    def test_history_records_every_layer_bottom_up(self) -> None:
        layers = [
            pre("proc", LayerKind.PROCESS, {"wall_loops": 3}),
            pre("obj", LayerKind.OBJECT, {"wall_loops": 6}),
        ]
        r = resolve(CAT, layers)
        assert r.history["wall_loops"] == ((None, 2), (LayerKind.PROCESS, 3), (LayerKind.OBJECT, 6))
        assert r.history["top_shell_layers"] == ((None, 5),)
        assert set(r.history) == set(CAT)


class TestValueBelow:
    LAYERS = (
        pre("proc", LayerKind.PROCESS, {"wall_loops": 3}),
        pre("proj", LayerKind.PROJECT, {"wall_loops": 5}),
        pre("obj", LayerKind.OBJECT, {"wall_loops": 6}),
    )

    def test_reset_target_for_each_layer(self) -> None:
        r = resolve(CAT, self.LAYERS)
        assert r.value_below("wall_loops", LayerKind.OBJECT) == 5
        assert r.value_below("wall_loops", LayerKind.PROJECT) == 3
        assert r.value_below("wall_loops", LayerKind.PROCESS) == 2
        assert r.value_below("wall_loops", LayerKind.MACHINE) == 2

    def test_skips_absent_layers(self) -> None:
        r = resolve(CAT, [pre("proc", LayerKind.PROCESS, {"wall_loops": 3})])
        assert r.value_below("wall_loops", LayerKind.OBJECT) == 3

    def test_unset_key_gives_default(self) -> None:
        r = resolve(CAT, self.LAYERS)
        assert r.value_below("top_shell_layers", LayerKind.OBJECT) == 5

    def test_unknown_key(self) -> None:
        with pytest.raises(KeyError):
            resolve(CAT, []).value_below("nope", LayerKind.OBJECT)


class TestValidateValuesEdges:
    def test_blank_inherits_rejected(self) -> None:
        for blank in ("", "   "):
            with pytest.raises(SettingError) as ei:
                validate_preset(pre(inherits=blank), CAT)
            assert ei.value.json_path == "$.inherits"

    def test_long_key_rejected_and_message_bounded(self) -> None:
        with pytest.raises(SettingError) as ei:
            validate_preset(pre(values={"k" * 500_000: 1}), CAT)
        assert ei.value.json_path == "$.values"
        assert len(str(ei.value)) < 300

    def test_key_at_limit_is_looked_up(self) -> None:
        with pytest.raises(SettingError, match="unknown setting"):
            validate_preset(pre(values={"k" * MAX_KEY_CHARS: 1}), CAT)


class TestNamePolicy:
    """SEC-011: names from shared files are short, trimmed and free of control characters."""

    @pytest.mark.parametrize(
        "bad",
        [" padded", "padded ", "tab\there", "new\nline", "rtl\u202eevil", "x" * 101, "\x85next"],
    )
    def test_bad_names_rejected(self, bad: str) -> None:
        with pytest.raises(SettingError) as ei:
            validate_preset(pre(name=bad), CAT)
        assert ei.value.json_path == "$.name"

    def test_bad_inherits_rejected(self) -> None:
        with pytest.raises(SettingError) as ei:
            validate_preset(pre(inherits="evil\u202e"), CAT)
        assert ei.value.json_path == "$.inherits"

    @pytest.mark.parametrize("good", ["0.20mm Standard", "Düse 0,4 ✓", "x" * 100, "A1 mini (mine)"])
    def test_good_names_accepted(self, good: str) -> None:
        assert validate_preset(pre(name=good), CAT).name == good


class TestRetiredKeys:
    """``after_anchor`` became a per-anchor choice (S16); old presets still load."""

    def test_not_in_the_catalog(self) -> None:
        assert "after_anchor" not in CAT

    @pytest.mark.parametrize("kind", [LayerKind.PROCESS, LayerKind.PROJECT, LayerKind.OBJECT])
    @pytest.mark.parametrize("value", ["blend_to_neutral", "fade_to_top", 7, None])
    def test_a_preset_naming_it_loads_without_it(self, kind: LayerKind, value: Any) -> None:
        preset = pre(kind=kind, values={"wall_loops": 4, "after_anchor": value})
        clean = validate_preset(preset, CAT)
        assert "after_anchor" not in clean.values
        assert clean.values == {"wall_loops": 4}

    def test_resolving_ignores_it(self) -> None:
        resolved = resolve(CAT, [pre(values={"after_anchor": "fade_to_top"})])
        assert "after_anchor" not in resolved.values

    def test_other_unknown_keys_are_still_refused(self) -> None:
        with pytest.raises(SettingError, match="unknown setting"):
            validate_preset(pre(values={"after_anchors": "x"}), CAT)
