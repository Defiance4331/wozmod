"""wozmod command line: install, update and uninstall. With nothing to go on, it asks."""

import argparse
import sys
from pathlib import Path

from wozmod import remembered, resources
from wozmod.install import reports
from wozmod.version import __version__
from wozmod.install import steps
from wozmod.install import (FILES, IMAGE_FIRST, INPUTS, PROGRAMS, REINSTALL_QUESTION, TOOLS, InstallError, check_input,
                            existing_install, install, install_state, program_status, uninstall)
from wozmod.progress import Cancelled, Progress, TerminalView, duration
from wozmod.workers import SEPARATOR_WORKER


def interactive() -> bool:
    return bool(sys.stdin and sys.stdin.isatty())


def ask_yes(question: str, default: bool) -> bool:
    while True:
        answer = input(f"{question} [{'Y/n' if default else 'y/N'}] ").strip().lower()
        if not answer:
            return default
        if answer in ("y", "yes"):
            return True
        if answer in ("n", "no"):
            return False


def ask_choice(options: list[str]) -> int | None:
    """Show a numbered menu and return the 1-based pick; the last option is Quit and returns None."""
    for number, text in enumerate(options, 1):
        print(f"  {number}) {text}")
    while True:
        answer = input(f"Choose 1-{len(options)}: ").strip()
        if answer.isdecimal() and 1 <= int(answer) <= len(options):
            return None if int(answer) == len(options) else int(answer)


def ask_path(label: str, offered: str | None, check, keep: tuple[str, ...] = ()) -> Path:
    """Ask until the answer passes the check; an empty answer takes the remembered path. A problem in `keep` belongs
    to another input, so the answer cannot fix it: it is shown, and the answer kept."""
    while True:
        raw = input(f"{label}{f' [{offered}]' if offered else ''}: ").strip()
        if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
            raw = raw[1:-1].strip()
        answer = raw or offered or ""
        if not answer:
            continue
        print("  checking...", flush=True)
        problem = check(Path(answer))
        if problem is None or problem in keep:
            print(f"  {problem or '✓ OK'}")
            return Path(answer)
        print(f"  {problem}")

ASKED = ("game", *PROGRAMS, *TOOLS)
SHIPPED = {"lettering": "lettering.zip", "dll": "d3d9.dll", "speech": "speech", "separator": "dream-voice"}


def attribute(name: str) -> str:
    return name.replace("-", "_")


def program_inputs(args: argparse.Namespace) -> dict:
    return {name: getattr(args, attribute(name)) for name in (*PROGRAMS, *TOOLS, *FILES.values())}


def missing(name: str, args: argparse.Namespace) -> bool:
    """True when the terminal still needs this input: absent, and for a program, a disc has nothing else to go on."""
    return getattr(args, attribute(name)) is None and (name not in TOOLS or name in program_status(name, program_inputs(args)).problems)


def ask_missing(args: argparse.Namespace) -> None:
    """Ask for each missing input, offering what the setup window remembered, and check the answer at once."""
    saved = remembered.load_settings()
    for name in ASKED:
        if missing(name, args):
            if name in TOOLS:
                check, label, keep = ((lambda p, n=name: program_status(n, {**program_inputs(args), n: p}).verdict(n)),
                                      f"{INPUTS[name].label} you already have", (IMAGE_FIRST,))
            else:
                check, label, keep = (lambda p, n=name: check_input(n, p)), INPUTS[name].label, ()
            setattr(args, attribute(name), ask_path(label, saved.get(name), check, keep))


def remember(args: argparse.Namespace) -> None:
    values = {name: str(getattr(args, attribute(name)))
              for name in (*ASKED, *FILES.values()) if getattr(args, attribute(name), None)}
    remembered.save_settings({**remembered.load_settings(), **values})


def run_install(args: argparse.Namespace) -> int:
    absent = [f"--{name} or " + " and ".join(f"--{FILES[disc]}" for disc in TOOLS[name]) if name in TOOLS else f"--{name}"
              for name in ASKED if missing(name, args)]
    if any(getattr(args, name) is None for name in SHIPPED):
        print("wozmod: --lettering, --dll, --speech and --separator are needed outside the release program.",
              file=sys.stderr)
        return 2
    if absent and not interactive():
        print(f"wozmod: missing {', '.join(absent)}. Give each one, or run wozmod in a terminal and it asks.",
              file=sys.stderr)
        return 2
    if absent:
        print(f"wozmod {__version__}. Give the paths below. Drag a file into the window to paste its path.\n")
        ask_missing(args)
        remember(args)
    state, found = install_state(args.game) if args.game.is_dir() else ("none", None)
    if state == "update":
        before = existing_install(args.game)
        print(f"Updating wozmod {'(an earlier version)' if before == '0' else before} to {__version__}. "
              "Your settings stay.")
    elif state == "reinstall":
        if not args.force:
            if not interactive():
                print(f"wozmod: wozmod {__version__} is already installed in {args.game}. Pass --force to "
                      "reinstall it.", file=sys.stderr)
                return 2
            if not ask_yes(" ".join(REINSTALL_QUESTION).format(version=__version__), False):
                print("Nothing was changed.")
                return 1
        print(f"Reinstalling wozmod {__version__}. Your settings stay.")
    elif state == "downgrade" and not args.force and interactive():
        if not ask_yes(f"wozmod {found or 'of an unknown version'} is installed here, and this is wozmod "
                       f"{__version__}. Go back to this older version?", False):
            print("Nothing was changed.")
            return 1
        args.force = True
    view = TerminalView()
    progress = Progress(view)
    notes: list[str] = []
    with reports.track("install", progress):
        install(args.game, {name: getattr(args, attribute(name)) for name in INPUTS if name != "game"},
                force=args.force, log=lambda _: None, progress=progress, note=notes.append)
    view.finish(progress, f"Installed in {duration(progress.elapsed())}. Start the game as usual.")
    for line in notes:
        print(line)
    return 0


def run_uninstall(args: argparse.Namespace) -> int:
    if args.game is None:
        if not interactive():
            print("wozmod: missing --game. Give it, or run wozmod in a terminal and it asks.", file=sys.stderr)
            return 2
        args.game = ask_path(INPUTS["game"].label, remembered.load_settings().get("game"),
                             lambda p: None if (p / "wozmod/install.json").is_file() else "wozmod is not installed there.")
    keep = not args.remove_settings
    if not (args.keep_settings or args.remove_settings) and interactive():
        keep = ask_yes("Keep your wozmod settings (language, field of view, frame rate, camera)?", True)
    with reports.track("uninstall", None):
        return 1 if uninstall(args.game, log=print, keep_settings=keep) else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="wozmod", description=__doc__)
    parser.add_argument("-v", "--version", action="version", version=f"wozmod {__version__}")
    commands = parser.add_subparsers(dest="command")
    add = commands.add_parser(
        "install", help="build the mod into a Musou Orochi Z folder (also updates an older install)",
        epilog="environment: WOZMOD_JOBS=N runs each build stage on at most N workers "
               "(default: one fewer than the CPUs, fewer if RAM is short). In a terminal, a path left out is asked for.")
    packaged = getattr(sys, "frozen", False)
    for name, each in INPUTS.items():
        shipped = resources.root() / SHIPPED[name] if packaged and name in SHIPPED else None
        add.add_argument(f"--{name}", type=Path, default=shipped, help=argparse.SUPPRESS if each.help is None else each.help)
    add.add_argument("--force", action="store_true", help="reinstall, or go back to an older version, without asking")
    remove = commands.add_parser("uninstall", help="delete the files the install wrote")
    remove.add_argument("--game", type=Path, help="the Musou Orochi Z folder")
    settings = remove.add_mutually_exclusive_group()
    settings.add_argument("--keep-settings", action="store_true", help="keep your settings (the default)")
    settings.add_argument("--remove-settings", action="store_true",
                          help="also delete the settings and log the game wrote, leaving the stock folder")
    private = commands.add_parser("private-dump", help="ask Windows to offer a private crash dump on next launch")
    private.add_argument("--cancel", action="store_true", help="cancel the pending offer")
    report = commands.add_parser("report", help="preview or save one local diagnostic report")
    report.add_argument("--game", type=Path)
    report.add_argument("--session", choices=reports.SESSIONS, default="session")
    report.add_argument("--output", type=Path, help="save to a new file instead of printing")
    report.add_argument("--no-hardware", action="store_true")
    report.add_argument("--no-gameplay", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "private-dump":
        try:
            reports.private_request(not args.cancel)
        except OSError as error:
            print(f"Cannot change the dump request: {error}", file=sys.stderr)
            return 1
        print("Request cancelled." if args.cancel else
              "Confirm at next launch. Dumps may contain personal data. Never post them publicly.")
        return 0
    if args.command == "report":
        text = reports.read(args.game, args.session, hardware=not args.no_hardware, gameplay=not args.no_gameplay)
        if not text:
            print("No compatible report found. For a game session, supply --game.", file=sys.stderr)
            return 1
        if not args.output:
            print(text, end="")
            return 0
        try:
            with args.output.open("xb") as stream:
                stream.write(text.encode("ascii"))
        except OSError as error:
            print(f"Could not save report: {error}", file=sys.stderr)
            return 1
        return 0
    try:
        if args.command is None:
            if not interactive():
                parser.print_help()
                return 2
            print(f"wozmod {__version__}")
            choice = ask_choice(["Install or update", "Uninstall", "Quit"])
            if choice is None:
                return 0
            args = parser.parse_args(["install" if choice == 1 else "uninstall"])
        return run_install(args) if args.command == "install" else run_uninstall(args)
    except InstallError as error:
        print(f"wozmod: {error}", file=sys.stderr)
        return 1
    except (Cancelled, KeyboardInterrupt, EOFError):
        print("\nwozmod: cancelled. Nothing was changed.", file=sys.stderr)
        return 1


SETUP_WINDOW = "--setup-window"


def program() -> int:
    """The release's wozmod program: the command line, the setup window when wozmod-setup starts it, or a build
    step's worker or the Dream voices' separating process when an install starts one."""
    if sys.argv[1:] == [steps.WORKER]:
        steps.worker()
        return 0
    if sys.argv[1:2] == [SEPARATOR_WORKER]:
        from wozmod.voices import separation

        separation.worker(sys.argv[2])
        return 0
    if sys.argv[1:] == [SETUP_WINDOW]:
        from wozmod import window
        return window.main()
    return main()


if __name__ == "__main__":
    raise SystemExit(program())
