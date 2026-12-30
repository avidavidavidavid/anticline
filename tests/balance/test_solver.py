"""``anticline.balance.solver``: linear programs on a thread that never ends."""

from __future__ import annotations

import re
import threading
from pathlib import Path

import numpy as np
import pytest
from numpy.typing import NDArray

import anticline
from anticline.balance.solver import solve


def arrays(*values: object) -> tuple[NDArray[np.float64], ...]:
    return tuple(np.array(v, dtype=np.float64) for v in values)


def test_the_cheapest_answer_is_found() -> None:
    # x + y = 3 with x <= 2: y costs more, so x is used up first.
    best = solve(*arrays([1.0, 5.0], [[1.0, 1.0]], [3.0], [[0.0, 2.0], [0.0, 9.0]]))
    assert best is not None
    assert best == pytest.approx([2.0, 1.0])
    assert best.dtype == np.float64


def test_none_if_there_is_no_answer() -> None:
    assert solve(*arrays([1.0], [[1.0]], [3.0], [[0.0, 2.0]])) is None


def test_an_error_reaches_the_caller_and_the_next_call_works() -> None:
    with pytest.raises(ValueError, match="A_eq"):
        solve(*arrays([1.0, 1.0], [[1.0]], [1.0], [[0.0, 1.0]]))
    best = solve(*arrays([1.0], [[1.0]], [1.0], [[0.0, 2.0]]))
    assert best == pytest.approx([1.0])


def test_calls_from_many_threads_that_end() -> None:
    """With ``linprog`` called directly, this hung or crashed the process within 200 calls."""
    rng = np.random.default_rng(1)
    good: list[bool] = []

    def call() -> None:
        equal = rng.normal(size=(6, 200))
        right = equal @ np.full(200, 0.1)
        best = solve(rng.random(200), equal, right, np.tile([0.0, 1.0], (200, 1)))
        good.append(best is not None and bool(np.abs(equal @ best - right).max() < 1e-7))

    for _ in range(300):
        thread = threading.Thread(target=call)
        thread.start()
        thread.join(30.0)
        assert not thread.is_alive()
    assert good == [True] * 300
    assert [t.name for t in threading.enumerate()].count("anticline-solver") == 1


def test_calls_at_the_same_time_get_their_own_answers() -> None:
    answers: dict[int, float] = {}

    def call(k: int) -> None:
        best = solve(*arrays([1.0], [[1.0]], [float(k)], [[0.0, 100.0]]))
        assert best is not None
        answers[k] = float(best[0])

    threads = [threading.Thread(target=call, args=(k,)) for k in range(1, 21)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30.0)
    assert answers == pytest.approx({k: float(k) for k in range(1, 21)})


def test_nothing_else_calls_scipys_solver() -> None:
    package = Path(anticline.__file__).parent
    found = [
        path.relative_to(package).as_posix()
        for path in package.rglob("*.py")
        if re.search(r"\b(linprog|milp)\s*\(", path.read_text(encoding="utf-8"))
    ]
    assert found == ["balance/solver.py"]
