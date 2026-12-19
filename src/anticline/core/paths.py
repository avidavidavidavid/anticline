r"""Where Anticline keeps per-user files.

Context:
    ADR-0008: built-in configs ship inside the package; user copies, presets and
    preferences live in a per-user folder, ``%APPDATA%\Anticline`` on Windows.
    Headless code must not depend on Qt for this (QStandardPaths), so it is resolved
    from the environment here.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

ENV_OVERRIDE = "ANTICLINE_HOME"
"""Environment variable that replaces the per-user folder (tests, portable installs)."""


def user_data_dir(*, environ: Mapping[str, str] | None = None, windows: bool | None = None) -> Path:
    r"""Return the per-user Anticline folder. It is not created here.

    Args:
        environ: Environment to read; defaults to ``os.environ`` (tests pass their own).
        windows: Whether to use Windows rules; defaults to ``os.name == "nt"``.

    Returns:
        ``$ANTICLINE_HOME`` if set (made absolute); otherwise ``%APPDATA%\Anticline`` on Windows,
        ``$XDG_CONFIG_HOME/anticline`` (default ``~/.config/anticline``) elsewhere.
    """
    env = os.environ if environ is None else environ
    on_windows = os.name == "nt" if windows is None else windows
    override = env.get(ENV_OVERRIDE)
    if override:
        return Path(override).expanduser().resolve()
    if on_windows:
        appdata = env.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / "Anticline"
    xdg = env.get("XDG_CONFIG_HOME")
    return (Path(xdg) if xdg else Path.home() / ".config") / "anticline"


def local_data_dir(
    *, environ: Mapping[str, str] | None = None, windows: bool | None = None
) -> Path:
    r"""Return the per-user folder for this computer only (logs). It is not created here.

    Context:
        Security audit F10 (SEC-035): debug logs hold file paths and the user name,
        so they belong in the non-roaming profile, not ``%APPDATA%`` (which follows
        the user to other machines on a domain).

    Returns:
        ``$ANTICLINE_HOME`` if set (tests, portable installs: everything in one
        place); otherwise ``%LOCALAPPDATA%\Anticline`` on Windows,
        ``$XDG_STATE_HOME/anticline`` (default ``~/.local/state/anticline``) elsewhere.
    """
    env = os.environ if environ is None else environ
    on_windows = os.name == "nt" if windows is None else windows
    override = env.get(ENV_OVERRIDE)
    if override:
        return Path(override).expanduser().resolve()
    if on_windows:
        local = env.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / "AppData" / "Local"
        return base / "Anticline"
    state = env.get("XDG_STATE_HOME")
    return (Path(state) if state else Path.home() / ".local" / "state") / "anticline"
