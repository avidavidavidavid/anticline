"""Throwaway: report the geometry of the 5 mm wave-overhang test model."""

from pathlib import Path

import numpy as np

from anticline.io.importer import import_file
from anticline.model.body import body_from_mesh
from anticline.model.placement import centre_at, drop_to_plate
from anticline.model.project import Plate
from anticline.settings.catalog import BUILTIN_CATALOG
from anticline.slicing.planner import SliceSettings, slice_plate
from anticline.toolpath.ir import Feature

imported = import_file(Path("3d_models/5mm_wave_overhang_test.STEP")).bodies[0]
verts = np.asarray(imported.mesh.vertices)
faces = np.asarray(imported.mesh.faces)
print(f"bodies: 1  verts: {verts.shape}  faces: {faces.shape}")
print(f"bbox min {np.round(verts.min(0), 3)}  max {np.round(verts.max(0), 3)}")
print(f"size     {np.round(verts.max(0) - verts.min(0), 3)}")

body = body_from_mesh("wave", "wave overhang test", imported.mesh, face_ids=imported.face_ids)
body = drop_to_plate(centre_at(body, 90.0, 90.0))

settings = SliceSettings.from_values(BUILTIN_CATALOG.defaults())
result = slice_plate(Plate(bodies=(body,), plate_type="textured_pei"), settings)
tp = result.toolpath
print(f"layers: {result.layer_count}  moves: {len(tp.pos)}")

print(f"{'z':>6} {'xmin':>7} {'xmax':>7} {'ymin':>7} {'ymax':>7} {'ext':>5} {'feat':>12}")
for label in np.unique(tp.layer):
    rows = tp.layer == label
    extruding = rows & (tp.feature != int(Feature.TRAVEL))
    if not extruding.any():
        continue
    pos = tp.pos[extruding]
    feats = sorted({int(f) for f in np.unique(tp.feature[extruding])})
    print(
        f"{np.mean(pos[:, 2]):6.2f} {pos[:, 0].min():7.2f} {pos[:, 0].max():7.2f} "
        f"{pos[:, 1].min():7.2f} {pos[:, 1].max():7.2f} {len(pos):5d} {str(feats):>12}"
    )
