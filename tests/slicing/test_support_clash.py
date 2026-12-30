"""Tests for ``anticline.slicing.support_clash``: supports printed into the part beside them."""

from __future__ import annotations

import numpy as np
import pytest
from numpy.typing import NDArray

from anticline.slicing.geometry import Region, Solid
from anticline.slicing.support_clash import CLASH_MM, SupportedParts, first_clash

F64 = NDArray[np.float64]


def rect(x0: float, y0: float, x1: float, y1: float) -> Region:
    corners = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], dtype=np.float64)
    return Region.from_polygons([corners])


def block(x0: float, y0: float, x1: float, y1: float, z0: float, z1: float) -> Solid:
    return Solid.extruded(rect(x0, y0, x1, y1), z0, z1)


def flat(name: str, part: Solid, *layers: tuple[float, Region]) -> SupportedParts:
    return SupportedParts(name, part, layers=layers)


def curved(name: str, part: Solid, body: Solid) -> SupportedParts:
    return SupportedParts(name, part, body)


FAR = block(500, 500, 510, 510, 0, 5)
"""A part that is nowhere near anything else."""


# ------------------------------------------------------------- flat layers against a part
def test_flat_layers_over_the_other_part_clash() -> None:
    a = flat("A", FAR, (1.0, rect(0, 0, 10, 10)))
    b = flat(
        "B",
        block(5, 5, 15, 15, 0, 5),
    )
    assert a.runs_into(b)


def test_flat_layers_beside_the_other_part_do_not() -> None:
    a = flat("A", FAR, (1.0, rect(0, 0, 10, 10)))
    b = flat("B", block(20, 20, 30, 30, 0, 5))
    assert not a.runs_into(b)


def test_it_is_a_matter_of_the_height_of_the_layer() -> None:
    other = block(5, 5, 15, 15, 3, 5)  # starts above the layer
    assert not flat("A", FAR, (1.0, rect(0, 0, 10, 10))).runs_into(flat("B", other))
    assert flat("A", FAR, (4.0, rect(0, 0, 10, 10))).runs_into(flat("B", other))
    assert not flat("A", FAR, (6.0, rect(0, 0, 10, 10))).runs_into(flat("B", other))


def test_the_supports_of_the_other_group_count_too() -> None:
    a = flat("A", FAR, (1.0, rect(0, 0, 10, 10)))
    b = flat("B", block(100, 100, 110, 110, 0, 5), (1.0, rect(5, 5, 15, 15)))
    assert a.runs_into(b)
    assert b.runs_into(a)


def test_two_supports_at_the_same_height_clash_and_at_another_height_do_not() -> None:
    far = block(300, 300, 310, 310, 0, 5)
    a = flat("A", FAR, (1.0, rect(0, 0, 10, 10)))
    same = flat("B", far, (1.0, rect(5, 5, 15, 15)))
    other = flat("B", far, (1.2, rect(5, 5, 15, 15)))
    assert a.runs_into(same)
    assert not a.runs_into(other)
    assert first_clash([a, other]) is None


def test_heights_are_compared_to_a_millionth_of_a_millimeter() -> None:
    far = block(300, 300, 310, 310, 0, 5)
    a = flat("A", FAR, (1.0, rect(0, 0, 10, 10)))
    assert a.runs_into(flat("B", far, (1.0 + 1e-8, rect(5, 5, 15, 15))))
    assert not a.runs_into(flat("B", far, (1.0 + 1e-4, rect(5, 5, 15, 15))))


# ----------------------------------------------------------------- touching and rounding
def test_supports_that_only_touch_a_part_are_fine() -> None:
    a = flat("A", FAR, (1.0, rect(0, 0, 10, 10)))
    assert not a.runs_into(flat("B", block(10, 0, 20, 10, 0, 5)))
    assert not a.runs_into(flat("B", block(0, 10, 10, 20, 0, 5)))


def test_supports_that_only_touch_other_supports_are_fine() -> None:
    far = block(300, 300, 310, 310, 0, 5)
    a = flat("A", FAR, (1.0, rect(0, 0, 10, 10)))
    assert not a.runs_into(flat("B", far, (1.0, rect(10, 0, 20, 10))))


def test_an_overlap_below_the_rounding_size_is_fine_and_above_it_is_not() -> None:
    thin = 0.5 * CLASH_MM / 10.0  # width of a 10 mm long strip that has half the limit
    wide = 2.0 * CLASH_MM / 10.0
    a = flat("A", FAR, (1.0, rect(0, 0, 10, 10)))
    assert not a.runs_into(flat("B", block(10 - thin, 0, 20, 10, 0, 5)))
    assert a.runs_into(flat("B", block(10 - wide, 0, 20, 10, 0, 5)))


# ------------------------------------------------------------------------- a body
def test_a_body_that_shares_space_with_the_other_part_clashes() -> None:
    a = curved("A", FAR, block(0, 0, 10, 10, 0, 5))
    assert a.runs_into(flat("B", block(5, 5, 15, 15, 0, 5)))


def test_a_body_beside_or_only_touching_the_other_part_is_fine() -> None:
    a = curved("A", FAR, block(0, 0, 10, 10, 0, 5))
    assert not a.runs_into(flat("B", block(20, 0, 30, 10, 0, 5)))
    assert not a.runs_into(flat("B", block(10, 0, 20, 10, 0, 5)))  # a shared face
    assert not a.runs_into(flat("B", block(0, 0, 10, 10, 5, 8)))  # on top of it


def test_a_body_against_the_body_of_the_other() -> None:
    far = block(300, 300, 310, 310, 0, 5)
    a = curved("A", FAR, block(0, 0, 10, 10, 0, 5))
    assert a.runs_into(curved("B", far, block(5, 5, 15, 15, 2, 8)))
    assert not a.runs_into(curved("B", far, block(5, 5, 15, 15, 5, 8)))
    assert not a.runs_into(curved("B", far, block(20, 20, 30, 30, 0, 5)))


def test_a_body_against_flat_layers_clashes_from_the_side_of_the_layers() -> None:
    far = block(300, 300, 310, 310, 0, 5)
    body = curved("Body", FAR, block(0, 0, 10, 10, 0, 5))
    layers = flat("Layers", far, (2.0, rect(5, 5, 15, 15)))
    assert layers.runs_into(body)  # the layer lies inside the body there
    assert not body.runs_into(layers)  # seen from the body's side nothing is looked at
    assert first_clash([body, layers]) == ("Body", "Layers")
    assert first_clash([layers, body]) == ("Layers", "Body")


def test_flat_layers_above_or_beside_a_body_are_fine() -> None:
    far = block(300, 300, 310, 310, 0, 5)
    body = curved("Body", FAR, block(0, 0, 10, 10, 0, 5))
    assert first_clash([body, flat("L", far, (7.0, rect(0, 0, 10, 10)))]) is None
    assert first_clash([flat("L", far, (2.0, rect(20, 20, 30, 30))), body]) is None


# ----------------------------------------------------------------------- supports_at
def test_supports_at_gives_the_layer_at_that_height() -> None:
    area = rect(0, 0, 10, 10)
    a = flat("A", FAR, (1.0, area), (2.0, rect(0, 0, 5, 5)))
    assert a.supports_at(1.0).area == pytest.approx(100.0)
    assert a.supports_at(2.0).area == pytest.approx(25.0)
    assert a.supports_at(1.0 + 1e-9).area == pytest.approx(100.0)


def test_nothing_at_another_height_is_an_empty_region() -> None:
    a = flat("A", FAR, (1.0, rect(0, 0, 10, 10)))
    assert a.supports_at(3.0).is_empty
    assert a.supports_at(-1.0).is_empty


def test_a_body_gives_its_cross_section() -> None:
    a = curved("A", FAR, block(0, 0, 10, 10, 2, 6))
    assert a.supports_at(4.0).area == pytest.approx(100.0)
    assert a.supports_at(1.0).is_empty
    assert a.supports_at(7.0).is_empty
    assert a.supports_at(2.0).is_empty  # exactly at the bottom face: nothing inside


# ------------------------------------------------------------------------------ empty
def test_empty_parts_and_bodies_clash_with_nothing() -> None:
    empty = Solid.from_bodies([])
    assert empty.is_empty
    full = flat("F", block(0, 0, 10, 10, 0, 5), (1.0, rect(0, 0, 10, 10)))
    for one in (
        curved("E", empty, empty),
        flat("E", empty),
        flat("E", empty, (1.0, Region.empty())),
    ):
        assert not one.runs_into(full)
        assert not full.runs_into(one)
        assert first_clash([one, full]) is None


def test_a_body_against_an_empty_part() -> None:
    a = curved("A", FAR, block(0, 0, 10, 10, 0, 5))
    assert not a.runs_into(curved("E", Solid.from_bodies([]), Solid.from_bodies([])))


def test_a_layer_with_no_area_clashes_with_nothing() -> None:
    a = flat("A", FAR, (1.0, Region.empty()))
    assert not a.runs_into(flat("B", block(0, 0, 10, 10, 0, 5)))


def test_a_group_with_no_supports_at_all_clashes_with_nothing() -> None:
    a = flat("A", block(0, 0, 10, 10, 0, 5))
    assert not a.runs_into(flat("B", block(5, 5, 15, 15, 0, 5)))
    assert a.supports_at(1.0).is_empty


# -------------------------------------------------------------------------- first_clash
def test_first_clash_of_nothing_or_one_group_is_none() -> None:
    assert first_clash([]) is None
    assert first_clash([flat("A", block(0, 0, 10, 10, 0, 5), (1.0, rect(0, 0, 10, 10)))]) is None


def test_first_clash_names_the_two_groups() -> None:
    far = block(300, 300, 310, 310, 0, 5)
    a = flat("A", FAR, (1.0, rect(0, 0, 10, 10)))
    b = flat("B", block(5, 5, 15, 15, 0, 5))
    c = flat("C", far)
    assert first_clash([a, c, b]) == ("A", "B")
    assert first_clash([c, a, b]) == ("A", "B")


def test_first_clash_finds_a_clash_in_either_direction() -> None:
    a = flat("A", FAR, (1.0, rect(0, 0, 10, 10)))
    b = flat("B", block(5, 5, 15, 15, 0, 5))
    assert first_clash([a, b]) == ("A", "B")
    assert first_clash([b, a]) == ("B", "A")  # the supports are A's, the order is the list's


def test_first_clash_is_none_when_all_stand_clear() -> None:
    groups = [
        flat(name, block(x, 0, x + 10, 10, 0, 5), (1.0, rect(x - 2, -2, x + 12, 12)))
        for name, x in (("A", 0.0), ("B", 40.0), ("C", 80.0))
    ]
    assert first_clash(groups) is None


def test_first_clash_returns_the_first_pair_in_list_order() -> None:
    a = flat("A", block(0, 0, 10, 10, 0, 5), (1.0, rect(0, 0, 10, 10)))
    b = flat("B", block(5, 5, 15, 15, 0, 5), (1.0, rect(5, 5, 15, 15)))
    c = flat("C", block(8, 8, 18, 18, 0, 5), (1.0, rect(8, 8, 18, 18)))
    assert first_clash([a, b, c]) == ("A", "B")
    assert first_clash([a, c, b]) == ("A", "C")
