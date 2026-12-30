"""Run an import or export worker as a contained child process (SEC-013).

Context:
    The workers parse untrusted files, so the parent must survive whatever
    it does. ``run_contained`` adds the limits the security audit asked for:

    - **the real interpreter, not the venv launcher**: ``sys._base_executable`` with
      ``-I -S`` and only this environment's site-packages added, so the process we
      start is the one doing the work (no grandchild escapes the limits) and no
      globally installed packages can shadow ours;
    - **memory cap and tree kill**: on Windows a Job Object with a per-process memory
      limit and kill-on-close; elsewhere ``RLIMIT_AS``;
    - **bounded output**: stdin and stdout are discarded and stderr goes to a file whose
      tail is read back, never an unbounded pipe;
    - **quiet and minimal**: no console window, a small explicit environment, the
      temporary folder as working directory;
    - a hard timeout, and a ``cancel`` event that stops the worker at once;
    - optionally a cap on what it writes into its folder, so it can't fill the disk.

    Packaging note (S20): a frozen exe needs its own worker entry; this module assumes
    a normal Python installation or virtual environment.
"""

from __future__ import annotations

import contextlib
import ctypes
import importlib
import os
import shutil
import site
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

DEFAULT_MEMORY_LIMIT: Final = 6 << 30
"""Most memory one worker may commit (6 GiB)."""
POLL_S: Final = 0.2
"""How often a running worker's ``cancel`` event is looked at, seconds."""
CLEANUP_S: Final = 1.0
"""How long deleting a worker's folder is tried, seconds."""
STDERR_TAIL_BYTES: Final = 4096

_BOOTSTRAP: Final = (
    "import os, site, sys\n"
    "for p in sys.argv[1].split(os.pathsep):\n"
    "    if p:\n"
    "        site.addsitedir(p)\n"
    "module = __import__(sys.argv[2], fromlist=['main'])\n"
    "raise SystemExit(module.main(sys.argv[3:]))\n"
)

_SAFE_ENV_KEYS: Final = (
    "SYSTEMROOT",
    "WINDIR",
    "PATH",
    "TEMP",
    "TMP",
    "USERPROFILE",
    "HOME",
    "LANG",
)


class WorkerTimeoutError(Exception):
    """The worker ran longer than allowed and was killed."""


class WorkerCancelledError(Exception):
    """``cancel`` was set while the worker ran; it was killed."""


class WorkerOutputError(Exception):
    """The worker wrote more than it may and was killed."""


@dataclass(frozen=True, slots=True)
class WorkerResult:
    """How the worker ended.

    Attributes:
        returncode: The process exit code.
        stderr_tail: The last ``STDERR_TAIL_BYTES`` of its error output, decoded.
    """

    returncode: int
    stderr_tail: str


FROZEN_WORKER_FLAG: Final = "--anticline-worker"
"""First argument that makes a packaged ``Anticline.exe`` run a worker (S25)."""
FROZEN_WORKER_MODULES: Final = frozenset(
    {"anticline.io.export_worker", "anticline.io.import_worker"}
)
"""The only modules a packaged build will run as a worker (an allow-list)."""


def worker_command(module: str, args: Sequence[str]) -> list[str]:
    """The argv that runs ``module.main(args)`` in an isolated base interpreter.

    Args:
        module: Dotted module name with a ``main(argv) -> int`` function.
        args: Arguments for ``main``.

    Context:
        A PyInstaller build (S25, coworker release) has no Python interpreter to
        run ``-c`` with: ``sys.executable`` is ``Anticline.exe``. It then runs
        itself with ``FROZEN_WORKER_FLAG``, and ``anticline.__main__`` hands the
        allow-listed module to ``run_frozen_worker``. The containment (job
        limits, minimal environment) is applied by the caller either way.
    """
    if getattr(sys, "frozen", False):
        return [sys.executable, FROZEN_WORKER_FLAG, module, *args]
    base = getattr(sys, "_base_executable", None) or sys.executable
    site_dirs = os.pathsep.join(p for p in site.getsitepackages() if Path(p).is_dir())
    return [base, "-I", "-S", "-c", _BOOTSTRAP, site_dirs, module, *args]


def run_frozen_worker(argv: Sequence[str]) -> int:
    """Run an allow-listed worker module inside a packaged build (S25).

    Args:
        argv: The module name, then its arguments.

    Returns:
        The worker's exit code, or 2 for a module that isn't allow-listed.
    """
    if not argv or argv[0] not in FROZEN_WORKER_MODULES:
        _stderr("anticline: not a worker module\n")
        return 2
    try:
        module = importlib.import_module(argv[0])
        result: int = module.main(list(argv[1:]))
    except BaseException:
        # A windowed build would otherwise show PyInstaller's "Unhandled
        # exception" dialog, and the hidden worker would hang until its timeout
        # (SEC-046 review). The parent reads the traceback from stderr.
        _stderr(traceback.format_exc())
        return 1
    return result


def _stderr(text: str) -> None:
    """Write to stderr if this process has one (a windowed build may not)."""
    stream = sys.stderr if sys.stderr is not None else sys.__stderr__
    if stream is not None:
        stream.write(text)
        stream.flush()


def _minimal_env() -> dict[str, str]:
    """The few variables a worker needs, and one thread for numpy's linear algebra.

    With a thread per core, OpenBLAS alone set aside about 0.8 GiB on a 32-core machine,
    in workers that never use it (2026-12-26).
    """
    kept = {k: v for k, v in os.environ.items() if k.upper() in _SAFE_ENV_KEYS}
    return kept | {"OPENBLAS_NUM_THREADS": "1"}


class _IoCounters(ctypes.Structure):
    _fields_ = (
        ("read_ops", ctypes.c_ulonglong),
        ("write_ops", ctypes.c_ulonglong),
        ("other_ops", ctypes.c_ulonglong),
        ("read_bytes", ctypes.c_ulonglong),
        ("write_bytes", ctypes.c_ulonglong),
        ("other_bytes", ctypes.c_ulonglong),
    )


class _BasicLimits(ctypes.Structure):
    _fields_ = (
        ("per_process_user_time", ctypes.c_int64),
        ("per_job_user_time", ctypes.c_int64),
        ("limit_flags", ctypes.c_uint32),
        ("min_working_set", ctypes.c_size_t),
        ("max_working_set", ctypes.c_size_t),
        ("active_process_limit", ctypes.c_uint32),
        ("affinity", ctypes.c_size_t),
        ("priority_class", ctypes.c_uint32),
        ("scheduling_class", ctypes.c_uint32),
    )


class _ExtendedLimits(ctypes.Structure):
    """JOBOBJECT_EXTENDED_LIMIT_INFORMATION (Win32)."""

    _fields_ = (
        ("basic", _BasicLimits),
        ("io", _IoCounters),
        ("process_memory_limit", ctypes.c_size_t),
        ("job_memory_limit", ctypes.c_size_t),
        ("peak_process_memory", ctypes.c_size_t),
        ("peak_job_memory", ctypes.c_size_t),
    )


class _WindowsJob:
    """A Job Object that caps memory and kills its processes when closed."""

    _EXTENDED_LIMIT_INFORMATION = 9
    _LIMIT_PROCESS_MEMORY = 0x100
    _LIMIT_DIE_ON_UNHANDLED_EXCEPTION = 0x400
    _LIMIT_KILL_ON_JOB_CLOSE = 0x2000

    def __init__(self, memory_limit: int) -> None:
        kernel32 = getattr(ctypes, "WinDLL")("kernel32", use_last_error=True)  # noqa: B009 - Windows-only API
        self._k = kernel32
        self._k.CreateJobObjectW.restype = ctypes.c_void_p
        self._k.SetInformationJobObject.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_uint32,
        ]
        self._k.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        self._k.TerminateJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        self._k.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = self._k.CreateJobObjectW(None, None)
        if not handle:
            raise OSError(ctypes.get_last_error(), "CreateJobObjectW failed")
        self.handle: int = handle
        info = _ExtendedLimits()
        info.basic.limit_flags = (
            self._LIMIT_PROCESS_MEMORY
            | self._LIMIT_KILL_ON_JOB_CLOSE
            | self._LIMIT_DIE_ON_UNHANDLED_EXCEPTION
        )
        info.process_memory_limit = memory_limit
        if not self._k.SetInformationJobObject(
            self.handle, self._EXTENDED_LIMIT_INFORMATION, ctypes.byref(info), ctypes.sizeof(info)
        ):
            self.close()
            raise OSError(ctypes.get_last_error(), "SetInformationJobObject failed")

    def assign(self, process: subprocess.Popen[bytes]) -> None:
        handle = getattr(process, "_handle", None)
        if handle is None or not self._k.AssignProcessToJobObject(self.handle, int(handle)):
            raise OSError(ctypes.get_last_error(), "AssignProcessToJobObject failed")

    def kill_all(self) -> None:
        self._k.TerminateJobObject(self.handle, 1)

    def close(self) -> None:
        if self.handle:
            self._k.CloseHandle(self.handle)  # kill-on-close ends anything still running
            self.handle = 0


def _posix_limits(memory_limit: int) -> Callable[[], None]:
    def apply() -> None:  # pragma: no cover - runs in the child on POSIX only
        resource = importlib.import_module("resource")
        resource.setrlimit(resource.RLIMIT_AS, (memory_limit, memory_limit))

    return apply


@contextlib.contextmanager
def working_folder(prefix: str, base: Path | None = None) -> Iterator[Path]:
    """A temporary folder for one worker, deleted afterwards.

    Context:
        Windows lets go of a killed worker's files a moment after the process has ended
        (0.03 s measured), so deleting is tried again for up to ``CLEANUP_S``. Whatever
        is still held then stays behind.

    Args:
        prefix: Start of the folder's name.
        base: Where to make it; None for the system's temporary folder.
    """
    folder = Path(tempfile.mkdtemp(prefix=prefix, dir=base))
    try:
        yield folder
    finally:
        end = time.monotonic() + CLEANUP_S
        while folder.exists():
            shutil.rmtree(folder, ignore_errors=True)
            if time.monotonic() >= end:
                break
            if folder.exists():
                time.sleep(0.02)


def _folder_bytes(folder: Path) -> int:
    """Size of the files directly in ``folder``, bytes (a file that just went counts as 0)."""
    total = 0
    for path in folder.iterdir():
        try:
            total += path.lstat().st_size
        except OSError:
            continue
    return total


def _wait(
    process: subprocess.Popen[bytes],
    timeout_s: float,
    cancel: threading.Event | None,
    folder: Path,
    max_folder_bytes: int | None,
) -> int:
    """The exit code of ``process``; raises when it goes over a limit or ``cancel`` is set."""
    end = time.monotonic() + timeout_s
    code: int | None = None
    while code is None:
        try:
            code = process.wait(timeout=max(0.0, min(POLL_S, end - time.monotonic())))
        except subprocess.TimeoutExpired:
            if cancel is not None and cancel.is_set():
                raise WorkerCancelledError("stopped by the user") from None
            if time.monotonic() >= end:
                raise WorkerTimeoutError(f"stopped after {timeout_s:g} s") from None
        # Also once more after it ended: it may have written the most in its last moments.
        if max_folder_bytes is not None and _folder_bytes(folder) > max_folder_bytes:
            raise WorkerOutputError(f"wrote more than {max_folder_bytes} bytes")
    return code


def run_contained(
    command: Sequence[str],
    *,
    cwd: Path,
    timeout_s: float,
    memory_limit: int = DEFAULT_MEMORY_LIMIT,
    cancel: threading.Event | None = None,
    max_folder_bytes: int | None = None,
) -> WorkerResult:
    """Run ``command`` with a memory cap, a timeout and bounded output.

    Args:
        command: Full argv (``worker_command``); no shell is involved.
        cwd: Working directory (the import's temporary folder); stderr is written there.
        timeout_s: Longest the process may run.
        memory_limit: Most memory it may commit, bytes.
        cancel: Set it to stop the process early.
        max_folder_bytes: Most it may write into ``cwd``, looked at every ``POLL_S``
            seconds and when it ends, so a little more can land there. None for no limit.

    Returns:
        The exit code and the tail of its error output.

    Raises:
        WorkerTimeoutError: If it ran longer than ``timeout_s`` (it is killed first).
        WorkerCancelledError: If ``cancel`` was set (it is killed first).
        WorkerOutputError: If it wrote more than ``max_folder_bytes`` (it is killed first).
        OSError: If the process cannot be started or contained.
    """
    stderr_path = cwd / "worker.stderr"
    windows = os.name == "nt"
    job = _WindowsJob(memory_limit) if windows else None
    try:
        with stderr_path.open("wb") as stderr_file:
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if windows else 0
            process = subprocess.Popen(  # noqa: S603 - fixed argv built by worker_command, no shell
                list(command),
                cwd=cwd,
                env=_minimal_env(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=stderr_file,
                creationflags=creationflags,
                preexec_fn=None if windows else _posix_limits(memory_limit),
            )
            if job is not None:
                try:
                    job.assign(process)
                except OSError:
                    process.kill()
                    process.wait()
                    raise
            try:
                returncode = _wait(process, timeout_s, cancel, cwd, max_folder_bytes)
            except BaseException:  # out of time, cancelled, or Ctrl+C
                if job is not None:
                    job.kill_all()
                process.kill()
                process.wait()
                raise
    finally:
        if job is not None:
            job.close()
    with stderr_path.open("rb") as f:
        size = f.seek(0, os.SEEK_END)
        f.seek(max(0, size - STDERR_TAIL_BYTES))
        tail = f.read().decode("utf-8", "replace")
    return WorkerResult(returncode, tail)
