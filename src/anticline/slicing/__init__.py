"""Slicing: from placed bodies to a toolpath (S7 onwards).

- ``field``: the layer field (ADR-0005); ``PlanarField`` for now.
- ``geometry``: typed adapter over ``manifold3d`` (solids, sections, offsets).
- ``paths``: walls, rectilinear fill and nearest-neighbour ordering.
- ``planner``: puts it together into one ``Toolpath`` for a plate.
"""
