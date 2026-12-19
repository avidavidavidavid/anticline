import time, sys
from common import *
from anticline.slicing.planner import slice_plate
s, lim = machine_settings(); print("slope limit", lim, "layer", s.layer_height_mm)
for z in (4.0, 5.0, 6.0, 7.0, 8.0):
    t=time.perf_counter()
    try:
        r = slice_plate(plate(z), s, slope_limit_deg=lim)
        print(z, "ok", r.layer_count, round(time.perf_counter()-t,2))
    except Exception as e:
        print(z, "ERR", str(e)[:150])
