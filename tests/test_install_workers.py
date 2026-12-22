"""How many workers the install starts by default."""

import pytest

from wozmod.install import GIB, default_workers


@pytest.mark.parametrize(("cpus", "total", "available", "workers"), [
    (16, 46 * GIB, 32 * GIB, 15),
    (8, 8 * GIB, 6 * GIB, 7),
    (16, 8 * GIB, 5 * GIB, 9),
    (16, 8 * GIB, 7 * GIB // 2, 1),
    (16, 7 * GIB, 17 * GIB // 4, 3),
    (16, 16 * GIB, 13 * GIB // 2, 5),
    (4, 32 * GIB, 30 * GIB, 3),
    (1, 32 * GIB, 30 * GIB, 1),
])
def test_default_workers_leave_a_core_and_a_quarter_of_ram_free(cpus, total, available, workers):
    """Bug: the headroom or the install's own need is left out of the budget (too many workers on a small PC), a
    worker is charged more than the thread and ffmpeg it adds (three workers, not nine, with 5 GiB free), the first
    worker is charged twice, the 2 GiB floor or the quarter is dropped, or the free core is not kept. The rows are
    by hand: available RAM less the headroom (a quarter, at least 2 GiB) less 2 GiB for the install."""
    assert default_workers(cpus, (total, available)) == workers


def test_unknown_memory_falls_back_to_the_core_limit():
    assert default_workers(8, None) == 7
