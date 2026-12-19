"""Per-run scratch folders: removed on exit, or swept on a later start (SEC-020).

Context:
    The UI keeps copies of imported files and the sources extracted from opened
    projects in one temporary folder per run. A normal exit deletes it; a crash or a
    killed process leaves it behind, so each start sweeps folders that no running
    Anticline owns.

    Ownership is a lock file held open for the whole run. On Windows a file that is
    open in another process cannot be deleted, so "can I delete the lock?" tells a
    live session from a dead one without trusting process ids. On POSIX the same
    file carries an ``flock``.

    ``tempfile.mkdtemp`` creates the folder owner-only (Python 3.13 sets a
    restrictive ACL on Windows; checked 2026-12-05 with ``icacls``: SYSTEM,
    Administrators and OWNER RIGHTS only).
"""

from __future__ import annotations

import itertools
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Final

SESSION_PREFIX: Final = "anticline-session-"
LOCK_NAME: Final = "session.lock"
UNLOCKED_GRACE_S: Final = 3600.0
"""A folder without a lock file may be one that is being created; wait this long."""
MAX_SWEPT: Final = 1000
"""Most candidate folders looked at per sweep."""


class SessionDir:
    """A temporary folder owned by this process until ``close``.

    Attributes:
        path: The folder (``<temp>/anticline-session-XXXX``).
    """

    def __init__(self, base: Path | None = None) -> None:
        """Create the folder and take its lock.

        Args:
            base: Parent folder; the system temp folder if None.

        Raises:
            OSError: If the folder or its lock cannot be created.
        """
        self.path = Path(tempfile.mkdtemp(prefix=SESSION_PREFIX, dir=base))
        self._lock = (self.path / LOCK_NAME).open("wb")
        if sys.platform != "win32":
            import fcntl

            fcntl.flock(self._lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def close(self) -> None:
        """Release the lock and delete the folder (best effort; safe to repeat)."""
        if not self._lock.closed:
            self._lock.close()
        shutil.rmtree(self.path, ignore_errors=True)


def sweep_stale_sessions(base: Path | None = None) -> list[Path]:
    """Delete session folders that no running Anticline owns.

    Args:
        base: Where to look; the system temp folder if None.

    Returns:
        The folders removed.

    Invariants:
        A folder whose lock is held by a live process is never touched. Links and
        junctions are skipped, never followed.
    """
    root = base if base is not None else Path(tempfile.gettempdir())
    removed: list[Path] = []
    try:
        candidates = list(itertools.islice(root.glob(SESSION_PREFIX + "*"), MAX_SWEPT))
    except OSError:
        return removed
    for folder in candidates:
        try:
            if folder.is_symlink() or folder.is_junction() or not folder.is_dir():
                continue
            if _in_use(folder):
                continue
        except OSError:
            continue
        shutil.rmtree(folder, ignore_errors=True)
        removed.append(folder)
    return removed


def _in_use(folder: Path) -> bool:
    lock = folder / LOCK_NAME
    if not lock.exists():
        return time.time() - folder.stat().st_mtime < UNLOCKED_GRACE_S
    if sys.platform == "win32":
        try:
            lock.unlink()  # refused while the owning process holds it open
        except PermissionError:
            return True
        return False
    else:
        import fcntl

        with lock.open("rb") as handle:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
        return False
