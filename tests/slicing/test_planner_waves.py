"""Engine tests for wave overhangs (ADR-0014): the 5 mm strip and the fallback."""

from __future__ import annotations

import numpy as np
import pytest

from anticline.io.importer import import_file
from anticline.model.body import Body, body_from_mesh
from anticline.model.placement import centre_at, drop_to_plate, set_scale
from anticline.model.project import Plate
from anticline.slicing.field import Layer
from anticline.slicing.geometry import Region, Solid
from anticline.slicing.planner import (
    SliceResult,
    SliceSettings,
    _Job,
    _plan_waves,
    slice_plate,
)
from anticline.testprints import MODELS_DIR, PLATE_CENTRE, PLATE_TYPE, WAVE_STRIP_FILE
from anticline.toolpath.ir import Feature


@pytest.fixture(scope="module")
def strip_body() -> Body:
    """The 5 mm wave-overhang strip, centred on the bed."""
    imported = import_file(MODELS_DIR / WAVE_STRIP_FILE).bodies[0]
    body = body_from_mesh("wave", "wave overhang test", imported.mesh, face_ids=imported.face_ids)
    return drop_to_plate(centre_at(body, *PLATE_CENTRE))


@pytest.fixture(scope="module")
def strip_slice(strip_body: Body) -> SliceResult:
    """The strip sliced with the default bridge method (wave overhangs)."""
    return slice_plate(Plate(bodies=(strip_body,), plate_type=PLATE_TYPE), SliceSettings())


@pytest.fixture(scope="module")
def strip_regular(strip_body: Body) -> SliceResult:
    """The same strip with ordinary bridging."""
    return slice_plate(
        Plate(bodies=(strip_body,), plate_type=PLATE_TYPE),
        SliceSettings(bridge_method="regular"),
    )


@pytest.mark.slow
def test_waves_print_at_the_reserved_layer(strip_slice: SliceResult) -> None:
    """Wave rows exist, only at the band's layer, with the paper's fixed bead."""
    path = strip_slice.toolpath
    wave = path.feature == Feature.WAVE_OVERHANG
    assert wave.any()
    assert np.unique(np.round(path.pos[wave, 2], 3)).tolist() == [5.4]
    assert np.unique(path.width[wave]) == pytest.approx([0.46])
    assert np.unique(path.height[wave]) == pytest.approx([0.40])
    assert np.unique(path.feed[wave]) == pytest.approx([2.0])


@pytest.mark.slow
def test_waves_start_on_the_supported_edge_and_cross_the_span(strip_slice: SliceResult) -> None:
    wave = strip_slice.toolpath.feature == Feature.WAVE_OVERHANG
    ys = strip_slice.toolpath.pos[wave, 1]
    assert ys.min() == pytest.approx(92.5, abs=0.1)
    assert ys.max() > 96.0


@pytest.mark.slow
def test_waves_print_before_the_band_layers_walls(strip_slice: SliceResult) -> None:
    """The support rings go down before the overhang's own perimeter (ADR-0014)."""
    path = strip_slice.toolpath
    wave = np.flatnonzero(path.feature == Feature.WAVE_OVERHANG)
    label = np.unique(path.layer[wave])[0]
    rows = np.flatnonzero(path.layer == label)
    wall = rows[np.isin(path.feature[rows], (Feature.OUTER_WALL, Feature.INNER_WALL))]
    assert wave.size
    assert wall.size
    assert wave[0] < wall[0]


@pytest.mark.slow
def test_reserved_layers_print_nothing_in_the_overhang(strip_slice: SliceResult) -> None:
    """The first layer over air reserves walls and fill; the band layer then fills it."""
    path = strip_slice.toolpath
    below_band = (path.layer == 25.0) & (path.feature != Feature.TRAVEL)
    assert below_band.any()
    assert not (path.pos[below_band, 1] > 93.0).any()
    band = (path.layer == 26.0) & (path.feature != Feature.TRAVEL)
    assert (path.pos[band, 1] > 93.0).any()


@pytest.mark.slow
def test_the_five_millimetre_span_is_fully_covered(strip_slice: SliceResult) -> None:
    """At exactly 5 mm the outermost bead covers the last sliver, so no fallback."""
    assert strip_slice.wave_fallback_mm2 == 0.0


@pytest.mark.slow
def test_regular_bridging_has_no_wave_rows(strip_regular: SliceResult) -> None:
    assert not (strip_regular.toolpath.feature == Feature.WAVE_OVERHANG).any()


def test_band_reserves_layers_and_sets_the_floor(dev_bodies: tuple[Body, Body]) -> None:
    """The band lands two layers up, the layers between are reserved, then floors."""

    def strip(x1: float) -> Region:
        return Region.from_polygons([np.array([[0.0, 0.0], [x1, 0.0], [x1, 10.0], [0.0, 10.0]])])

    outlines = [strip(10.0), strip(10.0)] + [strip(12.0)] * 6
    solid = Solid.from_bodies([dev_bodies[0]])
    members = [
        _Job(
            solid,
            Layer(index=i, top_z=0.2 * (i + 1), thickness=0.2),
            outline=outlines[i],
        )
        for i in range(len(outlines))
    ]
    _plan_waves(members, SliceSettings())
    assert not members[1].wave_lines
    assert members[3].wave_lines  # support top 0.4 + bead 0.4 = 0.8 -> layer 3
    assert members[2].wave_reserved is not None
    assert members[3].wave_reserved is not None
    assert members[4].wave_floor is not None
    assert members[5].wave_floor is not None
    assert members[6].wave_floor is None


@pytest.mark.slow
def test_a_wide_overhang_is_flagged_for_the_fallback(strip_body: Body) -> None:
    """A 10 mm overhang exceeds the 5 mm span, so the engine reports fallback area."""
    wide = set_scale(strip_body, (2.0, 2.0, 1.0))  # the arm's span doubles
    result = slice_plate(Plate(bodies=(wide,), plate_type=PLATE_TYPE), SliceSettings())
    assert result.wave_fallback_mm2 > 1.0
    assert (result.toolpath.feature == Feature.WAVE_OVERHANG).any()
