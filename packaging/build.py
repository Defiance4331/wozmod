"""Build wozmod-<version>-<windows|linux>.zip (the wozmod and wozmod-setup programs) for this platform.

    uv sync --group build
    uv run python packaging/build.py --assets DIR --speech SPEECH --separator SEPARATOR

DIR holds the release d3d9.dll and lettering.zip: work/release-assets/, where packaging/release_assets.py makes them. SPEECH is the speech model folder
(voices/phones.py MODEL, PocketSphinx's US English model) and SEPARATOR the Dream voice separator's folder
(voices/separation.py MODEL, with each system's ONNX Runtime: work/release-assets/dream-voice/, where
packaging/separator_model.py and packaging/separator_runtime.py make it); the zip carries both, so an install needs
nothing more.
Run it on the platform you build for: PyInstaller cannot cross-build.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import time
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packaging"))
sys.path.insert(0, str(ROOT / "src"))
import linux_sdk
import notices
import pins
import release_check
import separator_runtime
import windows_imports
OUT = ROOT / "build/packaging"
WINDOWS = sys.platform == "win32"
PLATFORM = "windows" if WINDOWS else "linux"
EXE = "wozmod.exe" if WINDOWS else "wozmod"
SETUP = "wozmod-setup.exe" if WINDOWS else "wozmod-setup"
BUILD = OUT / PLATFORM
ZIP_TIMESTAMP = (1980, 1, 1, 0, 0, 0)


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def prepare_ffmpeg() -> Path:
    """Our own static ffmpeg (packaging/ffmpeg/), the proven program packaging/pins.json pins: on Linux from the
    main checkout's work/release-assets/, for Windows as packaging/build_windows.sh staged it from there (Wine cannot
    reach the main checkout's work/ by its path). Built only when its recipe changes."""
    if not WINDOWS:
        return pins.release_ffmpeg(PLATFORM)
    program = OUT / "ffmpeg" / PLATFORM / pins.ffmpeg_pin(PLATFORM)["file"]
    if problem := pins.ffmpeg_problem(PLATFORM, program):
        raise SystemExit(f"{problem}; packaging/build_windows.sh stages it")
    return program


def prepare_voice_encoder() -> Path:
    """Our in-process donor voice encoder library (packaging/ffmpeg/build_voice.sh), pinned in packaging/pins.json."""
    if not WINDOWS:
        return pins.release_voice_encoder(PLATFORM)
    library = OUT / "ffmpeg" / PLATFORM / pins.voice_encoder_pin(PLATFORM)["file"]
    if problem := pins.voice_encoder_problem(PLATFORM, library):
        raise SystemExit(f"{problem}; packaging/build_windows.sh stages it")
    return library


def add_setup_launcher(stage: Path) -> None:
    """wozmod-setup beside wozmod, which it starts in window mode: on Windows the small windowed launcher
    packaging/build_windows.sh builds (packaging/setup_launcher.c), on Linux a script."""
    from wozmod.__main__ import SETUP_WINDOW

    if WINDOWS:
        launcher = OUT / "launcher/wozmod-setup.exe"
        if not launcher.is_file():
            raise SystemExit(f"{launcher} is missing: packaging/build_windows.sh builds it")
        shutil.copy2(launcher, stage / SETUP)
    else:
        (stage / SETUP).write_text(f'#!/bin/sh\nexec "$(dirname "$0")/wozmod" {SETUP_WINDOW}\n', encoding="utf-8")
        (stage / SETUP).chmod(0o755)


def add_speech_model(source: Path, stage: Path) -> None:
    """The pinned speech model files, and only those, at _internal/speech/ (where the release looks for them)."""
    from wozmod.voices.phones import MODEL, model_problem

    if problem := model_problem(source):
        raise SystemExit(f"{source}: {problem}")
    for name in MODEL:
        target = stage / "_internal/speech" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / name, target)


def add_separator(source: Path, stage: Path) -> None:
    """The Dream voice separator at _internal/dream-voice/ (where the release looks for it): the pinned model files,
    the pinned Vulkan shaders as SPIR-V (which packaging/separator_kernels.py compiles), this system's ONNX
    Runtime as packaging/pins.json pins it, and their notices in licenses/. No CUDA kernels: that engine is out of
    every build (native/src/cuda.rs)."""
    from wozmod.voices.separation import MODEL, SHADERS, model_problem, pinned_problem

    if problem := (pins.separator_problem(PLATFORM, source) or model_problem(source) or pinned_problem(source, SHADERS)):
        raise SystemExit(f"{source}: {problem}")
    target = stage / "_internal/dream-voice"
    (target / PLATFORM).mkdir(parents=True)
    for name in (*MODEL, *SHADERS):
        shutil.copy2(source / name, target / name)
    for pin in pins.pins()["separator"]["files"][PLATFORM]:
        shutil.copy2(source / PLATFORM / pin["file"], target / PLATFORM / pin["file"])
        if PLATFORM == "windows":
            windows_imports.bundle(target / PLATFORM / pin["file"],
                                   separator_runtime.wheel(source, pins.pins()["separator"]["imports"]["windows"]))
    shutil.copy2(ROOT / "packaging/SEPARATOR-NOTICE.txt", stage / "licenses")
    for licence in sorted((ROOT / "packaging/separator/licenses").iterdir()):
        shutil.copy2(licence, stage / "licenses")
    for pin in pins.pins()["separator"]["licenses"][PLATFORM]:
        shutil.copy2(source / "licenses" / PLATFORM / pin["file"], stage / "licenses" / pin["file"])


def add_notices(stage: Path) -> None:
    """The licences of the third-party code in the program, in licenses/ (packaging/notices.py): what PyInstaller froze
    in, and the Rust crates our module is built from. The crates notice is made here on Linux, and on Windows by
    packaging/build_windows.sh before it starts this under Wine, which cannot run cargo."""
    notices.write_runtime(BUILD / "work/wozmod", PLATFORM, stage / "licenses" / notices.RUNTIME)
    target = stage / "licenses" / notices.CRATES
    if not WINDOWS:
        notices.write_crates(PLATFORM, target)
        return
    staged = OUT / "notices" / PLATFORM / notices.CRATES
    if problem := notices.crates_problem(staged, PLATFORM):
        raise SystemExit(problem)
    shutil.copy2(staged, target)


def check_assets(assets: Path) -> None:
    for name in ("d3d9.dll", "lettering.zip"):
        path, (size, digest) = assets / name, pins.asset_pin(name)
        if not path.is_file() or path.stat().st_size != size or sha256(path) != digest:
            raise SystemExit(f"{path} is missing or not the file pinned in {pins.PINS}: "
                             "packaging/release_assets.py makes both files and writes their pins")


def build_outputs(stage: Path) -> dict[str, dict[str, str]]:
    """Run the packaged workers on verified inputs. Only their checksums leave the temporary folder."""
    from wozmod.donors import DISCS, DonorsFolder, verify_file
    from wozmod.install import gate, manifest, steps, stock, worker_count
    from wozmod.progress import Progress

    sys.path.insert(0, str(ROOT / "tools"))
    from checkout import inputs

    if settings := sorted({name for group in manifest.ENVIRONMENT.values() for name in group if name in os.environ}):
        raise SystemExit(f"Unset {', '.join(settings)} to build release outputs with the default settings.")
    paths = os.environ if WINDOWS else inputs() | os.environ
    if not all(paths.get(name) for name in ("WOZMOD_GAME", "WOZMOD_DONORS")):
        raise SystemExit("Set WOZMOD_GAME and WOZMOD_DONORS in [tests] in work/harness.toml to build the release.")
    game, donors = (Path(paths[name]).resolve() for name in ("WOZMOD_GAME", "WOZMOD_DONORS"))
    internal = stage / "_internal"
    if problem := stock.check_game(game, dll=internal / "d3d9.dll").problem():
        raise SystemExit(problem)
    discs = DonorsFolder(donors)
    for disc, source in DISCS.items():
        discs.program(disc)
        needed = {name for step in steps.STEPS for name in manifest.disc_reads(step).get(disc, ())}
        for member in source.donor.files:
            if member.path in needed:
                verify_file(discs.folder(disc) / member.path, member)

    build = steps.Inputs(game, donors, internal / "speech", internal / "dream-voice",
                         internal / "lettering.zip", worker_count())
    (ROOT / "work").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "work", prefix="release-outputs-") as temp:
        work = {}
        for step in steps.STEPS:
            staging, out = Path(temp) / step / "staging", Path(temp) / step / "out"
            staging.mkdir(parents=True)
            out.mkdir()
            work[step] = build.arguments(staging, out)
        steps.run(work, Progress(), None, mode=gate.ENFORCE, executable=stage / EXE)
        outputs = {}
        for step, arguments in work.items():
            out = arguments["out"]
            outputs[step] = {p.relative_to(out).as_posix(): sha256(p) for p in out.rglob("*") if p.is_file()}
        return outputs


def write_step_keys(stage: Path) -> None:
    from PyInstaller.archive.readers import CArchiveReader

    import voice_program
    from wozmod.install import manifest, step_keys

    folder = stage / "_internal"
    program = voice_program.fingerprint(CArchiveReader(stage / EXE), folder, manifest.manifest("voices"))
    outputs = build_outputs(stage)
    document = step_keys.shipped_document(ROOT, outputs, folder / "lettering.zip", program)
    (folder / manifest.SHIPPED).write_text(json.dumps(document, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    for step, identity in step_keys.keys(folder).items():
        if not step_keys.matches(step, identity, "", outputs[step]):
            raise SystemExit(f"the packaged {step} key does not match the files just built")


def _strip_linux_stage(stage: Path) -> None:
    """Drop redundant Pillow symlinks and non-loadable debug/relocation sections from bundled Linux ELF libraries."""
    internal = stage / "_internal"
    for entry in sorted(internal.iterdir()):
        if entry.is_symlink() and os.readlink(entry).startswith("pillow.libs/"):
            entry.unlink()
    for path in sorted(internal.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        with path.open("rb") as stream:
            if stream.read(4) != b"\x7fELF":
                continue
        mode = path.stat().st_mode
        if not (mode & 0o200):
            path.chmod(mode | 0o200)
        subprocess.run(["strip", "--strip-unneeded", str(path)], check=True)
        subprocess.run(["objcopy", "-R", ".rela.text", "-R", ".rela.rodata", "-R", ".rela.eh_frame",
                        "-R", ".rela.data", "-R", ".rela.data.rel.ro", "-R", ".comment", str(path)], check=True)
        if not (mode & 0o200):
            path.chmod(mode)


def _pack_musou_recipes(stage: Path) -> None:
    """Replace the 88 staged True Musou JSON recipes with one lossless packed file."""
    from wozmod.art import musou

    folder = stage / "_internal/data/art/musou"
    index = json.loads((folder / "index.json").read_text(encoding="utf-8"))
    recipes = {name: json.loads((folder / name).read_text(encoding="utf-8")) for name in index}
    packed = musou.pack_recipes(recipes)
    if musou.unpack_recipes(packed) != recipes:
        raise SystemExit("packed True Musou recipes did not round-trip identically")
    (folder / Path(musou.PACKED).name).write_bytes(packed)
    for name in index:
        (folder / name).unlink()


def _already_compressed(path: Path) -> bool:
    return path.name == "lettering.zip" or path.suffix.lower() == ".zst"


def write_release_zip(stage: Path, zip_path: Path) -> None:
    """Pack stage into zip_path with a fixed DOS timestamp so release archive metadata is deterministic."""
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as bundle:
        for path in sorted(stage.rglob("*")):
            info = zipfile.ZipInfo.from_file(path, path.relative_to(stage.parent))
            info.date_time = ZIP_TIMESTAMP
            if info.is_dir():
                info.compress_type = zipfile.ZIP_STORED
                bundle.writestr(info, b"")
            else:
                info.compress_type = zipfile.ZIP_STORED if _already_compressed(path) else zipfile.ZIP_DEFLATED
                with path.open("rb") as source, bundle.open(info, "w") as target:
                    shutil.copyfileobj(source, target)


def _bwrap_command(args: argparse.Namespace) -> list[str]:
    """Bubblewrap command that re-execs this Linux build under neutral /tmp/wozmod-build paths."""
    sys.path.insert(0, str(ROOT / "tools"))
    from checkout import inputs

    mount = "/tmp/wozmod-build"
    paths = inputs() | os.environ
    if not all(paths.get(name) for name in ("WOZMOD_GAME", "WOZMOD_DONORS")):
        raise SystemExit("Set WOZMOD_GAME and WOZMOD_DONORS in [tests] in work/harness.toml to build the release.")
    game = Path(paths["WOZMOD_GAME"]).resolve()
    donors = Path(paths["WOZMOD_DONORS"]).resolve()
    assets = args.assets.resolve()
    speech = args.speech.resolve()
    separator = args.separator.resolve()
    release_assets = pins.release_assets().resolve()
    base_prefix = Path(sys.base_prefix).resolve()
    cargo_home = Path(os.environ.get("CARGO_HOME") or Path.home() / ".cargo").resolve()
    rustup_home = Path(os.environ.get("RUSTUP_HOME") or Path.home() / ".rustup").resolve()
    site_dirs = sorted({Path(sysconfig.get_path(k)).resolve() for k in ("purelib", "platlib")})

    cmd = [
        "bwrap", "--clearenv", "--bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/home",
        "--dir", mount, "--dir", f"{mount}/user", "--dir", f"{mount}/user/.cargo",
        "--bind", str(ROOT.resolve()), f"{mount}/src",
        "--ro-bind", str(assets), f"{mount}/assets",
        "--ro-bind", str(speech), f"{mount}/speech",
        "--ro-bind", str(separator), f"{mount}/separator",
        "--ro-bind", str(game), f"{mount}/game",
        "--ro-bind", str(donors), f"{mount}/donors",
        "--ro-bind", str(release_assets), f"{mount}/release-assets",
    ]
    if (cargo_home / "registry").is_dir():
        cmd += ["--bind", str(cargo_home / "registry"), f"{mount}/user/.cargo/registry"]
    if (cargo_home / "bin").is_dir():
        cmd += ["--ro-bind", str(cargo_home / "bin"), f"{mount}/user/.cargo/bin"]
    if rustup_home.is_dir():
        cmd += ["--ro-bind", str(rustup_home), f"{mount}/user/.rustup"]

    if base_prefix != Path("/usr") and base_prefix.is_dir():
        cmd += ["--ro-bind", str(base_prefix), f"{mount}/python"]
        python_exe = f"{mount}/python/bin/{Path(sys.executable).resolve().name}"
    else:
        python_exe = sys.executable

    pythonpath = []
    for index, site_dir in enumerate(site_dirs):
        if site_dir.is_dir() and site_dir != base_prefix and base_prefix not in site_dir.parents:
            target = f"{mount}/site-packages-{index}"
            cmd += ["--ro-bind", str(site_dir), target]
            pythonpath.append(target)

    path_env = f"{mount}/user/.cargo/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    cmd += [
        "--setenv", "HOME", f"{mount}/user",
        "--setenv", "USER", "builder",
        "--setenv", "LOGNAME", "builder",
        "--setenv", "LANG", "C.UTF-8",
        "--setenv", "LC_ALL", "C.UTF-8",
        "--setenv", "TZ", "UTC",
        "--setenv", "PATH", path_env,
        "--setenv", "CARGO_HOME", f"{mount}/user/.cargo",
        "--setenv", "RUSTUP_HOME", f"{mount}/user/.rustup",
        "--setenv", "WOZMOD_IN_BWRAP", "1",
        "--setenv", "WOZMOD_BUILD_HOME", Path.home().as_posix(),
        "--setenv", "WOZMOD_BUILD_USER", Path.home().name,
        "--setenv", "WOZMOD_GAME", f"{mount}/game",
        "--setenv", "WOZMOD_DONORS", f"{mount}/donors",
        "--setenv", "WOZMOD_RELEASE_ASSETS", f"{mount}/release-assets",
        "--setenv", "WOZMOD_HARNESS_CONFIG", "/dev/null",
        "--chdir", f"{mount}/src",
    ]
    if toolchain := os.environ.get("RUSTUP_TOOLCHAIN"):
        cmd += ["--setenv", "RUSTUP_TOOLCHAIN", toolchain]
    if pythonpath:
        cmd += ["--setenv", "PYTHONPATH", os.pathsep.join(pythonpath)]

    cmd += [
        "--", python_exe, f"{mount}/src/packaging/build.py",
        "--assets", f"{mount}/assets",
        "--speech", f"{mount}/speech",
        "--separator", f"{mount}/separator",
    ]
    if args.tag:
        cmd += ["--tag", args.tag]
    return cmd


def main() -> int:
    os.environ["TZ"] = "UTC"
    if hasattr(time, "tzset"):
        time.tzset()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--assets", type=Path, required=True, help="folder with d3d9.dll and lettering.zip")
    parser.add_argument("--speech", type=Path, required=True, help="the speech model folder (voices/phones.py MODEL)")
    parser.add_argument("--separator", type=Path, required=True,
                        help="the Dream voice separator's folder (voices/separation.py MODEL)")
    parser.add_argument("--tag", help="the release tag (for example v0.1.0); it must match the version in pyproject.toml")
    args = parser.parse_args()
    if (not WINDOWS and not os.environ.get("WOZMOD_IN_BWRAP")
            and os.environ.get("WOZMOD_NO_BWRAP") != "1" and shutil.which("bwrap")):
        os.execvp("bwrap", _bwrap_command(args))
    host_home = os.environ.pop("WOZMOD_BUILD_HOME", None)
    host_user = os.environ.pop("WOZMOD_BUILD_USER", None)
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    if args.tag and args.tag != f"v{version}":
        raise SystemExit(f"tag {args.tag} does not match version {version} in pyproject.toml")
    check_assets(args.assets)
    sdk = ROOT / "work/linux-release/sdk"
    if not WINDOWS:
        module = linux_sdk.build_native(sdk)

    ffmpeg = prepare_ffmpeg()
    voice_encoder = prepare_voice_encoder()
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--distpath", str(BUILD / "dist"),
                    "--workpath", str(BUILD / "work"), str(ROOT / "packaging/wozmod.spec")], check=True)

    name = f"wozmod-{version}-{PLATFORM}"
    stage = BUILD / "stage" / name
    shutil.rmtree(BUILD / "stage", ignore_errors=True)
    shutil.copytree(BUILD / "dist/wozmod", stage, symlinks=True)
    internal = stage / "_internal"
    codecs = list(internal.rglob("wozmod_native*"))
    if not codecs:
        raise SystemExit("the packaged program lacks the Rust codecs")
    if not WINDOWS and (codecs != [internal / module.name] or sha256(codecs[0]) != sha256(module)):
        raise SystemExit("PyInstaller did not freeze the Linux release module")
    if not WINDOWS:
        _strip_linux_stage(stage)
    _pack_musou_recipes(stage)
    from wozmod import resources

    bundled_ffmpeg = resources.bundled_ffmpeg(stage / "_internal")
    bundled_ffmpeg.parent.mkdir(parents=True)
    shutil.copy2(ffmpeg, bundled_ffmpeg)
    shutil.copy2(voice_encoder, resources.bundled_voice_encoder(stage / "_internal"))
    for file in (args.assets / "d3d9.dll", args.assets / "lettering.zip"):
        shutil.copy2(file, stage / "_internal")
    shutil.copy2(args.assets / "SDL3.dll", stage / "_internal")
    add_speech_model(args.speech, stage)
    add_setup_launcher(stage)
    shutil.copy2(ROOT / "LICENSE", stage)
    (stage / "licenses").mkdir()
    shutil.copy2(args.assets / "SDL3-LICENSE.txt", stage / "licenses")
    shutil.copy2(ROOT / "packaging/FFMPEG-NOTICE.txt", stage / "licenses")
    for licence in sorted((ROOT / "packaging/ffmpeg/licenses").iterdir()):
        shutil.copy2(licence, stage / "licenses")
    shutil.copy2(ROOT / "packaging/POCKETSPHINX-NOTICE.txt", stage / "licenses")
    add_separator(args.separator, stage)
    add_notices(stage)

    if not bundled_ffmpeg.is_file():
        raise SystemExit("the packaged program lacks ffmpeg")
    if not WINDOWS:
        linux_sdk.check(stage, sdk)
    for codec in internal.rglob("wozmod_native*.pyd"):
        windows_imports.bundle(codec, separator_runtime.wheel(
            args.separator, pins.pins()["separator"]["imports"]["windows"]), also=internal)
    tk_data = all((internal / folder).is_dir() for folder in ("_tcl_data", "_tk_data")) or all(
        list(internal.glob(f"libt{name}*.zip")) for name in ("cl", "k"))
    if not (stage / SETUP).is_file() or not tk_data:
        raise SystemExit("the packaged setup window is missing or lacks the Tcl and Tk files")
    smoke = subprocess.run([stage / EXE, "--help"], capture_output=True, text=True, encoding="utf-8")
    if smoke.returncode or "install" not in smoke.stdout:
        raise SystemExit(f"the packaged program does not start:\n{smoke.stdout}{smoke.stderr}")

    write_step_keys(stage)
    zip_path = OUT / f"{name}.zip"
    write_release_zip(stage, zip_path)
    if issues := release_check.check_release_zip(zip_path, home=host_home, user=host_user):
        zip_path.unlink()
        raise SystemExit("the release zip failed build hygiene checks:\n" + "\n".join(f"  - {item}" for item in issues))
    if WINDOWS and (wrong := windows_imports.missing(zip_path) | windows_imports.differing(zip_path)):
        zip_path.unlink()
        raise SystemExit("the zip's libraries would not all load with its own DLLs (a DLL one imports is not where "
                         "Windows looks before System32, or the zip holds two versions of one):\n"
                         + "\n".join(f"  {name}: {', '.join(dlls)}" for name, dlls in wrong.items()))
    print(f"{zip_path} {zip_path.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
