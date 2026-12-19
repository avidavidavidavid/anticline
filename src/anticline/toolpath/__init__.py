"""The toolpath IR: one ordered sequence of moves (ADR-0005, PLAN §4.3).

Everything between slicing and G-code speaks this format: the planner builds it,
the preview draws it, the validator checks it and the post-processor turns it into
G-code. See ``toolpath.ir`` for the conventions.
"""

from anticline.toolpath.ir import Feature, Toolpath, ToolpathBuilder, bead_area

__all__ = ["Feature", "Toolpath", "ToolpathBuilder", "bead_area"]
