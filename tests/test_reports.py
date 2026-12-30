"""Player reports must never copy untrusted text or a different run."""

import struct

import pytest

from wozmod.install import INPUTS, InstallError, reports
from wozmod.__main__ import main


def test_one_session_excludes_private_text_and_torn_events(tmp_path):
    game = tmp_path / "wozmod"
    game.mkdir()
    data = bytearray(272 * 64)

    def put(slot, seq, kind, *values):
        struct.pack_into("<16I", data, slot * 64, seq, 500, kind, *values, *[0] * (12 - len(values)), seq)

    put(0, 1, 1, 0x574f5a01, 0, 3, 1)
    put(2, 2, 3, 0, 1234, 5678)
    put(4, 3, 5, 1920, 1080, 3, 165)
    put(5, 5, 6, 7, 2, 107)
    put(6, 6, 7, 107, 11, 14, 16, 1, 96, 96, 96, 0)
    put(8, 9, 9, 0xc0000005, 3, 0x14408f, 0, 0)
    put(17, 7, 19, 1, 2, 0, 107)
    put(18, 4, 17, 3, 42)
    put(19, 8, 18, 999)
    data[19 * 64 + 60] = 0
    data[-32:] = b"UNTRUSTED_TEXT!".ljust(32)
    (game / "session.bin").write_bytes(data)
    (game / "runtime.log").write_text("UNTRUSTED_TEXT", encoding="ascii")
    (game / "previous.bin").write_bytes(b"UNTRUSTED_TEXT")
    output = tmp_path / "out.txt"
    assert main(["report", "--game", str(tmp_path), "--output", str(output)]) == 0
    text = output.read_text(encoding="ascii")
    assert "0xc0000005" in text and "system-d3d9" in text and "0x14408f" in text and "read" in text
    summary, details = text.split("Technical details")
    assert summary.startswith("Game crashed after less than a second")
    assert "Pause menu, stage 107" in summary and "Player 1: character ID 14" in summary
    assert "Player 2" not in summary and "1920 x 1080 at 165 FPS" in summary
    assert details.index("row=42") < details.index("transition from=1")
    assert "1920" not in reports.read(tmp_path, "session", hardware=False)
    assert "character ID" not in reports.read(tmp_path, "session", gameplay=False)
    assert "UNTRUSTED_TEXT" not in text and "999" not in text
    assert "vendor=1234" in text
    short = reports.read(tmp_path, "session", hardware=False, gameplay=False)
    assert "1234" not in short and "107" not in short and "row=" not in short
    put(5, 10, 6, 2, 2, 108)
    data[8 * 64 + 60] = 0
    (game / "session.bin").write_bytes(data)
    summary = reports.read(tmp_path, "session").split("Technical details")[0]
    assert summary.startswith("No exit recorded") and "Battle, stage 108" in summary
    assert "Player 1" not in summary and "crashed" not in summary
    assert not reports.read(tmp_path, "previous")
    assert main(["report", "--game", str(tmp_path), "--output", str(output)]) == 1


def test_failure_never_exports_exception_or_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(reports.remembered, "settings_path", lambda: tmp_path / "setup.json")
    reports.failure("install", ["check"], PermissionError("UNTRUSTED_TEXT"))
    text = reports.read(None, "setup")
    assert "check" in text and "permission" in text and "UNTRUSTED_TEXT" not in text
    reports.failure("install", ["check"], InstallError(f"{INPUTS['game'].label}: UNTRUSTED_TEXT movie200: another mod changed"))
    text = reports.read(None, "setup")
    assert (tmp_path / "setup-failure.txt").read_text(encoding="ascii") == text
    assert "input=game" in text and "changed-movie200" in text and "UNTRUSTED_TEXT" not in text
    (tmp_path / "failure.txt").write_text("install check UNTRUSTED_TEXT", encoding="ascii")
    assert not reports.read(None, "setup")


def test_setup_result_cannot_impersonate_an_earlier_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(reports.remembered, "settings_path", lambda: tmp_path / "setup.json")
    with pytest.raises(FileNotFoundError), reports.track("install", None):
        raise FileNotFoundError("UNTRUSTED_TEXT")
    with reports.track("install", None):
        pass
    assert "missing" in reports.read(None, "setup")


def test_private_request_can_be_cancelled_without_reading_a_dump(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert main(["private-dump"]) == 0
    folder = tmp_path / "wozmod"
    marker = folder / "request.once"
    assert marker.is_file()
    dump = folder / "private.dmp"
    dump.write_bytes(b"UNTRUSTED_TEXT")
    assert not reports.read(tmp_path, "private")
    assert main(["private-dump", "--cancel"]) == 0
    assert not marker.exists() and dump.read_bytes() == b"UNTRUSTED_TEXT"


def test_menu_and_results_survive_without_a_stage_and_torn_transitions_stay_private(tmp_path):
    folder = tmp_path / "wozmod"
    folder.mkdir()
    data = bytearray(400 * 64)

    def put(slot, seq, ms, kind, fields, complete=True):
        struct.pack_into("<16I", data, slot * 64, seq, ms, kind, *fields, *[0] * (12 - len(fields)), seq if complete else 0)

    put(0, 1, 0, 1, [0x574f5a01, 0, 4, 0, 1, 2026, 12, 5, 14, 30, 10, 125])
    put(5, 12, 61000, 6, [10, 2, 0xffffffff])
    put(272, 2, 30, 19, [0xffffffff, 0, 0, 0xffffffff])
    put(273, 3, 1000, 30, [7, 1920, 1080, 1, *[0] * 7, 1])
    put(274, 4, 50000, 17, [2, 98765], complete=False)
    put(275, 11, 61000, 19, [2, 10, 2, 0xffffffff, *[0] * 7, 3])
    (folder / "session.bin").write_bytes(data)
    text = reports.read(tmp_path, "session")
    assert "Started 2026-12-05 14:30:10.125 UTC" in text and "Last recorded scene: Results" in text
    assert text.index("00:00:00  Menus") < text.index("Display 1920 x 1080") < text.index("00:01:01  Results")
    assert "98765" not in text and "4294967295" not in text
    assert "1920" not in reports.read(tmp_path, "session", hardware=False)
    assert "Results" not in reports.read(tmp_path, "session", gameplay=False)
    (folder / "session.bin").write_bytes(data[:-1])
    assert not reports.read(tmp_path, "session")


def test_truncated_new_run_cannot_pass_as_a_complete_older_report(tmp_path):
    from wozmod.runtime import diagnostics

    folder = tmp_path / "wozmod"
    folder.mkdir()
    data = bytearray(400 * 64)
    struct.pack_into("<16I", data, 0, 1, 0, 1, diagnostics.MAGIC, *([0] * 11), 1)
    (folder / "session.bin").write_bytes(data)
    assert reports.read(tmp_path, "session") == ""
    struct.pack_into("<I", data, 12, diagnostics.PREVIOUS)
    (folder / "session.bin").write_bytes(data)
    assert "Startup status unavailable" in reports.read(tmp_path, "session")
