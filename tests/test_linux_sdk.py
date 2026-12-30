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


def test_prepare_reuses_unchanged_sdk_and_wipes_target_when_key_changes(tmp_path, monkeypatch):
    """Bug: prepare wipes Cargo's target directory on an unchanged SDK, or reuses a stale SDK and target directory
    after the SDK inputs change or an earlier prepare was interrupted."""
    target = tmp_path / "sdk"
    extracts = []
    stamp = ["key-v1"]
    monkeypatch.setattr(sdk, "sdk_key", lambda path: stamp[0])
    monkeypatch.setattr(sdk, "package", lambda name, digest: tmp_path / name)
    monkeypatch.setattr(sdk.subprocess, "run", lambda cmd, check=True: extracts.append(cmd))

    compiler = sdk.prepare(target)
    assert compiler == target / "bin/gcc" and compiler.is_file()
    first_count = len(extracts)
    assert first_count > 0

    stale = target / "target/stale"
    stale.parent.mkdir(parents=True)
    stale.write_text("cached", encoding="utf-8")

    extracts.clear()
    assert sdk.prepare(target) == compiler
    assert extracts == []
    assert stale.is_file()

    stamp[0] = "key-v2"
    assert sdk.prepare(target) == compiler
    assert len(extracts) == first_count
    assert not stale.exists()

    stale.parent.mkdir(parents=True)
    stale.write_text("interrupted", encoding="utf-8")
    (target / ".sdk-key").unlink()
    extracts.clear()
    assert sdk.prepare(target) == compiler
    assert len(extracts) == first_count
    assert not stale.exists()
