"""Shared builders for the balancing tests: a small drum with one tooth, and its settings.

The drum is a cylinder with a bore and a tooth on one side, so its center of mass is off the
axis through the bore. It is small (a few seconds of slicing at most) but has real infill.
"""

from __future__ import annotations

import manifold3d  # type: ignore[import-not-found]  # untyped, as in the source
import numpy as np

from anticline.balance.axis import Axis
from anticline.io.step_mesh import TriMesh
from anticline.model.body import Body, body_from_mesh
from anticline.model.project import Plate
from anticline.model.transform import Transform
from anticline.settings import BUILTIN_CATALOG
from anticline.slicing.planner import SliceSettings

DRUM_RADIUS_MM = 15.0
DRUM_HEIGHT_MM = 14.0
HOME = Transform.from_parts((70.0, 90.0, 0.0))
"""Where the drum's axis (its own Z axis) stands on the bed."""
NOZZLE_MM = 0.4

_QUADS = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))


def box_mesh(sx: float, sy: float, sz: float) -> TriMesh:
    """A closed box from (0, 0, 0) to (sx, sy, sz)."""
    corners = np.array([[i & 1, (i >> 1) & 1, (i >> 2) & 1] for i in range(8)], np.float64)
    tris = [t for a, b, c, d in _QUADS for t in ((a, b, c), (a, c, d))]
    return TriMesh(corners * (sx, sy, sz), np.array(tris, dtype=np.int32))


def drum_mesh(tooth: bool = True) -> TriMesh:
    """A drum of 12 mm radius with a 2.5 mm bore, and (if ``tooth``) a tooth along +x."""
    drum = manifold3d.Manifold.cylinder(DRUM_HEIGHT_MM, DRUM_RADIUS_MM, DRUM_RADIUS_MM, 64)
    bore = manifold3d.Manifold.cylinder(DRUM_HEIGHT_MM + 2.0, 2.5, 2.5, 32).translate([0, 0, -1])
    if tooth:
        cube = manifold3d.Manifold.cube([5.0, 5.0, DRUM_HEIGHT_MM], False).translate(
            [13.0, -2.5, 0]
        )
        drum = drum + cube
    out = (drum - bore).to_mesh()
    return TriMesh(
        np.asarray(out.vert_properties, dtype=np.float64)[:, :3].copy(),
        np.asarray(out.tri_verts, dtype=np.int32),
    )


def drum(name: str = "drum", transform: Transform = HOME, tooth: bool = True) -> Body:
    return body_from_mesh(name, name, drum_mesh(tooth)).with_transform(transform)


def axis_of(body: Body) -> Axis:
    """The drum's own Z axis, where the body stands (machine coordinates)."""
    return Axis(body.transform.matrix[:3, 3].copy(), np.array([0.0, 0.0, 1.0]))


def plate_of(*bodies: Body) -> Plate:
    return Plate(bodies=bodies)


def settings(pattern: str = "cubic", density: float = 15.0, **more: object) -> SliceSettings:
    values: dict[str, object] = {k: BUILTIN_CATALOG[k].default for k in BUILTIN_CATALOG}
    values.update(sparse_infill_pattern=pattern, sparse_infill_density_pct=density)
    values.update(more)
    return SliceSettings.from_values(values)
