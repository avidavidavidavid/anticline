"""Shared fixtures for the G-code writer tests: the dev cube, sliced once per session."""

from __future__ import annotations

import pytest

from anticline.machine.config import MachineConfig
from anticline.machine.configfile import builtin_machine_configs
from anticline.model.project import Plate
from anticline.post.bambu import GcodeResult, PostSettings, generate_gcode
from anticline.slicing.planner import SliceSettings, slice_plate
from anticline.toolpath.ir import Toolpath
from anticline.ui.startup import load_dev_models


@pytest.fixture(scope="session")
def a1_mini() -> MachineConfig:
    """The built-in Bambu A1 mini machine config."""
    return builtin_machine_configs()["bambu_a1_mini"]


@pytest.fixture(scope="session")
def cube_toolpath() -> Toolpath:
    """The 10 mm dev cube sliced with default settings (50 layers)."""
    cube = load_dev_models()[0][0]
    return slice_plate(Plate(bodies=(cube,)), SliceSettings()).toolpath


@pytest.fixture(scope="session")
def cube_result(cube_toolpath: Toolpath, a1_mini: MachineConfig) -> GcodeResult:
    """G-code for the cube with default post settings on textured PEI."""
    return generate_gcode(
        cube_toolpath, machine=a1_mini, settings=PostSettings(), plate_type="textured_pei"
    )
