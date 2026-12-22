"""Where wozmod finds data/, runtime/ and ffmpeg, in the source tree and in a PyInstaller bundle."""

import sys
from pathlib import Path

import pytest

import fake_program
from wozmod import resources
from wozmod import ffmpeg


def fake_ffmpeg(path, text):
    """A program that writes `text` to the last file named on its command line, as ffmpeg writes its output."""
    return fake_program.program(path, f"import sys\nfrom pathlib import Path\nPath(sys.argv[-1]).write_bytes({text!r}.encode() + b'\\n')\n")


def test_source_tree_root_holds_the_files_the_install_reads():
    """Bug: the root points one folder too high or too low, so every data file is "missing" when run from the source."""
    for name in ("data/text/table.json", "data/art/lettering.json", "runtime/english_runtime.c"):
        assert (resources.root() / name).is_file(), name


@pytest.mark.parametrize("bundled, on_path, found", [
    pytest.param(True, True, "bundled", id="bundled-over-path"),
    pytest.param(False, True, "path", id="path-without-bundle"),
    pytest.param(False, False, None, id="neither"),
])
def test_ffmpeg_is_the_bundled_one_else_the_one_on_path_else_none(tmp_path, monkeypatch, bundled, on_path, found):
    """Bugs: shutil.which("ffmpeg") or a bare "ffmpeg" in the command finds the player's own ffmpeg before the bundled
    one; developers (no bundle) lose their PATH ffmpeg; or a fallback name instead of None, so check_inputs never
    says that ffmpeg is missing. The fakes write their own name, so the output says which one ran."""
    fakes = {}
    if bundled:
        fakes["bundled"] = fake_ffmpeg(tmp_path / "bundle/ffmpeg/bin/ffmpeg", "bundled")
        monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "bundle"), raising=False)
    if on_path:
        fakes["path"] = fake_ffmpeg(tmp_path / "path/ffmpeg", "path")
    monkeypatch.setenv("PATH", str(tmp_path / "path"))
    path = resources.ffmpeg()
    # Windows file names ignore case: https://learn.microsoft.com/en-us/windows/win32/fileio/naming-a-file
    assert (path and Path(path)) == (found and fakes[found])
    if found:
        assert list(ffmpeg.each([([], b"clip", [])], 1)) == [f"{found}\n".encode()]


@pytest.mark.parametrize("bundled, beside_path, expected", [
    pytest.param(True, True, "bundled", id="bundled-over-path"),
    pytest.param(False, True, "path", id="beside-path-ffmpeg"),
    pytest.param(False, False, None, id="absent"),
])
def test_voice_encoder_prefers_the_bundled_library_then_one_beside_ffmpeg(tmp_path, monkeypatch, bundled, beside_path, expected):
    """Bug: a bundled release picks up a library from PATH before its own, a checkout with a voice library beside its
    ffmpeg fails to find it, or an absent library returns a fake path instead of None (breaking ffmpeg.each fallback)."""
    from wozmod import platform

    lib_name = platform.shared_library("wozmod_voice")
    found = {}
    if bundled:
        (tmp_path / "bundle/ffmpeg/bin").mkdir(parents=True)
        found["bundled"] = tmp_path / "bundle/ffmpeg/bin" / lib_name
        found["bundled"].write_bytes(b"bundled")
        monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "bundle"), raising=False)
    fake_ffmpeg(tmp_path / "path/ffmpeg", "path")
    if beside_path:
        found["path"] = tmp_path / "path" / lib_name
        found["path"].write_bytes(b"path")
    monkeypatch.setenv("PATH", str(tmp_path / "path"))
    assert resources.voice_encoder() == (expected and str(found[expected]))


def test_lzp2_cache_key_needs_no_source_file(monkeypatch):
    """Bug: the key read the codec's .py file, which a packaged program does not have (FileNotFoundError mid-install)."""
    from wozmod.art import packing

    namespace = {}
    exec(compile("def encode(data):\n    return data\n", "wozmod/not/on/disk.py", "exec"), namespace)
    monkeypatch.setattr(packing, "encode_lzp2", namespace["encode"])
    packing._lzp2_codec.cache_clear()
    try:
        assert len(packing._lzp2_codec()) == 32
    finally:
        packing._lzp2_codec.cache_clear()


def test_packaged_install_takes_the_dll_and_lettering_from_inside_the_bundle(tmp_path, monkeypatch, capsys):
    """Bug: the defaults still point beside the program (where players no longer see the files), resolve against
    the working folder, or leak into source runs; or --dll and --lettering show up in --help."""
    from wozmod import __main__ as cli
    seen = {}
    monkeypatch.setattr(cli, "install", lambda game, inputs, **_: seen.update(inputs))
    discs = [arg for name in ("wo1-x360", "wo2-x360", "wo2-psp", "x360-tool", "psp-tool") for arg in (f"--{name}", name)]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "release" / "wozmod"))
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "release/_internal"), raising=False)
    assert cli.main(["install", "--game", "g", *discs]) == 0
    assert (seen["dll"], seen["lettering"]) == (tmp_path / "release/_internal/d3d9.dll",
                                                tmp_path / "release/_internal/lettering.zip")
    monkeypatch.setattr(sys, "frozen", False)
    assert cli.main(["install", "--game", "g", *discs]) == 2
    with pytest.raises(SystemExit):
        cli.main(["install", "--help"])
    assert "--dll" not in capsys.readouterr().out
