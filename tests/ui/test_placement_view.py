"""Tests for the per-axis scale in anticline.ui.placement_view (S5 step 6)."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from PySide6.QtGui import QStandardItemModel
from pytestqt.qtbot import QtBot

from anticline.io.step_mesh import TriMesh
from anticline.model.anchors import set_anchor_mode, set_modifier_infill, set_modifier_walls
from anticline.model.body import AnchorMode, Body, BodyKind, Role, body_from_mesh
from anticline.model.placement import set_scale
from anticline.ui.placement_view import FIELDS, SCALE_KEYS, PlacementView, scale_factors

pct = st.floats(min_value=1.0, max_value=10000.0, allow_nan=False, allow_infinity=False)
triple = st.tuples(pct, pct, pct)
axis_st = st.sampled_from(SCALE_KEYS)


def test_docstring_example_uniform() -> None:
    """Uniform on: every axis scales by the edited axis's ratio."""
    assert scale_factors((100, 200, 100), "sx", 150, uniform=True) == pytest.approx((1.5, 3.0, 1.5))


def test_docstring_example_per_axis() -> None:
    """Uniform off: only the edited axis changes."""
    assert scale_factors((100, 200, 100), "sx", 150, uniform=False) == pytest.approx(
        (1.5, 2.0, 1.0)
    )


@pytest.mark.parametrize(("axis", "index"), [("sx", 0), ("sy", 1), ("sz", 2)])
def test_each_axis_uniform_off(axis: str, index: int) -> None:
    """Uniform off: each key edits exactly its own axis."""
    expected = [1.0, 2.0, 3.0]
    expected[index] = 0.5
    got = scale_factors((100, 200, 300), axis, 50, uniform=False)
    assert got == pytest.approx(tuple(expected))


@pytest.mark.parametrize(("axis", "index"), [("sx", 0), ("sy", 1), ("sz", 2)])
def test_each_axis_uniform_on(axis: str, index: int) -> None:
    """Uniform on: each key sets its axis and scales the others by the same ratio."""
    current = (100.0, 200.0, 300.0)
    got = scale_factors(current, axis, current[index] * 2, uniform=True)
    assert got == pytest.approx((2.0, 4.0, 6.0))


@pytest.mark.parametrize("uniform", [True, False])
@pytest.mark.parametrize("axis", ["x", "scale", "", "SX", "rx"])
def test_unknown_axis_raises(axis: str, uniform: bool) -> None:
    """A key that is not a scale field is rejected."""
    with pytest.raises(ValueError, match="scale field"):
        scale_factors((100, 100, 100), axis, 100, uniform=uniform)


@pytest.mark.parametrize("uniform", [True, False])
@pytest.mark.parametrize("value", [0.0, -5.0])
def test_non_positive_value_raises(value: float, uniform: bool) -> None:
    """A zero or negative new value is rejected."""
    with pytest.raises(ValueError, match="positive"):
        scale_factors((100, 100, 100), "sx", value, uniform=uniform)


@pytest.mark.parametrize("uniform", [True, False])
@pytest.mark.parametrize(
    "current", [(0.0, 100.0, 100.0), (100.0, -1.0, 100.0), (100.0, 100.0, 0.0)]
)
def test_non_positive_current_raises(current: tuple[float, float, float], uniform: bool) -> None:
    """A non-positive current scale on any axis is rejected."""
    with pytest.raises(ValueError, match="positive"):
        scale_factors(current, "sx", 100, uniform=uniform)


@pytest.mark.parametrize("current", [(), (100.0,), (100.0, 100.0), (100.0, 100.0, 100.0, 100.0)])
def test_wrong_length_current_raises(current: tuple[float, ...]) -> None:
    """current_pct must have exactly three entries."""
    with pytest.raises(ValueError, match="positive"):
        scale_factors(current, "sx", 100, uniform=True)


@given(current=triple, axis=axis_st, value=pct)
def test_uniform_keeps_ratios_and_sets_edited_axis(
    current: tuple[float, float, float], axis: str, value: float
) -> None:
    """Uniform on: ratios sx:sy:sz are kept and the edited axis is value/100."""
    out = scale_factors(current, axis, value, uniform=True)
    index = SCALE_KEYS.index(axis)
    assert out[index] == pytest.approx(value / 100.0, rel=1e-12)
    assert all(f > 0 for f in out)
    assert out[0] / out[1] == pytest.approx(current[0] / current[1], rel=1e-9)
    assert out[1] / out[2] == pytest.approx(current[1] / current[2], rel=1e-9)


@given(current=triple, axis=axis_st, value=pct)
def test_per_axis_changes_only_the_edited_axis(
    current: tuple[float, float, float], axis: str, value: float
) -> None:
    """Uniform off: other axes keep their current factor; the edited one is value/100."""
    out = scale_factors(current, axis, value, uniform=False)
    index = SCALE_KEYS.index(axis)
    for i in range(3):
        want = value if i == index else current[i]
        assert out[i] == pytest.approx(want / 100.0, rel=1e-12)


@given(current=triple, axis=axis_st, value=pct, uniform=st.booleans())
def test_result_is_three_positive_factors(
    current: tuple[float, float, float], axis: str, value: float, uniform: bool
) -> None:
    """The result is always three positive finite factors."""
    out = scale_factors(current, axis, value, uniform=uniform)
    assert len(out) == 3
    assert all(f > 0 and np.isfinite(f) for f in out)


# ------------------------------------------------------------------ widget tests


def _tetra() -> TriMesh:
    verts = np.array([[0, 0, 0], [10, 0, 0], [0, 10, 0], [0, 0, 10]], dtype=np.float64)
    faces = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]], dtype=np.int32)
    return TriMesh(vertices=verts, faces=faces)


def _scaled_body() -> Body:
    return set_scale(body_from_mesh("b", "b", _tetra()), (1.5, 2.0, 0.5))


def _uniform(view: PlacementView) -> bool:
    return view.uniform


@pytest.mark.gui
def test_view_has_three_scale_fields_and_no_single_scale(qtbot: QtBot) -> None:
    """The view has sx, sy, sz fields and no combined 'scale' field."""
    view = PlacementView()
    qtbot.addWidget(view)
    assert {"sx", "sy", "sz"} <= set(view.fields)
    assert "scale" not in view.fields
    assert "scale" not in {f[0] for f in FIELDS}


@pytest.mark.gui
def test_uniform_switch_starts_on_and_property_follows(qtbot: QtBot) -> None:
    """Uniform is on by default and the property mirrors the switch."""
    view = PlacementView()
    qtbot.addWidget(view)
    assert view.uniform_switch.isChecked()
    assert _uniform(view) is True
    view.uniform_switch.setChecked(False)
    assert _uniform(view) is False
    view.uniform_switch.setChecked(True)
    assert _uniform(view) is True


@pytest.mark.gui
def test_show_body_fills_scale_fields_without_emitting(qtbot: QtBot) -> None:
    """show_body shows a non-uniform scale in sx, sy, sz and emits no edited signal."""
    view = PlacementView()
    qtbot.addWidget(view)
    emitted: list[tuple[str, float]] = []
    view.edited.connect(lambda k, v: emitted.append((k, v)))
    view.show_body(_scaled_body())
    assert view.fields["sx"].value() == pytest.approx(150.0)
    assert view.fields["sy"].value() == pytest.approx(200.0)
    assert view.fields["sz"].value() == pytest.approx(50.0)
    assert emitted == []


# ------------------------------------------------------------------ S16: After anchor


def _anchored_part() -> Body:
    """A part with one anchor triangle picked."""
    return dataclasses.replace(
        body_from_mesh("a", "anchored", _tetra()), anchor_triangles=frozenset({3})
    )


def _anchor_surface() -> Body:
    return body_from_mesh("s", "surface", _tetra(), kind=BodyKind.SURFACE, role=Role.ANCHOR)


def _mode_values(view: PlacementView) -> list[str]:
    return [str(view.mode_combo.itemData(i)) for i in range(view.mode_combo.count())]


@pytest.mark.gui
def test_after_anchor_row_is_hidden_for_a_plain_part(qtbot: QtBot) -> None:
    view = PlacementView()
    qtbot.addWidget(view)
    view.show()
    view.show_body(body_from_mesh("b", "plain", _tetra()))
    assert not view.mode_row.isVisible()


@pytest.mark.gui
@pytest.mark.parametrize("make", [_anchored_part, _anchor_surface])
def test_after_anchor_row_is_shown_for_bodies_with_anchors(
    qtbot: QtBot, make: Callable[[], Body]
) -> None:
    view = PlacementView()
    qtbot.addWidget(view)
    view.show()
    view.show_body(body_from_mesh("b", "plain", _tetra()))
    assert not view.mode_row.isVisible()
    view.show_body(make())
    assert view.mode_row.isVisible()
    view.show_body(body_from_mesh("b", "plain", _tetra()))
    assert not view.mode_row.isVisible()


@pytest.mark.gui
def test_after_anchor_offers_the_three_modes(qtbot: QtBot) -> None:
    view = PlacementView()
    qtbot.addWidget(view)
    assert _mode_values(view) == [m.value for m in AnchorMode]
    assert [view.mode_combo.itemText(i) for i in range(3)] == [
        "Blend to flat",
        "Fade to top",
        "Blend to next anchor",
    ]


@pytest.mark.gui
@pytest.mark.parametrize("index", [0, 1, 2])
def test_choosing_a_mode_emits_its_value(qtbot: QtBot, index: int) -> None:
    view = PlacementView()
    qtbot.addWidget(view)
    view.show()
    view.show_body(_anchored_part())
    chosen: list[str] = []
    view.anchor_mode_chosen.connect(chosen.append)
    # ``activated`` is what a user's pick fires; setCurrentIndex alone does not.
    view.mode_combo.setCurrentIndex(index)
    view.mode_combo.activated.emit(index)
    assert chosen == [list(AnchorMode)[index].value]


@pytest.mark.gui
@pytest.mark.parametrize("mode", list(AnchorMode))
def test_show_body_selects_the_current_mode_without_emitting(
    qtbot: QtBot, mode: AnchorMode
) -> None:
    view = PlacementView()
    qtbot.addWidget(view)
    chosen: list[str] = []
    view.anchor_mode_chosen.connect(chosen.append)
    view.show_body(set_anchor_mode(_anchored_part(), mode))
    assert view.mode_combo.currentData() == mode.value
    assert chosen == []


# ------------------------------------------------------------------ S19: modifier infill


def _modifier(density: float | None = 60.0, pattern: str | None = "gyroid") -> Body:
    body = body_from_mesh("m", "modifier", _tetra(), role=Role.MODIFIER)
    return set_modifier_infill(body, density, pattern)


@pytest.mark.gui
def test_the_modifier_role_is_enabled(qtbot: QtBot) -> None:
    view = PlacementView()
    qtbot.addWidget(view)
    index = view.role_combo.findData("modifier")
    assert index >= 0
    model = view.role_combo.model()
    assert isinstance(model, QStandardItemModel)
    item = model.item(index)
    assert item is not None
    assert item.isEnabled()


@pytest.mark.gui
@pytest.mark.parametrize("role", [Role.PART, Role.ANCHOR])
def test_the_infill_row_is_hidden_unless_the_role_is_modifier(qtbot: QtBot, role: Role) -> None:
    view = PlacementView()
    qtbot.addWidget(view)
    view.show()
    view.show_body(_modifier())
    assert view.modifier_row.isVisible()
    view.show_body(dataclasses.replace(body_from_mesh("b", "plain", _tetra()), role=role))
    assert not view.modifier_row.isVisible()
    view.show_body(_modifier())
    assert view.modifier_row.isVisible()


@pytest.mark.gui
@pytest.mark.parametrize(
    ("density", "pattern"),
    [(60.0, "gyroid"), (0.0, "rectilinear"), (100.0, "grid"), (40.0, "cubic")],
)
def test_show_body_sets_density_and_pattern_without_emitting(
    qtbot: QtBot, density: float, pattern: str
) -> None:
    view = PlacementView()
    qtbot.addWidget(view)
    chosen: list[tuple[float, str]] = []
    view.modifier_infill_chosen.connect(lambda d, p: chosen.append((d, p)))
    view.show_body(_modifier(density, pattern))
    assert view.density_field.value() == pytest.approx(density, abs=1e-6)
    assert view.pattern_combo.currentData() == pattern
    assert chosen == []


@pytest.mark.gui
def test_the_pattern_dropdown_offers_every_pattern(qtbot: QtBot) -> None:
    view = PlacementView()
    qtbot.addWidget(view)
    values = [view.pattern_combo.itemData(i) for i in range(view.pattern_combo.count())]
    assert values == ["cubic", "grid", "rectilinear", "gyroid"]


@pytest.mark.gui
def test_editing_the_density_emits_density_and_pattern(qtbot: QtBot) -> None:
    view = PlacementView()
    qtbot.addWidget(view)
    view.show()
    view.show_body(_modifier(60.0, "gyroid"))
    chosen: list[tuple[float, str]] = []
    view.modifier_infill_chosen.connect(lambda d, p: chosen.append((d, p)))
    view.density_field.setValue(25.0)
    view.density_field.editingFinished.emit()
    assert chosen == [(25.0, "gyroid")]


@pytest.mark.gui
def test_choosing_a_pattern_emits_density_and_pattern(qtbot: QtBot) -> None:
    view = PlacementView()
    qtbot.addWidget(view)
    view.show()
    view.show_body(_modifier(60.0, "gyroid"))
    chosen: list[tuple[float, str]] = []
    view.modifier_infill_chosen.connect(lambda d, p: chosen.append((d, p)))
    index = view.pattern_combo.findData("rectilinear")
    view.pattern_combo.setCurrentIndex(index)
    view.pattern_combo.activated.emit(index)
    assert chosen == [(60.0, "rectilinear")]


# ------------------------------------------------------------------ S19: modifier walls


@pytest.mark.gui
def test_the_walls_row_is_shown_only_for_modifiers(qtbot: QtBot) -> None:
    view = PlacementView()
    qtbot.addWidget(view)
    view.show()
    view.show_body(_modifier())
    assert view.walls_row.isVisible()
    for role in (Role.PART, Role.ANCHOR):
        view.show_body(dataclasses.replace(body_from_mesh("b", "plain", _tetra()), role=role))
        assert not view.walls_row.isVisible()
    view.show_body(_modifier())
    assert view.walls_row.isVisible()


@pytest.mark.gui
@pytest.mark.parametrize("walls", [0, 1, 5, 20])
def test_show_body_sets_the_walls_field_without_emitting(qtbot: QtBot, walls: int) -> None:
    view = PlacementView()
    qtbot.addWidget(view)
    chosen: list[int] = []
    view.modifier_walls_chosen.connect(chosen.append)
    view.show_body(set_modifier_walls(_modifier(), walls))
    assert view.walls_field.value() == walls
    assert chosen == []


@pytest.mark.gui
def test_editing_the_walls_field_emits_the_count(qtbot: QtBot) -> None:
    view = PlacementView()
    qtbot.addWidget(view)
    view.show()
    view.show_body(set_modifier_walls(_modifier(), 3))
    chosen: list[int] = []
    view.modifier_walls_chosen.connect(chosen.append)
    view.walls_field.setValue(6)
    view.walls_field.editingFinished.emit()
    assert chosen == [6]
