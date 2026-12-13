#!/usr/bin/env python3
"""Preview the landing plan with --plan. Run it on a snapshot or verify --commit HEAD for main.
Use ref STEP for explicit builds and release for the full suite. WOZMOD_WINDOWS=1 adds Windows.
"""
from __future__ import annotations

import argparse
import fcntl
import fnmatch
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

MAIN = "main"
# Only this pre-receipt revision uses the incoming verifier and rules for the transition.
TRANSITION = "6dea7e1889ce29126fffee6407dd855c3f51d3b3"
STEPS = ("text", "voices", "art")
# The slow switches (tests/*.py skipif). A switch a tree adds and this list lacks makes release fail as narrowed.
SWITCHES = ("ART_COMPOSE", "ART_WORDS", "ASR", "AUDIO", "CONTEXTS", "EVENT_TIMING", "FONT_GEOMETRY", "FRAME_TIE",
            "INSTALL_E2E", "LIPS", "MOVIE_CAPTIONS", "RELEASE_PINS", "RUNTIME_COMPILE", "SHOUT_BANKS", "STOCK_PIECES",
            "TEXT_ROOM")
WINDOWS = "WOZMOD_WINDOWS"  # "1": run the Windows suite and make main need its verdict (opt-in; module docstring)
# What release runs alone, as a measuring run: the timed first install, and the battle the game plays at 60 and 240
# FPS, whose oracle counts its presents a second. Beside the parallel slow suite (a load average of 49), the 240 FPS
# phase drew 173 and 215 of the 228 it needs, and passed alone.
ALONE = ("tests/test_install_e2e.py", "tests/test_frame_tie_play.py")
PYTEST = ("-o", "addopts=", "-q", "-p", "no:cacheprovider", "-rs")


def git(repo: Path, *arguments: str, env: dict | None = None, check: bool = True) -> str:
    run = subprocess.run(["git", *arguments], cwd=repo, env=env, capture_output=True, encoding="utf-8")
    if check and run.returncode:
        raise SystemExit(f"verify: git {' '.join(arguments)}: {run.stderr.strip()}")
    return run.stdout.strip()


def work(repo: Path) -> Path:
    """The main checkout's work/, from it or any linked worktree."""
    return Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")).parent / "work"


def tree_id(repo: Path) -> str:
    """The tree the checkout holds now, untracked files included and ignored ones left out: git write-tree of a copy
    of its index after `git add -A`. The checkout's own index is not touched."""
    index = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-path", "index"))
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "index"
        if index.is_file():
            shutil.copyfile(index, copy)  # its file stats spare hashing every file again
        env = {**os.environ, "GIT_INDEX_FILE": str(copy)}
        git(repo, "add", "-A", env=env)
        return git(repo, "write-tree", env=env)


def export(repo: Path, tree: str, folder: Path) -> Path:
    """tree's files in folder (no .git): what a landing or reference run reads, whatever the checkout does next."""
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    archive = subprocess.Popen(["git", "archive", tree], cwd=repo, stdout=subprocess.PIPE)
    subprocess.run(["tar", "-x", "-C", folder], stdin=archive.stdout, check=True)
    if archive.wait():
        raise SystemExit(f"verify: git archive {tree} failed")
    return folder


def outcome(junit: Path, code: int) -> dict:
    """Summarise pytest and retain the failing test names for replay."""
    found = {"verdict": "fail", "failed": []}
    if not junit.is_file():
        found["summary"] = f"pytest wrote no results (exit {code})"
        return found
    counts = dict.fromkeys(("passed", "failed", "errors", "skipped"), 0)
    named = {"failed": [], "errors": []}
    for case in ET.parse(junit).getroot().iter("testcase"):
        test, at, group = case.get("name").rpartition("@")
        # xdist's loadgroup names a grouped test test@group (tests/conftest.py groups those sharing a module fixture)
        name = f"{case.get('classname')}::{test if at and ']' not in group else case.get('name')}"
        kind = next((child.tag for child in case if child.tag in ("failure", "error", "skipped")), "passed")
        kind = {"failure": "failed", "error": "errors"}.get(kind, kind)
        counts[kind] += 1
        if kind in named:
            found["failed"].append(name)
            named[kind].append(name)
    found["verdict"] = "pass" if code == 0 and counts["passed"] and not found["failed"] else "fail"
    found["summary"] = ", ".join(f"{n} {kind}{ids(named.get(kind))}" for kind, n in counts.items() if n) + \
        f" (exit {code})"
    return found


def ids(names: list[str] | None, shown: int = 10) -> str:
    """names for a summary, in parentheses: the first shown of them, then how many more the record's list holds."""
    if not names:
        return ""
    more = f", and {len(names) - shown} more" if len(names) > shown else ""
    return f" ({', '.join(names[:shown])}{more})"


def stopped(code: int, what: str) -> None:
    """A run a signal ended is no verdict: stop before anything records it as a fail."""
    if code < 0:
        raise SystemExit(f"verify: {what} was stopped by signal {-code}; nothing is recorded")


def pytest(cwd: Path, out: Path, arguments: list[str], env: dict, python: list[str]) -> dict:
    """Run pytest in cwd with python, its log and junit file in out."""
    out.mkdir(parents=True, exist_ok=True)
    junit = out / "junit.xml"
    junit.unlink(missing_ok=True)
    started = time.monotonic()
    with (out / "pytest.log").open("w", encoding="utf-8") as log:
        code = subprocess.run([*python, "-m", "pytest", *PYTEST, f"--junitxml={junit}", *arguments], cwd=cwd, env=env,
                              stdout=log, stderr=subprocess.STDOUT).returncode
    stopped(code, "pytest")
    found = outcome(junit, code)
    found["summary"] += f" in {time.monotonic() - started:.0f} s, log {out / 'pytest.log'}"
    return found


def harness_inputs(repo: Path) -> dict:
    config = work(repo) / "harness.toml"
    table = tomllib.loads(config.read_text(encoding="utf-8")).get("tests", {}) if config.is_file() else {}
    return {name: os.environ.get(name, str(value)) for name, value in table.items()}


LIVE = ["uv", "run", "--extra", "native", "python"]  # the checkout's own environment


def machine_lock(repo: Path):
    """tools/machine_lock.py, the checkout's: the machine-wide lock every run of every checkout takes."""
    if str(repo / "tools") not in sys.path:
        sys.path.insert(0, str(repo / "tools"))
    import machine_lock

    return machine_lock


def exported_path(folder: Path) -> dict:
    """What a run on the export in folder imports from it: its own code, not the checkout's."""
    return {"PYTHONPATH": os.pathsep.join([str(folder / "src"), str(folder / "tools")])}


def export_env(repo: Path, folder: Path) -> dict[str, str]:
    """Tell only this exported folder where the main checkout lives (the main one even when repo is a linked
    worktree), without overriding fake checkouts in tests."""
    return {"WOZMOD_EXPORT_ROOT": str(folder.resolve()), "WOZMOD_MAIN_CHECKOUT": str(work(repo).parent.resolve())}


def venv_folder(repo: Path, tree: str, native: bool = True) -> Path:
    """Where tree's Python environment is: work/verify/venvs/KEY/, where KEY hashes the files it is made from."""
    paths = ["uv.lock", "pyproject.toml"]
    if native:
        paths.append("native")
    listing = git(repo, "ls-tree", "-r", tree, "--", *paths)
    return work(repo) / "verify/venvs" / hashlib.sha256(listing.encode()).hexdigest()[:16]


def venv(repo: Path, tree: str, folder: Path, native: bool) -> list[str]:
    """A Python environment with tree's locked packages and its native codecs, in venv_folder; made in KEY.partial
    and renamed into place, under KEY.lock, so a crash leaves nothing taken for finished and two runs never make it at
    once. Callers hold the machine, exclusively or shared."""
    made = venv_folder(repo, tree, native)
    made.parent.mkdir(parents=True, exist_ok=True)
    with made.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if (made / "bin/python").exists():
            os.utime(made)
            return [str(made / "bin/python")]
        partial = made.with_suffix(".partial")
        shutil.rmtree(partial, ignore_errors=True)
        env = {**os.environ, "UV_PROJECT_ENVIRONMENT": str(partial),
               "CARGO_TARGET_DIR": str(work(repo) / "verify/cargo-target")}
        extras = ["--extra", "native"] if native else []
        subprocess.run(["uv", "sync", "--frozen", *extras, "--no-install-project", "-q"], cwd=folder,
                       env=env, check=True)
        partial.rename(made)
    return [str(made / "bin/python")]


def prepare_reference(repo: Path, folder: Path, names) -> dict:
    """Give exported voice builds and their readers the release encoder when available.
    Leave PATH alone for test utilities that need the system FFmpeg's extra filters.
    The live release checkout gets no files. Cleanup prepares the same export for key lookup.
    """
    pins = folder / "packaging/pins.json"
    if "voices" in names and folder != repo and pins.is_file() and not (folder / "ffmpeg").exists():
        pin = json.loads(pins.read_bytes())["ffmpeg"]["linux"]
        program = work(repo) / "release-assets" / Path(pin["file"]).name
        if program.is_file() and program.stat().st_size == pin["size"]:
            data = program.read_bytes()
            if hashlib.sha256(data).hexdigest() == pin["sha256"]:
                # A private copy keeps the executable stable across a concurrent asset refresh.
                target = folder / "ffmpeg/bin/ffmpeg"
                target.parent.mkdir(parents=True)
                target.write_bytes(data)
                target.chmod(0o755)
    inputs = harness_inputs(repo) | {"WOZMOD_HARNESS_CONFIG": str(work(repo) / "harness.toml")}
    env = {name: value for name, value in os.environ.items() if not name.startswith("WOZMOD_")} | inputs
    if Path("/tmp").is_dir():
        env["TMPDIR"] = "/tmp"
    return env | export_env(repo, folder) | exported_path(folder)


LETTERING_RECIPE = "data/art/lettering.json"  # the requests a lettering bundle holds; compose refuses another's


def bundle_recipe(bundle: Path) -> str | None:
    """The recipe SHA-256 a lettering bundle was rendered for (its index.json), or None for none readable."""
    try:
        with zipfile.ZipFile(bundle) as archive:
            return json.loads(archive.read("index.json")).get("recipe_sha256")
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return None


def lettering_target(repo: Path, folder: Path, env: dict) -> Path | None:
    """The recipe-specific bundle path, or None if this checkout needs no override."""
    recipe, machine = folder / LETTERING_RECIPE, env.get("WOZMOD_LETTERING")
    if not recipe.is_file() or not machine:
        return None
    sha = hashlib.sha256(recipe.read_bytes()).hexdigest()
    if bundle_recipe(Path(machine)) == sha:
        return None
    return work(repo) / "verify/builds/lettering" / f"{sha}.zip"


def side_lettering(repo: Path, folder: Path, python: list[str], env: dict) -> str | None:
    """Render a missing bundle only for a build. Cleanup only looks up the target."""
    made = lettering_target(repo, folder, env)
    if made is None:
        return None
    made.parent.mkdir(parents=True, exist_ok=True)
    with made.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # another run that needs the same recipe waits and reuses it
        if not made.is_file():
            partial, log = made.with_suffix(".partial.zip"), made.with_suffix(".log")
            with log.open("w", encoding="utf-8") as out:
                code = subprocess.run([*python, "-m", "wozmod.art", "render", str(partial),
                                       "--text-donors", env.get("WOZMOD_DONORS", "")],
                                      cwd=folder, env=env, stdout=out, stderr=subprocess.STDOUT).returncode
            if code:
                raise SystemExit(f"verify: rendering the lettering of recipe {made.stem[:12]} failed (exit {code}), "
                                 f"see {log}")
            partial.rename(made)
    return str(made)


def step_keys(python: list[str], folder: Path, env: dict, names: list[str]) -> dict[str, str]:
    run = subprocess.run([*python, "-m", "reference", "keys", *names], cwd=folder, env=env,
                         capture_output=True, encoding="utf-8")
    if run.returncode:
        raise SystemExit(f"verify: the step keys of {folder} failed:\n{run.stderr[-2000:]}")
    return json.loads(run.stdout)


def build(python: list[str], folder: Path, step: str, key: str, tree: str, env: dict, builds: Path) -> tuple[Path, str]:
    """The build of step at key (made in KEY.partial, renamed into place; a failed one is kept as KEY.failed), under
    KEY.lock, so a run that needs the same key while another builds it waits for that build and reuses it."""
    made = builds / step / key
    made.parent.mkdir(parents=True, exist_ok=True)
    with made.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _build(python, folder, step, key, tree, env, made)


def _build(python: list[str], folder: Path, step: str, key: str, tree: str, env: dict, made: Path) -> tuple[Path, str]:
    if (made / "build.json").is_file():
        os.utime(made)  # cleanup ages the cache by last use, including hits
        return made, "reused"
    partial, failed = made.with_suffix(".partial"), made.with_suffix(".failed")
    for stale in (partial, failed):
        shutil.rmtree(stale, ignore_errors=True)
    partial.mkdir(parents=True)
    started = time.monotonic()
    command = [*python, "-m", "reference", step, partial]
    with (partial / "driver.log").open("w", encoding="utf-8") as log:
        code = subprocess.run(command, cwd=folder, env=env, stdout=log, stderr=subprocess.STDOUT).returncode
    if (partial / "art-staging").is_dir():
        (partial / "art-staging").rename(partial / "staging")
    if code:
        partial.rename(failed)
        tail = (failed / "driver.log").read_text(encoding="utf-8", errors="replace")[-1500:]
        raise SystemExit(f"verify: the {step} build of tree {tree[:12]} failed (exit {code}), in {failed}:\n{tail}")
    seconds = round(time.monotonic() - started)
    (partial / "build.json").write_text(json.dumps({"step": step, "key": key, "tree": tree, "seconds": seconds,
                                                    "gate": (partial / "trace.jsonl").is_file()}, indent=1) + "\n",
                                        encoding="utf-8")
    partial.rename(made)
    return made, f"built in {seconds} s"


POLICY = "tools/verify_checks.toml"
HYGIENE = "tests/test_repository_hygiene.py"
PARALLEL = ["-n", "6", "--dist", "loadgroup"]


def select(policy, paths, files, requested=()):
    fast, slow, steps, reasons = {HYGIENE}, set(), set(requested), {}
    broad = False
    unknown = []
    production = ("src/", "runtime/", "native/", "data/", "packaging/")
    product = any(p.startswith(production) for p in paths)
    for path in paths:
        matched = False
        for row in policy.get("row", []):
            if any(fnmatch.fnmatchcase(path, pattern) for pattern in row["paths"]) or (
                    product and path.startswith("tests/") and any(path == n.split("::")[0] for n in row["run"])):
                matched = True
                reasons.setdefault(row["name"], []).append(path)
                for node in row["run"]:
                    if node.startswith("ref "):
                        steps.add(node[4:])
                    else:
                        slow.add(node)
        if path.startswith(production) or path == "uv.lock":
            broad = True
            if not matched and not any(fnmatch.fnmatchcase(path, pattern) for pattern in policy["fast"]):
                unknown.append(path)
        elif path.startswith("tests/test_") and path.endswith(".py"):
            if path in files:
                fast.add(path)
            else:
                broad = True
        elif path.startswith("tools/"):
            test = f"tests/test_{Path(path).stem}.py"
            if test in files:
                fast.add(test)
        if path in (POLICY, "tools/verify.py", "tools/reference.py", "tests/conftest.py", "pyproject.toml") or \
                path.startswith("tools/githooks/"):
            fast.update(f"tests/test_{name}.py" for name in
                        ("verify", "githooks", "replay", "cleanup", "required_inputs", "private_display", "checkout"))
    for step in steps:
        slow.update(policy["readers"][step])
    slow = {node for node in slow if "::" not in node or node.split("::")[0] not in slow}
    inputs = set()
    for name in steps:
        inputs.update(policy["inputs"][name])
    for row in policy.get("row", []):
        if row["name"] in reasons:
            inputs.update(row.get("inputs", []))
    targets = ["tests"] if broad else sorted(fast - slow)
    return dict(inputs=sorted(inputs), fast=[] if requested else targets,
                slow=sorted(slow), steps=sorted(steps), reasons=reasons, unknown=unknown,
                windows=not requested and os.environ.get(WINDOWS) == "1")


def plan(repo, base, tree, requested=()):
    policy = tomllib.loads(git(repo, "show", f"{tree if base == TRANSITION else base}:{POLICY}"))
    if policy.get("version") != 2:
        raise SystemExit("verify: unsupported policy on main")
    changed = "" if requested else git(repo, "diff", "--name-only", "--no-renames", "-z", base, tree)
    paths = changed.split("\0")[:-1]
    files = set(git(repo, "ls-tree", "-rz", "--name-only", tree).split("\0"))
    selected = select(policy, paths, files, requested)
    if POLICY in paths:
        proposed = tomllib.loads(git(repo, "show", f"{tree}:{POLICY}"))
        if proposed.get("version") != 2:
            raise SystemExit("verify: missing or unsupported candidate policy")
        future = select(proposed, paths, files, requested)
        if future != selected:
            print("Proposed policy would select", json.dumps(future, indent=2))
    return selected


def environment(repo, strict=False):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WOZMOD_REFERENCE_", "PYTEST_"))
           and k not in ("WOZMOD_REQUIRE_INPUTS", "WOZMOD_STRICT_SELECTION", "WOZMOD_RELEASE", "PYTHONPATH")
           and k.removeprefix("WOZMOD_") not in SWITCHES}
    env["WOZMOD_HARNESS_CONFIG"] = str(work(repo) / "harness.toml")
    if strict:
        env.update(WOZMOD_REQUIRE_INPUTS="1", WOZMOD_STRICT_SELECTION="1")
        env.update({f"WOZMOD_{name}": "1" for name in SWITCHES})
    return env


def references(repo, folder, tree, python, names):
    if not names:
        return {}
    env = prepare_reference(repo, folder, names)
    if "art" in names and (bundle := side_lettering(repo, folder, python, env)):
        env["WOZMOD_LETTERING"] = bundle
    keys = step_keys(python, folder, env, names)
    result = {}
    for name in names:
        made, how = build(python, folder, name, keys[name], tree, env, work(repo) / "verify/builds")
        print(name, how, made, flush=True)
        unread = json.loads((made / "unread.json").read_text(encoding="utf-8"))["stock"]
        if unread:
            raise SystemExit(f"verify: {name} no longer reads {len(unread)} declared stock pieces, see {made}")
        result[f"WOZMOD_REFERENCE_{name.upper()}"] = str(made)
    if "art" in names and "WOZMOD_LETTERING" in env:
        result["WOZMOD_LETTERING"] = env["WOZMOD_LETTERING"]
    return result


def windows(repo, folder, out):
    env = environment(repo) | export_env(repo, folder)
    env["WOZMOD_REQUIRE_INPUTS"] = "1"
    code = subprocess.run([sys.executable, repo / "tools/windows_suite.py", "--tree", folder, "--out", out],
                          cwd=folder, env=env).returncode
    stopped(code, "Windows")
    return outcome(out / "junit.xml", code)


def run_dir(repo, tree):
    runs = work(repo) / "verify/runs" / tree
    runs.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(dir=runs))


def execute(repo, tree, selection, *, replay=False):
    if selection["unknown"]:
        raise SystemExit(f"verify: classify these paths first: {selection['unknown']}")
    out = run_dir(repo, tree)
    trees = work(repo) / "verify/trees"
    trees.mkdir(exist_ok=True)
    results = {}
    with machine_lock(repo).holding("test", f"verify {tree[:12]}"), tempfile.TemporaryDirectory(dir=trees) as temp:
        folder = export(repo, tree, Path(temp) / "candidate")
        python = venv(repo, tree, folder, native=bool(selection["slow"]) or selection["fast"] != [HYGIENE])
        extra = export_env(repo, folder) | exported_path(folder)
        extra["WOZMOD_TRACKED_TREE"] = tree
        for phase in ("fast", "slow", "windows"):
            if not selection[phase]:
                continue
            if phase == "windows":
                result = windows(repo, folder, out / phase)
            else:
                args = list(selection[phase])
                env = environment(repo, phase == "slow") | extra
                if phase == "slow":
                    env |= references(repo, folder, tree, python, selection["steps"])
                else:
                    args.extend(f"--deselect={node}" for node in selection["slow"])
                if args[0] == "tests" or len(selection[phase]) >= 8:
                    args.extend(PARALLEL)
                result = pytest(folder, out / phase, args, env, python)
            print(phase, result["verdict"], result["summary"], flush=True)
            results[phase] = result
            if result["verdict"] != "pass" and not replay:
                break
    if not results:
        raise SystemExit("verify: no tests selected")
    return results


def release(repo, tree):
    out = run_dir(repo, tree)
    lock = machine_lock(repo)
    if not os.environ.get("WOZMOD_RELEASE"):
        raise SystemExit("verify: set WOZMOD_RELEASE to the release zips")
    with lock.holding("build", "release suite"):
        env = environment(repo, True) | {"WOZMOD_RELEASE": os.environ["WOZMOD_RELEASE"]}
        refs = references(repo, repo, tree, LIVE, STEPS)
        result = pytest(repo, out / "suite", [*PARALLEL, *(f"--ignore={p}" for p in ALONE)], env | refs, LIVE)
        print(result["summary"], flush=True)
        if result["verdict"] != "pass":
            return 1
        if os.environ.get(WINDOWS) == "1" and windows(repo, repo, out / "windows")["verdict"] != "pass":
            return 1
    with lock.holding("measure", "timed install and battle"):
        env[lock.HELD] = lock.ALONE
        result = pytest(repo, out / "alone", ["-n0", *ALONE], env, LIVE)
        print(result["summary"])
        return int(result["verdict"] != "pass")


def receipt(repo, base, tree, selection):
    payload = json.dumps(dict(base=base, tree=tree, plan=selection), sort_keys=True)
    return work(repo) / "verify/passed" / hashlib.sha256(payload.encode()).hexdigest(), payload


def verify_commit(repo, base, tree, selection, rerun):
    path, payload = receipt(repo, base, tree, selection)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not rerun and path.is_file() and path.read_text(encoding="utf-8") == payload:
            print("Already verified", tree)
            return 0
        path.unlink(missing_ok=True)
        if any(r["verdict"] != "pass" for r in execute(repo, tree, selection).values()):
            return 1
        if git(repo, "rev-parse", MAIN) != base:
            raise SystemExit("verify: main moved, rebase and verify again")
        partial = path.with_suffix(".partial")
        partial.write_text(payload, encoding="utf-8")
        partial.replace(path)
        print("Verified", tree)
        return 0


def gate(repo, updates):
    moves = [line.split() for line in updates if line.strip()]
    deleted = lambda new: new.strip("0") == ""
    pending = [new for _, new, ref in moves if ref.startswith("refs/remotes/") and not deleted(new)]
    problems = []
    for old, new, ref in moves:
        if ref != f"refs/heads/{MAIN}" or deleted(new):
            continue
        tree = git(repo, "rev-parse", f"{new}^{{tree}}")
        if tree == git(repo, "rev-parse", "-q", "--verify", f"refs/heads/{MAIN}^{{tree}}", check=False):
            continue  # a re-stamp or an amended message: main's content stays what it was
        if git(repo, "for-each-ref", "--count=1", "--contains", new, "--format=%(refname)", "refs/remotes/") or any(
                subprocess.run(["git", "merge-base", "--is-ancestor", new, tip], cwd=repo).returncode == 0
                for tip in pending):
            continue  # upstream's commit: a pull or a fast-forward to it
        base = git(repo, "rev-parse", MAIN)
        if git(repo, "merge-base", base, new, check=False) != base:
            problems.append("rebase onto main before landing")
            continue
        path, payload = receipt(repo, base, tree, plan(repo, base, tree))
        if not path.is_file() or path.read_text(encoding="utf-8") != payload:
            problems.append(f"no current receipt, run tools/verify.py --commit {new}")
    return problems


def main(argv):
    repo = Path(git(Path.cwd(), "rev-parse", "--show-toplevel"))
    if "__file__" in globals() and (argv == ["_gate"] or "--commit" in argv):
        # The candidate cannot relax the verifier that grants its own receipt.
        base = git(repo, "rev-parse", MAIN)
        if base != TRANSITION:
            source = git(repo, "show", f"{base}:tools/verify.py")
            if source != Path(__file__).read_text(encoding="utf-8").strip():
                os.execv(sys.executable, [sys.executable, "-c", source, *argv])
    if argv == ["_gate"]:
        problems = gate(repo, sys.stdin.read().splitlines())
        for problem in problems:
            print(problem, file=sys.stderr)
        return int(bool(problems))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", metavar="REV")
    parser.add_argument("--plan", action="store_true")
    parser.add_argument("--rerun", action="store_true")
    parser.add_argument("mode", nargs="?", choices=["ref", "release"])
    parser.add_argument("steps", nargs="*")
    args = parser.parse_args(argv)
    if (args.mode and args.commit) or (args.rerun and not args.commit):
        parser.error("use --rerun with --commit, and ref or release separately")
    if args.steps and (args.mode != "ref" or set(args.steps) - set(STEPS)):
        parser.error("ref accepts text, voices and art")
    if args.mode == "release":
        if args.plan:
            parser.error("release always runs all applicable tests")
        return release(repo, tree_id(repo))
    base = git(repo, "rev-parse", MAIN)
    tree = tree_id(repo) if not args.commit else git(repo, "rev-parse", "--verify", f"{args.commit}^{{tree}}")
    if args.commit and git(repo, "merge-base", base, args.commit) != base:
        parser.error("rebase onto main before verifying a commit")
    selection = plan(repo, base, tree, (args.steps or STEPS) if args.mode == "ref" else ())
    print("main", base, "candidate", tree, json.dumps(selection, indent=2), flush=True)
    if args.plan:
        return int(bool(selection["unknown"]))
    if args.commit:
        return verify_commit(repo, base, tree, selection, args.rerun)
    return int(any(r["verdict"] != "pass" for r in execute(repo, tree, selection).values()))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
