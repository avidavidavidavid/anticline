"""Supports of separately planned groups that would run into each other (SEC-062).

A balanced part, a part with an anchor face and "all the rest" are planned one group at a time.
The test plate is a mushroom (pillar 8 mm, cap 40 mm) with small boxes under its cap: the
supports of the cap reach down to the bed through the space of the boxes.
"""

from __future__ import annotations

import dataclasses
import math

import manifold3d  # type: ignore[import-not-found]  # untyped, as in the source
import numpy as np
import pytest

from anticline.io.step_mesh import TriMesh
from anticline.model.anchors import toggle_anchor_face
from anticline.model.balance import Balance, BalanceGoal, WidthField
from anticline.model.body import Body, body_from_mesh
from anticline.model.project import Plate
from anticline.model.transform import Transform
from anticline.settings import BUILTIN_CATALOG
from anticline.slicing.planner import SliceError, SliceSettings, slice_plate

CENTER = (90.0, 90.0)


def mesh_of(solid: manifold3d.Manifold) -> TriMesh:
    out = solid.to_mesh()
    return TriMesh(
        np.asarray(out.vert_properties, dtype=np.float64)[:, :3].copy(),
        np.asarray(out.tri_verts, dtype=np.int32),
    )


def mushroom_mesh(tilt_deg: float = 0.0) -> TriMesh:
    pillar = manifold3d.Manifold.cube([8.0, 8.0, 10.0], False).translate([-4.0, -4.0, 0.0])
    cap = manifold3d.Manifold.cube([40.0, 40.0, 4.0], False).translate([-20.0, -20.0, 10.0])
    solid = pillar + cap
    if tilt_deg:
        angle = math.radians(tilt_deg)
        normal = [-math.sin(angle), 0.0, math.cos(angle)]
        # trim_by_plane keeps what lies on the side the normal points to: flip it.
        solid = solid.trim_by_plane([-v for v in normal], -normal[2] * 14.0)
    return mesh_of(solid)


def mushroom(tilt_deg: float = 0.0, name: str = "Mushroom") -> Body:
    body = body_from_mesh("mushroom", name, mushroom_mesh(tilt_deg))
    return body.with_transform(Transform.from_parts((*CENTER, 0.0)))


def small_box(body_id: str, x: float, y: float, name: str | None = None) -> Body:
    mesh = mesh_of(manifold3d.Manifold.cube([6.0, 6.0, 6.0], False))
    body = body_from_mesh(body_id, name or body_id, mesh)
    return body.with_transform(Transform.from_parts((x, y, 0.0)))


def balanced(body: Body) -> Body:
    widths = WidthField(np.full(3, -100.0), 100.0, np.ones((3, 3, 3)))
    balance = Balance(
        body.transform, np.zeros(3), np.array([0.0, 0.0, 1.0]), BalanceGoal.EITHER, widths
    )
    return dataclasses.replace(body, balance=balance)


def anchored(body: Body) -> Body:
    corners = body.mesh.vertices[body.mesh.faces]
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    up = int(np.argmax(normals[:, 2]))
    marked = toggle_anchor_face(body, up)
    assert marked.has_anchors
    return marked


def settings(*, supports: bool = True) -> SliceSettings:
    values: dict[str, object] = {k: BUILTIN_CATALOG[k].default for k in BUILTIN_CATALOG}
    values.update(support_enabled=supports, sparse_infill_density_pct=15.0)
    return SliceSettings.from_values(values)


def slice_of(*bodies: Body, supports: bool = True) -> None:
    slice_plate(Plate(bodies=bodies), settings(supports=supports))


UNDER_CAP = small_box("box", 100.0, 90.0, "Box")
CLEAR = small_box("box", 140.0, 90.0, "Box")


# ------------------------------------------------------------------------- the baseline
def test_nothing_balanced_or_anchored_is_fine() -> None:
    slice_of(mushroom(), UNDER_CAP)


def test_the_cap_needs_support_where_the_box_stands() -> None:
    """Without this the other tests prove nothing: the support is really there."""
    with_supports = slice_plate(Plate(bodies=(mushroom(),)), settings())
    without = slice_plate(Plate(bodies=(mushroom(),)), settings(supports=False))
    assert with_supports.toolpath.deposited_volume() > without.toolpath.deposited_volume() + 50.0


# ------------------------------------------------------------------------------ refused
def test_a_balanced_mushroom_over_a_box_is_refused() -> None:
    with pytest.raises(SliceError, match="too close together") as error:
        slice_of(balanced(mushroom()), UNDER_CAP)
    assert "Mushroom" in str(error.value)
    assert "Box" in str(error.value)


def test_a_balanced_box_under_the_mushroom_is_refused() -> None:
    with pytest.raises(SliceError, match="too close together") as error:
        slice_of(mushroom(), balanced(UNDER_CAP))
    assert "Mushroom" in str(error.value)
    assert "Box" in str(error.value)


def test_a_mushroom_with_an_anchor_face_over_a_box_is_refused() -> None:
    with pytest.raises(SliceError, match="too close together") as error:
        slice_of(anchored(mushroom(tilt_deg=4.0)), UNDER_CAP)
    assert "Mushroom" in str(error.value)
    assert "Box" in str(error.value)


def test_the_message_tells_what_to_do() -> None:
    with pytest.raises(SliceError) as error:
        slice_of(balanced(mushroom()), UNDER_CAP)
    assert "Move them apart, or turn supports off." in str(error.value)
    assert "the supports of one would run into the other" in str(error.value)


def test_the_order_of_the_bodies_does_not_matter() -> None:
    with pytest.raises(SliceError, match="too close together"):
        slice_of(UNDER_CAP, balanced(mushroom()))
    with pytest.raises(SliceError, match="too close together"):
        slice_of(balanced(UNDER_CAP), mushroom())


def test_a_moved_and_turned_balanced_mushroom_is_refused_where_it_lies() -> None:
    there = Transform.from_parts((140.0, 120.0, 0.0), (0.0, 0.0, 33.0))
    body = balanced(mushroom()).with_transform(there)
    under = small_box("box", 147.06, 123.5, "Box")  # under the cap, 12 mm from its middle
    with pytest.raises(SliceError, match="too close together"):
        slice_of(body, under)


def test_the_balanced_mushroom_is_fine_where_the_box_does_not_stand() -> None:
    there = Transform.from_parts((140.0, 120.0, 0.0), (0.0, 0.0, 33.0))
    body = balanced(mushroom()).with_transform(there)
    slice_of(body, UNDER_CAP)  # the box is where the mushroom was, not where it is


# ---------------------------------------------------------------------------- fine
def test_a_balanced_mushroom_with_the_box_standing_clear_is_fine() -> None:
    slice_of(balanced(mushroom()), CLEAR)


def test_a_balanced_box_with_the_mushroom_standing_clear_is_fine() -> None:
    slice_of(mushroom(), balanced(CLEAR))


def test_an_anchored_mushroom_with_the_box_standing_clear_is_fine() -> None:
    slice_of(anchored(mushroom(tilt_deg=4.0)), CLEAR)


def test_with_supports_off_nothing_is_refused() -> None:
    slice_of(balanced(mushroom()), UNDER_CAP, supports=False)
    slice_of(mushroom(), balanced(UNDER_CAP), supports=False)
    slice_of(anchored(mushroom(tilt_deg=4.0)), UNDER_CAP, supports=False)


def test_a_balanced_mushroom_alone_is_fine() -> None:
    slice_of(balanced(mushroom()))


def test_the_tilted_mushroom_without_an_anchor_is_fine_beside_a_box() -> None:
    slice_of(mushroom(tilt_deg=4.0), UNDER_CAP)


# ------------------------------------------------------------------------------ naming
def test_the_rest_of_the_parts_is_named_another_part_when_it_is_more_than_one() -> None:
    second = small_box("box2", 80.0, 90.0, "Box 2")
    with pytest.raises(SliceError) as error:
        slice_of(balanced(mushroom()), UNDER_CAP, second)
    message = str(error.value)
    assert "Mushroom and another part are too close together" in message
    assert "Box" not in message


def test_the_rest_is_named_when_it_is_one_part() -> None:
    with pytest.raises(SliceError) as error:
        slice_of(balanced(mushroom()), UNDER_CAP)
    assert "another part" not in str(error.value)


def test_two_balanced_parts_are_both_named() -> None:
    with pytest.raises(SliceError) as error:
        slice_of(balanced(mushroom()), balanced(UNDER_CAP))
    message = str(error.value)
    assert "Mushroom" in message
    assert "Box" in message
    assert "another part" not in message


def test_a_part_name_with_markup_is_in_the_message_as_it_is() -> None:
    with pytest.raises(SliceError) as error:
        slice_of(balanced(mushroom(name="<b>Cap</b>")), UNDER_CAP)
    assert "<b>Cap</b>" in str(error.value)
