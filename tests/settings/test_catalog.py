"""Tests for ``anticline.settings.catalog``: the built-in catalog and ``Catalog`` queries."""

from __future__ import annotations

import re

import pytest

from anticline.settings import (
    BUILTIN_CATALOG,
    BUILTIN_SETTINGS,
    Catalog,
    Group,
    Scope,
    SettingDef,
)

QUICK_ACCESS = {
    "layer_height_mm",
    "wall_loops",
    "top_shell_layers",
    "sparse_infill_density_pct",
    "outer_wall_speed_mm_s",
    "min_layer_ratio",
}

# Bambu Studio v02.09.02.62: 0.20mm Standard @BBL A1M, Generic PLA @BBL A1M, A1 mini 0.4
# nozzle (research/bambu-a1-mini.md); the non-planar settings are Anticline's own.
EXPECTED_DEFAULTS: dict[str, bool | int | float | str] = {
    "layer_height_mm": 0.20,
    "initial_layer_height_mm": 0.20,
    "line_width_mm": 0.42,
    "initial_layer_line_width_mm": 0.50,
    "seam_position": "aligned",
    "resolution_mm": 0.012,
    "wall_loops": 2,
    "top_shell_layers": 5,
    "bottom_shell_layers": 3,
    "sparse_infill_density_pct": 15.0,
    "sparse_infill_pattern": "cubic",  # owner, 2026-12-30 (Bambu: grid)
    "outer_wall_speed_mm_s": 200.0,
    "inner_wall_speed_mm_s": 300.0,
    "sparse_infill_speed_mm_s": 270.0,
    "internal_solid_infill_speed_mm_s": 250.0,
    "top_surface_speed_mm_s": 200.0,
    "initial_layer_speed_mm_s": 50.0,
    "travel_speed_mm_s": 700.0,
    "default_acceleration_mm_s2": 6000.0,
    "initial_layer_acceleration_mm_s2": 500.0,
    "end_tune": "37/7 41/7 44/7 49+44+41/28",
    "machine_start_gcode": "",
    "fin_spacing_mm": 8.0,
    "fin_foot_mm": 2.0,
    "brim_type": "none",
    "brim_width_mm": 5.0,
    "brim_object_gap_mm": 0.1,
    "fin_width_mm": 0.8,
    "machine_end_gcode": "",
    "machine_end_handshake_gcode": "",
    "min_layer_ratio": 0.60,
    "min_blend_height_mm": 0.0,
    "skin_direction": "alternate",
    "top_shell_thickness_mm": 1.0,
    "internal_bridge_speed_mm_s": 50.0,
    "bridge_method": "wave_overhangs",
    "support_enabled": False,
    "support_threshold_angle_deg": 45.0,
    "support_pattern": "grid",
    "tree_branch_radius_mm": 0.8,
    "tree_branch_max_radius_mm": 2.0,
    "tree_merge_distance_mm": 1.2,
    "tree_branch_angle_deg": 45.0,
    "tree_seed_spacing_mm": 1.0,
    "support_density_pct": 15.0,
    "support_z_gap_mm": 0.2,
    "support_xy_distance_mm": 0.35,
    "support_interface_layers": 2,
    "support_wall_loops": 1,
    "support_wall_offset_mm": 0.4,
    "support_speed_mm_s": 150.0,
    "support_interface_speed_mm_s": 80.0,
    "chord_length_mm": 1.0,
    "nozzle_temp_c": 220.0,
    "nozzle_temp_initial_layer_c": 220.0,
    "bed_temp_c": 65.0,
    "chamber_temp_c": 0.0,
    "bed_temp_initial_layer_c": 65.0,
    "flow_ratio": 0.98,
    "max_volumetric_speed_mm3_s": 12.0,
    "filament_diameter_mm": 1.75,
    "filament_density_g_cm3": 1.24,
    "fan_min_speed_pct": 60.0,
    "fan_max_speed_pct": 80.0,
    "fan_off_first_layers": 1,
    "fan_cooling_layer_time_s": 80.0,
    "slow_down_layer_time_s": 8.0,
    "slow_down_min_speed_mm_s": 20.0,
    "retraction_length_mm": 0.8,
    "retraction_speed_mm_s": 30.0,
    "deretraction_speed_mm_s": 30.0,
    "retraction_min_travel_mm": 1.0,
    "reduce_infill_retraction": True,
    "z_hop_mm": 0.4,
    "wipe": True,
    "wipe_distance_mm": 2.0,
}

UNIT_SUFFIX = {
    "mm": "_mm",
    "mm/s": "_mm_s",
    "°C": "_c",
    "%": "_pct",
    "mm/s²": "_mm_s2",
    "mm³/s": "_mm3_s",
    "g/cm³": "_g_cm3",
    "s": "_s",
}


def mk(key: str, group: Group = Group.QUALITY, scope: Scope = Scope.PROCESS) -> SettingDef:
    return SettingDef(
        key=key, label=f"Label {key}", help="h", group=group, scope=scope, default=1.0
    )


class TestBuiltinCatalog:
    def test_unique_keys(self) -> None:
        keys = [d.key for d in BUILTIN_SETTINGS]
        assert len(keys) == len(set(keys))
        assert len(BUILTIN_CATALOG) == len(keys)
        assert list(BUILTIN_CATALOG) == keys

    def test_defaults_pass_coerce(self) -> None:
        for d in BUILTIN_CATALOG.values():
            out = d.coerce(d.default)
            assert out == d.default
            assert type(out) is type(d.default)

    def test_keys_snake_case(self) -> None:
        for key in BUILTIN_CATALOG:
            assert re.fullmatch(r"[a-z][a-z0-9]*(_[a-z0-9]+)*", key)

    def test_unit_suffix(self) -> None:
        for d in BUILTIN_CATALOG.values():
            suffix = UNIT_SUFFIX.get(d.unit)
            if suffix is not None:
                assert d.key.endswith(suffix), f"{d.key} should end with {suffix}"

    def test_label_and_help(self) -> None:
        for d in BUILTIN_CATALOG.values():
            assert d.label.strip()
            assert d.help.strip()

    def test_groups_in_enum_order_and_non_empty(self) -> None:
        groups = BUILTIN_CATALOG.groups()
        order = list(Group)
        got = [g for g, _ in groups]
        assert got == sorted(got, key=order.index)
        assert len(set(got)) == len(got)
        for g, defs in groups:
            assert defs
            assert all(d.group is g for d in defs)

    def test_groups_cover_every_setting_once(self) -> None:
        flat = [d.key for _, defs in BUILTIN_CATALOG.groups() for d in defs]
        assert sorted(flat) == sorted(BUILTIN_CATALOG)

    def test_every_group_is_used(self) -> None:
        assert {g for g, _ in BUILTIN_CATALOG.groups()} == set(Group)

    def test_every_scope_populated(self) -> None:
        for scope in Scope:
            assert BUILTIN_CATALOG.in_scope(scope)

    def test_default_pins_are_the_six_quick_access_settings(self) -> None:
        assert BUILTIN_CATALOG.default_pins() == QUICK_ACCESS

    def test_every_default_is_pinned(self) -> None:
        # Regression guard for the Bambu-sourced defaults (THIRD_PARTY.md): a new
        # setting must add its expected default here.
        assert set(EXPECTED_DEFAULTS) == set(BUILTIN_CATALOG)
        for key, value in EXPECTED_DEFAULTS.items():
            default = BUILTIN_CATALOG[key].default
            assert type(default) is type(value), key
            assert default == value, key

    def test_choice_settings_have_display_labels(self) -> None:
        for d in BUILTIN_CATALOG.values():
            if d.choices:
                assert len(d.choice_labels) == len(d.choices), d.key

    def test_tree_support_settings(self) -> None:
        # The tree-v1 spec's table: type, default and range are part of the API.
        expected: dict[str, tuple[float, float, float]] = {
            "tree_branch_radius_mm": (0.8, 0.3, 5.0),
            "tree_branch_max_radius_mm": (2.0, 0.5, 10.0),
            "tree_merge_distance_mm": (1.2, 0.0, 10.0),
            "tree_branch_angle_deg": (45.0, 10.0, 80.0),
            "tree_seed_spacing_mm": (1.0, 0.3, 5.0),
        }
        for key, (default, minimum, maximum) in expected.items():
            definition = BUILTIN_CATALOG[key]
            assert definition.group is Group.SUPPORT
            assert definition.value_type is float
            assert definition.default == default
            assert definition.minimum == minimum
            assert definition.maximum == maximum

    def test_min_layer_ratio_cannot_reach_one(self) -> None:
        # N = ceil(dT / (h - r*h)) divides by zero at r = 1 (PLAN 2.1).
        maximum = BUILTIN_CATALOG["min_layer_ratio"].maximum
        assert maximum is not None
        assert maximum < 1.0

    def test_defaults_mapping(self) -> None:
        defaults = BUILTIN_CATALOG.defaults()
        assert set(defaults) == set(BUILTIN_CATALOG)
        assert all(defaults[k] == d.default for k, d in BUILTIN_CATALOG.items())
        with pytest.raises(TypeError):
            defaults["wall_loops"] = 3  # type: ignore[index]


class TestCatalogQueries:
    def test_duplicate_key_rejected(self) -> None:
        with pytest.raises(ValueError, match="duplicate"):
            Catalog([mk("a"), mk("a")])

    def test_empty_catalog(self) -> None:
        c = Catalog([])
        assert len(c) == 0
        assert c.groups() == ()
        assert c.default_pins() == frozenset()
        assert c.search("a") == ()

    def test_mapping_behaviour(self) -> None:
        c = Catalog([mk("a"), mk("b")])
        assert list(c) == ["a", "b"]
        assert c.get("zzz") is None
        assert "a" in c
        with pytest.raises(KeyError):
            c["zzz"]

    def test_in_scope_order_and_filter(self) -> None:
        a, b, c_ = mk("a"), mk("b", scope=Scope.FILAMENT), mk("c")
        cat = Catalog([a, b, c_])
        assert cat.in_scope(Scope.PROCESS) == (a, c_)
        assert cat.in_scope(Scope.FILAMENT) == (b,)
        assert cat.in_scope(Scope.MACHINE) == ()

    def test_groups_order_follows_enum_not_catalog(self) -> None:
        late = mk("late", group=Group.RETRACTION)
        early = mk("early", group=Group.QUALITY)
        cat = Catalog([late, early])
        assert [g for g, _ in cat.groups()] == [Group.QUALITY, Group.RETRACTION]

    def test_groups_keys_ignores_unknown_and_keeps_catalog_order(self) -> None:
        a, b, c_ = mk("a"), mk("b"), mk("c", group=Group.SPEED)
        cat = Catalog([a, b, c_])
        got = cat.groups(["c", "nope", "b"])
        assert got == ((Group.QUALITY, (b,)), (Group.SPEED, (c_,)))
        got2 = cat.groups(["b", "a"])
        assert got2 == ((Group.QUALITY, (a, b)),)

    def test_groups_empty_keys(self) -> None:
        assert BUILTIN_CATALOG.groups([]) == ()
        assert BUILTIN_CATALOG.groups(["nope"]) == ()

    def test_groups_accepts_iterator(self) -> None:
        got = BUILTIN_CATALOG.groups(iter(["wall_loops"]))
        assert [d.key for _, defs in got for d in defs] == ["wall_loops"]

    def test_search_case_insensitive(self) -> None:
        keys = {d.key for d in BUILTIN_CATALOG.search("LAYER HEIGHT")}
        assert "layer_height_mm" in keys
        assert keys == {d.key for d in BUILTIN_CATALOG.search("layer height")}

    def test_search_matches_key(self) -> None:
        assert [d.key for d in BUILTIN_CATALOG.search("z_hop")] == ["z_hop_mm"]
        assert [d.key for d in BUILTIN_CATALOG.search("Z_HOP")] == ["z_hop_mm"]

    @pytest.mark.parametrize("query", ["", "   ", "\t\n"])
    def test_search_empty(self, query: str) -> None:
        assert BUILTIN_CATALOG.search(query) == ()

    def test_search_strips_whitespace(self) -> None:
        assert BUILTIN_CATALOG.search("  z_hop  ") == BUILTIN_CATALOG.search("z_hop")

    def test_search_no_match(self) -> None:
        assert BUILTIN_CATALOG.search("zzzqqq") == ()

    def test_search_catalog_order(self) -> None:
        hits = [d.key for d in BUILTIN_CATALOG.search("speed")]
        order = list(BUILTIN_CATALOG)
        assert hits == sorted(hits, key=order.index)
        assert len(hits) > 3

    def test_in_scope_builtin_contents(self) -> None:
        assert all(d.scope is Scope.MACHINE for d in BUILTIN_CATALOG.in_scope(Scope.MACHINE))
        assert "z_hop_mm" in {d.key for d in BUILTIN_CATALOG.in_scope(Scope.MACHINE)}
        assert "nozzle_temp_c" in {d.key for d in BUILTIN_CATALOG.in_scope(Scope.FILAMENT)}
        assert "wall_loops" in {d.key for d in BUILTIN_CATALOG.in_scope(Scope.PROCESS)}
