# Licence of the test models

The test models in this folder (STEP, STL and SolidWorks `.SLDPRT` files) are licensed under [Creative Commons Attribution 4.0 International (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/).

Attribution: **Anticline contributors**.

This licence covers the files in this folder only. The Anticline source code is under [AGPL-3.0-or-later](../LICENSE).

## Not included

The CAD model of the A1 mini print head is **not** in this repository. It derives from a vendor model, so it isn't ours to redistribute. Without it, the toolhead preview falls back to a simple shape. Slicing and collision checks don't depend on it: they use the measured clearance cone ([A1 mini clearance](../docs/machine/a1-mini-clearance.md)).
