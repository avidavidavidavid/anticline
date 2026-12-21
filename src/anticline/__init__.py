"""Anticline: a non-planar slicer built on layer fields.

Context:
    Top-level package. The headless core (everything except ``anticline.ui``)
    is the project's Python API (PLAN §4.1, principle 6) and must never import
    Qt. Subpackages are added as their stages are implemented; see the layout
    in docs/PLAN.md §4.5.

Conventions (ADR-0004, ADR-0005):
    Right-handed, Z up, millimetres, bed origin at the front-left corner.
    Layers are iso-surfaces of a layer field; toolpaths are one ordered
    sequence of moves, and a layer index is only a label.
"""

__version__ = "0.1.0b2"
