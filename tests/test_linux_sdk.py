"""A Linux release must load using the target's libraries even on a newer build machine."""

import hashlib
import importlib.util
import subprocess
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("linux_sdk", Path(__file__).resolve().parents[1] / "packaging/linux_sdk.py")
sdk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sdk)


def test_changed_cached_package_stops_the_build(tmp_path, monkeypatch):
    monkeypatch.setattr(sdk, "CACHE", tmp_path)
    archive = tmp_path / "gcc.rpm"
    archive.write_bytes(b"original")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    assert sdk.package(archive.name, digest) == archive
    archive.write_bytes(b"modified")
    with pytest.raises(SystemExit, match="SHA-256"):
        sdk.package(archive.name, digest)


@pytest.mark.linux_only("the Linux release uses GNU ELF version definitions")
def test_frozen_libraries_must_supply_the_requested_version(tmp_path):
    stage = tmp_path / "app"
    target = tmp_path / "usr/lib64"
    internal = stage / "_internal"
    target.mkdir(parents=True)
    internal.mkdir(parents=True)

    def shared(output, code, *args):
        subprocess.run(["gcc", "-nostdlib", "-fPIC", "-shared", "-x", "c", "-", *args, "-o", output],
                       input=code, text=True, encoding="utf-8", check=True)

    def provider(folder, version):
        script = tmp_path / "exports"
        script.write_text(f"{version} {{ global: encode; }};", encoding="utf-8")
        shared(folder / "libvoice.so", "void encode(void) {}", f"-Wl,--version-script={script}")

    provider(target, "VOICE_NEXT")
    shared(internal / "caller.so", "extern void encode(void); void run(void) { encode(); }", f"-L{target}", "-lvoice")
    sdk.check(stage, tmp_path)
    provider(internal, "VOICE_1")
    with pytest.raises(SystemExit, match="VOICE_NEXT"):
        sdk.check(stage, tmp_path)
    (internal / "libvoice.so").unlink()
    (target / "libvoice.so").unlink()
    with pytest.raises(SystemExit, match="unavailable library libvoice.so"):
        sdk.check(stage, tmp_path)
