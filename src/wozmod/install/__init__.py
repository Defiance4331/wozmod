"""Install and uninstall wozmod in a stock Musou Orochi Z folder from the player's own inputs."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from wozmod.version import __version__ as VERSION
from wozmod import progress as reporting
from wozmod import native, platform, remembered, resources
from wozmod.donors.discs import DISCS, DonorsFolder
from wozmod.install import manifest, step_keys, steps
from wozmod.install.stock import STEPS, Verdict, check_game
from wozmod.progress import Progress

MANIFEST = "wozmod/install.json"
RECORD_FORMAT = 2  # 1: files only; 2: also each step's key and files, and each movie's key (see _write_manifest)
RUNTIME_FILES = ("wozmod/settings.ini", "wozmod/runtime.log", "wozmod/runtime.crash.log")  # written by the game, not by the installer

# The game folder is checked piece by piece: only the parts of the stock files the build reads (install/stock.py).

_MOD_PATH = re.compile(r"d3d9\.dll|wozmod(/[A-Za-z0-9_][A-Za-z0-9_.-]*)+")


class InstallError(Exception):
    """An input, the game folder or an existing install stops the operation."""


GIB = 1 << 30
# What the whole install holds (every process it starts, all steps side by side), measured on Windows 11 and Linux in
# 2026-11: at one worker it peaks at 1.91 GiB (Windows, committed) and 1.95 GiB (Linux, resident), rounded up here; most
# of it is the voices step's clips and its Dream scenes, which fewer workers cannot shrink. A worker is a thread in each
# step, so one more adds only its own work: one ffmpeg in the voices step (89 MiB on Windows, 75 MiB on Linux), a Dream
# scene cut beside the others, and its art thread's share; seven workers peaked 0.50 GiB (Windows) and 0.57 GiB (Linux)
# above one.
INSTALL_MEMORY = 2 * GIB
WORKER_MEMORY = GIB // 8


def default_workers(cpus: int, memory: tuple[int, int] | None) -> int:
    """Workers that leave the player one core and a quarter of RAM (at least 2 GiB) free, beside what the install
    needs at one worker; never fewer than one."""
    workers = max(1, cpus - 1)
    if memory:
        total, available = memory
        spare = available - max(total // 4, 2 * GIB) - INSTALL_MEMORY
        workers = min(workers, 1 + max(0, spare // WORKER_MEMORY))
    return workers


def worker_count() -> int:
    """Worker processes for each build stage: WOZMOD_JOBS, else what the CPUs and free RAM allow."""
    value = os.environ.get("WOZMOD_JOBS", "")
    if not value:
        return default_workers(os.process_cpu_count() or 1, platform.memory())
    if not value.isdecimal() or int(value) < 1:
        raise InstallError(f"WOZMOD_JOBS must be a whole number of 1 or more, not {value!r}")
    return int(value)


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@dataclass(frozen=True)
class Input:
    """A path the player gives, and how the command line, the setup window and the install name it."""
    label: str  # error lines, the terminal's prompts and the window's row
    help: str | None  # --help; None hides the option
    kind: str | None = None  # the window's picker: folder, image or file; None keeps it out of the window
    note: str = ""  # the window's line under the row: what to pick
    row: str | None = None  # the window's row, where it differs from label
    disc: str | None = None  # an already decrypted program file: its disc, and the program input it stands in for
    tool: str | None = None


def _decrypted(disc: str, tool: str, what: str, help_what: str, note: str) -> Input:
    title = DISCS[disc].title
    return Input(f"Already decrypted {title} {what}", f"advanced: in place of --{tool}, the {title} {help_what} already "
                 "decrypted", "file", note, disc=disc, tool=tool)


# Every input, once, in the order the command line, the terminal and the window list them.
INPUTS = {
    "game": Input("Game folder", "the stock Musou Orochi Z folder", "folder",
                  "The folder that contains the game's .exe (the Japanese PC release).", "Musou Orochi Z folder"),
    **{name: Input(f"{disc.title} disc image", f"{disc.title} disc image", "image", "The .iso file made from this disc.",
                   disc.title) for name, disc in DISCS.items()},
    "x360-tool": Input("Xbox 360 decryption program",
                       "a decryption program you already have, for the default.xex on both Xbox 360 discs", "file",
                       "A decryption program you already have for default.xex, the encrypted file on both Xbox 360 discs."),
    "psp-tool": Input("PSP decryption program", "a decryption program you already have, for the PSP EBOOT.BIN", "file",
                      "A decryption program you already have for EBOOT.BIN, the PSP game's encrypted file."),
    "wo2-x360-file": _decrypted("wo2-x360", "x360-tool", "program file", "program file",
                            "The decrypted program inside its default.xex (about 18 MB). Use it instead of the program above."),
    "wo1-x360-file": _decrypted("wo1-x360", "x360-tool", "program file", "program file",
                                "The decrypted program inside its default.xex (about 17 MB). Use it instead of the program above."),
    "wo2-psp-file": _decrypted("wo2-psp", "psp-tool", "EBOOT", "EBOOT.BIN",
                           "The decrypted PSP_GAME/SYSDIR/EBOOT.BIN. Use it instead of the program above."),
    "lettering": Input("lettering.zip", None),  # for development: a lettering bundle, such as the release's
    "dll": Input("d3d9.dll", None),  # with SDL3.dll beside it, from packaging/release_assets.py
    "speech": Input("Speech model folder", None),  # PocketSphinx's US English model (voices.phones.MODEL)
    "separator": Input("Dream voice model folder", None),  # the separator's model and runtime (voices.separation.MODEL)
}
RELEASE_FILES = ("lettering", "dll", "speech", "separator")  # what the release download gives the install, beside the program
# disc image input: (the encrypted file inside the image, the decryption program input the player has for it,
# the alternative input: that file already decrypted, checked against the pin and never run). One program serves
# both Xbox 360 discs.
FILES = {disc: file for disc in DISCS for file, each in INPUTS.items() if each.disc == disc}
PROGRAMS = {disc: (DISCS[disc].program.member, INPUTS[file].tool, file) for disc, file in FILES.items()}
TOOLS = {tool: tuple(disc for disc, (_, each, _) in PROGRAMS.items() if each == tool) for _, tool, _ in PROGRAMS.values()}
FILE_PROGRAMS = {file: disc for disc, file in FILES.items()}
NEITHER = "Pick a decryption program, or a decrypted file under Advanced."
WRONG_FILE = ("This is not the decrypted file wozmod needs. Pick the file your decryption program made, "
              "or give wozmod the program instead.")
FILE_IN_IMAGE = "Not needed: your disc image already has the decrypted file. Clear this box."
FILE_AND_PROGRAM = "You also gave the decryption program. Give one or the other: clear this box or the program."
IMAGE_FIRST = "Pick the right disc image first."
_TOOL_RUNS: dict[tuple, tuple[bytes | None, str]] = {}  # one run per program and image, whoever asks (window, check, build)
_TOOL_LOCK = threading.Lock()


def _trimmed(disc: str, path: Path | str) -> bytes | None:
    """The pinned decrypted program when this file is it (extra trailing bytes allowed); else None. Nothing runs."""
    from wozmod.donors import read_pinned

    try:
        return read_pinned(path, DISCS[disc].program.plain)
    except OSError:
        return None


def program_in_image(disc: str, image: Path | str) -> bytes | None:
    """The decrypted program the disc image already holds, or None."""
    from wozmod.donors import read_disc_member, trim_program

    try:
        data = read_disc_member(Path(image), DISCS[disc].donor, DISCS[disc].program.member)
    except (OSError, ValueError):
        return None
    return None if data is None else trim_program(data, DISCS[disc].program.plain)


def resolve_program(disc: str, inputs: dict, log=None) -> tuple[str, bytes | str]:
    """(the input the outcome belongs to, the pinned program of this disc image or the plain problem).

    Each disc takes one source: a decrypted copy in the disc image, a decrypted file, or the decryption program.
    A decrypted file given beside either other source is refused on its own row. Only the program runs anything.
    """
    _, tool, file_input = PROGRAMS[disc]
    image, file = inputs.get(disc), inputs.get(file_input)
    held = program_in_image(disc, image) if image and not check_input(disc, image) else None
    if file:
        if held is not None:
            return file_input, FILE_IN_IMAGE
        if inputs.get(tool):
            return file_input, FILE_AND_PROGRAM
        return file_input, check_input(file_input, file) or _trimmed(disc, file)
    if held is not None:
        return disc, held
    return tool, decrypt_with_tool(disc, inputs.get(tool), image, log)


def decrypt_with_tool(disc: str, tool: Path | str | None, image: Path | str | None, log=None) -> bytes | str:
    """The pinned program, made by running the player's decryption program on the encrypted file from the disc
    image; or the plain reason it cannot be made. The result is kept, so the window and the install run it once."""
    from wozmod.donors import NOT_PRODUCED, read_disc_member, run_tool, trim_program

    member = DISCS[disc].program.member
    if not tool:
        return NEITHER
    if not image or check_input(disc, image):
        return IMAGE_FIRST
    tool, image = Path(tool), Path(image)
    if not tool.is_file():
        return "File not found."
    try:
        data = read_disc_member(image, DISCS[disc].donor, member)
    except (OSError, ValueError):
        return "The disc image cannot be read."
    decrypted, encrypted = DISCS[disc].program.plain, DISCS[disc].program.encrypted
    if data is None or data != trim_program(data, encrypted):
        return f"{member.rsplit('/', 1)[-1]} on the disc image is not the supported file."
    key = (disc, tool, image, tool.stat().st_mtime_ns, image.stat().st_mtime_ns)
    with _TOOL_LOCK:  # the input check (on its own thread) and the build ask at once: run the program once
        if key not in _TOOL_RUNS:
            if len(_TOOL_RUNS) >= 4:
                _TOOL_RUNS.clear()
            _TOOL_RUNS[key] = run_tool(tool, decrypted, data)
        program, transcript = _TOOL_RUNS[key]
    if log:
        log(transcript)
    return program if program is not None else NOT_PRODUCED


@dataclass(frozen=True)
class ProgramStatus:
    """One decryption program input's verdict. The install, the command line and the window all word theirs from it."""

    covered: str | None  # None while a disc it serves has no usable decrypted file, so the program is needed; else
    # "disc" when each disc image holds the file, "file" when a decrypted file under Advanced stands in
    problems: dict[str, str]  # each plain problem on the input that caused it: the program (also when it is given
    # but not needed), a decrypted file, or a disc image the program cannot be checked against (IMAGE_FIRST)
    made: bool  # the program made the file for at least one disc

    def verdict(self, tool: str) -> str | None:
        """What the program's own row says: its own problem, else that a disc image it needs is wrong."""
        return self.problems.get(tool) or (IMAGE_FIRST if IMAGE_FIRST in self.problems.values() else None)


def file_problem(file: str, inputs: dict) -> str | None:
    """The problem a given decrypted file input shows, worded as `program_status` words it. Nothing runs."""
    found = resolve_program(FILE_PROGRAMS[file], inputs)[1]
    return found if isinstance(found, str) else None


def program_status(tool: str, inputs: dict, log=None) -> ProgramStatus:
    """Check each disc the program serves on its own, in `resolve_program`'s order. The program runs (once, and the
    result is kept) only on a disc whose image holds no decrypted copy and that has no decrypted file given."""
    problems, covered, made = {}, [], False
    for disc in TOOLS[tool]:
        source, found = resolve_program(disc, inputs, log)
        if found == IMAGE_FIRST:  # the program cannot be checked here: the problem is the image's
            source = disc
        if found == FILE_IN_IMAGE:  # the image's copy stands; only the file row is wrong
            covered.append("disc")
        if isinstance(found, str):
            problems.setdefault(source, found)
        elif source == tool:
            made = True
        else:
            covered.append("disc" if source == disc else "file")
    whole = len(covered) == len(TOOLS[tool])
    if whole and inputs.get(tool):  # a file covers a disc only with no program given, so here each image holds it
        problems[tool] = ("Not needed: your disc images already have the decrypted files. Clear this box."
                          if len(TOOLS[tool]) > 1 else FILE_IN_IMAGE)
    return ProgramStatus(("disc" if set(covered) == {"disc"} else "file") if whole else None, problems, made)


def check_input(name: str, path: Path | str) -> str | None:
    """None when this input is the supported file or folder; else one plain reason.

    The setup window and `check_inputs` both call this, so they never disagree.
    """
    path = Path(path)
    if name == "game":
        return _game_check(path, planned_rebuild(path))[0]
    if name in DISCS:
        from wozmod.donors import check_donor_image

        if not path.is_file():
            return "File not found. Pick the .iso file again."
        try:
            check_donor_image(path, DISCS[name].donor)
        except (OSError, ValueError):
            return f"Not the {INPUTS[name].label}. Pick the .iso made from that disc."
        return None
    if name in FILE_PROGRAMS:  # an already decrypted file: read, never run
        if not path.is_file():
            return "File not found. Pick the file again."
        return None if _trimmed(FILE_PROGRAMS[name], path) is not None else WRONG_FILE
    if name == "speech":
        from wozmod.voices.phones import model_problem

        if problem := model_problem(path):
            return f"{problem}. Download wozmod again."
        return None
    if name == "separator":
        from wozmod.voices.separation import model_problem

        if problem := model_problem(path):
            return f"{problem}. Download wozmod again."
        return None
    return None if path.is_file() else "File not found. Download wozmod again."  # lettering.zip, d3d9.dll


def _shipped_dll() -> Path | None:
    """The release's d3d9.dll, which the window and the packaged command line install; None where there is none (a
    development checkout)."""
    path = resources.root() / "d3d9.dll"
    return path if path.is_file() else None


def _game_check(path: Path, rebuilt=STEPS, dll: Path | None = None) -> tuple[str | None, Verdict | None]:
    """(the reason the game folder cannot be used or None, what check_game found). Only a changed piece that a step
    in rebuilt reads stops the install; exe code wozmod patches that another mod changed always does. The exe's code
    is checked against the guards of ``dll``, else of the release's own d3d9.dll."""
    if not path.is_dir():
        return "Not a folder. Pick the folder that contains the game's .exe.", None
    verdict = check_game(path, dll=dll or _shipped_dll())
    return verdict.problem(rebuilt), verdict


def check_inputs(game: Path, inputs: dict[str, Path | None], log=None, rebuilt=STEPS) -> list[str]:
    """Raise one InstallError naming every missing or wrong input; else return the notes for the player (what
    another mod in the game folder also replaces, and what it changed that only kept steps read). rebuilt: the steps
    this install builds; the others are kept from the last install.

    The release download's two files and its two models come first, on their own: a wrong download is named in
    a moment, not after the seconds the game folder's hashes take. Every other wrong input is then named in one error.
    """
    if wrong := [f"{INPUTS[name].label}: {problem}" for name in RELEASE_FILES
                 if (problem := check_input(name, inputs[name]))]:
        raise InstallError("\n".join(wrong))
    problem, verdict = _game_check(Path(game), rebuilt, inputs["dll"])
    problems = {"game": problem}
    for name in DISCS:
        problems[name] = check_input(name, inputs[name])
    for tool in TOOLS:  # a wrong disc image is named once, on the image: its key is already set above
        for source, problem in program_status(tool, inputs, log).problems.items():
            problems.setdefault(source, problem)
    lines = [f"{INPUTS[name].label}: {problem}" for name, problem in problems.items() if problem]
    if "voices" in rebuilt and resources.ffmpeg() is None:
        lines.append("ffmpeg was not found on PATH; the voice build needs it")
    if "voices" in rebuilt and not all(hasattr(native.module, name) for name in ("xcorr_lag", "lip_shapes", "aligned_phones", "separator_spectrum")):
        # a checkout synced without --extra native, or before the package gained the mouths
        lines.append("the wozmod-native package is missing or out of date; the voice build needs it for the Dream "
                     "movies and scenes and the event lines' mouths")
    if "art" in rebuilt and not all(hasattr(native.module, name) for name in ("strokes", "nearest_cuts", "unglowed")):
        lines.append("the wozmod-native package is missing or out of date; the art build needs it to read the "
                     "lettering faces")
    if lines:
        raise InstallError("\n".join(lines))
    return [*verdict.notes(), *verdict.kept_notes(rebuilt)]


def read_manifest(game: Path) -> dict[str, str]:
    """The install record's files and their SHA-256, refused (InstallError) when unreadable or naming a file the
    installer never writes."""
    return _read_record(game)["files"]


def _read_record(game: Path) -> dict:
    path = game / MANIFEST
    try:
        record = json.loads(path.read_bytes())
        files = record["files"]
        if not isinstance(files, dict):
            raise ValueError("expected a map of file names to hashes")
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise InstallError(f"{path} is unreadable: {error}") from error
    for name, digest in files.items():
        if (not _MOD_PATH.fullmatch(name) or name == MANIFEST or ".." in name.split("/")
                or not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest)):
            raise InstallError(f"{path} lists {name!r}, which the installer never writes; nothing was removed")
    return record


def _prune(game: Path, names) -> None:
    """Remove the now-empty folders that held these files, deepest first."""
    folders = {parent for name in names for parent in (game / name).parents
               if parent.is_relative_to(game / "wozmod")}
    for folder in sorted(folders, key=lambda p: len(p.parts), reverse=True):
        try:
            folder.rmdir()
        except OSError:
            pass


def _remove(game: Path, files: dict[str, str]) -> dict[str, str]:
    """Delete each listed file whose SHA-256 still matches; return the changed ones."""
    changed = {}
    for name, digest in files.items():
        path = game / name
        if not path.is_file():
            continue
        if _sha256(path) == digest:
            path.unlink()
        else:
            changed[name] = digest
    return changed


def _unlock(game: Path, names, log) -> None:
    """Give the installed files the game folder's permissions before anything reads them: releases up to 0.2.1
    placed them so that only the account that installed them could open them (platform.match_folder_access)."""
    try:
        changed = platform.match_folder_access(game / name for name in names)
    except PermissionError as error:
        raise InstallError(f"wozmod needs administrator rights, just this once, to fix its files in {game}. Close "
                           "wozmod, right-click wozmod-setup.exe, choose \"Run as administrator\", and try "
                           "again.") from error
    if changed:
        log(f"gave {changed} installed files the game folder's permissions")


def _write_manifest(game: Path, files: dict[str, str], version: str | None = VERSION, steps: dict | None = None) -> None:
    """Write the install record: format 2 holds the version, the platform and every installed file with its SHA-256,
    and, when steps is given, each step's key and files ({"key", "parts", "files"}) and each movie's key under
    "movies". Every later version reads every earlier format; uninstall needs only "files"."""
    path = game / MANIFEST
    temporary = path.with_name(path.name + ".tmp")
    record = {"format": RECORD_FORMAT, **({"version": version} if version else {}), "platform": platform.NAME,
              "files": dict(sorted(files.items())), **({"steps": steps} if steps is not None else {})}
    temporary.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def installed_version(game: Path) -> str | None:
    """The wozmod version that wrote the install record, or None for a record that does not say."""
    try:
        version = json.loads((Path(game) / MANIFEST).read_text(encoding="utf-8")).get("version")
    except (OSError, ValueError, AttributeError):
        return None
    return version if isinstance(version, str) else None


def existing_install(game: Path) -> str | None:
    """The wozmod version that installed here; "0" for a record written before versions were recorded;
    None when wozmod is not installed."""
    return (installed_version(game) or "0") if (Path(game) / MANIFEST).is_file() else None


def _version_key(version: str | None) -> tuple[int, ...] | None:
    if version is None:
        return (0,)  # records written before versions were recorded
    parts = version.split(".")
    return tuple(int(p) for p in parts) if all(p.isascii() and p.isdecimal() for p in parts) else None


# The question before a reinstall of the same version, which keeps every intact part and builds the rest (row 34):
# (what is installed, the question). The command line joins them with a space, the window with a blank line.
REINSTALL_QUESTION = ("wozmod {version} is already installed here.",
                      "Install it again? Parts that are already up to date are kept, and your settings stay.")


def install_state(game: Path) -> tuple[str, str | None]:
    """How an install here would go: ("none" | "update" | "reinstall" | "downgrade", the installed version).

    "downgrade" (a newer version, or one this wozmod cannot read) is the only state that needs consent.
    """
    game = Path(game)
    return _state(_read_record(game) if (game / MANIFEST).is_file() else None)


def _state(record: dict | None) -> tuple[str, str | None]:
    if record is None:
        return "none", None
    found = record.get("version") if isinstance(record.get("version"), str) else None
    have, now = _version_key(found), _version_key(VERSION)
    if found == VERSION:
        return "reinstall", found
    return ("update" if have is not None and have < now else "downgrade"), found


def uninstall(game: Path, keep_settings: bool = True, log=print) -> dict[str, str]:
    """Delete the files the install wrote; return (and keep listed) any the player changed.

    keep_settings=False also deletes the files the game wrote (settings and log), so a stock folder is left.
    """
    game = Path(game)
    if not (game / MANIFEST).is_file():
        raise InstallError(f"no wozmod install in {game} ({MANIFEST} is missing)")
    files = read_manifest(game)
    version = installed_version(game)
    _unlock(game, files, log)
    changed = _remove(game, files)
    if changed:
        _write_manifest(game, changed, version)
        for name in changed:
            log(f"changed since install, left in place: {name}")
    else:
        (game / MANIFEST).unlink()
    if not keep_settings:
        for name in RUNTIME_FILES:
            (game / name).unlink(missing_ok=True)
        log("removed your wozmod settings")
    _prune(game, [*files, MANIFEST])
    log(f"removed {len(files) - len(changed)} of {len(files)} installed files")
    return changed


@dataclass(frozen=True)
class Reuse:
    """What an install keeps from the last one: the installed files left in place, and what it builds."""

    kept: dict[str, str]  # installed file -> SHA-256, left where it is
    previous: dict[str, list[str]]  # files of each kept step
    rebuilt: tuple[str, ...]  # the steps to build, in STEPS order
    movies: tuple[str, ...]  # the movies to copy from the discs, by their place in the game folder
    keys: dict
    pins: dict[str, str]
    reasons: dict[str, str]  # step -> why it is kept or built, for the install log

    def record(self, written: dict[str, list[str]], files: dict[str, str]) -> dict:
        """Every installed step gets the current identity, whether built or kept."""
        names = self.previous | written
        record = {"movies": self.pins}
        for step, identity in self.keys.items():
            installed = {name: files[name] for name in names[step]}
            record[step] = {"key": step_keys.installed_key(identity, installed),
                            "parts": identity["parts"], "files": names[step]}
        return record


def _intact(game: Path, names, files: dict[str, str]) -> list[str]:
    """The names whose installed file is missing or no longer has its recorded SHA-256 (hashed side by side)."""
    def broken(name: str) -> bool:
        path = game / name
        return not path.is_file() or _sha256(path) != files[name]

    with ThreadPoolExecutor(4) as pool:  # hashlib lets go of the GIL
        return [name for name, bad in zip(names, pool.map(broken, names), strict=True) if bad]


def _recorded_steps(record: dict) -> dict | str:
    """The record's steps, or why they cannot be used (then every step is built)."""
    if record.get("format") != RECORD_FORMAT or not isinstance(record.get("steps"), dict):
        return "the last install was made by a wozmod from before step keys"
    if record.get("platform") != platform.NAME:
        return f"the last install was made on {record.get('platform')}"
    steps, files = record["steps"], record["files"]
    owners = set()
    for step in (*STEPS, "movies"):
        if step not in steps:
            continue
        claim = steps[step]
        if not isinstance(claim, dict):
            return f"the install record's {step} is unreadable"
        names = list(claim) if step == "movies" else claim.get("files")
        if (not isinstance(names, list) or (step != "movies" and not isinstance(claim.get("key"), str))
                or not isinstance(claim.get("parts", {}), dict)):
            return f"the install record's {step} is unreadable"
        for name in names:
            if not isinstance(name, str) or name not in files or name in owners:
                return f"the install record has an unknown or repeated file in {step}"
            owners.add(name)
    return steps


def _changed_parts(old: dict, new: dict) -> str:
    names = {"mod": "the mod's code or data", "game": "the game files it reads", "donors": "the disc files it reads",
             "lettering": "lettering.zip", "speech": "the speech model", "separator": "the Dream voice model",
             "environment": "WOZMOD_ settings"}
    parts = [names.get(p, p) for p in new if (old or {}).get(p) != new[p]]
    return ", ".join(parts) or "its key"


def _candidates(record: dict | None, keys: dict) -> tuple[dict[str, list[str]], dict[str, str]]:
    """Files eligible to keep, and the reason for each rebuild. Setup and install use the same decision."""
    steps = _recorded_steps(record) if record else "no earlier install"
    if isinstance(steps, str):
        return {}, dict.fromkeys(STEPS, f"built: {steps}")
    candidates, reasons = {}, {}
    for step in STEPS:
        old = steps.get(step, {})
        if step not in keys:
            reasons[step] = "built: no step keys"
        elif old and step_keys.matches(step, keys[step], old["key"], {n: record["files"][n] for n in old["files"]}):
            candidates[step] = old["files"]
        else:
            changed = _changed_parts(old.get("parts"), keys[step]["parts"])
            reasons[step] = f"built: changed since the last install: {changed}"
    return candidates, reasons


def plan_reuse(game: Path, lettering: Path, record: dict | None, log=print) -> Reuse:
    """Check every eligible file on disk. Copied movies have their own donor pins even without step keys."""
    pins = step_keys.movie_keys()
    try:
        keys = step_keys.keys(lettering=lettering)
    except (step_keys.StepKeyError, OSError, ValueError) as error:
        log(f"wozmod cannot make step keys ({error})")
        keys = {}
    candidates, reasons = _candidates(record, keys)
    files = record["files"] if record else {}
    copies = {name: pin for name, pin in pins.items() if pin == files.get(name)}
    names = [name for group in candidates.values() for name in group]
    broken = set(_intact(game, [*names, *copies], files))
    kept = {name: pin for name, pin in copies.items() if name not in broken}
    missing = tuple(name for name in pins if name not in kept)
    reasons["movies"] = f"kept {len(kept)} of {len(pins)}"
    previous = {}
    for step, group in candidates.items():
        if bad := sorted(broken.intersection(group)):
            reasons[step] = f"built: {len(bad)} of its installed files changed or went missing ({bad[0]})"
        else:
            kept.update((name, files[name]) for name in group)
            previous[step] = group
            reasons[step] = f"kept: {len(group)} files"
    return Reuse(kept, previous, tuple(s for s in STEPS if s not in previous), missing, keys, pins,
                 {s: reasons[s] for s in (*STEPS, "movies")})


def planned_rebuild(game: Path) -> tuple[str, ...]:
    """Setup checks the record. Install also checks the actual bytes before keeping any file."""
    try:
        eligible, _ = _candidates(_read_record(Path(game)), step_keys.keys())
    except (OSError, ValueError, InstallError, step_keys.StepKeyError):
        return STEPS
    return tuple(s for s in STEPS if s not in eligible)


def _extract(flag: str, image: Path, donor, destination: Path, files, label: str, lo: float, hi: float,
             failed=lambda: None) -> None:
    from wozmod.donors import extract_donor

    def reading(done: int, total: int) -> None:
        reporting.report("discs", label, lo + (hi - lo) * done / total)
        failed()  # raises as soon as the input checks found a wrong input, so the read stops there

    try:
        extract_donor(image, donor, destination, files=files, on_bytes=reading)
    except (OSError, ValueError) as error:  # DiscError is a ValueError
        raise InstallError(f"{INPUTS[flag].label}: {image} is not the supported disc image ({error})") from error


def _place_programs(inputs: dict[str, Path | None], donors: Path) -> None:
    """Put the decrypted program files, made by the player's programs, where the text build reads them."""
    for disc in DISCS:
        source, found = resolve_program(disc, inputs)
        if isinstance(found, str):
            raise InstallError(f"{INPUTS[source].label}: {found}")
        DonorsFolder(donors).stage_program(disc, found)


def _text_table(game: Path, donors: Path, out: Path) -> None:
    from wozmod.text.build import text_step

    text_step(game, donors, out)


def _menu_art(game: Path, donors: Path, lettering: Path, staging: Path, out: Path, jobs: int) -> None:
    """The art stage: build the menu art in staging and move all of it into out/wozmod."""
    from wozmod.art.build import ArtError
    from wozmod.art.compose import compose

    folders = DonorsFolder(donors)
    try:
        art = compose(game, {"wo1-x360": folders.folder("wo1-x360") / "linkdata_ens",
                             "wo2-x360": folders.folder("wo2-x360") / "linkdata_ens", "text": donors},
                      lettering, staging, True, jobs)
    except ArtError as error:
        disc = next((f"{disc.title} disc: " for disc in DISCS.values() if disc.donor == error.donor), "")
        raise InstallError(f"Menu art: {disc}{error}") from error
    (out / "wozmod").mkdir(parents=True, exist_ok=True)
    for built in art.iterdir():
        os.replace(built, out / "wozmod" / built.name)


def _voice_banks(game: Path, donors: Path, speech: Path, separator: Path, out: Path, jobs: int) -> None:
    """The voice stage, at a lower priority than the art stage: the banks go below out/wozmod.

    The voices are many independent ffmpeg runs that can fill any gap; the art stage has long serial steps
    that set the install time. ffmpeg inherits the lower priority. The batch policy also saves work: ffmpeg
    hands every 64-sample audio frame to its encoder thread, and without wake-up preemption it makes far fewer
    thread switches (measured: 25 % less system time, 8 % less user time).
    """
    from wozmod.voices import build_voice_banks

    platform.lower_priority()  # threads and child processes started from here inherit it
    build_voice_banks(game, donors, speech, separator, out / "wozmod", jobs)


def _build(game: Path, inputs: dict[str, Path], staging: Path, progress: Progress, jobs: int, checked,
           rebuilt=STEPS, movies=None) -> tuple[Path, dict[str, list[str]]]:
    """Build the steps in rebuilt and copy the movies named in movies (all when None) into staging/out, laid out as
    the game folder; return it, with the files each step wrote. Only the disc files those steps read are read.

    The input checks run while the discs are read; `checked()` waits for them and raises when an input is wrong,
    and `checked(wait=False)` raises only once they are done, so a wrong input stops the read at once.
    """
    from wozmod.movies import movie_donors

    donors, out = staging / "donors", staging / "out"
    folders = DonorsFolder(donors)
    wanted = [m for donor in movie_donors().values() for m in donor.files
              if movies is None or f"wozmod/movie/{m.path}" in movies]
    reads: dict[str, list[str]] = {}
    for step in rebuilt:
        for disc, files in manifest.disc_reads(step).items():
            reads.setdefault(disc, []).extend(f for f in files if f not in reads[disc])
    plan = [(disc, DISCS[disc].donor, folders.folder(disc), files, f"reading the {DISCS[disc].title} disc")
            for disc, files in reads.items()]
    if wanted:
        plan += [(name, donor, donors / "movie", [m.path for m in donor.files if m in wanted],
                  "copying the English movies") for name, donor in movie_donors().items()
                 if any(m in wanted for m in donor.files)]
    sizes = [sum(m.size for m in donor.files if m.path in files) for _, donor, _, files, _ in plan]
    progress.begin("discs")
    offset, unread = 0, None
    try:
        for (flag, donor, folder, files, label), size in zip(plan, sizes, strict=True):
            _extract(flag, inputs[flag], donor, folder, files, label,
                     offset / max(sum(sizes), 1), (offset + size) / max(sum(sizes), 1), lambda: checked(wait=False))
            offset += size
    except InstallError as error:
        unread = error
    checked()  # a wrong input is named before a disc that failed to read
    if unread:
        raise unread
    if set(manifest.PROGRAMS) & set(rebuilt):
        _place_programs(inputs, donors)
    progress.finish("discs")
    progress.checkpoint()

    # The builds are independent: run them side by side, each in its own process, each into its own folder laid out
    # as the game folder, so that the record knows which step wrote which file.
    progress.begin("build")
    given = steps.Inputs(game=game, donors=donors, speech=inputs["speech"], separator=inputs["separator"],
                         lettering=inputs["lettering"], jobs=jobs)
    work = {name: given.arguments(staging / name, staging / "steps" / name) for name in rebuilt}
    for name, step in steps.STEPS.items():
        progress.begin(name, step.label)
    for name in [s for s in STEPS if s not in work]:
        progress.finish(name)
    log_path = remembered.settings_path().with_name("install.log")  # one folder with the remembered paths
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8"):  # install() starts it; the workers add what the build prints
            pass
    except OSError:
        log_path = None  # no log is better than no install
    steps.run(work, progress, log_path)
    written: dict[str, list[str]] = {}
    for name in work:
        folder = work[name]["out"]
        folder.mkdir(parents=True, exist_ok=True)
        written[name] = []
        for built in sorted(p for p in folder.rglob("*") if p.is_file()):
            relative = built.relative_to(folder).as_posix()
            target = out / relative
            if target.exists():
                raise InstallError(f"two build steps wrote {relative}")
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(built, target)
            written[name].append(relative)
    progress.finish("build")
    for copied in sorted(p for p in (donors / "movie").rglob("*") if p.is_file()):  # beside the movies the voices built
        target = out / "wozmod/movie" / copied.relative_to(donors / "movie")
        if target.exists():
            raise InstallError(f"a build step wrote the copied movie {target.relative_to(out).as_posix()}")
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(copied, target)
    (out / "wozmod").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(inputs["dll"], out / "d3d9.dll")
    controller = inputs["dll"].with_name("SDL3.dll")
    if not controller.is_file():
        raise InstallError("SDL3.dll is missing beside d3d9.dll. Rebuild the release assets or download wozmod again.")
    shutil.copyfile(controller, out / "wozmod/SDL3.dll")
    return out, written


def install(game: Path, inputs: dict[str, Path], force: bool = False, log=print,
            progress: Progress | None = None, note=None) -> dict[str, str]:
    """Build wozmod into game; return the installed files with their SHA-256.

    An update keeps intact files accepted by plan_reuse. The install log explains each decision.

    `note` gets each note for the player once the files are in place (another mod in the game folder that also
    replaces something wozmod replaces); without it they go to `log`.

    `progress` carries the listener that shows the steps and the cancel flag. A cancel leaves the game
    folder as it was, unless the files are already being placed: then the install finishes.
    """
    game = Path(game)
    progress = progress or Progress()
    record = _read_record(game) if (game / MANIFEST).is_file() else None
    old = record["files"] if record else {}
    state, found = _state(record)
    if state == "downgrade" and not force:
        raise InstallError(f"wozmod {found or 'of an unknown version'} is installed in {game}. This is wozmod "
                           f"{VERSION}, so installing would go back to an older version. Pass --force to do that")
    foreign = [p.relative_to(game).as_posix() for p in [game / "d3d9.dll", *(game / "wozmod").rglob("*")]
               if p.is_file() and p.relative_to(game).as_posix() not in {*old, MANIFEST, *RUNTIME_FILES}]
    if foreign:
        raise InstallError("these files were not written by the installer; move them away first:\n"
                           + "\n".join(foreign))
    _unlock(game, old, log)
    jobs = worker_count()
    reporting.attach(progress.apply, progress.cancel)
    try:
        progress.begin("check")
        started = time.monotonic()
        reuse = plan_reuse(game, inputs["lettering"], record, log)
        _start_log(reuse, time.monotonic() - started)
        checker = ThreadPoolExecutor(1)  # hashing the inputs overlaps with reading the discs; nothing but the build folder changes meanwhile
        check = checker.submit(check_inputs, game, inputs, log, reuse.rebuilt)
        done, notes = [], []

        def checked(wait: bool = True) -> None:
            if not wait and not check.done():
                return
            notes[:] = check.result()  # raises the InstallError for a wrong input
            if not done:
                done.append(progress.finish("check"))
            progress.checkpoint()

        try:
            staging = platform.staging_folder(game, ".wozmod-build-")
        except OSError:
            checked()  # a game folder that is not there is named by the checks
            raise
        written: list[str] = []
        try:
            out, wrote = _build(game, inputs, staging, progress, jobs, checked, rebuilt=reuse.rebuilt,
                                movies=set(reuse.movies))
            checked()
            progress.checkpoint()  # the last place to cancel: below, the files are put in place
            progress.begin("place")
            built = {p.relative_to(out).as_posix(): _sha256(p) for p in sorted(out.rglob("*")) if p.is_file()}
            if duplicates := reuse.kept.keys() & built.keys():
                raise InstallError(f"two build steps wrote {min(duplicates)}")
            files = reuse.kept | built
            steps = reuse.record(wrote, files)
            # A built file whose installed copy has the same bytes stays in place: rewriting it costs its size in new
            # disk blocks. A kept file is never touched.
            same = set(reuse.kept) | {name for name, digest in built.items()
                                      if old.get(name) == digest and (game / name).is_file()
                                      and _sha256(game / name) == digest}
            _remove(game, {name: digest for name, digest in old.items() if name not in same})
            try:
                for name in [name for name in built if name not in same]:
                    (game / name).parent.mkdir(parents=True, exist_ok=True)
                    os.replace(out / name, game / name)
                    written.append(name)
                _write_manifest(game, files, steps=steps)
            except BaseException:
                for name in written:
                    (game / name).unlink(missing_ok=True)
                _prune(game, written)
                raise
            progress.finish("place")
        finally:
            checker.shutdown()
            shutil.rmtree(staging, ignore_errors=True)
    finally:
        reporting.attach(None, None)
    progress.end()
    log(f"Placed {len(files)} files in the game folder.")
    for line in notes:
        (note or log)(line)
    return files


def _start_log(reuse: Reuse, seconds: float) -> None:
    """Start install.log with which steps this install keeps and which it builds, and why; the build workers add
    what the build prints."""
    lines = [*(f"{step}: {reason}" for step, reason in reuse.reasons.items()),
             f"checking the installed files to keep took {seconds:.1f} s"]
    path = remembered.settings_path().with_name("install.log")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    except OSError:
        pass  # no log is better than no install
