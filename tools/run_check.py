#!/usr/bin/env python3
"""Stage a run, launch the game, run a check spec, stop, and print the result: one command.

    uv run python tools/run_check.py --install work/install [--dll FILE] [--art DIR] [--save NAME]
        [--only SCREEN,...] [SPEC]

Without --dll, build the current checkout's test runtime. Successful checks keep their evidence,
fixtures and staged file hashes. Failed runs also keep the game copy for diagnosis.

With --to SCREEN [--stage N] it routes the game there instead and leaves it running for hand commands
(`game_harness.py ACTION --root RUN`); `game_harness.py stop --root RUN` ends it, or 15 minutes without a command does.

With --ab it runs the spec twice, A on the install as it stands (--ab stock: as the stock game, the runtime's Japanese
text setting, which serves none of the mod's menu art or lettering) and B with the --dll, --file, --entries-dir or --art
swaps, and writes B's evidence/ab-sheet.html: each screen's A and B captures side by side, cropped to the screen's
`crop` box ([x0, y0, x1, y1] layout px) when its check names one. It exits on B's result.

SPEC defaults to data/checks/layout.toml. Running this launches the game under the machine-wide lock (two games at most).
It also writes evidence/contact-sheet.html: each capture beside its rows, for review.
Exit 1 on any FAIL row, a run that did not end by our stop, or a game that never started.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import contact_sheet
import game_harness as harness
import prepare_run
import routes
import screen_checks
from wozmod.runtime.build import build_dll

DEFAULT_SPEC = prepare_run.REPO / "data/checks/layout.toml"
START_WAIT = 300
SLOT_REPORT = 30
IDLE = 900
STOP_WAIT = 60
RETRIES = 2


def launch(root: Path, pad: str | None = None, size: str | None = None, video: bool = False,
           idle: float | None = None, unplugged: bool = False, route_keys: bool = False,
           spare: str | None = None, hz: int | None = None) -> subprocess.Popen:
    """The supervisor, in a game slot, in its own process group so it can be ended whole; ``pad``: a virtual pad of
    that model (harness PAD_MODELS), which routes press unless ``route_keys``, plugged in after the start when
    ``unplugged`` (game_harness.py plug on); ``spare``: a second XInput identity, linked by reenumerate; ``size``:
    render at WxH instead of 1080p upscaled; ``video``: output 1080p without FSR, so the video command keeps the game
    at full speed; ``hz``: Gamescope refresh rate override (MUSOU_HARNESS_HZ)."""
    command = [sys.executable, str(Path(harness.__file__).resolve()), "run", "--root", str(root), "--slot",
               "--target", harness.TARGET, "--game", str(root / "game"), "--timeout", "1800",
               *(["--pad", pad, "--route-input", "keys" if route_keys else "pad"] if pad else []),
               *(["--spare", spare] if pad and spare else []),
               *(["--unplugged"] if pad and unplugged else []), *(["--size", size] if size else []),
               *(["--video"] if video else []), *(["--idle", str(idle)] if idle else [])]
    extra = {"env": {**os.environ, "MUSOU_HARNESS_HZ": str(hz)}} if hz is not None else {}
    with (root / "run.log").open("w", encoding="utf-8") as log:
        return subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                start_new_session=True, **extra)


POLL = 0.5


def wait_slot(root: Path, proc: subprocess.Popen, report: float = SLOT_REPORT) -> bool:
    """True once the run holds a game slot; meanwhile say every ``report`` seconds what it waits for: the machine
    (held by a measuring run, or by one ahead in line) before a slot, then the slots' holders. False when the run ended
    first. The wait has no limit of its own, as for every run in the machine's line: a launch keeps its place however
    long the runs ahead take, and whoever started run_check decides how long to wait."""
    reported = time.monotonic()
    while not (root / "slot.json").is_file():
        due = time.monotonic() - reported >= report
        waits = (harness.machine_lock.waits(proc.pid)
                 or "a game slot, held by " + (", ".join(harness.slot_holders()) or "nobody now")) if due else ""
        if proc.poll() is not None:
            return False
        if due:
            print(f"run_check: waiting for {waits}", file=sys.stderr)
            reported = time.monotonic()
        time.sleep(POLL)
    return True


def wait_up(root: Path, proc: subprocess.Popen, seconds: float = START_WAIT) -> bool:
    """True once the game answers a screen request (a frame ran); False when the run ended first or the wait ran
    out. The clock starts once the run holds a game slot. Raises at once on an error waiting cannot fix, such as a run
    path through a symlink."""
    if not wait_slot(root, proc):
        return False
    deadline = time.monotonic() + seconds
    while proc.poll() is None and time.monotonic() < deadline:
        log = root / "game/wozmod/runtime.log"
        if log.is_file():
            with log.open(encoding="utf-8", errors="replace") as stream:
                startup = stream.read(16384)
            if "wozmod is off:" in startup:
                raise ValueError(f"{root.name}: runtime refused startup, see {log}\n{startup.strip()}")
        try:
            if harness.send(root, {"action": "screen"}, 30)["ok"]:
                return True
        except (harness.NotReady, TimeoutError, FileNotFoundError):
            pass
        except ValueError:
            if harness.ended(root) is None:
                raise
            return False
        time.sleep(POLL)
    return False


def stop(root: Path, proc: subprocess.Popen) -> None:
    """End the game with the stop command and wait for the supervisor; end its group if it will not go."""
    if proc.poll() is None:
        try:
            harness.send(root, {"action": "stop"}, 30)
        except (ValueError, TimeoutError, OSError):
            pass
        try:
            proc.wait(STOP_WAIT)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(15)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()


def run_name(label: str, attempt: int) -> str:
    base = datetime.now().strftime("%Y-%m-%d_%H%M-") + label + (f"-r{attempt}" if attempt else "")
    name, n = base, 1
    while (prepare_run.WORK / "runtime-tests" / name).exists():
        n += 1
        name = f"{base}-{n}"
    return name


def test_build(install: Path, into: Path) -> Path:
    """This checkout's runtime as a --test build, from the install's stock OROCHI_Z.exe. No --log: it writes on the game
    thread, which timing and video runs must not pay; only tour reads it, so pass a --log build with --dll for that."""
    os.environ.setdefault("WOZMOD_DLL_CACHE", str(prepare_run.WORK / "verify/dll-cache"))
    return build_dll(install / "OROCHI_Z.exe", into / "d3d9.dll", test=True)


def is_test_build(dll: Path) -> bool:
    return harness.TEST_MAGIC in dll.read_bytes()


def run_check(args: argparse.Namespace, stage=prepare_run.prepare, start=launch, build=test_build) -> int:
    if args.dll and not is_test_build(args.dll):
        print(f"run_check: {args.dll} is not a --test build; omit --dll to build this checkout's runtime as one",
              file=sys.stderr)
        return 1
    to, spec, only = getattr(args, "to", None), None, None
    if to:
        routes.require_reachable(to)
    else:
        spec = args.spec.resolve(strict=True)
        only = args.only.split(",") if args.only else None
        try:
            for sc in screen_checks.load_spec(spec, only):
                routes.require_reachable(sc["route"])
        except ValueError as exc:
            print(f"run_check: {exc}", file=sys.stderr)
            return 1
    prepare_run.WORK.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=prepare_run.WORK, prefix=".test-dll-") as built:
        dll = args.dll or build(args.install.resolve(strict=True), Path(built))
        return staged_run(args, dll, to, spec, only, stage, start)


def ended_before_game_started(up: bool, record: dict | None, root: Path) -> bool:
    """Whether the run in root, with the exit record given, ended before the game did anything, so a fresh one may work.
    An exit status from the game says that it ran, even when the harness recorded no reason: the compositor can end
    first."""
    game_ran = up or (root / "evidence/game-exit.json").is_file()
    return not game_ran and record is not None and record["reason"] == "unknown"


def staged_run(args: argparse.Namespace, dll: Path | None, to: str | None, spec: Path | None, only: list[str] | None,
               stage, start) -> int:
    """Stage, boot, then check the spec or route to ``to``, retrying a run that ended before the game started."""
    phases: dict[str, float] = {"stage": 0.0, "boot": 0.0, "check": 0.0, "stop": 0.0}
    began, result, record = time.monotonic(), 1, None
    for attempt in range(RETRIES + 1):
        t = time.monotonic()
        size = getattr(args, "size", None)
        root = stage(run_name(args.name, attempt), args.install.resolve(strict=True), dll, args.save,
                     settings=args.setting + ([f"display.size={size}"] if size else []), replace=args.file,
                     art=args.art and args.art.resolve(strict=True))
        bank = root / "game/wozmod/hires.bin"
        if not args.dll and bank.is_file():
            from wozmod.art.hires import HIRES_MAGIC

            with bank.open("rb") as stream:
                if stream.read(len(HIRES_MAGIC)) != HIRES_MAGIC:
                    raise ValueError(f"{bank}: incompatible art, stage a current build with --art")
        phases["stage"] += time.monotonic() - t
        t, proc = time.monotonic(), start(root, getattr(args, "pad", None), size=size,
                                         video=getattr(args, "video", False), idle=IDLE if to else None,
                                         unplugged=getattr(args, "unplugged", False),
                                         route_keys=getattr(args, "route_keys", False),
                                         spare=getattr(args, "spare", None))
        up = False
        try:
            up = wait_up(root, proc)
            phases["boot"] += time.monotonic() - t
            if up:
                t = time.monotonic()
                try:
                    result = harness.route(root, to, args.stage, getattr(args, "movie", None),
                                           getattr(args, "officer", None)) if to else harness.check(root, spec, only)
                except (OSError, ValueError, RuntimeError) as exc:
                    print(f"run_check: check failed: {exc}", file=sys.stderr)
                phases["check"] += time.monotonic() - t
        finally:
            t = time.monotonic()
            if not (to and up and result == 0):
                stop(root, proc)
            phases["stop"] += time.monotonic() - t
        record = harness.exit_info(root)
        if not ended_before_game_started(up, record, root):
            break
        print(f"run_check: {root.name} ended before the game started (see evidence/harness.log); "
              + ("retrying" if attempt < RETRIES else "giving up"), file=sys.stderr)
    if to and up and result == 0:
        print(f"run: {root.name}\nphases: stage {phases['stage']:.1f} s, boot {phases['boot']:.1f} s, "
              f"route {phases['check']:.1f} s\nup at {to}: game_harness.py ACTION --root {root.name}; stop ends it")
        return 0
    reason = record["reason"] if record else "missing exit.json (see run.log)"
    phases["total"] = time.monotonic() - began
    print(f"run: {root.name}")
    print("phases: " + ", ".join(f"{k} {v:.1f} s" for k, v in phases.items()) + f"; starts {attempt + 1}")
    print(f"exit: {harness.describe_exit(record) if record else reason}")
    if (root / "evidence").is_dir():
        harness.write_json(root / "evidence/run-check.json", {"phases": phases, "reason": reason, "starts": attempt + 1})
    if (root / "evidence/check-report.json").is_file():
        print(f"sheet: {contact_sheet.write(root / 'evidence')}")
    if not up or result != 0 or reason != "stopped":
        return 1
    if (root / "game").is_dir() and root.parent == prepare_run.WORK / "runtime-tests":
        shutil.rmtree(root / "game")
    return 0


STOCK = "language.text=japanese"
BATTLE_SCREENS = frozenset({"battle", "story-battle", "story-wei-battle", "free-battle"})
LOADED_SCREENS = BATTLE_SCREENS | frozenset({"pre-battle", "story-pre-battle", "story-wei-pre-battle", "free-pre-battle"})


class Session:
    """One live game session reused across probes: stage and boot once, route and adjust display settings between
    probes, and guarantee stop and disposable game-copy cleanup on exit."""

    def __init__(
        self,
        install: Path,
        *,
        dll: Path | None = None,
        save: str = "full-unlock",
        settings: list[str] | None = None,
        replace: list[str] | None = None,
        art: Path | None = None,
        pad: str | None = None,
        size: str | None = None,
        video: bool = False,
        idle: float | None = IDLE,
        hz: int | None = None,
        name: str = "session",
        stage=prepare_run.prepare,
        start=launch,
        build=test_build,
    ) -> None:
        self.install = Path(install)
        self.dll = Path(dll) if dll else None
        self.save = save
        self.settings = list(settings or [])
        self.replace = list(replace or [])
        self.art = Path(art) if art else None
        self.pad, self.size, self.video, self.idle, self.hz, self.name = pad, size, video, idle, hz, name
        self._stage, self._start, self._build = stage, start, build
        self._built_dir: tempfile.TemporaryDirectory[str] | None = None
        self.root: Path | None = None
        self._proc: subprocess.Popen | None = None
        self.stage: int | None = None

    def __enter__(self) -> Session:
        if self.dll and not is_test_build(self.dll):
            raise ValueError(f"{self.dll} is not a --test build; omit dll to build this checkout's test runtime")
        prepare_run.WORK.mkdir(parents=True, exist_ok=True)
        dll = self.dll
        if dll is None:
            self._built_dir = tempfile.TemporaryDirectory(dir=prepare_run.WORK, prefix=".test-dll-")
            dll = self._build(self.install.resolve(strict=True), Path(self._built_dir.name))
        settings = self.settings + ([f"display.size={self.size}"] if self.size else [])
        start_kwargs: dict = {"size": self.size, "video": self.video, "idle": self.idle}
        if self.hz is not None:
            start_kwargs["hz"] = self.hz
        for attempt in range(RETRIES + 1):
            root = self._stage(
                run_name(self.name, attempt), self.install.resolve(strict=True), dll, self.save,
                settings=settings, replace=self.replace, art=self.art and self.art.resolve(strict=True),
            )
            proc = self._start(root, self.pad, **start_kwargs)
            up = False
            try:
                up = wait_up(root, proc)
            except BaseException:
                stop(root, proc)
                raise
            if up:
                self.root, self._proc, self.stage = root, proc, None
                return self
            stop(root, proc)
            record = harness.exit_info(root)
            if not ended_before_game_started(up, record, root) or attempt == RETRIES:
                reason = record["reason"] if record else "missing exit.json (see run.log)"
                raise RuntimeError(
                    f"session {root.name} failed to start: {harness.describe_exit(record) if record else reason}"
                )
        raise RuntimeError("session failed to start")

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            if self.root is not None and self._proc is not None:
                stop(self.root, self._proc)
                record = harness.exit_info(self.root)
                if (exc_type is None and record and record.get("reason") == "stopped"
                        and (self.root / "game").is_dir() and self.root.parent == prepare_run.WORK / "runtime-tests"):
                    shutil.rmtree(self.root / "game")
        finally:
            self._proc = None
            if self._built_dir is not None:
                self._built_dir.cleanup()
                self._built_dir = None

    def _require_open(self) -> Path:
        if self.root is None or self._proc is None:
            raise RuntimeError("session is not open; enter it with `with Session(...) as s:`")
        return self.root

    def ask(self, request: dict, timeout: float = 30) -> dict:
        """Send one harness action to the running session and raise on refusal or error."""
        return harness.ask(self._require_open(), request, timeout)

    def configure(self, *, fps: int | str | None = None, all_characters: bool | None = None,
                  long_distance: bool | None = None) -> dict:
        """Read or update live display settings (`fps` works anywhere; `all_characters` and `long_distance` require
        being outside a loaded stage when changed)."""
        request: dict = {"action": "display"}
        if fps is not None:
            request["fps"] = fps
        if all_characters is not None:
            request["all_characters"] = bool(all_characters)
        if long_distance is not None:
            request["long_distance"] = bool(long_distance)
        return self.ask(request)

    def wait_frames(self, frames: int = 1, timeout: float | None = None) -> dict:
        """Wait until the game presents ``frames`` new frames instead of sleeping by wall clock."""
        seconds = max(30.0, frames / 30.0 + 10.0) if timeout is None else timeout
        return self.ask({"action": "wait-frames", "frames": frames, "seconds": seconds}, timeout=seconds + 5)

    @contextlib.contextmanager
    def measure(self, what: str = "", timeout: float = 600):
        """Upgrade this session's shared game lock to an exclusive measuring lock for a timed window, then downgrade."""
        root = self._require_open()
        harness.request_measure(root, True, what, timeout)
        failed = False
        try:
            yield
        except BaseException:
            failed = True
            raise
        finally:
            try:
                harness.request_measure(root, False, "", 30)
            except (OSError, ValueError, RuntimeError, TimeoutError):
                if not failed:
                    raise

    def enter(self, screen: str, *, stage: int | None = None, clean: bool = False,
              fps: int | str | None = None, all_characters: bool | None = None,
              long_distance: bool | None = None, movie: int | None = None,
              officers: list[str] | None = None) -> str:
        """Move the running session to ``screen``, reusing the loaded battle when already on the same stage and
        settings with ``clean=False``, and leaving to the menu first when reloading or changing stage-load settings."""
        root = self._require_open()
        routes.require_reachable(screen)
        position = harness.route_position(root)
        want_stage = routes.DREAM_STAGES[0] if (screen == "battle" and stage is None) else stage
        stage_settings_change = False
        if all_characters is not None or long_distance is not None:
            current = self.configure()
            stage_settings_change = (
                (all_characters is not None and bool(all_characters) != current["all_characters"])
                or (long_distance is not None and bool(long_distance) != current["long_distance"])
            )
        need_exit = position in LOADED_SCREENS and (
            stage_settings_change
            or (position == screen and (clean or self.stage != want_stage))
        )
        if need_exit:
            if harness.route(root, "menu"):
                raise RuntimeError(f"failed to leave {position} to menu before entering {screen}")
            position, self.stage = harness.route_position(root), None
        if fps is not None or all_characters is not None or long_distance is not None:
            self.configure(fps=fps, all_characters=all_characters, long_distance=long_distance)
        if position != screen or (screen in BATTLE_SCREENS and self.stage != want_stage):
            if harness.route(root, screen, want_stage, movie, officers):
                raise RuntimeError(f"route to {screen} (stage={want_stage}) failed")
            self.stage = want_stage if screen in BATTLE_SCREENS else None
        return harness.route_position(root) or screen


def ab(args: argparse.Namespace, run=run_check, stage=prepare_run.prepare) -> int:
    """Run the spec on the install as it stands, or as the stock game with ``args.ab`` stock (A), then with the swaps
    (B), and write B's A/B sheet; exit on B's result, since A shows the state the swaps change."""
    roots: dict[str, Path] = {}
    codes = {}
    a = {"dll": None, "file": [], "art": None}
    if args.ab == "stock":
        a["setting"] = [s for s in args.setting if not s.startswith("language.text=")] + [STOCK]
    for side, unswapped in (("a", a), ("b", {})):
        def staged(*given, side=side, **named):
            roots[side] = stage(*given, **named)
            return roots[side]
        codes[side] = run(argparse.Namespace(**{**vars(args), **unswapped, "name": f"{args.name}-{side}"}),
                          stage=staged)
    if not all(side in roots and (roots[side] / "evidence/check-report.json").is_file() for side in "ab"):
        print("run_check: --ab: a run wrote no check report, so there is no A/B sheet", file=sys.stderr)
        return 1
    crops = {sc["name"]: sc["crop"] for sc in screen_checks.load_spec(args.spec) if "crop" in sc}
    print(f"ab sheet: {contact_sheet.write_ab(roots['a'] / 'evidence', roots['b'] / 'evidence', crops)}")
    return codes["b"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("spec", type=Path, nargs="?", default=DEFAULT_SPEC, help="check file (default layout.toml)")
    parser.add_argument("--install", type=Path, required=True, help="directory holding d3d9.dll and wozmod/")
    parser.add_argument("--dll", type=Path, help="use this --test build of d3d9.dll instead of "
                        "building this checkout's test runtime")
    parser.add_argument("--save", default="full-unlock",
                        help="fixture under work/saves (default full-unlock), a save.dat path, or none for a fresh profile")
    parser.add_argument("--file", action="append", default=[], metavar="INSTALLED=PATH",
                        help="swap one installed file for a working build, such as wozmod/table.bin=PATH")
    parser.add_argument("--art", type=Path, metavar="DIR",
                        help="swap all of the install's menu art for a fresh art build's: DIR as `python -m "
                             "wozmod.art.build --output-dir DIR --hires` or `python -m wozmod.art compose` wrote it")
    parser.add_argument("--entries-dir", type=Path, metavar="DIR",
                        help="swap in each menu-art entry DIR holds (<ordinal>.bin), as `python -m wozmod.art.build "
                             "--entries N... --entries-dir DIR` writes them in seconds")
    parser.add_argument("--setting", action="append", default=[], metavar="SECTION.KEY=VALUE",
                        help="a mod setting saved before the run, such as display.fps=120")
    parser.add_argument("--pad", nargs="?", const="x360", choices=harness.PAD_MODELS,
                        help="give the game a virtual pad (default x360; steam, ds4, dualsense, ...), which routes "
                             "press, so captures show the pad's prompts")
    parser.add_argument("--unplugged", action="store_true",
                        help="with --pad: the pad is plugged in after the start (game_harness.py plug on)")
    parser.add_argument("--spare", choices=[model for model in harness.PAD_MODELS if model in harness.XINPUT_PADS],
                        help="with --pad: a second XInput identity; game_harness.py reenumerate links it instead")
    parser.add_argument("--route-keys", action="store_true",
                        help="with --pad: routes press the keyboard, for a pad the game may not bind")
    parser.add_argument("--only", metavar="SCREEN,...", help="run only these screens of the spec")
    parser.add_argument("--video", action="store_true", help="with --to: output 1080p without FSR, so "
                        "`game_harness.py video NAME --seconds N` records at full speed")
    parser.add_argument("--size", metavar="WxH", help="render the game at this listed display size (saved as the "
                        "player's choice) instead of 1080p upscaled")
    parser.add_argument("--ab", nargs="?", const="install", choices=("install", "stock"),
                        help="run the spec without the swaps (A: the install, or stock: the stock game's text and "
                             "art), then with them (B), and write B's evidence/ab-sheet.html: each pair side by side")
    parser.add_argument("--name", default="check", help="label in the run directory name")
    parser.add_argument("--to", metavar="SCREEN", help="instead of a spec: route to this screen (game_harness.py "
                        "route) and leave the game running")
    parser.add_argument("--stage", type=int, help="with --to: the story chapter or Dream stage the route picks")
    parser.add_argument("--movie", type=int, help="with --to gallery-movie-play: the movie NNN to play")
    parser.add_argument("--officer", action="append", default=[], metavar="NAME",
                        help="with --to a Free Mode screen: an officer for the team (repeat, up to 3)")
    args = parser.parse_args(argv)
    if args.entries_dir:
        built = sorted(args.entries_dir.resolve(strict=True).glob("*.bin"))
        if not built:
            parser.error(f"--entries-dir {args.entries_dir} holds no <ordinal>.bin")
        args.file += [f"wozmod/entries/{entry.name}={entry}" for entry in built]
    if args.ab and (args.to or not (args.dll or args.file or args.art)):
        parser.error("--ab compares a spec's screens without and with a swap: give --dll, --file, --entries-dir or "
                     "--art, and no --to")
    try:
        return ab(args) if args.ab else run_check(args)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"run_check: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
