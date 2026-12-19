"""Tests for per-run session folders and the stale-folder sweep (SEC-020)."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from anticline.core.session_dir import (
    LOCK_NAME,
    SESSION_PREFIX,
    UNLOCKED_GRACE_S,
    SessionDir,
    sweep_stale_sessions,
)


def test_session_folder_is_created_locked_and_removed(tmp_path: Path) -> None:
    session = SessionDir(tmp_path)
    assert session.path.parent == tmp_path
    assert session.path.name.startswith(SESSION_PREFIX)
    assert (session.path / LOCK_NAME).is_file()
    (session.path / "copy.step").write_bytes(b"x")
    session.close()
    assert not session.path.exists()
    session.close()  # safe to repeat


def test_sweep_leaves_a_live_session_alone(tmp_path: Path) -> None:
    session = SessionDir(tmp_path)
    try:
        (session.path / "copy.step").write_bytes(b"x")
        assert sweep_stale_sessions(tmp_path) == []
        assert (session.path / "copy.step").is_file()
        assert (session.path / LOCK_NAME).is_file()
    finally:
        session.close()


def test_sweep_removes_a_crashed_session(tmp_path: Path) -> None:
    session = SessionDir(tmp_path)
    (session.path / "copy.step").write_bytes(b"x")
    session._lock.close()  # what a crash leaves: the folder, with nobody holding the lock
    assert sweep_stale_sessions(tmp_path) == [session.path]
    assert not session.path.exists()


def test_unlocked_folders_get_a_grace_period(tmp_path: Path) -> None:
    young = tmp_path / f"{SESSION_PREFIX}young"
    old = tmp_path / f"{SESSION_PREFIX}old"
    young.mkdir()
    old.mkdir()
    past = time.time() - UNLOCKED_GRACE_S - 60
    os.utime(old, (past, past))
    assert sweep_stale_sessions(tmp_path) == [old]
    assert young.is_dir()


def test_sweep_ignores_other_names_and_files(tmp_path: Path) -> None:
    other = tmp_path / "someone-else"
    other.mkdir()
    (tmp_path / f"{SESSION_PREFIX}file").write_text("not a folder")
    assert sweep_stale_sessions(tmp_path) == []
    assert other.is_dir()


def test_sweep_never_follows_links(tmp_path: Path) -> None:
    target = tmp_path / "keep"
    target.mkdir()
    (target / "precious.txt").write_text("x")
    os.utime(target, (0, 0))  # old enough to sweep, if it were followed
    try:
        (tmp_path / f"{SESSION_PREFIX}link").symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("creating symlinks needs developer mode or admin rights here")
    assert sweep_stale_sessions(tmp_path) == []
    assert (target / "precious.txt").is_file()


def test_missing_base_folder_is_harmless(tmp_path: Path) -> None:
    assert sweep_stale_sessions(tmp_path / "nowhere") == []
