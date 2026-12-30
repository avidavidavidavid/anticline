"""``working_folder`` and the output cap of ``run_contained`` (security review, 2026-12-30)."""

from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from anticline.io import worker_process
from anticline.io.worker_process import (
    CLEANUP_S,
    WorkerOutputError,
    run_contained,
    working_folder,
)


def _base_python(code: str) -> list[str]:
    base = getattr(sys, "_base_executable", None) or sys.executable
    return [base, "-I", "-S", "-c", code]


# --------------------------------------------------------------------------- working_folder
def test_the_folder_is_made_in_the_base_with_the_prefix_and_deleted_after(tmp_path: Path) -> None:
    with working_folder("anticline-test-", tmp_path) as folder:
        assert folder.is_dir()
        assert folder.parent == tmp_path
        assert folder.name.startswith("anticline-test-")
        (folder / "a" / "b").mkdir(parents=True)
        (folder / "a" / "b" / "file").write_text("x")
    assert list(tmp_path.iterdir()) == []


def _fail_inside(base: Path) -> None:
    with working_folder("p-", base) as folder:
        (folder / "file").write_text("x")
        raise RuntimeError("boom")


def test_the_folder_is_deleted_after_an_exception_too(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="boom"):
        _fail_inside(tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_without_a_base_it_is_in_the_system_temporary_folder() -> None:
    import tempfile

    with working_folder("anticline-test-") as folder:
        assert folder.parent == Path(tempfile.gettempdir())
        assert folder.is_dir()
    assert not folder.exists()


def test_two_folders_are_different(tmp_path: Path) -> None:
    with working_folder("p-", tmp_path) as a, working_folder("p-", tmp_path) as b:
        assert a != b


def test_deleting_is_tried_again_while_something_still_holds_a_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = shutil.rmtree
    calls: list[int] = []

    def held_for_three_tries(path: Any, ignore_errors: bool = False) -> None:
        calls.append(1)
        if len(calls) > 3:
            real(path, ignore_errors=ignore_errors)

    monkeypatch.setattr(shutil, "rmtree", held_for_three_tries)
    with working_folder("p-", tmp_path):
        pass
    assert len(calls) == 4
    assert list(tmp_path.iterdir()) == []


def test_it_gives_up_after_cleanup_s_without_raising(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(worker_process, "CLEANUP_S", 0.2)
    monkeypatch.setattr(shutil, "rmtree", lambda *_a, **_k: None)
    started = time.monotonic()
    with working_folder("p-", tmp_path) as folder:
        pass
    assert 0.15 < time.monotonic() - started < 3.0
    assert folder.exists()  # whatever is still held stays behind


def test_giving_up_does_not_hide_the_exception_of_the_body(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(worker_process, "CLEANUP_S", 0.05)
    monkeypatch.setattr(shutil, "rmtree", lambda *_a, **_k: None)
    with pytest.raises(RuntimeError, match="boom"):
        _fail_inside(tmp_path)


def test_cleanup_time_is_short() -> None:
    assert 0 < CLEANUP_S <= 5


def test_a_folder_that_is_already_gone_is_fine(tmp_path: Path) -> None:
    with working_folder("p-", tmp_path) as folder:
        shutil.rmtree(folder)
    assert list(tmp_path.iterdir()) == []


# ---------------------------------------------------------------------- max_folder_bytes
@pytest.mark.slow
def test_a_worker_that_writes_too_much_is_stopped_and_killed(tmp_path: Path) -> None:
    code = (
        "import time\n"
        "while True:\n"
        "    open('big', 'ab').write(b'x' * 100_000)\n"
        "    time.sleep(0.01)\n"
    )
    with pytest.raises(WorkerOutputError, match="more than 300000 bytes"):
        run_contained(_base_python(code), cwd=tmp_path, timeout_s=60.0, max_folder_bytes=300_000)
    size = (tmp_path / "big").stat().st_size
    assert size > 300_000
    time.sleep(0.5)
    assert (tmp_path / "big").stat().st_size == size, "the worker is still running"


@pytest.mark.slow
def test_a_worker_that_wrote_too_much_just_before_it_ended_is_refused(tmp_path: Path) -> None:
    code = "open('big', 'wb').write(b'x' * 2_000_000)"  # done long before the first look
    with pytest.raises(WorkerOutputError, match="more than 300000 bytes"):
        run_contained(_base_python(code), cwd=tmp_path, timeout_s=30.0, max_folder_bytes=300_000)


@pytest.mark.slow
def test_a_worker_that_stays_under_the_cap_is_not_stopped(tmp_path: Path) -> None:
    code = "open('small', 'wb').write(b'x' * 1000)"
    result = run_contained(
        _base_python(code), cwd=tmp_path, timeout_s=30.0, max_folder_bytes=100_000
    )
    assert result.returncode == 0
    assert (tmp_path / "small").stat().st_size == 1000


@pytest.mark.slow
def test_without_a_cap_nothing_is_counted(tmp_path: Path) -> None:
    code = "open('more', 'wb').write(b'x' * 2_000_000)"
    assert run_contained(_base_python(code), cwd=tmp_path, timeout_s=30.0).returncode == 0


@pytest.mark.slow
def test_the_cap_does_not_hide_a_timeout(tmp_path: Path) -> None:
    from anticline.io.worker_process import WorkerTimeoutError

    with pytest.raises(WorkerTimeoutError):
        run_contained(
            _base_python("import time; time.sleep(30)"),
            cwd=tmp_path,
            timeout_s=1.0,
            max_folder_bytes=1_000_000,
        )


def test_the_folder_size_counts_the_files_in_it(tmp_path: Path) -> None:
    (tmp_path / "a").write_bytes(b"x" * 10)
    (tmp_path / "b").write_bytes(b"y" * 5)
    assert worker_process._folder_bytes(tmp_path) == 15
