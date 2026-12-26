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
    put(8, 9, 9, 0xc0000005, 3, 0x14408f, 0, 0)
    put(17, 7, 19, 1, 2, 0, 107)
    put(18, 4, 17, 3, 42)
    put(19, 8, 18, 999)
    data[19 * 64 + 60] = 0
    data[-32:] = b"PRIVATE!".ljust(32)
    (game / "session.bin").write_bytes(data)
    (game / "runtime.log").write_text("PRIVATE", encoding="ascii")
    (game / "previous.bin").write_bytes(b"PRIVATE")
    output = tmp_path / "out.txt"
    assert main(["report", "--game", str(tmp_path), "--output", str(output)]) == 0
    text = output.read_text(encoding="ascii")
    assert "0xc0000005" in text and "system-d3d9" in text and "0x14408f" in text and "read" in text
    assert text.index("row=42") < text.index("stage=107")
    assert "PRIVATE" not in text and "999" not in text
    assert "vendor=1234" in text
    short = reports.read(tmp_path, "session", hardware=False, gameplay=False)
    assert "1234" not in short and "107" not in short and "row=" not in short
    assert not reports.read(tmp_path, "previous")
    assert main(["report", "--game", str(tmp_path), "--output", str(output)]) == 1


def test_failure_never_exports_exception_or_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(reports.remembered, "settings_path", lambda: tmp_path / "setup.json")
    reports.failure("install", ["check"], PermissionError("PRIVATE"))
    text = reports.read(None, "setup")
    assert "check" in text and "permission" in text and "PRIVATE" not in text
    reports.failure("install", ["check"], InstallError(f"{INPUTS['game'].label}: PRIVATE movie200: another mod changed"))
    text = reports.read(None, "setup")
    assert "input=game" in text and "changed-movie200" in text and "PRIVATE" not in text
    (tmp_path / "failure.txt").write_text("install check PRIVATE", encoding="ascii")
    assert not reports.read(None, "setup")


def test_setup_result_cannot_impersonate_an_earlier_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(reports.remembered, "settings_path", lambda: tmp_path / "setup.json")
    with pytest.raises(FileNotFoundError), reports.track("install", None):
        raise FileNotFoundError("PRIVATE")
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
    dump.write_bytes(b"PRIVATE")
    assert not reports.read(tmp_path, "private")
    assert main(["private-dump", "--cancel"]) == 0
    assert not marker.exists() and dump.read_bytes() == b"PRIVATE"
