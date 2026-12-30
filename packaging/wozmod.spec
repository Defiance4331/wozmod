# PyInstaller spec for the `wozmod` program: python packaging/build.py runs it.
# One folder, not one file: a one-file program would unpack itself on every start, and in every build worker.
import sys
from pathlib import Path

root = Path(SPECPATH).parent
sys.path.insert(0, str(root / "src"))
from wozmod.resources import PACKAGED
# The python.org Windows build keeps the Tcl 9 and Tk 9 scripts in two zip files beside Python, not inside
# the DLLs, so PyInstaller leaves them out. Tcl finds them when they sit next to tcl90.dll.
tcl_zips = [(str(zip_file), ".") for zip_file in (Path(sys.base_prefix) / "tcl").glob("libt*.zip")] if sys.platform == "win32" else []
# What the install never loads (a full install with the built program proved it; repeat one when this list changes):
# - numpy and cairo: only the lettering render (wozmod.fonts, run on the developer machine) imports them;
# - Pillow's optional native modules, each imported in a try block that Pillow falls back from: AVIF, WebP, fonts,
#   colour management, Tk images, ImageMath and ImageMorph. The install reads and writes PNG with Pillow's core;
# - ssl and its OpenSSL libraries: an install makes no connection (tests/test_no_downloads.py). On Windows, excluding
#   _hashlib also drops libcrypto-3.dll; hot SHA-256 paths use wozmod_native and stdlib hashlib falls back to _sha2.
EXCLUDES = ["numpy", "cairo", "fontforge", "PIL._avif", "PIL._webp", "PIL._imagingft", "PIL._imagingcms",
            "PIL._imagingtk", "PIL._imagingmath", "PIL._imagingmorph", "ssl", "_ssl"]
# One program, as the console program wozmod was: wozmod-setup, which packaging/build.py adds beside it (a small
# launcher on Windows, a script on Linux), starts it with --setup-window (wozmod.__main__.program).
linux = sys.platform == "linux"
if linux:
    EXCLUDES.append("wozmod_native")  # ignore any development wheel
else:
    EXCLUDES.append("_hashlib")
program = Analysis(
    [str(root / "src/wozmod/__main__.py")],
    pathex=[str(root / "src")],
    datas=[
        *((str(root / name), name if (root / name).is_dir() else str(Path(name).parent)) for name in PACKAGED),
        *tcl_zips,
    ],
    binaries=[(str(root / "work/linux-release/wozmod_native.so"), ".")] if linux else [],
    hiddenimports=["wozmod.window"] if linux else ["wozmod_native", "wozmod.window"],
    excludes=EXCLUDES,
)
if linux:
    # The target provides both. Host copies could raise the minimum CPU or glibc version.
    program.binaries = [entry for entry in program.binaries if entry[0] not in {"libz.so.1", "libgcc_s.so.1"}]
    # Restore python-build-standalone's relocatable /install prefix in _sysconfigdata so frozen builds stay host-independent.
    prefixes = sorted({sys.base_prefix, str(Path(sys.base_prefix).resolve())}, key=len, reverse=True)
    cleaned = []
    for name, src, kind in program.pure:
        if kind == "PYMODULE" and name.startswith("_sysconfigdata_") and src and Path(src).is_file():
            text = Path(src).read_text(encoding="utf-8")
            for prefix in prefixes:
                text = text.replace(prefix, "/install")
            staged = Path(workpath) / f"{name}.py"
            staged.write_text(text, encoding="utf-8")
            src = str(staged)
        cleaned.append((name, src, kind))
    program.pure = cleaned
# The bootloader starts Python isolated, so it ignores PYTHONUTF8 and PYTHONHASHSEED, which install/steps.FIXED sets
# for each step worker: pin them here. UTF-8 mode: Windows would read files with cp1252. Hash seed 0: a step's set
# order, and so what it writes, is the same in every worker. PyInstaller 6.22 on Python 3.14 happens to give seed 0
# without it (it always sets hash_seed, which turns use_hash_seed on); the option makes it ours, not a side effect.
options = [("X utf8", None, "OPTION"), ("hash_seed=0", None, "OPTION")]
exe = EXE(PYZ(program.pure), program.scripts, options, exclude_binaries=True, name="wozmod", console=True)
COLLECT(exe, program.binaries, program.datas, name="wozmod")
