"""Planner tests for grid supports (ADR-0015): columns, interface, print order."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from anticline.io.importer import import_file
from anticline.machine.configfile import builtin_machine_configs
from anticline.model.body import Body, BodyKind, Role, body_from_mesh
from anticline.model.placement import centre_at, drop_to_plate
from anticline.model.project import Plate
from anticline.settings.catalog import BUILTIN_CATALOG
from anticline.sim.collision import check_print, machine_cone
from anticline.slicing.planner import SliceResult, SliceSettings, slice_plate
from anticline.testprints import (
    MACHINE_ID,
    MODELS_DIR,
    PLATE_CENTRE,
    PLATE_TYPE,
    WAVE_STRIP_FILE,
    _defaults,
)
from anticline.toolpath.ir import Feature


@pytest.fixture(scope="module")
def strip_body() -> Body:
    """The 5 mm strip centred on the bed: its arm overhangs the bed."""
    imported = import_file(MODELS_DIR / WAVE_STRIP_FILE).bodies[0]
    body = body_from_mesh("wave", "wave overhang test", imported.mesh, face_ids=imported.face_ids)
    return drop_to_plate(centre_at(body, *PLATE_CENTRE))


@pytest.fixture(scope="module")
def supported(strip_body: Body) -> SliceResult:
    """The strip sliced with grid supports on."""
    return slice_plate(
        Plate(bodies=(strip_body,), plate_type=PLATE_TYPE), SliceSettings(support_enabled=True)
    )


@pytest.fixture(scope="module")
def tree_supported(strip_body: Body) -> SliceResult:
    """The strip sliced with tree supports on."""
    return slice_plate(
        Plate(bodies=(strip_body,), plate_type=PLATE_TYPE),
        SliceSettings(support_enabled=True, support_pattern="tree"),
    )


def test_support_and_interface_rows_exist(supported: SliceResult) -> None:
    path = supported.toolpath
    support = path.feature == Feature.SUPPORT
    interface = path.feature == Feature.SUPPORT_INTERFACE
    assert support.any()
    assert interface.any()
    # The column stops a Z gap below the 5.0 mm arm underside.
    assert path.pos[support | interface, 2].max() <= 4.8 + 1e-6
    assert supported.support_blocked_mm2 == 0.0


def test_support_wall_prints_before_the_grid(supported: SliceResult) -> None:
    """Every support layer starts with its wall, then the grid and interface."""
    path = supported.toolpath
    wall = path.feature == Feature.SUPPORT_WALL
    assert wall.any()
    for label in np.unique(path.layer[wall]):
        rows = np.flatnonzero(path.layer == label)
        support_rows = rows[
            np.isin(
                path.feature[rows],
                (Feature.SUPPORT_WALL, Feature.SUPPORT, Feature.SUPPORT_INTERFACE),
            )
        ]
        assert path.feature[support_rows[0]] == Feature.SUPPORT_WALL


def test_support_wall_loops_zero_prints_no_wall() -> None:
    """The opt-out restores the bare grid (owner: 0 means no wall)."""
    imported = import_file(MODELS_DIR / WAVE_STRIP_FILE).bodies[0]
    body = body_from_mesh("wave", "wave overhang test", imported.mesh, face_ids=imported.face_ids)
    body = drop_to_plate(centre_at(body, *PLATE_CENTRE))
    result = slice_plate(
        Plate(bodies=(body,), plate_type=PLATE_TYPE),
        SliceSettings(support_enabled=True, support_wall_loops=0),
    )
    assert not (result.toolpath.feature == Feature.SUPPORT_WALL).any()
    assert (result.toolpath.feature == Feature.SUPPORT).any()


def test_support_prints_before_the_part_on_its_layer(supported: SliceResult) -> None:
    path = supported.toolpath
    support = path.feature == Feature.SUPPORT
    label = np.unique(path.layer[support])[0]
    rows = np.flatnonzero(path.layer == label)
    support_rows = rows[
        np.isin(
            path.feature[rows],
            (Feature.SUPPORT_WALL, Feature.SUPPORT, Feature.SUPPORT_INTERFACE),
        )
    ]
    part_rows = rows[
        ~np.isin(
            path.feature[rows],
            (
                Feature.SUPPORT_WALL,
                Feature.SUPPORT,
                Feature.SUPPORT_INTERFACE,
                Feature.TRAVEL,
            ),
        )
    ]
    assert support_rows.size
    assert part_rows.size
    assert support_rows[0] < part_rows[0]


def test_xy_distance_keeps_support_rows_off_the_part(strip_body: Body) -> None:
    """A 0.5 mm XY distance leaves no SUPPORT or SUPPORT_WALL row within 0.45 mm
    of the part outline on its layer."""
    result = slice_plate(
        Plate(bodies=(strip_body,), plate_type=PLATE_TYPE),
        SliceSettings(support_enabled=True, support_xy_distance_mm=0.5),
    )
    path = result.toolpath
    support = np.isin(path.feature, (Feature.SUPPORT, Feature.SUPPORT_WALL))
    outline = path.feature == Feature.OUTER_WALL
    assert support.any()
    for z in np.unique(path.layer[np.isfinite(path.layer)]):
        on_layer = path.layer == z
        rows = np.flatnonzero(on_layer & support)
        part_points = path.pos[on_layer & outline][:, :2]
        if not len(rows) or not len(part_points):
            continue
        support_points = path.pos[rows][:, :2]
        distance = np.linalg.norm(
            support_points[:, None, :] - part_points[None, :, :], axis=2
        ).min()
        assert distance >= 0.45


def test_tree_support_rows_exist(tree_supported: SliceResult) -> None:
    path = tree_supported.toolpath
    support = np.isin(path.feature, (Feature.SUPPORT, Feature.SUPPORT_INTERFACE))
    assert support.any()
    assert path.pos[support, 2].max() <= 4.8 + 1e-6


def test_tree_support_wall_prints_before_the_fill(tree_supported: SliceResult) -> None:
    """Each tree layer starts with its wall, then the grid and interface."""
    path = tree_supported.toolpath
    wall = path.feature == Feature.SUPPORT_WALL
    assert wall.any()
    for label in np.unique(path.layer[wall]):
        rows = np.flatnonzero(path.layer == label)
        support_rows = rows[
            np.isin(
                path.feature[rows],
                (Feature.SUPPORT_WALL, Feature.SUPPORT, Feature.SUPPORT_INTERFACE),
            )
        ]
        assert path.feature[support_rows[0]] == Feature.SUPPORT_WALL


def test_tree_branches_keep_a_wall_with_zero_wall_loops() -> None:
    """Tree branches are hollow (ADR-0017 v2): the wall is the branch, so 0 still prints one.

    The grid has no grid inside a branch any more, so every branch move is a wall.
    """
    imported = import_file(MODELS_DIR / WAVE_STRIP_FILE).bodies[0]
    body = body_from_mesh("wave", "wave overhang test", imported.mesh, face_ids=imported.face_ids)
    body = drop_to_plate(centre_at(body, *PLATE_CENTRE))
    result = slice_plate(
        Plate(bodies=(body,), plate_type=PLATE_TYPE),
        SliceSettings(support_enabled=True, support_pattern="tree", support_wall_loops=0),
    )
    assert (result.toolpath.feature == Feature.SUPPORT_WALL).any()
    assert not (result.toolpath.feature == Feature.SUPPORT).any()


def test_tree_settings_reach_the_planner() -> None:
    values = dict(BUILTIN_CATALOG.defaults())
    values.update(
        tree_branch_radius_mm=1.0,
        tree_branch_max_radius_mm=3.0,
        tree_merge_distance_mm=2.0,
        tree_branch_angle_deg=30.0,
        tree_seed_spacing_mm=1.5,
    )
    settings = SliceSettings.from_values(values)
    assert settings.tree_branch_radius_mm == 1.0
    assert settings.tree_branch_max_radius_mm == 3.0
    assert settings.tree_merge_distance_mm == 2.0
    assert settings.tree_branch_angle_deg == 30.0
    assert settings.tree_seed_spacing_mm == 1.5


def test_supports_are_off_by_default() -> None:
    assert SliceSettings().support_enabled is False


@pytest.mark.slow
def test_anchored_part_without_overhang_reports_nothing_skipped() -> None:
    """ADR-0019: an anchored part is planned for supports; the roof has no overhang."""
    from anticline import testprints

    result = slice_plate(testprints.roof_plate(), SliceSettings(support_enabled=True))
    assert not result.support_skipped_curved
    assert not (result.toolpath.feature == Feature.SUPPORT).any()


def test_flat_part_does_not_report_skipped_supports(supported: SliceResult) -> None:
    assert not supported.support_skipped_curved


def test_supports_off_never_report_skipped() -> None:
    from anticline import testprints

    result = slice_plate(testprints.roof_plate(), SliceSettings())
    assert not result.support_skipped_curved


# --- supports cut by the layer field (ADR-0019) -------------------------------------------

ARM_UNDERSIDE_MM = 5.0
LEG_XY = (85.0, 95.0, 82.5, 92.5)  # the strip's leg box on the bed: x0, x1, y0, y1


@pytest.fixture(scope="module")
def anchored_plate(strip_body: Body) -> Plate:
    """The wave strip with ``angled_surface`` as a free anchor through its arm."""
    imported = import_file(MODELS_DIR / "angled_surface.STEP").bodies[0]
    anchor = body_from_mesh(
        "angled_surface",
        "angled_surface",
        imported.mesh,
        kind=BodyKind.SURFACE,
        role=Role.ANCHOR,
        face_ids=imported.face_ids,
    )
    anchor = anchor.with_transform(
        anchor.transform.with_translation((PLATE_CENTRE[0], PLATE_CENTRE[1], 6.0))
    )
    return Plate(bodies=(strip_body, anchor), plate_type=PLATE_TYPE)


def _machine_settings(**overrides: object) -> tuple[SliceSettings, float | None]:
    machine = builtin_machine_configs()[MACHINE_ID]
    base = SliceSettings.from_values(_defaults()).with_machine_limits(machine.layer_height.min_mm)
    cone = machine_cone(machine)
    fields: dict[str, object] = {
        "support_enabled": True,
        "support_pattern": "grid",
        "bridge_method": "regular",
    }
    fields.update(overrides)
    settings = replace(base, **fields)  # type: ignore[arg-type]
    return settings, (cone.max_layer_slope_deg if cone else None)


@pytest.fixture(scope="module")
def field_grid(anchored_plate: Plate) -> SliceResult:
    settings, limit = _machine_settings()
    return slice_plate(anchored_plate, settings, slope_limit_deg=limit)


@pytest.fixture(scope="module")
def field_tree(anchored_plate: Plate) -> SliceResult:
    settings, limit = _machine_settings(support_pattern="tree")
    return slice_plate(anchored_plate, settings, slope_limit_deg=limit)


@pytest.mark.slow
def test_field_grid_support_moves_exist(field_grid: SliceResult) -> None:
    feature = field_grid.toolpath.feature
    assert (feature == Feature.SUPPORT).any()
    assert (feature == Feature.SUPPORT_WALL).any()
    assert (feature == Feature.SUPPORT_INTERFACE).any()
    assert not field_grid.support_skipped_curved


@pytest.mark.slow
def test_field_interface_follows_the_curved_layers(field_grid: SliceResult) -> None:
    path = field_grid.toolpath
    z = path.pos[path.feature == Feature.SUPPORT_INTERFACE, 2]
    assert z.max() - z.min() > 0.05
    assert z.max() < ARM_UNDERSIDE_MM


@pytest.mark.slow
def test_field_support_stays_out_of_the_part(field_grid: SliceResult) -> None:
    path = field_grid.toolpath
    support = np.isin(
        path.feature, (Feature.SUPPORT, Feature.SUPPORT_WALL, Feature.SUPPORT_INTERFACE)
    )
    x, y, z = path.pos[support].T
    in_leg = (LEG_XY[0] < x) & (x < LEG_XY[1]) & (LEG_XY[2] < y) & (y < LEG_XY[3])
    assert not (in_leg & (z < ARM_UNDERSIDE_MM)).any()


@pytest.mark.slow
def test_field_supports_pass_the_collision_gate(field_grid: SliceResult) -> None:
    machine = builtin_machine_configs()[MACHINE_ID]
    assert check_print(field_grid.toolpath, machine).total == 0


@pytest.mark.slow
def test_field_tree_supports_are_skipped_and_flagged(field_tree: SliceResult) -> None:
    assert field_tree.support_skipped_curved
    path = field_tree.toolpath
    wall = path.feature == Feature.SUPPORT_WALL
    assert not (wall & (path.pos[:, 2] < ARM_UNDERSIDE_MM)).any()


@pytest.mark.slow
def test_grid_support_holds_the_overhang_so_no_waves_print_over_it(strip_body: Body) -> None:
    """Owner's wave_overhang_quality_issue (2026-12-12): rings printed over supports."""
    result = slice_plate(
        Plate(bodies=(strip_body,), plate_type=PLATE_TYPE),
        SliceSettings(support_enabled=True, bridge_method="wave_overhangs"),
    )
    assert (result.toolpath.feature == Feature.SUPPORT).any()
    assert not (result.toolpath.feature == Feature.WAVE_OVERHANG).any()
    assert result.wave_fallback_mm2 < 1.0
