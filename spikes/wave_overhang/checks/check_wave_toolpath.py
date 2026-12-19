"""Throwaway: exercise wave_strip_toolpath and the export gate."""

import numpy as np

from anticline.machine.configfile import builtin_machine_configs
from anticline.sim.collision import check_print
from anticline.testprints import WAVE_STRIP_FILE, wave_ledge, wave_strip_toolpath

tp = wave_strip_toolpath()
print("rows", len(tp))
print("layers", np.unique(tp.layer))
print("bands", np.unique(tp.layer)[-3:], "ymax per last band")

machine = builtin_machine_configs()["bambu_a1_mini"]
report = check_print(tp, machine)
print("gate ok", report.ok)
for v in report.violations[:5]:
    print("  ", v.reason, v.position)

band = tp.layer == tp.layer.max()
print("band rows", int(band.sum()))
pos = tp.pos[band]
print("band x", pos[:, 0].min(), pos[:, 0].max())
print("band y", pos[:, 1].min(), pos[:, 1].max())
print("band z", np.unique(np.round(pos[:, 2], 3)))
print("band height", np.unique(tp.height[band]), "width", np.unique(tp.width[band]))
print("model", WAVE_STRIP_FILE)
