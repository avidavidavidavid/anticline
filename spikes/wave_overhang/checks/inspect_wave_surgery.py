"""Throwaway: what happens to the 5.2/5.4 layers if the overhang rows are removed."""

from pathlib import Path

import numpy as np

from anticline.io.importer import import_file
from anticline.model.body import body_from_mesh
from anticline.model.placement import centre_at, drop_to_plate
from anticline.model.project import Plate
from anticline.settings.catalog import BUILTIN_CATALOG
from anticline.slicing.planner import SliceSettings, slice_plate

imported = import_file(Path("3d_models/5mm_wave_overhang_test.STEP")).bodies[0]
body = body_from_mesh("wave", "wave overhang test", imported.mesh, face_ids=imported.face_ids)
body = drop_to_plate(centre_at(body, 90.0, 90.0))
result = slice_plate(
    Plate(bodies=(body,), plate_type="textured_pei"),
    SliceSettings.from_values(BUILTIN_CATALOG.defaults()),
)
tp = result.toolpath
print("layer dtype", tp.layer.dtype, "unique[:8]", np.unique(tp.layer)[:8])
print("near 5.2:", np.unique(tp.layer)[(np.unique(tp.layer) > 4.9) & (np.unique(tp.layer) < 5.5)])

for label in (25, 26):
    rows = np.flatnonzero(tp.layer == label)
    xy = tp.pos[rows][:, :2]
    keep = tp.pos[rows][:, 1] <= 92.29 + 1e-6
    kept = xy[keep]
    jumps = np.linalg.norm(np.diff(kept, axis=0), axis=1)
    print(f"layer {label}: {len(rows)} rows, keep {keep.sum()}, removed {len(rows) - keep.sum()}")
    print(f"  max seg after filter {jumps.max():.2f} mm, segs > 2 mm: {int((jumps > 2).sum())}")
    print(f"  y range kept {kept[:, 1].min():.2f}..{kept[:, 1].max():.2f}")
    print(f"  first 8 kept: {np.round(kept[:8], 2).tolist()}")
