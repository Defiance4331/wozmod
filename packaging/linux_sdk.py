"""Release builds use host GCC with AlmaLinux 8 headers, startup objects and libraries."""

import hashlib
import inspect
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "work/alma8-rpms"
BASE = "https://repo.almalinux.org/almalinux/8/BaseOS/x86_64/os/Packages/"
TARGET = "x86_64-unknown-linux-gnu"


def package(name: str, digest: str) -> Path:
    path = CACHE / name
    if not path.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=CACHE) as folder:
            download = Path(folder) / name
            subprocess.run(["curl", "-fsSL", BASE + name, "-o", download], check=True)
            if hashlib.sha256(download.read_bytes()).hexdigest() != digest:
                raise SystemExit(f"Wrong SHA-256 for {name}")
            download.replace(path)
    elif hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise SystemExit(f"Wrong SHA-256 for {path}. Remove it to download again.")
    return path


def sdk_key(sdk: Path) -> str:
    """Content key for the target SDK and host compiler toolchain."""
    digest = hashlib.sha256(str(sdk.resolve()).encode("utf-8"))
    digest.update(Path(__file__).with_name("alma8-sha256.txt").read_bytes())
    digest.update(inspect.getsource(prepare).encode("utf-8"))
    for tool in ("/usr/bin/gcc", "/usr/bin/ld"):
        digest.update(subprocess.check_output([tool, "--version"]))
    return digest.hexdigest()


def prepare(sdk: Path) -> Path:
    """Recreate the target from verified RPMs when its key changed. Never run the RPMs' programs or scriptlets."""
    stamp = sdk_key(sdk)
    marker = sdk / ".sdk-key"
    compiler = sdk / "bin/gcc"
    if marker.is_file() and compiler.is_file() and marker.read_text(encoding="utf-8") == stamp:
        return compiler
    if sdk.exists():
        shutil.rmtree(sdk)
    sdk.mkdir(parents=True)
    for line in Path(__file__).with_name("alma8-sha256.txt").read_text(encoding="utf-8").splitlines():
        digest, name = line.split()
        subprocess.run(["bsdtar", "-xf", package(name, digest), "-C", sdk,
                        "-s", r",^\./lib64/,./usr/lib64/,"], check=True)
    (sdk / "lib64").symlink_to("usr/lib64")
    # GCC 16 links libatomic by itself, the host's here: https://gcc.gnu.org/gcc-16/changes.html
    compiler.parent.mkdir()
    compiler.write_text("""#!/bin/sh
sdk=$(dirname "$0")/..
exec /usr/bin/gcc -fno-link-libatomic --sysroot="$sdk" \\
    -B"$sdk/usr/lib/gcc/x86_64-redhat-linux/8/" -B"$sdk/usr/lib64/" -march=x86-64 "$@"
""", encoding="utf-8")
    compiler.chmod(0o755)
    marker.write_text(stamp, encoding="utf-8")
    return compiler


def build_native(sdk: Path) -> Path:
    """Keep Cargo's build scripts on the host and compile PocketSphinx for the release target."""
    compiler = str(prepare(sdk))
    # Cargo does not notice a changed SDK, so prepare wipes sdk (and target) whenever sdk_key changes:
    # https://doc.rust-lang.org/cargo/reference/build-scripts.html#change-detection
    target = sdk / "target"
    env = dict(os.environ, CARGO_TARGET_DIR=str(target), CARGO_BUILD_BUILD_DIR=str(sdk / "cargo"),
               PYO3_PYTHON=sys.executable, CC_x86_64_unknown_linux_gnu=compiler,
               CFLAGS_x86_64_unknown_linux_gnu="-march=x86-64 -fno-ident",
               CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER=compiler,
               CARGO_ENCODED_RUSTFLAGS="-Ctarget-cpu=x86-64", RUSTC_WRAPPER=str(ROOT / "native/.cargo/remap-paths.sh"))
    subprocess.run(["cargo", "build", "--locked", "--release", "--target", TARGET], cwd=ROOT / "native",
                   env=env, check=True)
    module = sdk.parent / "wozmod_native.so"
    shutil.copy2(target / TARGET / "release/libwozmod_native.so", module)
    subprocess.run(["objcopy", "--remove-section=.comment", str(module)], check=True)
    return module


def readelf(path: Path, flags: str = "-WdhVn") -> str:
    return subprocess.check_output(["readelf", flags, path], env=dict(os.environ, LC_ALL="C"), text=True, encoding="utf-8")


def check(stage: Path, sdk: Path) -> None:
    """Resolve each ELF dependency against the frozen program and target, never the build machine."""
    search = (stage / "_internal", stage / "_internal/pillow.libs", sdk / "usr/lib64")
    versions = {}
    for path in stage.rglob("*"):
        if not path.is_file():
            continue
        with path.open("rb") as stream:
            if stream.read(4) != b"\x7fELF":
                continue
        info = readelf(path)
        if "Advanced Micro Devices X86-64" not in info or re.search(r"x86 ISA needed:.*x86-64-v", info):
            raise SystemExit(f"{path} requires a CPU outside the x86-64 baseline")
        needs = {name: set() for name in re.findall(r"Shared library: \[(.*?)\]", info)}
        for field, value in re.findall(r"(File|Name): (\S+)", info.partition("Version needs section")[2]):
            if field == "File":
                library = value
            else:
                needs[library].add(value)
        for name, required in needs.items():
            if name not in versions:
                provider = next((base / name for base in search if (base / name).is_file()), None)
                if "/" in name or provider is None:
                    raise SystemExit(f"{path} needs unavailable library {name}")
                definitions = readelf(provider, "-WV").partition("Version definition section")[2]
                versions[name] = set(re.findall(r"Name: (\S+)", definitions.partition("Version needs section")[0]))
            if missing := required - versions[name]:
                raise SystemExit(f"{path} needs {name} with {sorted(missing)}")


if __name__ == "__main__":
    print(prepare(ROOT / "work/ffmpeg-build/voice-sdk"))
