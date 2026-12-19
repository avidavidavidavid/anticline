import numpy as np
from anticline.testprints import wave_strip_toolpath
tp = wave_strip_toolpath()
band = tp.layer == tp.layer.max()
bead = band & (tp.height > 0.0)
print(np.unique(tp.feed[bead], return_counts=True))
print(np.unique(tp.height[bead], return_counts=True))
print(np.unique(np.round(tp.pos[bead][:,2],3), return_counts=True))
