"""Render a single bounded incident from known numeric fields. Never include raw logs."""

from contextlib import contextmanager
import errno
import re
from pathlib import Path

from wozmod import remembered
from wozmod.runtime import diagnostics
from wozmod.install import INPUTS, InstallError
from wozmod.atomic import replacing
from wozmod.progress import Cancelled, PARALLEL, STEPS, Progress
from wozmod.version import __version__

SESSIONS = {"session": "Latest run", "previous": "Previous normal exit", "fault": "Previous crash",
            "unfinished": "Previous unconfirmed exit", "setup": "Last setup failure"}
_FIELDS = {
    2: "system major minor build wine architecture processors",
    3: "adapter result vendor device driver1 driver2 driver3 driver4 refresh",
    4: "options japanese_text japanese_voice full_soldiers full_distance fov patched",
    5: "display width height mode fps_choice tick_rate vsync quality distant fog characters",
    6: "state scene mode stage tick prompt_family music effects events min_free largest_free_min",
    7: "team stage p1a p1b p1c p1_slot p2a p2b p2c p2_slot",
    8: "battle stage frames worst_frame_us worst_work_us worst_present_us late stalls peak_distant elapsed_s squads_on_field free_slots pool_slots",
    10: "exit reason events",
    11: "system-d3d9 timestamp image_size",
    12: "content major minor patch",
    13: "present frame returned result",
    14: "pad slot family mapped connected",
    15: "voice stage line cue english_override japanese",
    16: "graphics operation result",
    17: "settings scene row",
    18: "movie id route",
    19: "transition from to mode stage",
    20: "active stage p1_slot p2_slot tick",
    21: "stall stage duration_us",
    22: "termination runtime",
    23: "menu input_site_rva",
    24: "pose player action actor motion_loaded tick",
    25: "load stage map",
    26: "candidate module rva",
    27: "prompt family",
    28: "line_loaded stage line tick",
    29: "last_graphics_failure operation result frame",
    30: "setting key value height mode",
}
_SCENES = {0: "Menus", 1: "Loading", 2: "Battle", 3: "Leaving battle", 6: "Battle event",
           7: "Pause menu", 10: "Results / post-battle menus"}
_ROW = diagnostics.ROW
_LEGACY_SIZE = 272 * _ROW.size
_SIZE = diagnostics.SIZE
_REASONS = {
    "permission": "Setup was denied access to a file or folder.",
    "missing": "A required file or folder was missing.",
    "space": "There was not enough free disk space.",
    "io": "Setup could not read or write a file.",
    "validation": "A setup check failed.",
    "unexpected": "Setup encountered an unexpected error.",
    "changed-movie200": "Another mod changed movie200.",
    "changed-movie201": "Another mod changed movie201.",
}
DETAILS = "Technical details"


@contextmanager
def track(action: str, progress: Progress | None):
    """Remember the last failed setup operation independently of the selected game."""
    try:
        yield
    except Cancelled:
        raise
    except Exception as error:
        running = [k for k, s in progress.stages.items() if s.running] if progress else []
        failure(action, running, error)
        raise


def failure(action: str, running: list[str], error: Exception) -> None:
    """Save a setup failure without storing exception text, paths or tool output."""
    roles = []
    if isinstance(error, OSError):
        why = ("permission" if isinstance(error, PermissionError) else "missing" if isinstance(error, FileNotFoundError)
               else "space" if error.errno == errno.ENOSPC else "io")
    else:
        why = "validation" if isinstance(error, InstallError) else "unexpected"
        if isinstance(error, InstallError):
            roles = ["input=" + name for name, item in INPUTS.items()
                     if any(line.startswith(item.label + ":") for line in str(error).splitlines())]
        for movie in ("movie200", "movie201"):
            if movie in str(error).lower() and "another mod changed" in str(error):
                why = "changed-" + movie
    steps = [s for s in (*STEPS, *PARALLEL) if s in running]
    try:
        target = remembered.settings_path().with_name("failure.txt")
        target.parent.mkdir(parents=True, exist_ok=True)
        data = " ".join([__version__, action, why, *steps, *roles]).encode("ascii")
        report = _setup(data)
        if report:
            with replacing(target) as temp:
                temp.write_bytes(data)
            with replacing(target.with_name("setup-failure.txt")) as temp:
                temp.write_text(report, encoding="utf-8")
    except OSError:
        pass


def _setup(data: bytes) -> str:
    fields = data.decode("ascii", errors="replace").split()
    if len(fields) < 3:
        return ""
    version, operation, why, *steps = fields
    allowed = STEPS.keys() | PARALLEL.keys() | {"input=" + name for name in INPUTS}
    if (not re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]{1,5}){2}", version) or operation not in ("install", "uninstall")
            or why not in _REASONS or not set(steps) <= allowed):
        return ""
    title = "Installation failed" if operation == "install" else "Uninstall failed"
    summary = [title, _REASONS[why]]
    for step in steps:
        if step.startswith("input="):
            summary.append(f"Input to check: {INPUTS[step.removeprefix('input=')].label}")
        elif step in STEPS:
            summary.append(f"Setup step: {STEPS[step][0]}")
    summary.extend(("", DETAILS, f"wozmod setup {version}",
                    f"{operation} failed during {', '.join(steps) or 'preflight'}", f"Reason: {why}"))
    return "\n".join(summary) + "\n"


def _describe(kind: int, values: list[int]) -> str:
    if kind == 9:
        code, module, offset, access, near = values[:5]
        name = {1: "game", 2: "proxy", 3: "system-d3d9"}.get(module)
        location = f"{name} +{offset:#x}" if name else "unknown module"
        operation = {0: "read", 1: "write", 8: "execute"}.get(access, "unknown")
        thread = {1: "game loop", 2: "other"}.get(values[5], "unknown")
        detail = " near null" if near == 1 else ""
        return f"exception {code:#x} in {location}, {operation}{detail}, thread={thread}"
    label, *keys = _FIELDS[kind].split()
    if kind == 26:
        name = {1: "game", 2: "proxy", 3: "system-d3d9"}.get(values[0])
        return f"candidate return {name} +{values[1]:#x}" if name else "unknown module"
    if kind == 3 and not values[0]:
        driver = ".".join(map(str, values[3:7]))
        return f"adapter vendor={values[1]} device={values[2]} driver={driver} refresh={values[7]}"
    if kind == 7:
        def roster(start: int) -> str:
            ids = values[start:start+3]
            slot = values[start+3]
            if ids == [96, 96, 96]:
                return "none"
            actor = ids[slot] if slot < 3 else "?"
            return "/".join(map(str, ids)) + f" active={actor}"
        return f"team stage={values[0]} P1={roster(1)} P2={roster(5)}"
    if kind == 30:
        key, value, height, mode = values[:4]
        if key == 3 and not value:
            return "Frame rate set to monitor refresh"
        if key == 7:
            return f"Display {value} x {height}, mode {mode}"
        settings = ("Japanese text", "Japanese voices", "Field of view (%)", "Frame rate", "VSync",
                    "Full+ characters", "Full+ distance", "Display", "Camera fix")
        if key < len(settings):
            return f"{settings[key]} set to {value}"
    if kind == 23:
        return f"menu input site game +{values[0]:#x}"
    if kind == 16:
        label = {0: "CreateDevice", 1: "Present", 2: "Reset started", 3: "Reset returned"}.get(values[0], label)
    return label + " " + " ".join(f"{key}={v if v != 0xffffffff else '?'}" for key, v in zip(keys, values, strict=False))


def _scene(state: list[int], team: list[int] | None) -> list[str]:
    scene = _SCENES.get(state[0], f"Scene {state[0]}")
    stage = state[2]
    if stage == 0xffffffff:
        return [f"Last recorded scene: {scene}"]
    lines = [f"Last recorded scene: {scene}, stage {stage}"]
    if team and team[0] == stage:
        for player, start in enumerate((1, 5), 1):
            slot = team[start + 3]
            if slot < 3 and team[start + slot] < 96:
                lines.append(f"Player {player}: character ID {team[start + slot]}")
    return lines


def _summary(snapshots: dict[int, tuple[int, list[int]]], outcome: str) -> list[str]:
    titles = {"exception": "Game crashed", "normal exit": "Game closed normally",
              "runtime termination": "The runtime stopped the game",
              "running or exit unconfirmed": "No exit recorded"}
    summary = [titles[outcome]]
    if 9 in snapshots:
        ms, fault = snapshots[9]
        seconds = ms // 1000
        when = f"{seconds // 60} min {seconds % 60} sec" if seconds >= 60 else f"{seconds} sec"
        summary[0] += " after " + (when if seconds else "less than a second")
        location = {1: "the game", 2: "wozmod", 3: "system Direct3D 9"}.get(fault[1])
        action = {0: "read", 1: "write to", 8: "execute code in"}.get(fault[3])
        if fault[0] == 0xc0000005 and action:
            summary.append(f"The program tried to {action} memory it could not access.")
        if location:
            summary.append(f"Crash location: {location}")
    elif outcome == "running or exit unconfirmed":
        summary.append("The game may still be running or may have closed unexpectedly.")
    if 6 in snapshots:
        _, state = snapshots[6]
        summary.extend(_scene(state, snapshots[7][1] if 7 in snapshots else None))
    if 5 in snapshots:
        _, display = snapshots[5]
        width, height, _, fps = display[:4]
        if 0 < width < 0xffffffff and 0 < height < 0xffffffff:
            rate = f" at {fps} FPS" if 0 < fps < 0xffffffff else ""
            summary.append(f"Display settings: {width} x {height}{rate}")
    return summary


def read(game: Path | None, session: str, *, hardware: bool = True, gameplay: bool = True) -> str:
    """Return the exact preview to export, or empty for absent, legacy or invalid records."""
    if session not in SESSIONS or (session != "setup" and not game):
        return ""
    try:
        path = (remembered.settings_path().with_name("failure.txt") if session == "setup"
                else game / "wozmod" / (session + ".bin"))
        with path.open("rb") as stream:
            data = stream.read(_SIZE + 1)
    except OSError:
        return ""
    if session == "setup":
        return _setup(data) if len(data) <= 256 else ""
    if len(data) not in (_LEGACY_SIZE, diagnostics.TIMELINE_END * _ROW.size, _SIZE):
        return ""
    header, *rows = _ROW.iter_unpack(data)
    magic = diagnostics.MAGIC if len(data) == _SIZE else diagnostics.PREVIOUS
    if header[0] != 1 or header[2:4] != (1, magic):
        return ""
    if header[-1] != 1:
        return ""
    version = ".".join(map(str, header[4:7]))
    lines, events, transitions = [], [], []
    snapshots = {}
    fixed = {13: 29, 14: None, 15: 22}
    startup = warnings = None
    lost = count = 0
    outcome = "running or exit unconfirmed"
    for slot, (seq, ms, kind, *v, end) in enumerate(rows, 1):
        if not seq and not end:
            continue
        if slot == 14 or slot == diagnostics.TIMELINE_END:
            if magic == diagnostics.MAGIC and seq and seq == end:
                if slot == 14 and kind == 31:
                    startup = v
                if slot == diagnostics.TIMELINE_END and kind == 32:
                    warnings = v
            continue
        if kind == 30 and (not gameplay or not hardware):
            continue
        if slot >= 272:
            if gameplay and seq and seq == end and kind in (14, 16, 17, 18, 19, 20, 23, 25, 30):
                transitions.append((v[11], ms, kind, v))
            continue
        if seq != end or kind not in {*_FIELDS, 9} or (slot < 16 and kind != fixed.get(slot, slot + 1)
                                                      or slot >= 16 and (kind < 14 or kind in (22, 29))):
            lost += 1
            continue
        if kind == 9:
            outcome = "exception"
        elif kind in (10, 22) and outcome != "exception":
            outcome = "normal exit" if kind == 10 else "runtime termination"
        if kind in (6, 10):
            count = max(count, v[7 if kind == 6 else 1])
        if not hardware and kind in (2, 3, 5, 11) or not gameplay and kind in (6, 7, 8, 15, 17, 18, 19, 20, 21, 23, 24, 25, 28):
            continue
        if slot < 16:
            snapshots[kind] = (ms, v)
        (lines if slot < 16 else events).append((seq, f"+{ms}ms {_describe(kind, v)}"))
    timeline = diagnostics.describe(startup, warnings)
    if not startup:
        timeline.insert(0, "Startup status unavailable")
    if len(data) > _LEGACY_SIZE:
        year, month, day, hour, minute, second, millis = header[8:15]
        timeline.append(f"Started {year:04}-{month:02}-{day:02} {hour:02}:{minute:02}:{second:02}.{millis:03} UTC")
    if transitions:
        timeline.extend(("", "Timeline (elapsed)", "00:00:00  Startup"))
        following = 0
        for index, ms, kind, values in sorted(transitions):
            if index > following:
                timeline.append(f"... {index - following} transitions omitted ...")
            following = index + 1
            seconds = ms // 1000
            stamp = f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}"
            event = _describe(kind, values)
            if kind == 17:
                event = f"Settings, row {values[1]}"
            elif kind == 19:
                event = f"{_SCENES.get(values[1], 'Scene')} ({values[1]}), mode {values[2]}"
                if values[3] != 0xffffffff:
                    event += f", stage {values[3]}"
            timeline.append(f"{stamp}  {event}")
    result = [*_summary(snapshots, outcome), *timeline, "", DETAILS,
              f"wozmod {version} | DLL checksum {header[7]:08x} | {outcome}", *(line for _, line in sorted(lines)),
              "", f"Recent events (overwritten at least {max(0, count - 256)}, incomplete {lost})",
              *(line for _, line in sorted(events))]
    return "\n".join(result) + "\n"


def private_request(enable: bool) -> None:
    """Ask the next game launch to offer a private dump, or cancel the pending offer."""
    import os
    folder = os.environ.get("LOCALAPPDATA")
    if not folder or not Path(folder).is_absolute():
        raise OSError("The Windows local application data folder is unavailable.")
    marker = Path(folder) / "wozmod" / "request.once"
    if enable:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch(exist_ok=False)
    else:
        marker.unlink(missing_ok=True)
