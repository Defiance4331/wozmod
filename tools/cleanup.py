#!/usr/bin/env python3
"""List the rebuildable state of the main checkout's work/, and delete it with --delete.

    uv run python tools/cleanup.py [--only KIND,...] [--skip KIND,...] [--keep-days N] [--keep-runs K] [--delete]

Scratch requires --only scratch. Other top-level experiments stay private. Without --delete it
deletes nothing and prints each candidate with its apparent size (reflinks and compression make the space freed
smaller), its file count, its age and why it is one. --delete removes them one at a time, a few thousand entries at a
time, and waits while the disk is busy or btrfs is stalled in a commit, so a large delete does not freeze the desktop.

Kinds:
  runs             game test runs in work/runtime-tests/ older than --keep-days, except the newest --keep-runs
  lettering-cache  work/lettering-cache/ renderer folders, except the newest
  install-e2e      work/install-e2e/ copies the install test left behind
  packages         work/package/ rounds (NAME, NAME-r2, NAME-r3...), except each name's newest round
  verify           reference builds and environments unused for --keep-days and unneeded by live checkouts or
                   their merge bases, plus abandoned exports and interrupted builds. Active runs keep everything.
  windows-env      work/windows-env/ Wine environments beyond the newest 2, unfinished .partial builds, and the
                   rebuildable pycache/; kept while a Windows run or build holds its lock or work/.machine.lock
  scratch          only work/scratch/TASK folders older than --keep-days, by explicit request

It never touches a path work/harness.toml or work/winvm/compose.yml names, work/install, work/donors, work/ghidra,
work/ghidra-psp, work/build-cache, work/xenia, the VM storage, the run template, work/handbacks, work/archive, or
anything outside the checkout's work/, and it keeps anything a running process uses (its working folder or a path in
its command line).
"""

from __future__ import annotations

import argparse
import fcntl
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path

import checkout
import verify

KINDS = ("runs", "lettering-cache", "install-e2e", "packages", "verify", "windows-env", "scratch")
KEEP_WINDOWS_ENVS = 2
DAY = 86400
CHUNK = 2000  # entries removed between two looks at the disk
BUSY = 80  # percent of the last 2 s the drive was busy, above which the delete waits
STALLS = {"handle_reserve_ticket", "wait_for_commit"}  # btrfs waits seen while the desktop froze
ROUND = re.compile(r"(?P<name>.+?)(?:-r(?P<round>\d+))?")


@dataclass
class Item:
    kind: str
    path: Path
    why: str
    age: float  # seconds since it last changed
    kept: str = ""  # why it is not deleted; empty for a candidate
    quiet: bool = False  # kept only for being new: counted, not listed
    stamp: int | None = None  # verifier directory modification time when selected, in nanoseconds


# Reading the machine


def processes() -> list[tuple[int, list[str]]]:
    """Each process's pid and the paths it uses: its working folder and the path-like words of its command line."""
    found = []
    for entry in Path("/proc").glob("[0-9]*"):
        try:
            cwd = os.readlink(entry / "cwd")
            words = (entry / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        paths = [cwd]
        for word in words:
            text = os.fsdecode(word).partition("=")[2] if b"=" in word else os.fsdecode(word)
            if "/" in text:
                paths.append(os.path.normpath(os.path.join(cwd, text)))
        found.append((int(entry.name), paths))
    return found


def user(path: Path, table: list[tuple[int, list[str]]]) -> int | None:
    """The pid of a process that uses path or anything under it."""
    inside = str(path).rstrip("/") + "/"
    for pid, paths in table:
        if any(p == str(path) or p.startswith(inside) for p in paths) and pid != os.getpid():
            return pid
    return None


def held(lock: Path) -> bool:
    """Whether another process holds this flock file, exclusively or shared: a test run, a game or the background
    Windows run holds work/.machine.lock shared while it uses an export or an environment."""
    if not lock.is_file():
        return False
    with lock.open("rb") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(handle, fcntl.LOCK_UN)
    return False


def backing_disks(device: Path) -> set[str]:
    """Follow device-mapper and RAID members, counting each physical drive once."""
    device = device.resolve(strict=True)
    if (device / "partition").exists():
        device = device.parent
    slaves = list((device / "slaves").iterdir())
    return set().union(*(backing_disks(s) for s in slaves)) if slaves else {device.name}


def storage(path: Path) -> tuple[set[str], bool]:
    kind, identity = subprocess.check_output(["findmnt", "-n", "-T", str(path), "-o", "FSTYPE,MAJ:MIN"],
                                             text=True, encoding="utf-8").split()
    if kind == "btrfs":
        uuid = subprocess.check_output(["findmnt", "-n", "-T", str(path), "-o", "UUID"], text=True, encoding="utf-8").strip()
        if not uuid:
            raise OSError(f"cannot identify Btrfs volume for {path}")
        members = list((Path("/sys/fs/btrfs") / uuid / "devices").iterdir())
        if not members:
            raise OSError(f"no backing devices found for {path}")
        return set().union(*(backing_disks(m) for m in members)), True
    return backing_disks(Path("/sys/dev/block") / identity), False


def busy(disks: set[str], seconds: float = 2.0) -> float:
    """Peak drive utilisation over the sample. Missing counters cannot establish idle storage."""
    def ticks() -> dict[str, int]:
        rows = (line.split() for line in Path("/proc/diskstats").read_text(encoding="utf-8").splitlines())
        found = {row[2]: int(row[12]) for row in rows if row[2] in disks}
        if disks - found.keys():
            raise OSError(f"missing disk statistics for {sorted(disks - found.keys())}")
        return found
    before = ticks()
    start = time.monotonic()
    time.sleep(seconds)
    after = ticks()
    return max(after[d] - before[d] for d in disks) / ((time.monotonic() - start) * 10)


def stalled() -> bool:
    """Whether any task waits in a btrfs transaction stall. /proc/pressure/io is no signal on this desktop: idle
    terminal io_uring waits read as nearly 100% pressure."""
    for wchan in Path("/proc").glob("[0-9]*/wchan"):
        try:
            if wchan.read_text(encoding="utf-8").strip() in STALLS:
                return True
        except OSError:
            continue
    return False


def pace(path: Path) -> None:
    """Before each chunk: a pause, then wait until the drive is under BUSY and btrfs is not stalled."""
    time.sleep(1)
    disks, btrfs = storage(path)
    while (btrfs and stalled()) or busy(disks) > BUSY:
        time.sleep(10)


def git(*args: str, cwd: Path, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, check=check)


# What is protected


def protected(repo: Path) -> list[Path]:
    """Paths no candidate may equal, hold or sit inside."""
    work = repo / "work"
    paths = [work / name for name in ("install", "donors", "winvm/storage", "runtime-tests/_template", "handbacks",
                                      "archive", "harness.toml", "saves", "ghidra", "ghidra-psp", "build-cache",
                                      "xenia", "asr", "frame-tie-reading")]
    config = Path(os.environ.get("WOZMOD_HARNESS_CONFIG", work / "harness.toml"))
    if config.is_file():
        paths.append(config)
        stack = [tomllib.loads(config.read_text(encoding="utf-8"))]
        while stack:
            value = stack.pop()
            if isinstance(value, dict):
                stack += value.values()
            elif isinstance(value, list):
                stack += value
            elif isinstance(value, str) and "/" in value:
                paths.append(repo / value)  # an absolute value replaces repo
    compose = work / "winvm/compose.yml"
    if compose.is_file():  # each volume's source: `- SOURCE:TARGET[:ro]`
        for source in re.findall(r"^\s*-\s*([./~][^:\s]*):", compose.read_text(encoding="utf-8"), re.MULTILINE):
            paths.append(compose.parent / Path(source).expanduser())
    return [Path(os.path.abspath(p)) for p in paths] + [p.resolve() for p in paths]


def refusal(path: Path, repo: Path, guarded: list[Path], table: list[tuple[int, list[str]]]) -> str:
    """Why path must not be deleted, or ''."""
    root = repo.resolve()
    form = path.resolve()
    if form != Path(os.path.abspath(path)):
        return "path crosses a symlink"
    if not form.is_relative_to(root / "work") or form == root / "work":
        return "outside the checkout's work/"
    for guard in guarded:
        if form == guard or form.is_relative_to(guard) or guard.is_relative_to(form):
            return f"protected: {guard}"
    if pid := user(path, table):
        return f"in use by process {pid}"
    return ""


# Finding candidates


def changed(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def folders(parent: Path) -> list[Path]:
    """parent's subfolders, not symlinks."""
    if parent.is_symlink() or not parent.is_dir():
        return []
    return sorted(p for p in parent.iterdir() if p.is_dir() and not p.is_symlink())


def runs(repo: Path, keep_days: float, keep_runs: int, now: float) -> list[Item]:
    work = repo / "work"
    found = [p for p in folders(work / "runtime-tests") if p.name != "_template"]
    ages = {p: now - max(changed(p), changed(p / "evidence")) for p in found}
    newest = set(sorted(found, key=ages.get)[:keep_runs])
    items = []
    for run in found:
        item = Item("runs", run, f"a game test run older than {keep_days:g} days", ages[run])
        if run in newest:
            item.kept, item.quiet = f"among the newest {keep_runs}", True
        elif ages[run] < keep_days * DAY:
            item.kept, item.quiet = f"newer than {keep_days:g} days", True
        items.append(item)
    return items


def newest_kept(kind: str, found: list[Path], why: str, now: float) -> list[Item]:
    """found, newest first, all but the newest as candidates."""
    found = sorted(found, key=changed, reverse=True)
    items = [Item(kind, p, why, now - changed(p)) for p in found]
    for item in items[:1]:
        item.kept, item.quiet = "the newest", True
    return items


def caches(repo: Path, now: float) -> list[Item]:
    return newest_kept("lettering-cache", folders(repo / "work/lettering-cache"), "layers an older renderer drew", now)


def install_e2e(repo: Path, now: float) -> list[Item]:
    work = repo / "work"
    lock = held(work / "install-e2e.lock")
    items = []
    copy = work / "install-e2e"
    if copy.is_dir() and not copy.is_symlink():
        item = Item("install-e2e", copy, "a game copy the install test left", now - changed(copy))
        if lock:
            item.kept = "an install test holds work/install-e2e.lock"
        items.append(item)
    return items


def packages(repo: Path, now: float) -> list[Item]:
    rounds: dict[str, list[tuple[int, Path]]] = {}
    numbered = set()
    for folder in folders(repo / "work/package"):
        match = ROUND.fullmatch(folder.name)
        rounds.setdefault(match["name"], []).append((int(match["round"] or 1), folder))
        if match["round"]:
            numbered.add(match["name"])
    items = []
    for name in sorted(numbered):
        ordered = sorted(rounds[name], reverse=True)
        for number, folder in ordered[1:]:
            items.append(Item("packages", folder, f"round {number} of {name}; round {ordered[0][0]} is newer",
                              now - changed(folder)))
    return items


def checkouts(repo: Path) -> list[Path]:
    """The main checkout and every linked worktree whose folder exists."""
    listing = git("worktree", "list", "--porcelain", cwd=repo).stdout.decode()
    found = [Path(line.split(" ", 1)[1]) for line in listing.splitlines() if line.startswith("worktree ")]
    return [path for path in found if path.is_dir()]


def live_keys(repo: Path, steps: set[str]) -> tuple[set[tuple[str, str]], set[Path], list[str]]:
    """((step, key) of each reference build a live tree has, the environments those trees use, what could not be
    worked out). The live trees: main's, and each checkout's as it is now and its merge base with main."""
    trees = {verify.git(repo, "rev-parse", f"{verify.MAIN}^{{tree}}")}
    for path in checkouts(repo):
        trees.add(verify.tree_id(path))
        if base := verify.git(path, "merge-base", "HEAD", verify.MAIN, check=False):
            trees.add(verify.git(path, "rev-parse", f"{base}^{{tree}}"))
    keys, environments, unknown = set(), set(), []
    for tree in sorted(trees):
        environment = verify.venv_folder(repo, tree)
        environments.update((environment, verify.venv_folder(repo, tree, native=False)))
        if not steps:
            continue
        if not (environment / "bin/python").exists():
            unknown.append(f"no build environment for {tree[:12]}")
            continue
        with tempfile.TemporaryDirectory(prefix="cleanup-keys-") as scratch:
            folder = verify.export(repo, tree, Path(scratch) / "tree")
            try:
                env = verify.prepare_reference(repo, folder, steps)
                if "art" in steps and (target := verify.lettering_target(repo, folder, env)):
                    env["WOZMOD_LETTERING"] = str(target)
                found = verify.step_keys([str(environment / "bin/python")], folder, env, sorted(steps))
            except SystemExit as error:
                unknown.append(f"the step keys of tree {tree[:12]}: {str(error).strip().splitlines()[-1]}")
                continue
        if not steps.issubset(found):
            unknown.append(f"incomplete step keys for {tree[:12]}")
        keys |= set(found.items())
    return keys, environments, unknown


def verify_state(repo: Path, keep_days: float, now: float) -> list[Item]:
    """work/verify/: the builds no live tree's step key names, the environments no live tree uses, and leftovers."""
    root = repo / "work/verify"
    if root.is_symlink() or (root / "builds").is_symlink():
        return []
    builds = [p for name in verify.STEPS for p in folders(root / "builds" / name)
              if re.fullmatch(r"[a-f0-9]{64}(?:\.partial|\.failed)?(?:\.deleting)?", p.name)]
    envs = [p for p in folders(root / "venvs") if re.fullmatch(r"[a-f0-9]{16}(?:\.partial)?(?:\.deleting)?", p.name)]
    trees = [p for p in folders(root / "trees")
             if re.fullmatch(r"(?:[a-f0-9]{16,64}\.\d+|tmp[\w-]{8})(?:\.deleting)?", p.name)]
    items = []
    locked = held(repo / "work/.machine.lock")
    cold = []
    for path in builds + envs + trees:
        try:
            stamp = path.stat().st_mtime_ns
        except FileNotFoundError:  # a concurrent verifier published or removed it
            continue
        item = Item("verify", path, "an interrupted run", now - stamp / 1e9, stamp=stamp)
        items.append(item)
        if locked:
            item.kept = "a run holds work/.machine.lock"
        elif path.parent == root / "trees" or path.suffix in (".partial", ".deleting"):
            continue
        elif item.age < keep_days * DAY:
            item.kept, item.quiet = f"used in the last {keep_days:g} days", True
        elif path.suffix == ".failed":
            item.why = "an old failed build"
        elif path.parent != root / "venvs" and not (path / "build.json").is_file():
            item.kept = "missing build record"
        else:
            cold.append(item)
    if cold:
        steps = {i.path.parent.name for i in cold if i.path.parent != root / "venvs"}
        keys, environments, unknown = live_keys(repo, steps)
        for line in unknown:
            print(f"cleanup: {line}, keeping reference builds", file=sys.stderr)
        for item in cold:
            path = item.path
            item.why = "unused by live checkouts"
            if path in environments or (path.parent.name, path.name) in keys:
                item.kept, item.quiet = "used by a live checkout", True
            elif unknown and path.parent != root / "venvs":
                item.kept, item.quiet = "live keys unavailable", True
    return items


def windows_env(repo: Path, now: float) -> list[Item]:
    """work/windows-env/: environments beyond the newest KEEP_WINDOWS_ENVS, unfinished .partial dirs, and pycache."""
    work = repo / "work"
    root = work / "windows-env"
    if not root.is_dir():
        return []
    runs_dir = root / "runs"
    active_run = runs_dir.is_dir() and any(held(lock) for lock in runs_dir.glob("*.lock"))
    locked = held(work / ".machine.lock") or held(root / ".build.lock") or active_run
    built = [p for p in folders(root) if (p / "env.json").is_file()]
    used_at = lambda p: changed(p / "used") if (p / "used").exists() else changed(p / "env.json")  # noqa: E731
    built.sort(key=used_at, reverse=True)
    items = []
    for index, env in enumerate(built):
        item = Item("windows-env", env, f"a Windows test environment beyond the newest {KEEP_WINDOWS_ENVS}",
                    now - used_at(env))
        if index < KEEP_WINDOWS_ENVS:
            item.kept, item.quiet = f"among the newest {KEEP_WINDOWS_ENVS}", True
        items.append(item)
    for partial in (p for p in folders(root) if p.name.endswith(".partial")):
        items.append(Item("windows-env", partial, "an unfinished Windows environment build", now - changed(partial)))
    pycache = root / "pycache"
    if pycache.is_dir() and not pycache.is_symlink():
        items.append(Item("windows-env", pycache, "rebuildable Windows Python bytecode cache", now - changed(pycache)))
    if locked:
        for item in items:
            if not item.kept:
                item.kept = "a Windows test run or build is active"
    return items


def scratch(repo: Path, keep_days: float, now: float) -> list[Item]:
    items = []
    for folder in folders(repo / "work/scratch"):
        age = now - changed(folder)
        item = Item("scratch", folder, f"a scratch task older than {keep_days:g} days", age)
        if age < keep_days * DAY:
            item.kept, item.quiet = f"newer than {keep_days:g} days", True
        items.append(item)
    return items


def plan(repo: Path, kinds: set[str], keep_days: float, keep_runs: int,
         table: list[tuple[int, list[str]]] | None = None, now: float | None = None) -> list[Item]:
    """Every item of the chosen kinds, each a candidate or kept with its reason."""
    now = time.time() if now is None else now
    table = processes() if table is None else table
    guarded = protected(repo)
    items = []
    if "runs" in kinds:
        items += runs(repo, keep_days, keep_runs, now)
    if "lettering-cache" in kinds:
        items += caches(repo, now)
    if "install-e2e" in kinds:
        items += install_e2e(repo, now)
    if "packages" in kinds:
        items += packages(repo, now)
    if "verify" in kinds:
        items += verify_state(repo, keep_days, now)
    if "windows-env" in kinds:
        items += windows_env(repo, now)
    if "scratch" in kinds:
        items += scratch(repo, keep_days, now)
    for item in items:
        if not item.kept:
            item.kept = refusal(item.path, repo, guarded, table)
    return items


# Measuring and deleting


def measure(path: Path) -> tuple[int, int, int, bool]:
    """Allocated bytes (each inode once), entries, bytes in files with other names, and whether every folder could
    be read."""
    seen, size, entries, linked, complete = set(), 0, 0, 0, True
    stack = [path]
    while stack:
        try:
            listing = list(os.scandir(stack.pop()))
        except OSError:
            complete = False
            continue
        for entry in listing:
            entries += 1
            found = entry.stat(follow_symlinks=False)
            if entry.is_dir(follow_symlinks=False):
                stack.append(entry.path)
            if (found.st_dev, found.st_ino) in seen:
                continue
            seen.add((found.st_dev, found.st_ino))
            size += found.st_blocks * 512
            if found.st_nlink > 1 and not stat.S_ISDIR(found.st_mode):
                linked += found.st_blocks * 512
    return size, entries, linked, complete


def remove_tree(path: Path) -> None:
    """Delete path, CHUNK entries at a time with pace() before each. Folders without u+rwx (overlayfs leaves its work
    folders at mode 000) get it first."""
    order: list[tuple[str, bool]] = []

    def visit(folder: str) -> None:
        mode = os.lstat(folder).st_mode
        if mode & 0o700 != 0o700:
            os.chmod(folder, mode | 0o700)
        with os.scandir(folder) as listing:
            entries = list(listing)
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                visit(entry.path)
            else:
                order.append((entry.path, False))
        order.append((folder, True))

    if path.is_symlink() or not path.is_dir():
        order.append((str(path), False))
    else:
        visit(str(path))
    for start in range(0, len(order), CHUNK):
        pace(path.parent)
        for name, folder in order[start:start + CHUNK]:
            os.rmdir(name) if folder else os.unlink(name)


def delete(item: Item, repo: Path) -> str:
    """Delete one candidate after checking it again; returns what was done."""
    if reason := refusal(item.path, repo, protected(repo), processes()):
        return f"kept: {reason}"
    path = item.path
    if item.kind == "verify":
        # Detach while readers are excluded. Slow disk pacing must never block a new run.
        with (repo / "work/.machine.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return "kept: a run started"
            if path.is_symlink() or path.stat().st_mtime_ns != item.stamp:
                return "kept: changed since planning"
            if path.suffix != ".deleting":
                path = path.rename(path.with_name(path.name + ".deleting"))
    remove_tree(path)
    return "deleted"


# The command


def size_text(count: float) -> str:
    for unit in ("B", "KiB", "MiB", "GiB"):
        if count < 1024 or unit == "GiB":
            return f"{count:.0f} {unit}" if unit == "B" else f"{count:.1f} {unit}"
        count /= 1024
    return ""


def show(repo: Path, items: list[Item]) -> int:
    """Print the plan; returns the total apparent bytes of the candidates."""
    total = 0
    for kind in KINDS:
        mine = [i for i in items if i.kind == kind]
        if not mine:
            continue
        candidates = [i for i in mine if not i.kept]
        print(f"{kind}: {len(candidates)} candidate(s)")
        for item in candidates:
            size, entries, linked, complete = measure(item.path)
            total += size
            note = "" if complete else ", some folders unreadable"
            note += f", {size_text(linked)} in hard-linked files" if linked else ""
            print(f"  {size_text(size):>10} {entries:>8} files {item.age / DAY:6.1f} d  "
                  f"{item.path.relative_to(repo)}  ({item.why}{note})")
        for item in mine:
            if item.kept and not item.quiet:
                print(f"  kept: {item.path.relative_to(repo)}  ({item.kept})")
        quiet = [i.kept for i in mine if i.quiet]
        for reason in sorted(set(quiet)):
            print(f"  kept: {quiet.count(reason)} {reason}")
    return total


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", default=",".join(k for k in KINDS if k != "scratch"),
                        metavar="KIND,...", help="only these kinds (default: all except scratch)")
    parser.add_argument("--skip", default="", metavar="KIND,...", help="leave these kinds out")
    parser.add_argument("--keep-days", type=float, default=7, metavar="N",
                        help="keep runs, scratch and verifier caches used in the last N days (default 7)")
    parser.add_argument("--keep-runs", type=int, default=10, metavar="K",
                        help="always keep the newest K runs (default 10)")
    parser.add_argument("--repo", type=Path, default=checkout.main_checkout(), help=argparse.SUPPRESS)
    parser.add_argument("--delete", action="store_true", help="delete the candidates (default: only list them)")
    args = parser.parse_args(argv)
    kinds = set(filter(None, args.only.split(","))) - set(filter(None, args.skip.split(",")))
    if unknown := kinds - set(KINDS):
        parser.error(f"unknown kind {', '.join(sorted(unknown))}; the kinds are {', '.join(KINDS)}")
    repo = args.repo.resolve()
    items = plan(repo, kinds, args.keep_days, args.keep_runs)
    total = show(repo, items)
    candidates = [i for i in items if not i.kept]
    print(f"{len(candidates)} candidate(s), {size_text(total)} apparent (the space freed is smaller: reflinks, "
          "compression, and snapshots that still hold them).")
    if not args.delete:
        if candidates:
            print("Nothing deleted. Add --delete to delete them, one at a time.")
        return 0
    lock_path = repo / "work/.cleanup.lock"
    lock_path.parent.mkdir(exist_ok=True)
    with lock_path.open("a", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("cleanup: another cleanup is deleting; two at once stall the disk", file=sys.stderr)
            return 1
        failed = 0
        for item in candidates:
            start = time.monotonic()
            try:
                done = delete(item, repo)
            except (OSError, subprocess.CalledProcessError) as error:
                done, failed = f"failed: {error}", failed + 1
            print(f"{item.path.relative_to(repo)}: {done} ({time.monotonic() - start:.0f} s)", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
