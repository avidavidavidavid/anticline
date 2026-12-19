"""S25: a packaged build re-runs itself as the import worker (allow-listed modules only)."""

from __future__ import annotations

import sys

import pytest

from anticline import __main__ as entry
from anticline.io.worker_process import (
    FROZEN_WORKER_FLAG,
    run_frozen_worker,
    worker_command,
)


def test_unfrozen_command_runs_an_isolated_interpreter() -> None:
    command = worker_command("anticline.io.import_worker", ["a", "b", "Z"])
    assert command[1:3] == ["-I", "-S"]


def test_frozen_command_reruns_the_exe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    command = worker_command("anticline.io.import_worker", ["a", "b", "Z"])
    assert command == [
        sys.executable,
        FROZEN_WORKER_FLAG,
        "anticline.io.import_worker",
        "a",
        "b",
        "Z",
    ]


def test_only_allow_listed_modules_run() -> None:
    assert run_frozen_worker(["os"]) == 2
    assert run_frozen_worker([]) == 2


def test_allow_listed_module_gets_its_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []

    class _Fake:
        @staticmethod
        def main(argv: list[str]) -> int:
            seen.append(argv)
            return 0

    monkeypatch.setattr("importlib.import_module", lambda _name: _Fake)
    assert run_frozen_worker(["anticline.io.import_worker", "x", "y", "Z"]) == 0
    assert seen == [["x", "y", "Z"]]


def test_the_flag_is_ignored_when_not_frozen(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[list[str]] = []

    def fake_ui(argv: list[str]) -> int:
        called.append(list(argv))
        return 0

    monkeypatch.setattr("anticline.ui.app.main", fake_ui)
    assert entry.main([FROZEN_WORKER_FLAG, "os"]) == 0
    assert called == [[FROZEN_WORKER_FLAG, "os"]]  # went to the UI, not a worker
