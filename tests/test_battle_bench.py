"""A controlled battle must reject unequal work even if the first frame matches."""

from pathlib import Path
import struct
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import battle_bench


def test_a_late_population_or_camera_change_cannot_pass_as_a_timing_difference(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    header = struct.pack("<8I", 10000000, 120, 12345, 155, 156, 1, 0, 2)
    first = struct.pack("<q12I", 100, 120, 123, 208, 980, 0, 119, 120, 1, 2, 3, 4, 5)
    last = [121, 456, 208, 979, 60, 120, 121, 1, 2, 4, 5, 6]
    a.write_bytes(header + first + struct.pack("<q12I", 200, *last))
    b.write_bytes(header + first + struct.pack("<q12I", 250, *last))
    hz, runs = battle_bench.compare([a, b], 2)
    assert (hz, [run[-1][0] for run in runs]) == (10000000, [200, 250])
    missed = []
    for i in range(len(last)):
        changed = last.copy()
        changed[i] += 1
        b.write_bytes(header + first + struct.pack("<q12I", 250, *changed))
        try:
            battle_bench.compare([a, b], 2)
        except ValueError:
            continue
        missed.append(i)
    assert missed == []


def test_two_equally_short_captures_cannot_be_reported_as_a_complete_battle(tmp_path):
    paths = [tmp_path / name for name in ("a", "b")]
    for path in paths:
        path.write_bytes(struct.pack("<8I", 10000000, 120, 12345, 155, 156, 1, 0, 2)
                         + struct.pack("<q12I", 100, 120, 123, 208, 980, 0, 119, 120, 1, 2, 3, 4, 5))
    with pytest.raises(ValueError, match="incomplete"):
        battle_bench.compare(paths, 2)
