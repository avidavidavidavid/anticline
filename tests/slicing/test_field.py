"""Tests for ``anticline.slicing.field``: the planar layer field."""

from __future__ import annotations

import itertools
import math
from typing import cast

import pytest
from hypothesis import given
from hypothesis import strategies as st

from anticline.slicing.field import TOP_TOLERANCE_MM, Layer, LayerSurface, PlanarField


def test_docstring_example_even_layers() -> None:
    """A 1 mm part with 0.2 mm layers has five layers topping at 0.2 ... 1.0."""
    layers = PlanarField(0.2, 0.2).layers(1.0)
    assert [round(layer.top_z, 3) for layer in layers] == [0.2, 0.4, 0.6, 0.8, 1.0]
    assert [layer.index for layer in layers] == [0, 1, 2, 3, 4]


def test_docstring_example_thinned_layers() -> None:
    """A 0.9 mm part thins the layers above the first evenly to 0.175 mm."""
    layers = PlanarField(0.2, 0.2).layers(0.9)
    assert [round(layer.thickness, 4) for layer in layers] == [0.2, 0.175, 0.175, 0.175, 0.175]


def test_section_z_is_mid_layer() -> None:
    """``section_z`` is the layer's top minus half its thickness."""
    assert Layer(3, 1.0, 0.2).section_z == pytest.approx(0.9, abs=1e-12)


def test_layers_are_planar() -> None:
    """Planar field layers report ``planar=True``."""
    assert all(layer.planar for layer in PlanarField(0.2, 0.3).layers(2.0))


def test_first_layer_height_differs() -> None:
    """The first layer uses ``first_layer_height``; later ones are at most ``layer_height``."""
    layers = PlanarField(0.2, 0.3).layers(2.0)
    assert layers[0].thickness == pytest.approx(0.3, abs=1e-9)
    assert all(layer.thickness <= 0.2 + 1e-6 for layer in layers[1:])


@pytest.mark.parametrize("z_top", [0.0, -1.0, -1e-9])
def test_non_positive_top_gives_no_layers(z_top: float) -> None:
    """``z_top <= 0`` produces no layers."""
    assert PlanarField(0.2, 0.2).layers(z_top) == []


def test_part_thinner_than_first_layer_gives_one_layer() -> None:
    """A part thinner than the first layer gets one layer of the part's height."""
    layers = PlanarField(0.2, 0.3).layers(0.1)
    assert len(layers) == 1
    assert layers[0].top_z == pytest.approx(0.1, abs=1e-9)
    assert layers[0].thickness == pytest.approx(0.1, abs=1e-9)


def test_part_exactly_first_layer_gives_one_layer() -> None:
    """A part exactly one first layer tall gets exactly one layer."""
    layers = PlanarField(0.2, 0.3).layers(0.3)
    assert len(layers) == 1
    assert layers[0].top_z == pytest.approx(0.3, abs=1e-9)


@pytest.mark.parametrize("name", ["layer_height", "first_layer_height"])
@pytest.mark.parametrize("bad", [0.0, -0.2, math.nan, math.inf, -math.inf])
def test_invalid_heights_raise(name: str, bad: float) -> None:
    """Non-positive or non-finite heights raise ``ValueError``."""
    kwargs = {"layer_height": 0.2, "first_layer_height": 0.2, name: bad}
    with pytest.raises(ValueError, match=name):
        PlanarField(**kwargs)


@given(
    layer_height=st.floats(0.05, 1.0),
    first=st.floats(0.05, 1.0),
    z_top=st.floats(0.01, 100.0),
)
def test_layer_invariants(layer_height: float, first: float, z_top: float) -> None:
    """Layers rise strictly, never exceed the height, end at z_top and sum to it."""
    layers = PlanarField(layer_height, first).layers(z_top)
    assert layers
    tops = [layer.top_z for layer in layers]
    assert all(b > a for a, b in itertools.pairwise(tops))
    assert all(layer.thickness <= layer_height + 1e-6 for layer in layers[1:])
    assert layers[-1].top_z == z_top
    assert sum(layer.thickness for layer in layers) == pytest.approx(z_top, abs=1e-8)
    # Within the field's own tolerance: a part a hair taller than the first layer is
    # one layer ending exactly on its top.
    assert layers[0].thickness == pytest.approx(min(first, z_top), abs=TOP_TOLERANCE_MM)
    for layer in layers:
        assert layer.section_z == pytest.approx(layer.top_z - layer.thickness / 2, abs=1e-12)
        assert 0.0 < layer.section_z < layer.top_z
    assert [layer.index for layer in layers] == list(range(len(layers)))


# --- Layer.surface and Layer.planar (S15, ADR-0010 §9) ---------------------------------


def test_layer_surface_defaults_to_none_and_is_planar() -> None:
    """A layer built without a surface is flat: ``surface is None``, ``planar`` True."""
    layer = Layer(0, 0.2, 0.2)
    assert layer.surface is None
    assert layer.planar is True


def test_layer_with_any_surface_is_not_planar() -> None:
    """Whatever object is given as the surface, ``planar`` is False."""
    surface = cast(LayerSurface, object())
    layer = Layer(3, 1.0, 0.2, surface)
    assert layer.surface is surface
    assert layer.planar is False
