"""External program contracts for the Linux developer tools."""
import subprocess
from pathlib import Path

import pytest

import asr_audit
import video_encoder
import wine_template

pytestmark = pytest.mark.linux_only("the Wine and GStreamer tools run on Linux")


def test_wine_update_or_changed_dxvk_cannot_reuse_an_old_prefix(tmp_path, monkeypatch):
    folder = tmp_path / "dxvk/x32"
    folder.mkdir(parents=True)
    monkeypatch.delenv("WOZMOD_DXVK", raising=False)
    for name in ("d3d9.dll", "dxgi.dll"):
        (folder / name).write_bytes(b"original")
    version = "1"
    monkeypatch.setattr(subprocess, "check_output", lambda *a, **k: version)

    def boot(args, env, **options):
        if args[0] == "xvfb-run":
            drive = Path(env["WINEPREFIX"]) / "drive_c"
            (drive / "windows/syswow64").mkdir(parents=True)
            (drive / "users" / wine_template.USER).mkdir(parents=True)

    monkeypatch.setattr(subprocess, "run", boot)
    first = wine_template.template(tmp_path)
    assert first == wine_template.template(tmp_path)
    version = "2"
    second = wine_template.template(tmp_path)
    (folder / "d3d9.dll").write_bytes(b"revision")
    third = wine_template.template(tmp_path)
    assert len({first, second, third}) == 3
    assert [(p / "prefix/drive_c/windows/syswow64/d3d9.dll").read_bytes()
            for p in (first, second, third)] == [b"original", b"original", b"revision"]


def test_installed_but_unusable_gpu_encoder_does_not_block_software_capture(monkeypatch):
    monkeypatch.delenv("WOZMOD_VIDEO_ENCODER", raising=False)
    def probe(args, **kwargs):
        if "x264enc" not in args:
            raise subprocess.CalledProcessError(1, args)

    monkeypatch.setattr(subprocess, "run", probe)
    video_encoder.encoder.cache_clear()
    try:
        assert "x264enc" in video_encoder.encoder(1280, 720, 60)
    finally:
        video_encoder.encoder.cache_clear()


def test_cpu_audit_cannot_reuse_cuda_or_different_model_transcripts(tmp_path, monkeypatch):
    monkeypatch.setattr(asr_audit.checkout, "work", lambda: tmp_path)
    model = tmp_path / "model"
    monkeypatch.setattr(asr_audit.shutil, "which", lambda name: __file__)
    model.write_bytes(b"one")
    caches = [asr_audit.transcripts(asr_audit.settings(engine, model))
              for engine in ("cpu", "cuda", "cpp", "cpp-cpu")]
    model.write_bytes(b"two")
    assert len(set(caches + [asr_audit.transcripts(asr_audit.settings("cpp", model))])) == 5


def test_forced_software_capture_still_probes_the_pipeline(monkeypatch):
    monkeypatch.setenv("WOZMOD_VIDEO_ENCODER", "x264enc")
    probes = []
    monkeypatch.setattr(subprocess, "run", lambda args, **kwargs: probes.append(args))
    video_encoder.encoder.cache_clear()
    try:
        assert "x264enc" in video_encoder.encoder(1920, 1080, 60)
        assert len(probes) == 1 and "matroskamux" in probes[0]
    finally:
        video_encoder.encoder.cache_clear()


def test_worker_override_cannot_disable_verification(monkeypatch):
    import verify

    monkeypatch.setenv("WOZMOD_TEST_WORKERS", "2")
    assert verify.worker_capacity() == 2
    monkeypatch.setenv("WOZMOD_TEST_WORKERS", "0")
    with pytest.raises(SystemExit, match="positive integer"):
        verify.worker_capacity()


def test_missed_release_targets_require_comparable_measurements(tmp_path, monkeypatch):
    import verify

    monkeypatch.delenv("WOZMOD_PERFORMANCE_REFERENCE", raising=False)
    baseline = tmp_path / "reference"
    baseline.mkdir()
    template = """<testsuite><testcase><properties>
        <property name="performance" value='["install", 300, %s]'/>
        <property name="performance" value='["free-melee", [60, 240], false]'/>
        </properties></testcase></testsuite>"""
    (baseline / "junit.xml").write_text(template % "true", encoding="utf-8")
    verify.performance_report(baseline, "original")
    monkeypatch.setenv("WOZMOD_PERFORMANCE_REFERENCE", str(baseline / "performance.json"))
    (tmp_path / "junit.xml").write_text(template % "false", encoding="utf-8")
    report = verify.performance_report(tmp_path, "candidate")
    assert "install: regression against reference" in report
    assert "free-melee: host could not meet the target on the reference either" in report
    assert "install: target missed, no comparable reference" in verify.performance_report(tmp_path, "original")


def test_gpu_audit_does_not_cache_a_silent_cpu_fallback(tmp_path, monkeypatch):
    program = tmp_path / "whisper-cli"
    program.write_text("#!/bin/sh\necho \"main: processing '0.wav'\" >&2\necho wrong > 0.wav.txt\n", encoding="utf-8")
    program.chmod(0o755)
    monkeypatch.setattr(asr_audit.shutil, "which", lambda name: str(program))
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: None)
    recipe = dict(device="cpp", language="en", beam_size=5, temperature=0)
    with pytest.raises(RuntimeError, match="GPU backend"):
        asr_audit.cpp_batch(recipe, tmp_path / "model", {tmp_path / "result": b""})
    assert not (tmp_path / "result").exists()


def test_one_gpu_model_load_for_independent_clips(tmp_path, monkeypatch):
    program = tmp_path / "whisper-cli"
    program.write_text("""#!/bin/sh
echo 'whisper_backend_init_gpu: using Vulkan0 backend' >&2
test -f 0.wav && test -f 1.wav || exit 1
echo first > 0.wav.txt
echo second > 1.wav.txt
""", encoding="utf-8")
    program.chmod(0o755)
    monkeypatch.setenv("WOZMOD_WHISPER_CLI", str(program))
    monkeypatch.setattr(subprocess, "run", lambda args, input, cwd, **kw: (cwd / args[-1]).write_bytes(input))
    targets = {tmp_path / "first": b"a", tmp_path / "second": b"b"}
    recipe = dict(device="cpp", language="en", beam_size=5, temperature=0)
    asr_audit.cpp_batch(recipe, tmp_path / "model", targets)
    assert [p.read_text(encoding="utf-8") for p in targets] == ["first", "second"]


def test_high_rate_va_driver_that_refuses_speed_controls_can_still_encode(monkeypatch):
    monkeypatch.setenv("WOZMOD_VIDEO_ENCODER", "vapostproc")
    attempts = []

    def probe(args, **kwargs):
        attempts.append(args)
        if "target-usage=7" in args:
            raise subprocess.CalledProcessError(1, args)

    monkeypatch.setattr(subprocess, "run", probe)
    video_encoder.encoder.cache_clear()
    try:
        selected = video_encoder.encoder(1920, 1080, 240)
        assert len(attempts) == 2 and "target-usage=7" in attempts[0]
        assert "vapostproc" in selected and "target-usage=7" not in selected
    finally:
        video_encoder.encoder.cache_clear()
