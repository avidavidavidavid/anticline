"""Tests for the pure per-vertex body colouring (S12 amber anchors)."""

from __future__ import annotations

import dataclasses

import numpy as np
import pygfx as gfx
from numpy.typing import NDArray

from anticline.io.step_mesh import TriMesh
from anticline.model.anchors import set_role
from anticline.model.body import Body, Role, body_from_mesh
from anticline.ui.viewport import (
    ANCHOR_COLOR,
    BAD_ANCHOR_COLOR,
    BODY_COLOR,
    SELECTED_COLOR,
    body_vertex_colors,
)

_QUADS = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))


def _mesh() -> TriMesh:
    corners = np.array([[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], np.float64)
    tris = [t for a, b, c, d in _QUADS for t in ((a, b, c), (a, c, d))]
    return TriMesh(vertices=corners * (10.0, 20.0, 30.0), faces=np.array(tris, dtype=np.int32))


def _box() -> Body:
    return body_from_mesh("b", "box", _mesh())


def _rgba(colour: str) -> NDArray[np.float32]:
    return np.array(gfx.Color(colour).rgba, np.float32)


def test_anchor_colour_is_the_logo_amber() -> None:
    """ANCHOR_COLOR is #CB8718."""
    assert ANCHOR_COLOR.upper() == "#CB8718"


def test_shape_and_dtype_are_per_vertex() -> None:
    """Three vertices per triangle: shape (3m, 4), float32."""
    colors = body_vertex_colors(_box(), False)
    assert colors.shape == (3 * 12, 4)
    assert colors.dtype == np.float32


def test_plain_body_is_the_body_colour() -> None:
    """With no anchors every vertex is the body colour."""
    colors = body_vertex_colors(_box(), False)
    np.testing.assert_allclose(colors, np.tile(_rgba(BODY_COLOR), (36, 1)), atol=1e-6)


def test_selected_body_is_tinted() -> None:
    """A selected body uses the selected colour."""
    colors = body_vertex_colors(_box(), True)
    np.testing.assert_allclose(colors, np.tile(_rgba(SELECTED_COLOR), (36, 1)), atol=1e-6)


def test_anchor_triangles_are_amber_on_all_three_vertices() -> None:
    """Anchor triangles get amber on each of their 3 vertices; the rest keep the base."""
    body = dataclasses.replace(_box(), anchor_triangles=frozenset({2, 3}))
    for selected, base in ((False, BODY_COLOR), (True, SELECTED_COLOR)):
        colors = body_vertex_colors(body, selected)
        per_tri = colors.reshape(12, 3, 4)
        for tri in range(12):
            want = _rgba(ANCHOR_COLOR if tri in (2, 3) else base)
            np.testing.assert_allclose(per_tri[tri], np.tile(want, (3, 1)), atol=1e-6)


def test_anchor_faces_are_amber() -> None:
    """Anchor faces (B-rep ids) colour their triangles amber."""
    face_ids = np.repeat(np.arange(6, dtype=np.int32), 2)
    body = dataclasses.replace(
        body_from_mesh("b", "box", _box().mesh, face_ids=face_ids), anchor_faces=frozenset({1})
    )
    per_tri = body_vertex_colors(body, False).reshape(12, 3, 4)
    amber = [i for i in range(12) if np.allclose(per_tri[i], _rgba(ANCHOR_COLOR), atol=1e-6)]
    assert amber == [2, 3]


def test_anchor_role_is_amber_everywhere() -> None:
    """A body with Role.ANCHOR is amber on every vertex, selected or not."""
    body = set_role(_box(), Role.ANCHOR)
    for selected in (False, True):
        colors = body_vertex_colors(body, selected)
        np.testing.assert_allclose(colors, np.tile(_rgba(ANCHOR_COLOR), (36, 1)), atol=1e-6)


def test_bad_anchor_colour_is_salmon() -> None:
    """BAD_ANCHOR_COLOR is #FA8072."""
    assert BAD_ANCHOR_COLOR.upper() == "#FA8072"


def test_bad_mask_gives_salmon_on_those_triangles_and_amber_on_other_anchors() -> None:
    """Bad triangles are salmon, other anchor triangles amber, the rest the base colour."""
    body = dataclasses.replace(_box(), anchor_triangles=frozenset({2, 3, 4}))
    bad = np.zeros(12, dtype=bool)
    bad[[3, 4]] = True
    per_tri = body_vertex_colors(body, False, bad).reshape(12, 3, 4)
    for tri in range(12):
        colour = BAD_ANCHOR_COLOR if bad[tri] else ANCHOR_COLOR if tri == 2 else BODY_COLOR
        np.testing.assert_allclose(per_tri[tri], np.tile(_rgba(colour), (3, 1)), atol=1e-6)


def test_bad_mask_none_or_empty_changes_nothing() -> None:
    """No bad mask, or an all-False one, gives the plain anchor colouring."""
    body = dataclasses.replace(_box(), anchor_triangles=frozenset({2, 3}))
    plain = body_vertex_colors(body, False)
    np.testing.assert_array_equal(body_vertex_colors(body, False, None), plain)
    np.testing.assert_array_equal(body_vertex_colors(body, False, np.zeros(12, dtype=bool)), plain)


def test_bad_mask_on_an_anchor_role_body_colours_only_marked_triangles() -> None:
    """On a whole-anchor body, salmon replaces amber only where marked; selection is kept."""
    body = set_role(_box(), Role.ANCHOR)
    bad = np.zeros(12, dtype=bool)
    bad[0] = True
    per_tri = body_vertex_colors(body, True, bad).reshape(12, 3, 4)
    np.testing.assert_allclose(per_tri[0], np.tile(_rgba(BAD_ANCHOR_COLOR), (3, 1)), atol=1e-6)
    np.testing.assert_allclose(per_tri[1:], np.tile(_rgba(ANCHOR_COLOR), (11, 3, 1)), atol=1e-6)


def test_the_anchor_preview_is_drawn_pale_over_everything() -> None:
    """The hover preview of the anchor-face tool tints its triangles (2026-12-20)."""
    from anticline.ui.viewport import ANCHOR_PREVIEW_COLOR

    body = dataclasses.replace(_box(), anchor_triangles=frozenset({0, 1}))
    preview = np.zeros(12, dtype=np.bool_)
    preview[[1, 2]] = True
    colors = body_vertex_colors(body, False, None, preview).reshape(12, 3, 4)
    assert np.allclose(colors[0], _rgba(ANCHOR_COLOR))
    assert np.allclose(colors[1], _rgba(ANCHOR_PREVIEW_COLOR))
    assert np.allclose(colors[2], _rgba(ANCHOR_PREVIEW_COLOR))
    assert np.allclose(colors[3], _rgba(BODY_COLOR))
