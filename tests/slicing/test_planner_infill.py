"""Tests for sparse infill and top/bottom shells in ``slice_plate`` (S19, PLAN S19)."""

from __future__ import annotations

import functools
import itertools
from collections.abc import Mapping
from types import SimpleNamespace
from typing import cast

import numpy as np
import pytest
from numpy.typing import NDArray

from anticline.io.step_mesh import TriMesh
from anticline.machine.config import MachineConfig
from anticline.machine.configfile import builtin_machine_configs
from anticline.model.anchors import toggle_anchor_face
from anticline.model.body import Body, body_from_mesh
from anticline.model.project import Plate
from anticline.settings import BUILTIN_CATALOG
from anticline.sim.collision import check_print
from anticline.slicing import planner
from anticline.slicing.planner import SliceResult, SliceSettings, slice_plate
from anticline.toolpath.ir import Feature, Toolpath

F64 = NDArray[np.float64]
ROOF_FACE = 2
FILL_FEATURES = (
    Feature.SPARSE_INFILL,
    Feature.SOLID_INFILL,
    Feature.TOP_SURFACE,
    Feature.BOTTOM_SURFACE,
)


# --------------------------------------------------------- helpers


def settings_with(**overrides: object) -> SliceSettings:
    """Catalog defaults with some values replaced, as ``SliceSettings``."""
    values: dict[str, object] = {k: BUILTIN_CATALOG[k].default for k in BUILTIN_CATALOG}
    values.update(overrides)
    return SliceSettings.from_values(values)


def sparse_settings(
    density: float = 15.0, pattern: str = "grid", top: int = 5, bottom: int = 3
) -> SliceSettings:
    """Settings with the infill keys under test."""
    return settings_with(
        sparse_infill_density_pct=density,
        sparse_infill_pattern=pattern,
        top_shell_layers=top,
        bottom_shell_layers=bottom,
    )


def box(x0: float, y0: float, sx: float, sy: float, sz: float, name: str) -> Body:
    """A closed box part on the bed with its front-left corner at (x0, y0)."""
    corners = np.array(
        [[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], dtype=np.float64
    ) * np.array([sx, sy, sz])
    vertices = corners + np.array([x0, y0, 0.0])
    # Index = x + 2y + 4z; outward counter-clockwise quads: -Z, +Z, -Y, +Y, -X, +X.
    quads = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))
    tris = [t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))]
    return body_from_mesh(name, name, TriMesh(vertices, np.array(tris, dtype=np.int32)))


def box_plate() -> Plate:
    """A 20 x 20 x 10 mm box."""
    return Plate(bodies=(box(80, 80, 20, 20, 10, "box"),))


def step_plate() -> Plate:
    """A tall box (x 80..100, 10 mm) and a short one (x 99..110, 5 mm) as one part."""
    return Plate(bodies=(box(80, 80, 20, 20, 10, "tall"), box(99, 80, 11, 20, 5, "short")))


def roof_plate(roof: Body) -> Plate:
    """The dev roof with its roof face as the anchor."""
    triangle = int(np.flatnonzero(roof.face_ids == ROOF_FACE)[0])
    return Plate(bodies=(toggle_anchor_face(roof, triangle),))


class Layers:
    """The extruding vertices of a toolpath, grouped by layer label."""

    def __init__(self, path: Toolpath) -> None:
        mask = path.extruding
        self.label = path.layer[1:][mask]
        self.feature = path.feature[1:][mask]
        self.pos = path.pos[1:][mask]
        self.labels = sorted({int(x) for x in self.label.tolist()})

    def rows(self, label: int, *features: Feature) -> F64:
        """Vertices (m, 3) of one layer, optionally only of the given features."""
        keep = self.label == label
        if features:
            keep &= np.isin(self.feature, [int(f) for f in features])
        out: F64 = self.pos[keep]
        return out

    def count(self, label: int, feature: Feature) -> int:
        """Number of vertices of ``feature`` in the layer."""
        return int(np.count_nonzero((self.label == label) & (self.feature == int(feature))))

    def features(self, label: int) -> set[Feature]:
        """The distinct extruding features in the layer."""
        keep = self.label == label
        return {Feature(int(f)) for f in np.unique(self.feature[keep])}


@functools.cache
def _slice_box(density: float, pattern: str, top: int, bottom: int) -> SliceResult:
    return slice_plate(box_plate(), sparse_settings(density, pattern, top, bottom))


@functools.cache
def _slice_step(top: int, bottom: int) -> SliceResult:
    return slice_plate(step_plate(), sparse_settings(15.0, "grid", top, bottom))


@pytest.fixture(scope="module")
def a1_mini() -> MachineConfig:
    return builtin_machine_configs()["bambu_a1_mini"]


# --------------------------------------------------------- 100 % density: all solid


def test_full_density_on_cube_is_all_solid(dev_bodies: tuple[Body, Body]) -> None:
    """At 100 % there is no sparse, top or bottom surface fill and the volume matches."""
    result = slice_plate(Plate(bodies=(dev_bodies[0],)), sparse_settings(100.0))
    features = {int(f) for f in np.unique(result.toolpath.feature)}
    assert int(Feature.SPARSE_INFILL) not in features
    assert int(Feature.TOP_SURFACE) not in features
    assert int(Feature.BOTTOM_SURFACE) not in features
    assert int(Feature.SOLID_INFILL) in features
    ratio = result.toolpath.deposited_volume() / result.part_volume_mm3
    assert ratio == pytest.approx(1.0, abs=0.05)


def test_full_density_on_box_is_all_solid() -> None:
    """The same for the 20 x 20 x 10 box, whatever the pattern and shell counts."""
    result = _slice_box(100.0, "rectilinear", 0, 0)
    features = {int(f) for f in np.unique(result.toolpath.feature)}
    assert features.isdisjoint(
        {int(Feature.SPARSE_INFILL), int(Feature.TOP_SURFACE), int(Feature.BOTTOM_SURFACE)}
    )
    ratio = result.toolpath.deposited_volume() / result.part_volume_mm3
    assert ratio == pytest.approx(1.0, abs=0.05)


def test_default_settings_stay_all_solid() -> None:
    """``SliceSettings()`` keeps 100 % density."""
    assert SliceSettings().sparse_infill_density_pct == 100.0
    result = slice_plate(box_plate(), SliceSettings())
    assert int(Feature.SPARSE_INFILL) not in {int(f) for f in np.unique(result.toolpath.feature)}


# --------------------------------------------------------- 15 % on a box


@pytest.mark.parametrize("pattern", ["grid", "rectilinear"])
def test_bottom_shell_layers_are_solid(pattern: str) -> None:
    """The first ``bottom_shell_layers`` layers are solid: bottom surface, then solid infill."""
    settings = sparse_settings(15.0, pattern)
    layers = Layers(_slice_box(15.0, pattern, 5, 3).toolpath)
    assert settings.bottom_shell_layers == 3
    first = layers.labels[0]
    assert layers.count(first, Feature.BOTTOM_SURFACE) > 0
    assert layers.count(first, Feature.SPARSE_INFILL) == 0
    assert layers.count(first, Feature.SOLID_INFILL) == 0
    for label in layers.labels[1:3]:
        assert layers.count(label, Feature.SOLID_INFILL) > 0
        assert layers.count(label, Feature.SPARSE_INFILL) == 0
        assert layers.count(label, Feature.BOTTOM_SURFACE) == 0
        assert layers.count(label, Feature.TOP_SURFACE) == 0


@pytest.mark.parametrize("pattern", ["grid", "rectilinear"])
def test_top_shell_layers_are_solid(pattern: str) -> None:
    """The last ``top_shell_layers`` layers have no sparse fill; the top layer is TOP_SURFACE."""
    layers = Layers(_slice_box(15.0, pattern, 5, 3).toolpath)
    last = layers.labels[-1]
    assert layers.count(last, Feature.TOP_SURFACE) > 0
    assert layers.count(last, Feature.SOLID_INFILL) == 0
    for label in layers.labels[-5:]:
        assert layers.count(label, Feature.SPARSE_INFILL) == 0
        # The first shell layer over sparse infill prints as an internal bridge (ADR-0012).
        solid = sum(
            layers.count(label, f)
            for f in (Feature.SOLID_INFILL, Feature.TOP_SURFACE, Feature.BRIDGE)
        )
        assert solid > 0
    for label in layers.labels[-5:-1]:
        assert layers.count(label, Feature.TOP_SURFACE) == 0


@pytest.mark.parametrize("pattern", ["grid", "rectilinear"])
def test_middle_layers_are_sparse_inside_walls(pattern: str) -> None:
    """Between the shells the fill is sparse only; the rest is walls."""
    layers = Layers(_slice_box(15.0, pattern, 5, 3).toolpath)
    for label in layers.labels[3:-5]:
        assert layers.count(label, Feature.SPARSE_INFILL) > 0
        assert layers.features(label) <= {
            Feature.OUTER_WALL,
            Feature.INNER_WALL,
            Feature.SPARSE_INFILL,
        }


@pytest.mark.parametrize("pattern", ["grid", "rectilinear"])
def test_sparse_box_deposits_less_than_part(pattern: str) -> None:
    """Sparse infill saves material, but the walls and shells still print."""
    result = _slice_box(15.0, pattern, 5, 3)
    ratio = result.toolpath.deposited_volume() / result.part_volume_mm3
    assert 0.2 < ratio < 1.0


def test_sparse_lines_stay_inside_the_box() -> None:
    """Sparse infill sits strictly inside the 20 x 20 outline."""
    layers = Layers(_slice_box(15.0, "grid", 5, 3).toolpath)
    rows = np.concatenate([layers.rows(k, Feature.SPARSE_INFILL) for k in layers.labels])
    assert rows[:, 0].min() > 80.0
    assert rows[:, 0].max() < 100.0
    assert rows[:, 1].min() > 80.0
    assert rows[:, 1].max() < 100.0


def test_rectilinear_sparse_turns_each_layer() -> None:
    """Rectilinear sparse lines in neighbouring layers run in different directions."""
    layers = Layers(_slice_box(15.0, "rectilinear", 5, 3).toolpath)
    mid = layers.labels[3:-5]
    a = layers.rows(mid[0], Feature.SPARSE_INFILL)
    b = layers.rows(mid[1], Feature.SPARSE_INFILL)

    def mean_direction(rows: F64) -> F64:
        delta = np.abs(np.diff(rows[:, :2], axis=0))
        unit = delta / np.maximum(np.linalg.norm(delta, axis=1, keepdims=True), 1e-12)
        out: F64 = unit[np.linalg.norm(delta, axis=1) > 1.0].mean(axis=0)
        return out

    assert float(np.dot(mean_direction(a), mean_direction(b))) < 0.9


def test_sparse_is_printed_before_the_top_surface() -> None:
    """Within a layer sparse infill goes down before the top surface."""
    layers = Layers(_slice_box(15.0, "grid", 5, 3).toolpath)
    # The layer under the top surface layers has sparse (or none); the check here is the
    # step part below, which has both in one layer.
    path = _slice_step(5, 3).toolpath
    mask = path.extruding
    labels = path.layer[1:][mask]
    features = path.feature[1:][mask]
    both = [
        k
        for k in sorted({int(x) for x in labels.tolist()})
        if {int(Feature.SPARSE_INFILL), int(Feature.TOP_SURFACE)}
        <= {int(f) for f in features[labels == k]}
    ]
    assert layers.labels
    assert both
    for k in both:
        f = features[labels == k]
        last_sparse = np.flatnonzero(f == int(Feature.SPARSE_INFILL)).max()
        first_top = np.flatnonzero(f == int(Feature.TOP_SURFACE)).min()
        assert last_sparse < first_top


# --------------------------------------------------------- a step


def test_step_top_surface_is_at_the_short_boxs_height() -> None:
    """The short box's top gets TOP_SURFACE at z = 5, and the tall box's at z = 10."""
    layers = Layers(_slice_step(5, 3).toolpath)
    top_z = {
        round(float(z), 3) for k in layers.labels for z in layers.rows(k, Feature.TOP_SURFACE)[:, 2]
    }
    assert top_z == {5.0, 10.0}
    short_top = np.concatenate([layers.rows(k, Feature.TOP_SURFACE) for k in layers.labels])
    short_top = short_top[np.isclose(short_top[:, 2], 5.0)]
    assert short_top[:, 0].min() > 100.0 - 1e-3  # only the part not under the tall box


def test_step_solid_under_the_short_top_for_top_shell_layers() -> None:
    """Under the short box's top, the top shell layers are solid; below them sparse."""
    layers = Layers(_slice_step(5, 3).toolpath)
    in_short = {}
    for k in layers.labels:
        solid = layers.rows(k, Feature.SOLID_INFILL, Feature.TOP_SURFACE, Feature.BRIDGE)
        in_short[k] = solid[solid[:, 0] > 100.5] if len(solid) else solid
    z_of = {k: float(layers.rows(k)[0, 2]) for k in layers.labels}
    solid_layers = [k for k in layers.labels if 4.1 < z_of[k] <= 5.0 + 1e-6]
    assert len(solid_layers) == 5
    for k in solid_layers:
        assert len(in_short[k]) > 0
        solid = layers.rows(k, Feature.SOLID_INFILL, Feature.TOP_SURFACE, Feature.BRIDGE)
        assert solid[:, 0].min() > 100.0 - 1e-3
    # Layers below the shell, above the bottom shell: no solid at all.
    for k in layers.labels:
        if 0.7 < z_of[k] <= 4.0 + 1e-6:
            solid_rows = layers.rows(k, Feature.SOLID_INFILL, Feature.TOP_SURFACE, Feature.BRIDGE)
            assert len(solid_rows) == 0
    # The tall box above keeps sparse infill over its own interior.
    assert any(layers.count(k, Feature.SPARSE_INFILL) > 0 for k in solid_layers)


# --------------------------------------------------------- zero shell layers


def test_zero_shell_layers_are_sparse_except_first_and_last() -> None:
    """With no shells, only the first layer (bottom) and last (top) are solid."""
    layers = Layers(_slice_box(15.0, "grid", 0, 0).toolpath)
    first, last = layers.labels[0], layers.labels[-1]
    assert layers.count(first, Feature.BOTTOM_SURFACE) > 0
    assert layers.count(last, Feature.TOP_SURFACE) > 0
    for k in layers.labels[1:-1]:
        assert layers.count(k, Feature.SPARSE_INFILL) > 0
        assert layers.features(k) <= {
            Feature.OUTER_WALL,
            Feature.INNER_WALL,
            Feature.SPARSE_INFILL,
        }


def test_zero_shell_layers_no_sparse_on_the_uncovered_layers() -> None:
    """Where the next layer doesn't cover, the area is surface, not sparse."""
    layers = Layers(_slice_box(15.0, "grid", 0, 0).toolpath)
    assert layers.count(layers.labels[-1], Feature.SPARSE_INFILL) == 0
    assert layers.count(layers.labels[0], Feature.SPARSE_INFILL) == 0


def test_zero_shell_step_has_top_surface_only_where_uncovered() -> None:
    """On the step with no shells, the short box's top layer is surface only beside the tall box."""
    layers = Layers(_slice_step(0, 0).toolpath)
    z_of = {k: float(layers.rows(k)[0, 2]) for k in layers.labels}
    k5 = next(k for k in layers.labels if abs(z_of[k] - 5.0) < 1e-6)
    top = layers.rows(k5, Feature.TOP_SURFACE)
    assert len(top) > 0
    assert top[:, 0].min() > 100.0 - 1e-3
    sparse = layers.rows(k5, Feature.SPARSE_INFILL)
    assert len(sparse) > 0
    assert sparse[:, 0].max() < 100.5
    # Layers 4.8 and below carry no surface fill.
    below = next(k for k in layers.labels if abs(z_of[k] - 4.8) < 1e-6)
    assert Feature.TOP_SURFACE not in layers.features(below)


# --------------------------------------------------------- shells follow curved layers


@pytest.fixture(scope="module")
def roof_result(dev_bodies: tuple[Body, Body]) -> SliceResult:
    """The anchored roof at 15 % grid."""
    return slice_plate(roof_plate(dev_bodies[1]), sparse_settings(15.0, "grid"))


@pytest.mark.slow
def test_roof_shells_follow_the_curved_layers(roof_result: SliceResult) -> None:
    """Under the roof face the top layers are solid, on curved (varying z) layers."""
    layers = Layers(roof_result.toolpath)
    last = layers.labels[-1]
    assert layers.count(last, Feature.TOP_SURFACE) > 0
    for label in layers.labels[-5:]:
        assert layers.count(label, Feature.SPARSE_INFILL) == 0
        # The first shell layer over sparse infill is an internal bridge (ADR-0012).
        solid = layers.rows(label, Feature.SOLID_INFILL, Feature.TOP_SURFACE, Feature.BRIDGE)
        assert len(solid) > 0
        assert float(np.ptp(solid[:, 2])) > 0.1  # a curved layer: z varies along it
    # Further down there is still sparse infill.
    assert any(layers.count(k, Feature.SPARSE_INFILL) > 0 for k in layers.labels[3:-5])


@pytest.mark.slow
def test_roof_has_bottom_shell_and_less_volume(roof_result: SliceResult) -> None:
    """The roof's first layer is bottom surface; sparse infill saves material."""
    layers = Layers(roof_result.toolpath)
    assert layers.count(layers.labels[0], Feature.BOTTOM_SURFACE) > 0
    ratio = roof_result.toolpath.deposited_volume() / roof_result.part_volume_mm3
    assert ratio < 1.0


# --------------------------------------------------------- the export gate


@pytest.mark.slow
@pytest.mark.parametrize("pattern", ["grid", "rectilinear"])
def test_cube_and_roof_pass_the_export_gate(
    pattern: str, dev_bodies: tuple[Body, Body], a1_mini: MachineConfig
) -> None:
    """``check_print`` is ok for the cube and the anchored roof at 15 %."""
    settings = sparse_settings(15.0, pattern)
    cube = slice_plate(Plate(bodies=(dev_bodies[0],)), settings)
    report = check_print(cube.toolpath, a1_mini)
    assert report.ok, report.violations[:3]
    roof = slice_plate(roof_plate(dev_bodies[1]), settings)
    report = check_print(roof.toolpath, a1_mini)
    assert report.ok, report.violations[:3]


# --------------------------------------------------------- SliceSettings.from_values


def test_from_values_reads_the_new_keys() -> None:
    """The six infill and shell keys are read from the values."""
    s = settings_with(
        sparse_infill_density_pct=22.0,
        sparse_infill_pattern="rectilinear",
        top_shell_layers=4,
        bottom_shell_layers=2,
        sparse_infill_speed_mm_s=123.0,
        top_surface_speed_mm_s=77.0,
    )
    assert s.sparse_infill_density_pct == 22.0
    assert s.sparse_infill_pattern == "rectilinear"
    assert s.top_shell_layers == 4
    assert s.bottom_shell_layers == 2
    assert s.sparse_infill_speed_mm_s == 123.0
    assert s.top_surface_speed_mm_s == 77.0


def test_from_values_catalog_defaults_for_the_new_keys() -> None:
    """The catalog defaults are 15 % cubic, 5 top and 3 bottom layers."""
    s = settings_with()
    assert s.sparse_infill_density_pct == 15.0
    assert s.sparse_infill_pattern == "cubic"
    assert (s.top_shell_layers, s.bottom_shell_layers) == (5, 3)


def test_from_values_bad_pattern_raises() -> None:
    """An unknown pattern is a ``TypeError``."""
    values: Mapping[str, object] = {
        **{k: BUILTIN_CATALOG[k].default for k in BUILTIN_CATALOG},
        "sparse_infill_pattern": "honeycomb",
    }
    with pytest.raises(TypeError):
        SliceSettings.from_values(values)


# --------------------------------------------------------- gyroid


def test_gyroid_box_sparse_rows_stay_inside() -> None:
    layers = Layers(_slice_box(15.0, "gyroid", 5, 3).toolpath)
    rows = np.concatenate([layers.rows(k, Feature.SPARSE_INFILL) for k in layers.labels])
    assert len(rows) > 0
    assert rows[:, 0].min() > 80.0
    assert rows[:, 0].max() < 100.0
    assert rows[:, 1].min() > 80.0
    assert rows[:, 1].max() < 100.0


def test_gyroid_volume_close_to_grid() -> None:
    gyroid = _slice_box(15.0, "gyroid", 5, 3).toolpath.deposited_volume()
    grid = _slice_box(15.0, "grid", 5, 3).toolpath.deposited_volume()
    assert gyroid == pytest.approx(grid, rel=0.15)


@pytest.mark.slow
def test_gyroid_box_passes_the_export_gate(a1_mini: MachineConfig) -> None:
    report = check_print(_slice_box(15.0, "gyroid", 5, 3).toolpath, a1_mini)
    assert report.ok, report.violations[:3]


@pytest.mark.slow
def test_gyroid_on_roof_follows_curved_layers(dev_bodies: tuple[Body, Body]) -> None:
    """Sparse rows of a curved layer are not all at one z (they sit on the layer surface)."""
    result = slice_plate(roof_plate(dev_bodies[1]), sparse_settings(15.0, "gyroid"))
    layers = Layers(result.toolpath)
    spans = [
        float(np.ptp(rows[:, 2]))
        for k in layers.labels
        if len(rows := layers.rows(k, Feature.SPARSE_INFILL)) > 0
    ]
    assert spans
    assert max(spans) > 0.1


# --------------------------------------------------------- cubic


def test_cubic_box_sparse_rows_stay_inside() -> None:
    layers = Layers(_slice_box(15.0, "cubic", 5, 3).toolpath)
    rows = np.concatenate([layers.rows(k, Feature.SPARSE_INFILL) for k in layers.labels])
    assert len(rows) > 0
    assert rows[:, 0].min() > 80.0
    assert rows[:, 0].max() < 100.0
    assert rows[:, 1].min() > 80.0
    assert rows[:, 1].max() < 100.0


def test_cubic_volume_close_to_grid() -> None:
    cubic = _slice_box(15.0, "cubic", 5, 3).toolpath.deposited_volume()
    grid = _slice_box(15.0, "grid", 5, 3).toolpath.deposited_volume()
    assert cubic == pytest.approx(grid, rel=0.10)


def test_cubic_sparse_lines_on_successive_layers_are_not_in_the_same_place() -> None:
    layers = Layers(_slice_box(15.0, "cubic", 5, 3).toolpath)
    infill = [k for k in layers.labels if len(layers.rows(k, Feature.SPARSE_INFILL)) > 0]
    assert len(infill) >= 4
    for a, b in itertools.pairwise(infill):
        first = {tuple(p) for p in np.round(layers.rows(a, Feature.SPARSE_INFILL)[:, :2], 2)}
        second = {tuple(p) for p in np.round(layers.rows(b, Feature.SPARSE_INFILL)[:, :2], 2)}
        assert len(first & second) < 0.2 * min(len(first), len(second))


@pytest.mark.slow
def test_cubic_box_passes_the_export_gate(a1_mini: MachineConfig) -> None:
    report = check_print(_slice_box(15.0, "cubic", 5, 3).toolpath, a1_mini)
    assert report.ok, report.violations[:3]


@pytest.mark.slow
def test_cubic_on_roof_follows_curved_layers(dev_bodies: tuple[Body, Body]) -> None:
    """Sparse rows of a curved layer are not all at one z (they sit on the layer surface)."""
    result = slice_plate(roof_plate(dev_bodies[1]), sparse_settings(15.0, "cubic"))
    layers = Layers(result.toolpath)
    spans = [
        float(np.ptp(rows[:, 2]))
        for k in layers.labels
        if len(rows := layers.rows(k, Feature.SPARSE_INFILL)) > 0
    ]
    assert spans
    assert max(spans) > 0.1


# --------------------------------------------------------- ADR-0012: curved line direction

SOLID_FEATURES = (
    Feature.SOLID_INFILL,
    Feature.TOP_SURFACE,
    Feature.BOTTOM_SURFACE,
    Feature.BRIDGE,
)


def _x_share(rows_a: F64, rows_b: F64) -> float:
    """Share of a layer's solid-line length that runs along X (1 = all X, 0 = all Y)."""
    d = np.abs(rows_b - rows_a)[:, :2]
    total = float(d.sum())
    return float(d[:, 0].sum()) / total


def _curved_solid_directions(direction: str, dev_roof: Body) -> dict[int, float]:
    """For each curved layer with solid lines, the share of its line length along X."""
    settings = settings_with(
        sparse_infill_density_pct=15.0,
        sparse_infill_pattern="grid",
        skin_direction=direction,
    )
    path = slice_plate(roof_plate(dev_roof), settings).toolpath
    start, end = path.pos[:-1], path.pos[1:]
    ends = path.extruding & np.isin(path.feature[1:], [int(f) for f in SOLID_FEATURES])
    label = path.layer[1:]
    out: dict[int, float] = {}
    for k in sorted({int(x) for x in label[ends].tolist()}):
        keep = ends & (label == k)
        if float(np.ptp(path.pos[1:][keep][:, 2])) > 0.05:  # a curved layer
            out[k] = _x_share(start[keep], end[keep])
    return out


@pytest.fixture(scope="module")
def roof_directions(dev_bodies: tuple[Body, Body]) -> dict[str, dict[int, float]]:
    """The X share of the curved solid lines, per skin direction."""
    return {
        d: _curved_solid_directions(d, dev_bodies[1]) for d in ("alternate", "contour", "gradient")
    }


@pytest.mark.slow
def test_alternate_runs_along_the_contours_on_even_curved_layers_and_across_on_odd(
    roof_directions: dict[str, dict[int, float]],
) -> None:
    shares = roof_directions["alternate"]
    assert len(shares) >= 3
    assert any(k % 2 == 0 for k in shares)
    assert any(k % 2 == 1 for k in shares)
    for k, share in shares.items():
        if k % 2 == 0:
            assert share > 0.95, (k, share)  # along the contours: parallel to X for the roof
        else:
            assert share < 0.05, (k, share)  # across them: parallel to Y


@pytest.mark.slow
def test_contour_keeps_x_on_every_curved_layer(
    roof_directions: dict[str, dict[int, float]],
) -> None:
    shares = roof_directions["contour"]
    assert len(shares) >= 3
    assert all(s > 0.95 for s in shares.values())


@pytest.mark.slow
def test_gradient_keeps_y_on_every_curved_layer(
    roof_directions: dict[str, dict[int, float]],
) -> None:
    shares = roof_directions["gradient"]
    assert len(shares) >= 3
    assert all(s < 0.05 for s in shares.values())


def test_skin_direction_unknown_value_raises() -> None:
    values: Mapping[str, object] = {
        **{k: BUILTIN_CATALOG[k].default for k in BUILTIN_CATALOG},
        "skin_direction": "sideways",
    }
    with pytest.raises(TypeError):
        SliceSettings.from_values(values)


# --------------------------------------------------------- ADR-0012: internal bridges


def _bridge_labels(layers: Layers) -> list[int]:
    return [k for k in layers.labels if layers.count(k, Feature.BRIDGE) > 0]


def test_first_solid_layer_over_sparse_infill_is_a_bridge() -> None:
    """The layer under the five top shell layers' first one is BRIDGE, and only that one."""
    path = _slice_box(15.0, "grid", 5, 3).toolpath
    layers = Layers(path)
    first_solid = layers.labels[-5]
    assert _bridge_labels(layers) == [first_solid]
    # Not sparse: the bridge layer holds solid lines (plus walls) only.
    assert layers.count(first_solid, Feature.SPARSE_INFILL) == 0


def test_the_bridge_runs_at_the_internal_bridge_speed() -> None:
    path = _slice_box(15.0, "grid", 5, 3).toolpath
    settings = sparse_settings(15.0, "grid", 5, 3)
    assert settings.internal_bridge_speed_mm_s == 50.0
    bridge = path.extruding & (path.feature[1:] == int(Feature.BRIDGE))
    assert bridge.any()
    np.testing.assert_allclose(path.feed[1:][bridge], 50.0, atol=1e-3)


def test_the_bridge_speed_follows_the_setting() -> None:
    settings = settings_with(
        sparse_infill_density_pct=15.0,
        sparse_infill_pattern="grid",
        internal_bridge_speed_mm_s=33.0,
    )
    path = slice_plate(box_plate(), settings).toolpath
    bridge = path.extruding & (path.feature[1:] == int(Feature.BRIDGE))
    assert bridge.any()
    np.testing.assert_allclose(path.feed[1:][bridge], 33.0, atol=1e-3)


def test_no_bridge_layers_above_the_first_solid_one() -> None:
    layers = Layers(_slice_box(15.0, "grid", 5, 3).toolpath)
    for k in layers.labels[-4:]:
        assert layers.count(k, Feature.BRIDGE) == 0


def test_the_bridge_covers_the_interior_of_the_layer() -> None:
    """The whole inside of the walls sits over sparse infill, so the bridge spans it."""
    layers = Layers(_slice_box(15.0, "grid", 5, 3).toolpath)
    rows = layers.rows(layers.labels[-5], Feature.BRIDGE)
    assert rows[:, 0].min() < 84.0
    assert rows[:, 0].max() > 96.0
    assert rows[:, 1].min() < 84.0
    assert rows[:, 1].max() > 96.0


def test_no_bridge_at_full_density() -> None:
    features = {int(f) for f in np.unique(_slice_box(100.0, "rectilinear", 5, 3).toolpath.feature)}
    assert int(Feature.BRIDGE) not in features


def test_no_bridge_in_a_part_with_no_sparse_layers() -> None:
    """With zero shell layers only the top surface is solid; it is not over solid-free sparse."""
    path = _slice_box(15.0, "grid", 0, 0).toolpath
    layers = Layers(path)
    # Nothing below the first layer is sparse, so the second layer is no bridge.
    assert layers.count(layers.labels[1], Feature.BRIDGE) == 0


def test_the_step_bridges_only_where_solid_sits_over_sparse() -> None:
    """Under the short box's top, the first shell layer is a bridge; above the bottom shell not."""
    layers = Layers(_slice_step(5, 3).toolpath)
    bridged = _bridge_labels(layers)
    assert bridged
    for k in bridged:
        rows = layers.rows(k, Feature.BRIDGE)
        assert len(rows) > 0
    first_layers = layers.labels[:4]
    assert not set(bridged) & set(first_layers)


# --------------------------------------------------------- ADR-0012: top shell thickness


def _solid_top_layers(path: Toolpath) -> int:
    """How many layers at the top carry solid fill and no sparse infill."""
    layers = Layers(path)
    count = 0
    for k in reversed(layers.labels):
        solid = sum(layers.count(k, f) for f in SOLID_FEATURES)
        if layers.count(k, Feature.SPARSE_INFILL) > 0 or solid == 0:
            break
        count += 1
    return count


def _thick(layer_h: float, top: int, thickness: float) -> Toolpath:
    settings = settings_with(
        sparse_infill_density_pct=15.0,
        sparse_infill_pattern="grid",
        layer_height_mm=layer_h,
        top_shell_layers=top,
        bottom_shell_layers=3,
        top_shell_thickness_mm=thickness,
    )
    return slice_plate(box_plate(), settings).toolpath


def test_five_layers_of_point_two_make_one_mm_so_no_extra() -> None:
    assert _solid_top_layers(_thick(0.2, 5, 1.0)) == 5


def _tall_box(name: str, x0: float, height: float) -> Body:
    """A 10 x 10 mm box on the bed, ``height`` mm high, from x = ``x0``."""
    return box(x0, 80, 10, 10, height, name)


def _round_shell_settings() -> SliceSettings:
    return settings_with(
        sparse_infill_density_pct=15.0,
        sparse_infill_pattern="grid",
        layer_height_mm=0.2,
        top_shell_layers=5,
        bottom_shell_layers=3,
        top_shell_thickness_mm=1.0,
    )


def _solid_top_layers_in(path: Toolpath, x_low: float, x_high: float) -> int:
    """``_solid_top_layers`` for what is printed with its first point between two x values."""
    layers = Layers(path)
    inside = (layers.pos[:, 0] >= x_low) & (layers.pos[:, 0] <= x_high)
    labels = sorted({int(v) for v in layers.label[inside].tolist()})
    count = 0
    for k in reversed(labels):
        here = inside & (layers.label == k)
        solid = np.isin(layers.feature[here], [int(f) for f in SOLID_FEATURES]).sum()
        sparse = (layers.feature[here] == int(Feature.SPARSE_INFILL)).sum()
        if sparse > 0 or solid == 0:
            break
        count += 1
    return count


def _volume_in(path: Toolpath, x_low: float, x_high: float) -> float:
    """Plastic of the moves ending between two x values, mm3."""
    inside = (path.pos[1:, 0] >= x_low) & (path.pos[1:, 0] <= x_high)
    return float(path.segment_volumes()[inside].sum())


def test_a_body_that_is_a_hair_under_its_height_still_gets_five_top_layers() -> None:
    """34.6 mm is 34.599998 in single precision: five layers add up to 0.99999996 mm, which
    is thick enough for a 1 mm shell, so no sixth solid layer is added."""
    path = slice_plate(Plate(bodies=(_tall_box("tall", 80, 34.6),)), _round_shell_settings())
    assert _solid_top_layers(path.toolpath) == 5


def test_without_the_forgiveness_that_body_would_get_a_sixth_layer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Shows the test above checks the fix: with it switched off the bug is back."""
    monkeypatch.setattr(planner, "SHELL_ROUNDING_MM", 1e-9)
    path = slice_plate(Plate(bodies=(_tall_box("tall", 80, 34.6),)), _round_shell_settings())
    assert _solid_top_layers(path.toolpath) == 6


def test_a_body_gets_the_same_shell_alone_and_beside_a_taller_one() -> None:
    config = _round_shell_settings()
    alone = slice_plate(Plate(bodies=(_tall_box("a", 80, 34.6),)), config).toolpath
    beside = slice_plate(
        Plate(bodies=(_tall_box("a", 80, 34.6), _tall_box("b", 120, 36.0))), config
    ).toolpath
    assert _solid_top_layers_in(alone, 79.0, 91.0) == 5
    assert _solid_top_layers_in(beside, 79.0, 91.0) == 5
    assert _solid_top_layers_in(beside, 119.0, 131.0) == 5  # the exact one, as before
    assert _volume_in(beside, 79.0, 91.0) == pytest.approx(_volume_in(alone, 79.0, 91.0), rel=1e-3)


def test_a_shell_that_is_really_too_thin_still_gets_another_layer() -> None:
    """Five layers of 0.19 mm are 0.95 mm, 0.05 short of 1 mm: a sixth is added."""
    assert _solid_top_layers(_thick(0.19, 5, 1.0)) == 6


def _jobs(thickness: float, count: int) -> list[planner._Job]:
    layer = SimpleNamespace(thickness=thickness)
    return cast("list[planner._Job]", [SimpleNamespace(layer=layer) for _ in range(count)])


@pytest.mark.parametrize(
    ("short_by_mm", "expected"),
    [
        (0.0, 5),
        (planner.SHELL_ROUNDING_MM * 0.9, 5),
        (planner.SHELL_ROUNDING_MM * 1.1, 6),
        (0.05, 6),
    ],
)
def test_a_shortfall_under_the_rounding_is_forgiven_and_over_it_is_not(
    short_by_mm: float, expected: int
) -> None:
    config = _round_shell_settings()
    members = _jobs((1.0 - short_by_mm) / 5.0, 12)
    assert planner._top_shell_count(members, 0, config) == expected


def test_the_rounding_that_is_forgiven_is_small() -> None:
    assert 0.0 < planner.SHELL_ROUNDING_MM <= 0.01


def test_the_count_stops_at_the_last_layer_of_the_series() -> None:
    config = _round_shell_settings()
    members = _jobs(0.01, 8)  # far too thin, and not enough layers above
    assert planner._top_shell_count(members, 0, config) == len(members)


def test_thickness_adds_layers_when_the_count_is_too_thin() -> None:
    assert _solid_top_layers(_thick(0.2, 3, 1.0)) == 5


def test_a_thin_layer_height_gives_ten_solid_top_layers() -> None:
    assert _solid_top_layers(_thick(0.1, 5, 1.0)) == 10


def test_zero_thickness_keeps_the_layer_count() -> None:
    assert _solid_top_layers(_thick(0.1, 5, 0.0)) == 5
    assert _solid_top_layers(_thick(0.2, 5, 0.0)) == 5


def test_a_thickness_below_the_count_changes_nothing() -> None:
    assert _solid_top_layers(_thick(0.2, 5, 0.3)) == 5


def test_zero_shell_layers_stay_zero_whatever_the_thickness() -> None:
    """Only the top surface itself is solid; the layer under it still has sparse infill."""
    path = _thick(0.2, 0, 1.0)
    layers = Layers(path)
    assert layers.count(layers.labels[-1], Feature.TOP_SURFACE) > 0
    assert layers.count(layers.labels[-2], Feature.SPARSE_INFILL) > 0
    assert _solid_top_layers(path) == 1


# --------------------------------------------------------- ADR-0012: settings


def test_from_values_reads_the_adr_0012_keys() -> None:
    s = settings_with(
        skin_direction="gradient", internal_bridge_speed_mm_s=40.0, top_shell_thickness_mm=2.5
    )
    assert s.skin_direction == "gradient"
    assert s.internal_bridge_speed_mm_s == 40.0
    assert s.top_shell_thickness_mm == 2.5


def test_catalog_defaults_for_the_adr_0012_keys() -> None:
    s = settings_with()
    assert s.skin_direction == "alternate"
    assert s.internal_bridge_speed_mm_s == 50.0
    assert s.top_shell_thickness_mm == 1.0
    assert BUILTIN_CATALOG["skin_direction"].choices == ("alternate", "contour", "gradient")


def test_plain_slice_settings_keep_the_old_behaviour() -> None:
    plain = SliceSettings()
    assert plain.skin_direction == "contour"
    assert plain.top_shell_thickness_mm == 0.0
