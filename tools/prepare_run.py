#!/usr/bin/env python3
"""Stage a disposable MOZ harness run under work/runtime-tests/.

The run gets links to the stock backup's files, reflinks of the install's d3d9.dll and wozmod/ folder (checked
against the installer's record), an overlay folder over the template Proton prefix, a seeded save
and a record of the mod files (game.sha256, and their stamps in fixtures.json), which game_harness.py run checks with
verify_copy before each launch. Runs, caches and saves live in the main checkout's work/, from any checkout; machine
paths come from its ignored work/harness.toml.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import checkout
from wozmod import install as installer
from wozmod.runtime.layout import c_array

REPO = Path(__file__).resolve().parents[1]
WORK = checkout.work()
CONFIG = checkout.config()
SAVE = "prefix/pfx/drive_c/users/steamuser/Documents/KOEI/Musou OROCHI Z/Savedata/save.dat"
STOCK_HASHED = ["OROCHI_Z.exe", *(f"LINKDATA{n}.{ext}" for n in "123" for ext in ("BIN", "IDX")),
                "data/Sound/Voice/Voice.bin"]


HASH_CACHE = WORK / "hash-cache.json"
MANIFEST = installer.MANIFEST  # the installer's record of every file it wrote, with its SHA-256
# the files an art build writes under wozmod/ (wozmod.art.build.build_art with hires, as the installer runs it)
ART_FILES = re.compile(r"wozmod/(entries/[0-9]+\.bin|glyphs\.bin|hires\.bin|prompts-(xbox|playstation|nintendo)(-hires)?\.bin)")
# the mod's own settings, as its Settings menu writes them to wozmod/settings.ini: section.key -> allowed values
SETTINGS = {"language.text": ("english", "japanese"), "language.voice": ("english", "japanese"),
            "camera.fov": None, "camera.moving_fix": ("on", "off"), "display.fps": ("60", "120", "144", "165", "240", "monitor"), "display.vsync": ("on", "off"),
            "display.all_characters": ("1", "0"), "display.long_distance": ("1", "0"),
            "display.mode": ("fullscreen", "windowed", "borderless"),
            # the runtime's display size list, read from its one source
            "display.size": tuple(f"{w}x{h}" for w, h in c_array(
                "display_sizes", (REPO / "runtime/display_fit.h").read_text(encoding="utf-8")))}
OVERLAID = ("prefix",)  # template parts a run sees through an overlay instead of a copy (the Steam runtime is its
# game slot's own: game_harness.RUNTIMES)


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def file_stamp(path: Path) -> list[int]:
    """A file's size, mtime and inode: equal stamps mean the same unchanged file, which need not be read again."""
    info = path.stat()
    return [info.st_size, info.st_mtime_ns, info.st_ino]


def cached_sha256s(paths: list[Path], cache_file: Path = HASH_CACHE) -> list[str]:
    """sha256 of each file, remembered by path, size, mtime and inode; any change rehashes. The misses are hashed in
    threads and the cache is written once.
    Shortcut: a file edited in place with its size and mtime restored is not noticed; keep the stock backup and
    installs read-only."""
    cache = json.loads(cache_file.read_text(encoding="utf-8")) if cache_file.is_file() else {}
    keys = [(str(path.resolve()), file_stamp(path)) for path in paths]
    missing = [(key, stamp) for key, stamp in keys if (cache.get(key) or {}).get("stamp") != stamp]
    if missing:
        with ThreadPoolExecutor() as pool:
            for (key, stamp), digest in zip(missing, pool.map(lambda m: sha256(Path(m[0])), missing), strict=True):
                cache[key] = {"stamp": stamp, "sha256": digest}
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        # a temporary file of its own: two checks staging at once must not rename each other's
        with tempfile.NamedTemporaryFile("w", dir=cache_file.parent, suffix=".next", delete=False, encoding="utf-8") as temporary:
            temporary.write(json.dumps(cache, indent=1) + "\n")
        Path(temporary.name).replace(cache_file)
    return [cache[key]["sha256"] for key, _ in keys]


def reflink(source: Path, target: Path) -> None:
    subprocess.run(["cp", "-a", "--reflink=always", str(source), str(target)], check=True)


def stock_backup() -> Path:
    if not CONFIG.is_file():
        raise ValueError(f"no {CONFIG}; write stock_backup = \"/path/to/stock/game\" there")
    stock = Path(tomllib.loads(CONFIG.read_text(encoding="utf-8"))["stock_backup"])
    if not (stock / "OROCHI_Z.exe").is_file():
        raise ValueError(f"no stock game at stock_backup: {stock}")
    return stock


def installed_files(install: Path, cache_file: Path = HASH_CACHE) -> dict[str, str]:
    """The install's files and their SHA-256, each matching the installer's own record, so a run plays what a
    player's install holds and nothing else."""
    try:
        listed = installer.read_manifest(install)
    except installer.InstallError as exc:
        raise ValueError(f"{install} has no installer record {MANIFEST}; stage a folder `wozmod install` wrote "
                         f"({exc})") from exc
    names = sorted(p.relative_to(install).as_posix() for p in [install / "d3d9.dll", *(install / "wozmod").rglob("*")]
                   if p.is_file())
    found = dict(zip(names, cached_sha256s([install / f for f in names], cache_file), strict=True))
    found.pop(MANIFEST)
    wrong = sorted(f for f in set(found) | set(listed) if found.get(f) != listed.get(f))
    if wrong:
        raise ValueError(f"{install} differs from its installer record at: {', '.join(wrong[:8])}")
    return found


def write_record(root: Path, files: dict[str, str], fixtures: dict) -> None:
    """Record the staged copy root/game: game.sha256 lists each checked file's SHA-256 by its name in game/, and
    fixtures.json keeps the fixtures with each file's stamp as staged, so verify_copy rehashes only a file that moved."""
    (root / "game.sha256").write_text("".join(f"{files[f]}  {f}\n" for f in sorted(files)), encoding="utf-8")
    (root / "fixtures.json").write_text(json.dumps(
        fixtures | {"stamps": {f: file_stamp(root / "game" / f) for f in sorted(files)}}, indent=2) + "\n", encoding="utf-8")


def recorded(root: Path) -> dict[str, str]:
    """game.sha256 of a staged run: each checked file's SHA-256 by its name in game/."""
    lines = local_path(root, "game.sha256").read_text(encoding="utf-8").splitlines()
    return {name: digest for digest, name in (line.split("  ", 1) for line in lines)}


def verify_copy(root: Path, game: Path) -> None:
    """Refuse a game copy whose mod files differ from the record write_record left, so a run never tests a changed
    build. A file with the stamp it was staged with is its unchanged reflink and is trusted unread; any other is hashed.
    Shortcut: a file rewritten in place with its size and mtime restored passes, as in cached_sha256s."""
    stamps = json.loads(local_path(root, "fixtures.json").read_text(encoding="utf-8"))["stamps"]
    for name, digest in recorded(root).items():
        path = game / name
        if not path.is_file():
            raise ValueError(f"the game copy lost {name} since prepare_run.py")
        if file_stamp(path) == stamps.get(name):
            continue
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError(f"the game copy changed since prepare_run.py: {name}")


def local_path(root: Path, name: str) -> Path:
    """root/name, refused when it leads out of the run or through a symlink."""
    path = root / name
    if path.resolve() != path or not path.is_relative_to(root):
        raise ValueError(f"run path must not contain symlinks: {path}")
    return path


def settings_ini(settings: list[str]) -> str:
    """settings.ini for section.key=value pairs, the file a player's earlier session left (Windows INI, CRLF)."""
    sections: dict[str, list[str]] = {}
    for pair in settings:
        key, _, value = pair.partition("=")
        allowed = SETTINGS.get(key, ())
        if key not in SETTINGS or (value not in allowed if allowed else not value.isdigit()):
            raise ValueError(f"setting {pair!r}: use one of {', '.join(SETTINGS)} with a value the Settings menu writes")
        section, _, name = key.partition(".")
        sections.setdefault(section, []).append(f"{name}={value}")
    return "".join(f"[{section}]\r\n" + "".join(f"{line}\r\n" for line in lines) for section, lines in sections.items())


# Proton deletes and recopies its Steam client, DXVK and vkd3d DLLs into the prefix on every launch (try_copy). A run
# sees the template prefix through an overlay, so each recopy writes the whole file into the run's own folder, about
# 120 MB a launch. The pinned copy is patched to keep a file that already holds the same bytes.
KEEP_IDENTICAL = "# wozmod: try_copy keeps a file that already holds the same bytes"
TRY_COPY = ("def try_copy(src, dst, prefix=None, add_write_perm=True, copy_metadata=False, optional=False,\n"
            "             follow_symlinks=True, track_file=None, link_debug=False):\n")
TRY_COPYFILE = "\ndef try_copyfile(src, dst):\n"
KEEP_IDENTICAL_CODE = f"""{KEEP_IDENTICAL}
def _keep_identical(copy):
    import filecmp

    def try_copy(src, dst, prefix=None, add_write_perm=True, copy_metadata=False, optional=False,
                 follow_symlinks=True, track_file=None, link_debug=False):
        path = os.path.join(prefix, dst) if prefix is not None else dst
        if os.path.isdir(path):
            path = os.path.join(path, os.path.basename(src))
        if (os.path.isfile(src) and (follow_symlinks or not os.path.islink(src)) and os.path.isfile(path)
                and not os.path.islink(path) and filecmp.cmp(src, path, shallow=False)):
            return
        return copy(src, dst, prefix, add_write_perm, copy_metadata, optional, follow_symlinks, track_file, link_debug)
    return try_copy


try_copy = _keep_identical(try_copy)

"""


def keep_identical(proton: str) -> str:
    """The Proton script with try_copy wrapped to keep identical files; unchanged when already patched. Refuses a
    script whose try_copy is not the one the wrapper was written for, so a newer Proton is not patched blind."""
    if KEEP_IDENTICAL in proton:
        return proton
    if TRY_COPY not in proton or TRY_COPYFILE not in proton or proton.index(TRY_COPY) > proton.index(TRY_COPYFILE):
        raise ValueError("this Proton's try_copy changed; update KEEP_IDENTICAL_CODE in tools/prepare_run.py for it")
    return proton.replace(TRY_COPYFILE, "\n" + KEEP_IDENTICAL_CODE + TRY_COPYFILE.lstrip("\n"), 1)


def proton_mtime(path: Path) -> str:
    """A file's mtime as Proton writes it into config_info (its getmtimestr): str of the float, "0" when missing."""
    try:
        return str(path.stat().st_mtime)
    except OSError:
        return "0"


def check_template(template: Path) -> None:
    """Refuse a template whose prefix a launch would rebuild. Wine rewrites its built-in DLLs when the prefix's
    .update-timestamp is not wine.inf's mtime, and Proton recopies them when config_info differs from what it computes
    at launch: its build's folders, the Steam folder, and the mtimes of Steam's client DLLs and of its default prefix.
    In a run those writes land in its own overlay, about 300 MB of unshared data per launch. So launch.sh runs a pinned
    copy of Proton in the template, and the prefix must have been set up by that copy since Steam last updated."""
    proton = template / "proton"
    if f'PROTON="{proton}/proton"' not in (template / "launch.sh").read_text(encoding="utf-8"):
        raise ValueError(f"{template}/launch.sh must run the pinned Proton {proton}/proton, not a copy that updates "
                         "itself (copy it there with cp -a --reflink=always)")
    if KEEP_IDENTICAL not in (proton / "proton").read_text(encoding="utf-8"):
        raise ValueError(f"{proton}/proton recopies unchanged DLLs into every run; patch it once with: "
                         "uv run python tools/refresh_template.py")
    stamp = (template / "prefix/pfx/.update-timestamp").read_text(encoding="utf-8").strip()
    info = (template / "prefix/config_info").read_text(encoding="utf-8").split("\n")
    steam, files = Path(info[3] if len(info) > 3 else ""), f"{proton}/files/"
    key = [f"{files}share/fonts/", f"{files}lib/", str(steam),
           *(proton_mtime(steam / "legacycompat" / name) for name in ("steamclient.dll", "steamclient64.dll", "Steam.dll")),
           f"{files}share/default_pfx/", proton_mtime(proton / "files/share/default_pfx/system.reg")]
    if stamp != str(int((proton / "files/share/wine/wine.inf").stat().st_mtime)) or info[1:9] != key:
        raise ValueError("the template prefix was set up by another Proton build or before Steam last updated; "
                         "refresh it once with: uv run python tools/refresh_template.py")


def key_configs(save: str) -> dict[str, bytes]:
    """The Key Config files (inputmap1.dat, inputmap2.dat) a save fixture brings, checked against its meta.json; a run
    without them keeps the template prefix's, whose maps name no pad."""
    fixture = WORK / "saves" / save
    hashes = json.loads((fixture / "meta.json").read_text(encoding="utf-8")).get("inputmap_sha256", {}) if fixture.is_dir() else {}
    files = {name: (fixture / name).read_bytes() for name in hashes}
    for name, data in files.items():
        if hashlib.sha256(data).hexdigest() != hashes[name]:
            raise ValueError(f"{fixture}/{name} changed since export")
    return files


def save_data(save: str, template: Path) -> tuple[bytes | None, str]:
    """The save.dat a run starts with, and its name for fixtures.json: a fixture under work/saves (its meta.json hash
    checked), a save.dat file, or none for a fresh profile, which the template prefix must then not supply instead."""
    if save == "none":
        if (template / SAVE).exists():
            raise ValueError(f"--save none: the template prefix holds {template / SAVE}, which the run would see "
                             "through its overlay; move it to a fixture under work/saves")
        return None, save
    fixture = WORK / "saves" / save
    if not fixture.is_dir():
        path = Path(save).resolve(strict=True)
        return path.read_bytes(), str(path)
    meta = json.loads((fixture / "meta.json").read_text(encoding="utf-8"))
    data = (fixture / "save.dat").read_bytes()
    if hashlib.sha256(data).hexdigest() != meta["save_sha256"]:
        raise ValueError(f"{fixture}/save.dat changed since export")
    return data, save


# An archive entry an art build may add to the install's: the runtime serves every wozmod/entries/<key>.bin it finds.
NEW_ENTRY = re.compile(r"wozmod/entries/[0-9]+\.bin")


def art_build(folder: Path, files: dict[str, str]) -> list[str]:
    """--file pairs that swap all of the install's menu art for an art build's: folder/wozmod as
    `python -m wozmod.art.build --output-dir FOLDER --hires` or `python -m wozmod.art compose` wrote it. Refused
    unless it holds every art file of the install record and nothing else, so a run never mixes two builds' art."""
    built = {p.relative_to(folder).as_posix(): p for p in (folder / "wozmod").rglob("*") if p.is_file()}
    installed = {name for name in files if ART_FILES.fullmatch(name)}
    if stray := sorted(set(built) - installed):
        raise ValueError(f"--art {folder}: not menu art of the install record: {', '.join(stray[:8])}")
    if missing := sorted(installed - set(built)):
        raise ValueError(f"--art {folder}: not a whole art build (give --hires), it lacks {', '.join(missing[:8])}")
    return [f"{name}={path}" for name, path in sorted(built.items())]


def prepare(name: str, install: Path, dll: Path | None, save: str, cache_file: Path = HASH_CACHE,
            settings: list[str] = (), replace: list[str] = (), art: Path | None = None) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", name):
        raise ValueError("run name is a short filename of letters, digits, . _ and -")
    template = WORK / "runtime-tests/_template"
    check_template(template)
    files = installed_files(install, cache_file)
    replaced = {}  # an installed file swapped for a working build, as --dll does for d3d9.dll; fixtures.json lists them
    for pair in [*replace, *(art_build(art, files) if art else [])]:
        listed, _, source = pair.partition("=")
        if (listed not in files and not NEW_ENTRY.fullmatch(listed)) or listed == "d3d9.dll":
            raise ValueError(f"--file {pair!r}: name a file of the install record, such as wozmod/table.bin=PATH "
                             "(d3d9.dll goes in with --dll)")
        if listed in replaced:
            raise ValueError(f"{listed} is swapped twice (by --file and --art?)")
        replaced[listed] = Path(source).resolve(strict=True)
    ini = settings_ini(settings) if settings else None
    dll = (dll or install / "d3d9.dll").resolve(strict=True)
    data, save = save_data(save, template)
    maps = key_configs(save)
    stock, root = stock_backup(), WORK / "runtime-tests" / name
    if root.exists():
        raise ValueError(f"exists: {root}")
    # Proton's lsteamclient loads $HOME/.steam/sdk64/steamclient.so; the harness HOME is run-local.
    (root / "home/.steam").mkdir(parents=True)
    for sdk in ("sdk32", "sdk64"):
        (root / "home/.steam" / sdk).symlink_to((Path.home() / ".steam" / sdk).resolve(strict=True))
    # The game reads the stock files through links into the read-only backup (it only adds files of its own), so a
    # run copies none of its 5.5 GB and only the mod's files are checked.
    game = root / "game"
    game.mkdir()
    for entry in sorted(stock.iterdir()):
        if entry.name not in ("d3d9.dll", "wozmod", "moz-english"):  # moz-english: the old build's folder
            (game / entry.name).symlink_to(entry)
    reflink(dll, game / "d3d9.dll")
    reflink(install / "wozmod", game / "wozmod")
    for listed, source in replaced.items():
        (game / listed).unlink(missing_ok=True)  # never write through the install's shared extent
        reflink(source, game / listed)
    if ini:  # the game rewrites it, so game.sha256 leaves it out
        (game / "wozmod/settings.ini").write_text(ini, newline="", encoding="utf-8")
    files |= dict(zip(["d3d9.dll", MANIFEST, *replaced], cached_sha256s([dll, install / MANIFEST, *replaced.values()],
                                                                       cache_file), strict=True))
    # The prefix is the template's seen through an overlay (game_harness.py run): the run's prefix/ holds only what the
    # run writes, here the game link and the save.
    for part in OVERLAID:
        (root / part).mkdir()
    link = root / "prefix/pfx/drive_c/Games/Musou Orochi Z"
    link.parent.mkdir(parents=True)
    link.symlink_to(game)
    shutil.copyfile(template / "launch.sh", root / "launch.sh")
    shutil.copymode(template / "launch.sh", root / "launch.sh")
    target = root / SAVE
    target.parent.mkdir(parents=True, exist_ok=True)
    if data is not None:
        target.write_bytes(data)
    for name, map_data in maps.items():
        (target.parent.parent / name).write_bytes(map_data)
    stock_sha256 = dict(zip(STOCK_HASHED, cached_sha256s([stock / f for f in STOCK_HASHED], cache_file), strict=True))
    write_record(root, files, {
        "save": {"name": save, "sha256": None if data is None else hashlib.sha256(data).hexdigest(),
                 "key_configs": sorted(maps)}, "dll": str(dll),
        "install": str(install),
        "version": installer.installed_version(install),
        "settings": list(settings),
        "replaced": {listed: str(source) for listed, source in replaced.items()},
        "stock": {"path": str(stock), "sha256": stock_sha256},
        "overlays": {part: str(template / part) for part in OVERLAID}})
    return root


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("name", help="new run directory name under work/runtime-tests")
    parser.add_argument("--install", type=Path, required=True, help="directory holding d3d9.dll and wozmod/")
    parser.add_argument("--dll", type=Path, help="use this d3d9.dll instead of the install's, such as instrumented/d3d9.dll")
    parser.add_argument("--save", default="full-unlock",
                        help="fixture under work/saves (default full-unlock), a save.dat path, or none for a fresh profile")
    parser.add_argument("--setting", action="append", default=[], metavar="SECTION.KEY=VALUE",
                        help="a mod setting the player saved earlier, such as display.fps=120 (default: none, as installed)")
    parser.add_argument("--file", action="append", default=[], metavar="INSTALLED=PATH",
                        help="swap one installed file for a working build, such as wozmod/table.bin=work/x/table.bin")
    parser.add_argument("--art", type=Path, metavar="DIR",
                        help="swap all of the install's menu art for an art build's output folder (DIR/wozmod)")
    args = parser.parse_args(argv)
    try:
        print(prepare(args.name, args.install.resolve(strict=True), args.dll, args.save, settings=args.setting,
                      replace=args.file, art=args.art and args.art.resolve(strict=True)))
        return 0
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        print(f"prepare_run: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
