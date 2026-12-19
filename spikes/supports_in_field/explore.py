import numpy as np
from anticline.io.importer import import_file
from anticline.model.body import body_from_mesh
from anticline.model.placement import centre_at, drop_to_plate
from anticline.testprints import MODELS_DIR, PLATE_CENTRE, WAVE_STRIP_FILE
imp = import_file(MODELS_DIR / WAVE_STRIP_FILE).bodies[0]
b = drop_to_plate(centre_at(body_from_mesh("w","w",imp.mesh,face_ids=imp.face_ids), *PLATE_CENTRE))
v=b.world_vertices(); print(v.min(0), v.max(0), len(b.mesh.faces))
a = import_file(MODELS_DIR/"angled_surface.STEP").bodies[0]
print(a.mesh.vertices.min(0), a.mesh.vertices.max(0))
m=b.mesh; V=b.world_vertices(); F=m.faces
n=np.cross(V[F[:,1]]-V[F[:,0]],V[F[:,2]]-V[F[:,0]]); ar=np.linalg.norm(n,axis=1)/2; n/=2*ar[:,None]
for i in range(len(F)): print(i, np.round(n[i],2), round(ar[i],1), np.round(V[F[i]].mean(0),1))
