"""Large-STEP import benchmark against the 3 s budget (PLAN §6.3, S5 step 6).

Context:
    The S2 baseline (a 10 mm cube) is too small to track the budget. This times the
    whole user-facing path, ``import_file``: worker start-up, STEP parsing,
    tessellation and reading the arrays back. Plain ``pytest`` runs it once,
    untimed. To time it and apply the 20% regression rule::

        uv run pytest <this file> --benchmark-enable --benchmark-autosave
        uv run pytest <this file> --benchmark-enable --benchmark-compare
            --benchmark-compare-fail=mean:20%

    First result (2026-12-05, owner's Windows PC): mean 2.47 s over 3 rounds.

    The print-head STEP (8.1 MB) is the owner's file and stays local until its
    licence is settled, so the test skips when the file is missing.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pytest_benchmark.fixture import BenchmarkFixture

from anticline.io.importer import import_file

LARGE_STEP = "Bambu Labs A1 Mini printhead.STEP"


@pytest.mark.slow
def test_bench_large_step_import(benchmark: BenchmarkFixture, models_dir: Path) -> None:
    path = models_dir / LARGE_STEP
    if not path.is_file():
        pytest.skip(f"{LARGE_STEP} is kept locally, not in the repo")
    # pedantic(): a fixed 3 rounds, as each import takes seconds (it is untyped upstream).
    result = benchmark.pedantic(import_file, args=(path,), rounds=3, iterations=1)  # type: ignore[no-untyped-call]
    assert [b.kind for b in result.bodies] == ["solid"] * 3
    assert sum(len(b.mesh.faces) for b in result.bodies) > 5_000
