"""What the app loads before the window opens: configs and the test models.

Context:
    Kept free of Qt so it is easy to test. Configs come from the user's folder with a
    fallback to the built-ins (a broken user file must never stop the app starting);
    problems are returned as messages for the window to show.

    Until import exists (S5) the app shows the owner's test models from the repo's
    ``3d_models/`` folder (owner decision 2026-12-05). They are trusted fixtures, so
    tessellating them in-process is acceptable (SEC-005); in an installed build the
    folder is absent and the plate starts empty.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from anticline.io.step_mesh import StepReadError, read_cad_shape, tessellate_shape
from anticline.machine.config import MachineConfig, SystemConfig
from anticline.machine.configfile import (
    MachineLibrary,
    default_machine_id,
    load_printers,
    machine_for,
    refresh_builtin_copies,
)
from anticline.model.body import Body, SourceRef, body_from_mesh
from anticline.model.placement import set_position
from anticline.model.project import Plate, Project
from anticline.settings.catalog import BUILTIN_CATALOG
from anticline.settings.library import PresetLibrary, load_preset_library
from anticline.settings.prefs import UserPrefs, load_prefs

DEV_MODELS_DIR: Final = Path(__file__).resolve().parents[3] / "3d_models"
"""The repo's test-model folder (only present in a source checkout)."""

DEV_MODELS: Final = (
    ("10 mm orientation cube", "10mm_Orientation_Test_Cube.STEP", (60.0, 90.0)),
    ("Sloped roof test piece", "Sloped_roof_test_piece.STEP", (115.0, 90.0)),
)
"""(name, file, plate position x/y mm) of the models shown at start-up."""


@dataclass(frozen=True, slots=True)
class Startup:
    """Everything the main window needs.

    Attributes:
        library: Available machine configs.
        system: The system config in use (user's or built-in).
        machine_id: The selected system-config machine id.
        project: The document: one plate with the start-up bodies.
        presets: Built-in and user presets.
        prefs: Per-user preferences (pins, Advanced, selected presets).
        user_dir: Where user files are saved, or None (nothing is saved).
        warnings: Messages for the user (bad config, preset or prefs files, models).
    """

    library: MachineLibrary
    system: SystemConfig
    machine_id: str
    project: Project
    presets: PresetLibrary
    prefs: UserPrefs
    user_dir: Path | None = None
    warnings: tuple[str, ...] = field(default_factory=tuple)

    @property
    def machine(self) -> MachineConfig:
        """The selected machine's config."""
        return machine_for(self.system, self.machine_id, self.library.configs)


def load_dev_models(folder: Path = DEV_MODELS_DIR) -> tuple[tuple[Body, ...], tuple[str, ...]]:
    """Load the start-up test models that exist in ``folder`` as placed bodies.

    Context:
        Trusted repo fixtures, read in-process (SEC-005); user files always go through
        ``io.importer``. Each body keeps its CAD face ids (lay flat) and is centred on
        its ``DEV_MODELS`` position, resting on the plate.

    Returns:
        (bodies, warnings); a missing folder gives no bodies and no warning.
    """
    if not folder.is_dir():
        return (), ()
    bodies: list[Body] = []
    warnings: list[str] = []
    for index, (name, filename, (x, y)) in enumerate(DEV_MODELS, start=1):
        path = folder / filename
        try:
            mesh, face_ids = tessellate_shape(read_cad_shape(path))
        except StepReadError as exc:
            warnings.append(f"Could not show the test model {filename}: {exc}")
            continue
        body = body_from_mesh(
            f"body-{index}", name, mesh, face_ids=face_ids, source=SourceRef(filename)
        )
        bodies.append(set_position(body, x, y, 0.0))
    return tuple(bodies), tuple(warnings)


def load_startup(user_dir: Path | None, *, with_models: bool = True) -> Startup:
    """Load configs, presets and prefs (falling back to built-ins on any error) and models.

    Args:
        user_dir: The per-user folder (``core.paths.user_data_dir()``), or None.
        with_models: Load the repo's test models.

    Returns:
        The start-up state. Never raises for user-file problems; see ``warnings``.
    """
    # Built-in printers are refreshed in the user's folder every start-up; edits to
    # them are kept as new printers first (owner, 2026-12-06).
    warnings = refresh_builtin_copies(user_dir) if user_dir is not None else []
    library, system, printer_warnings = load_printers(user_dir)
    warnings += printer_warnings
    presets = load_preset_library(BUILTIN_CATALOG, user_dir)
    warnings.extend(f"Skipped a preset: {e}" for e in presets.errors)
    prefs, prefs_warnings = load_prefs(user_dir)
    warnings.extend(prefs_warnings)
    bodies: tuple[Body, ...] = ()
    if with_models:
        bodies, model_warnings = load_dev_models()
        warnings.extend(model_warnings)
    machine_id = default_machine_id(system)
    project = Project(plates=(Plate(bodies=bodies),), machine_id=machine_id)
    return Startup(
        library,
        system,
        machine_id,
        project,
        presets,
        prefs,
        user_dir,
        tuple(warnings),
    )
