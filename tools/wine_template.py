"""Immutable Wine prefixes. Runs overlay one generation, even while another is being built."""
import getpass
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

USER = getpass.getuser()
LAUNCH = r'''set -eu
cd "$GAME_DIR"
export WINEDLLOVERRIDES="d3d9,dxgi=n,b;mscoree,mshtml="
export DXVK_CONFIG="d3d9.cachedWriteOnlyBuffers = True"
exec wine 'C:\Games\Musou Orochi Z\OROCHI_Z.exe'
'''


def dxvk(work: Path) -> Path:
    local = work / "dxvk/x32"
    packaged = Path("/usr/share/dxvk/x32")
    default = packaged if packaged.is_dir() and not local.exists() else local
    folder = Path(os.environ.get("WOZMOD_DXVK", default)).resolve()
    for name in ("d3d9.dll", "dxgi.dll"):
        if not (folder / name).is_file():
            raise FileNotFoundError(f"Set WOZMOD_DXVK to the 32-bit DXVK folder (missing {folder / name})")
    return folder


def template(work: Path) -> Path:
    folder = dxvk(work)
    libs = {name: (folder / name).read_bytes() for name in ("d3d9.dll", "dxgi.dll")}
    metadata = json.dumps(dict(user=USER, wine=subprocess.check_output(["wine", "--version"], text=True, encoding="utf-8").strip(),
                               recipe=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                               dxvk={name: hashlib.sha256(data).hexdigest() for name, data in libs.items()}))
    base = work / "runtime-tests/_template"
    target = base / hashlib.sha256(metadata.encode()).hexdigest()
    if target.is_dir():
        return target
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        stage = Path(tmp) / "stage"
        prefix = stage / "prefix"
        home = Path(tmp) / "home"
        home.mkdir()
        stage.mkdir()
        env = dict(os.environ, WINEPREFIX=str(prefix), HOME=str(home), WINEARCH="win64",
                   WINEDLLOVERRIDES="mscoree,mshtml=", WINEDEBUG="-all")
        subprocess.run(["xvfb-run", "-a", "wineboot", "-i"], env=env, check=True, timeout=120)
        subprocess.run(["wineserver", "-w"], env=env, check=True, timeout=60)
        profile = prefix / "drive_c/users" / USER
        for item in profile.iterdir():
            if item.is_symlink():
                item.unlink()
                item.mkdir()
        for name, data in libs.items():
            dll = prefix / "drive_c/windows/syswow64" / name
            dll.unlink(missing_ok=True)
            dll.write_bytes(data)
        (stage / "metadata.json").write_text(metadata, encoding="utf-8")
        try:
            stage.rename(target)
        except OSError:
            if not target.is_dir():
                raise
    return target
