#!/usr/bin/env python3
"""Preview the landing plan with --plan. Run it on a snapshot or verify --commit HEAD for main.
Use watch [tests/FILE.py] for local feedback on save. Use ref STEP for explicit builds and release for the full suite. WOZMOD_WINDOWS=1 adds Windows.
"""
from __future__ import annotations

import argparse
import collections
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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

if os.name == "posix":
    import fcntl

MAIN = "main"
STEPS = ("text", "voices", "art")
SWITCHES = ("ART_COMPOSE", "ART_WORDS", "ASR", "AUDIO", "CONTEXTS", "EVENT_TIMING", "FONT_GEOMETRY", "FRAME_TIE",
            "INSTALL_E2E", "LIPS", "MOVIE_CAPTIONS", "RELEASE_PINS", "RUNTIME_COMPILE", "SHOUT_BANKS", "STOCK_PIECES",
            "TEXT_ROOM")
WINDOWS = "WOZMOD_WINDOWS"
ALONE = ("tests/test_install_e2e.py",
         "tests/test_runtime_soldiers.py::test_walkers_finish_each_batch_once_with_the_game_rounding_mode",
         "tests/test_frame_tie_play.py::test_a_played_battle_lands_hits_and_keeps_its_clock_at_both_rates")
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
            shutil.copyfile(index, copy)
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


def outcome(junit: Path, code: int, *, strict: bool = True) -> dict:
    """Summarise pytest and retain the failing test names for replay."""
    found = {"verdict": "blocked", "failed": [], "passed": []}
    if not junit.is_file():
        found["summary"] = f"pytest wrote no results (exit {code})"
        return found
    counts = dict.fromkeys(("passed", "failed", "errors", "skipped"), 0)
    named = {"failed": [], "errors": []}
    seen = collections.Counter()
    try:
        expected = collections.Counter(json.loads(junit.with_name("cases.json").read_bytes()))
        report = ET.parse(junit)
    except (OSError, ValueError, ET.ParseError) as error:
        return found | {"summary": f"missing or invalid case report (exit {code}): {error}"}
    for case in report.iter("testcase"):
        seen[f"{case.get('classname')}::{case.get('name')}"] += 1
        test, at, group = case.get("name").rpartition("@")
        # xdist's loadgroup appends @group to a test's name:
        # https://github.com/pytest-dev/pytest-xdist/blob/v3.8.0/src/xdist/remote.py
        name = f"{case.get('classname')}::{test if at and ']' not in group else case.get('name')}"
        kind = next((child.tag for child in case if child.tag in ("failure", "error", "skipped")), "passed")
        kind = {"failure": "failed", "error": "errors"}.get(kind, kind)
        if strict and kind == "skipped" and case.find("./properties/property[@name='other_platform']") is None:
            kind = "errors"
        counts[kind] += 1
        if kind in named:
            named[kind].append(name)
        if kind in ("failed", "passed"):
            found[kind].append(name)
    if code == 0 and counts["passed"] and not counts["errors"] and not counts["failed"]:
        found["verdict"] = "pass"
    elif code == 1 and counts["failed"] and not counts["errors"]:
        found["verdict"] = "fail"
    found["summary"] = ", ".join(f"{n} {kind}{ids(named.get(kind))}" for kind, n in counts.items() if n) + \
        f" (exit {code})"
    if not expected or seen != expected or max(seen.values(), default=0) > 1:
        found.update(verdict="blocked", failed=[], passed=[])
        found["summary"] += f", incomplete selection, missing {list(expected - seen)[:3]}, unexpected {list(seen - expected)[:3]}"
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
    cases = out / "cases.json"
    cases.unlink(missing_ok=True)
    started = time.monotonic()
    plugin = "_wozmod_cases" if (cwd.parent / "_wozmod_cases.py").exists() else "verify_cases"
    with (out / "pytest.log").open("w", encoding="utf-8") as log:
        code = subprocess.run([*python, "-m", "pytest", *PYTEST, "-p", plugin, f"--record-cases={cases}",
                               f"--junitxml={junit}", *arguments], cwd=cwd, env=env,
                              stdout=log, stderr=subprocess.STDOUT).returncode
    stopped(code, "pytest")
    found = outcome(junit, code, strict=env.get("WOZMOD_STRICT_SELECTION") == "1")
    found["summary"] += f" in {time.monotonic() - started:.0f} s, log {out / 'pytest.log'}"
    return found


def harness_inputs(repo: Path) -> dict:
    config = work(repo) / "harness.toml"
    table = tomllib.loads(config.read_text(encoding="utf-8")).get("tests", {}) if config.is_file() else {}
    values = {name: str(value) for name, value in table.items()}
    for name in set(table) | {f"WOZMOD_{name}" for name in ("GAME", "DONORS", "LETTERING", "SPEECH", "SEPARATOR")}:
        if name in os.environ:
            values[name] = os.environ[name]
    return values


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
    listing += sys.implementation.cache_tag + sys.platform + os.uname().machine
    listing += repr([os.getenv(name) for name in ("UV_PYTHON", "CC", "CFLAGS", "RUSTFLAGS", "RUSTUP_TOOLCHAIN")])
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
    Cleanup prepares the same export for key lookup.
    """
    pins = folder / "packaging/pins.json"
    if "voices" in names and folder != repo and pins.is_file() and not (folder / "ffmpeg").exists():
        pinned = json.loads(pins.read_bytes())
        pin = pinned["ffmpeg"]["linux"]
        program = work(repo) / "release-assets" / Path(pin["file"]).name
        if program.is_file() and program.stat().st_size == pin["size"]:
            data = program.read_bytes()
            if hashlib.sha256(data).hexdigest() == pin["sha256"]:
                target = folder / "ffmpeg/bin/ffmpeg"
                target.parent.mkdir(parents=True)
                target.write_bytes(data)
                target.chmod(0o755)
        if vpin := pinned.get("voice_encoder", {}).get("linux"):
            library = work(repo) / "release-assets" / Path(vpin["file"]).name
            if library.is_file() and library.stat().st_size == vpin["size"]:
                vdata = library.read_bytes()
                if hashlib.sha256(vdata).hexdigest() == vpin["sha256"]:
                    vtarget = folder / "ffmpeg/bin/libwozmod_voice.so"
                    vtarget.parent.mkdir(parents=True, exist_ok=True)
                    vtarget.write_bytes(vdata)
                    vtarget.chmod(0o755)
    inputs = harness_inputs(repo) | {"WOZMOD_HARNESS_CONFIG": str(work(repo) / "harness.toml")}
    env = {name: value for name, value in os.environ.items() if not name.startswith("WOZMOD_")} | inputs
    if Path("/tmp").is_dir():
        env["TMPDIR"] = "/tmp"
    return env | export_env(repo, folder) | exported_path(folder)


LETTERING_RECIPE = "data/art/lettering.json"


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
        fcntl.flock(lock, fcntl.LOCK_EX)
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


def inventory(folder: Path) -> dict[str, str]:
    """A readable trace, the stock read gate and the exact files that readers consume."""
    if not (folder / "trace.jsonl").stat().st_size or json.loads((folder / "unread.json").read_bytes())["stock"] != []:
        raise ValueError("incomplete read gate")
    hashes = {}
    for path in (folder / "out").rglob("*"):
        if path.is_symlink():
            raise ValueError(f"linked output {path}")
        if path.is_file():
            with path.open("rb") as source:
                hashes[str(path.relative_to(folder))] = hashlib.file_digest(source, "sha256").hexdigest()
    if not hashes:
        raise ValueError("empty build")
    return hashes


def _build(python: list[str], folder: Path, step: str, key: str, tree: str, env: dict, made: Path) -> tuple[Path, str]:
    if made.exists():
        try:
            record = json.loads((made / "build.json").read_bytes())
            if record["step"] == step and record["key"] == key and record["gate"] is True and record["files"] == inventory(made):
                os.utime(made)
                return made, "reused"
        except (KeyError, ValueError, OSError, TypeError):
            pass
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
    try:
        files = inventory(partial)
    except (KeyError, ValueError, OSError, TypeError) as error:
        partial.rename(failed)
        raise SystemExit(f"verify: invalid {step} build in {failed}: {error}") from error
    record = dict(step=step, key=key, tree=tree, seconds=seconds, gate=True, files=files)
    (partial / "build.json").write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    if made.exists():
        made.rename(failed)
    partial.rename(made)
    return made, f"built in {seconds} s"


POLICY = "tools/verify_checks.toml"
HYGIENE = "tests/test_repository_hygiene.py"


def worker_capacity() -> int:
    """Share CPUs with other checkouts. Budget two GiB per pytest process for private fixtures."""
    if override := os.getenv("WOZMOD_TEST_WORKERS"):
        if not override.isdecimal() or int(override) < 1:
            raise SystemExit("WOZMOD_TEST_WORKERS must be a positive integer")
        return int(override)
    capacity = max(1, (os.process_cpu_count() or 1) // 2)
    if sys.platform == "linux":
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemAvailable:"):
                return min(capacity, max(1, int(line.split()[1]) // (2 * 1024 ** 2)))
    return capacity


def select(policy, paths, files, requested=(), dependencies=None):
    """Incident coverage plus actual build inputs. A changed reader also requests the output it consumes."""
    fast, slow, steps, reasons = {HYGIENE}, set(), set(requested), {}
    inputs, unknown = set(), []
    product = ("src/", "runtime/", "native/", "data/", "packaging/")
    product_changed = any(path.startswith(product) for path in paths)
    broad = False
    for path in paths:
        test = path.startswith("tests/test_") and path.endswith(".py") and path in files
        if test:
            fast.add(path)
        elif path.startswith((*product, "tools/", "tests/")) or path in ("uv.lock", "pyproject.toml"):
            broad = True
        matched = False
        for row in policy.get("row", []):
            if any(fnmatch.fnmatchcase(path, pattern) for pattern in row["paths"]) or (
                    product_changed and path.startswith("tests/") and any(path == n.split("::")[0] for n in row["run"])):
                matched = True
                targets = row["run"]
            elif test:
                targets = [n for n in row["run"] if n.split("::")[0] == path]
                if not targets:
                    continue
                if any(n.startswith("ref ") for n in row["run"]) and path in policy.get("all_steps", []):
                    steps.update(STEPS)
            else:
                continue
            reasons.setdefault(row["name"], []).append(path)
            inputs.update(row.get("inputs", []))
            for node in targets:
                if node.startswith("ref "):
                    steps.add(node[4:])
                else:
                    slow.add(node)
        if path.startswith(product) or path == "uv.lock":
            if not matched and not any(fnmatch.fnmatchcase(path, pattern) for pattern in policy["fast"]):
                unknown.append(path)
        for step in (dependencies or {}).get(path, ()):
            steps.add(step)
            reasons.setdefault(f"{step} build input", []).append(path)
    for step, readers in policy.get("readers", {}).items():
        for node in readers:
            file = node.split("::")[0]
            if file in paths or file in slow or node in slow:
                steps.add(step)
    for step in steps:
        inputs.update(policy["inputs"][step])
        slow.update(policy["readers"][step])
    slow = {n for n in slow if "::" not in n or n.split("::")[0] not in slow}
    targets = ["tests"] if broad else sorted(fast - slow)
    return dict(inputs=sorted(inputs), fast=[] if requested else targets, slow=sorted(slow), steps=sorted(steps),
                reasons=reasons, unknown=unknown, windows=not requested and os.environ.get(WINDOWS) == "1")


DEPENDENCIES = """
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path('trusted/src').resolve()))
from wozmod.install import manifest, step_keys
root = Path('inputs')
edges = {}
code = manifest._Code(root)
for step in manifest.steps.STEPS:
    spec = manifest._source_parts(code, step)
    paths = set(spec["bundled"])
    for module in spec["modules"]:
        path = manifest.source_file(root, module)
        if path:
            paths.add(path.relative_to(root).as_posix())
    paths.update(p.relative_to(root).as_posix() for p in (root / 'native').rglob('*') if p.is_file()
                 and step_keys.ONLY_STEP_USING_NATIVE_FILE.get(p.relative_to(root / 'native').as_posix(), step) == step)
    for path in sorted(paths):
        edges.setdefault(path, []).append(step)
print(json.dumps(edges, sort_keys=True))
"""


def dependencies(repo, base, tree):
    """Cache the derived edges by the exact installer source and the immutable input tree."""
    trusted = git(repo, "rev-parse", f"{base}:src")
    listing = git(repo, "ls-tree", tree, "--", "src", "data", "runtime", "native")
    key = hashlib.sha256((DEPENDENCIES + trusted + listing).encode()).hexdigest()
    cache = work(repo) / "verify/dependencies"
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / f"{key}.json"
    if not path.is_file():
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            folder = Path(tmp)
            export(repo, base, folder / "trusted")
            export(repo, tree, folder / "inputs")
            result = subprocess.check_output([sys.executable, "-I", "-c", DEPENDENCIES], cwd=folder)
            (folder / "graph").write_bytes(result)
            (folder / "graph").replace(path)
    return json.loads(path.read_bytes())


def plan(repo, base, tree, requested=()):
    policy = tomllib.loads(git(repo, "show", f"{base}:{POLICY}"))
    if policy.get("version") != 2:
        raise SystemExit("verify: unsupported policy on main")
    changed = "" if requested else git(repo, "diff", "--name-only", "--no-renames", "-z", base, tree)
    paths = changed.split("\0")[:-1]
    files = set(git(repo, "ls-tree", "-rz", "--name-only", tree).split("\0"))
    edges = {}
    if any(p.startswith(("src/", "data/", "runtime/", "native/")) for p in paths) and git(
            repo, "ls-tree", base, "--", "src/wozmod/install/manifest.py"):
        for version in (base, tree):
            for path, steps in dependencies(repo, base, version).items():
                edges.setdefault(path, set()).update(steps)
    selected = select(policy, paths, files, requested, edges)
    if POLICY in paths:
        proposed = tomllib.loads(git(repo, "show", f"{tree}:{POLICY}"))
        future = select(proposed, paths, files, requested, edges)
        for field in ("fast", "slow", "inputs", "steps"):
            selected[field] = sorted(set(selected[field]) | set(future[field]))
        for reason, matches in future["reasons"].items():
            selected["reasons"][reason] = sorted(set(selected["reasons"].get(reason, [])) | set(matches))
        if "tests" in selected["fast"]:
            selected["fast"] = ["tests"]
        selected["slow"] = [n for n in selected["slow"] if "::" not in n or n.split("::")[0] not in selected["slow"]]
    return selected


def environment(repo, strict=False):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WOZMOD_REFERENCE_", "PYTEST_"))
           and k not in ("WOZMOD_REQUIRE_INPUTS", "WOZMOD_STRICT_SELECTION", "WOZMOD_RELEASE",
                         "WOZMOD_FRESH_ASSETS", "PYTHONPATH")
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
    builds = work(repo) / "verify/builds"
    run_one = lambda name: build(python, folder, name, keys[name], tree, env, builds)
    if len(names) > 1:
        with ThreadPoolExecutor(max_workers=len(names)) as pool:
            built = list(pool.map(run_one, names))
    else:
        built = [run_one(names[0])]
    result = {}
    for name, (made, how) in zip(names, built, strict=True):
        print(name, how, made, flush=True)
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
    return outcome(out / "junit.xml", code, strict=False)


def temporary_tree(repo):
    trees = work(repo) / "verify/trees"
    trees.mkdir(exist_ok=True)
    return tempfile.TemporaryDirectory(dir=trees)


def run_dir(repo, tree):
    runs = work(repo) / "verify/runs" / tree
    runs.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(dir=runs))


def baseline(repo, base, temp):
    """Collect main once, outside the hook. A deleted test or parameter cannot disappear from a required run."""
    key = venv_folder(repo, base).name
    cache = work(repo) / "verify/inventory" / f"{base}-{key}.json"
    if not cache.is_file():
        folder = export(repo, base, temp / "base")
        python = venv(repo, base, folder, native=True)
        env = environment(repo) | export_env(repo, folder) | exported_path(folder)
        env["WOZMOD_TRACKED_TREE"] = git(repo, "rev-parse", f"{base}^{{tree}}")
        nodes = temp / "nodes.json"
        with (temp / "collection.log").open("w", encoding="utf-8") as log:
            code = subprocess.run([*python, "-m", "pytest", *PYTEST, "-p", "_wozmod_cases",
                                   f"--record-cases={temp / 'cases.json'}", "--collect-only", "tests"],
                                  cwd=folder, env=env | {"PYTHONPATH": str(temp) + os.pathsep + env["PYTHONPATH"]},
                                  stdout=log, stderr=subprocess.STDOUT).returncode
        if code or not nodes.exists():
            raise SystemExit("verify: main collection failed\n" + (temp / "collection.log").read_text(encoding="utf-8")[-1200:])
        cache.parent.mkdir(parents=True, exist_ok=True)
        nodes.replace(cache)
    return set(json.loads(cache.read_bytes()))


def complete(out, selection, expected, allow_removed=()):
    targets = set(selection["fast"] + selection["slow"])
    required = {node for node in expected if "tests" in targets or node.split("::")[0] in targets
                or node in targets or node.partition("[")[0] in targets}
    seen = set()
    for phase in ("fast", "slow"):
        if selection[phase]:
            nodes = json.loads((out / phase / "nodes.json").read_bytes())
            if seen.intersection(nodes) or len(set(nodes)) != len(nodes):
                raise SystemExit(f"verify: duplicate cases in {phase}")
            seen.update(nodes)
    allowed = set(allow_removed)
    if unknown := sorted(allowed - required):
        raise SystemExit(f"verify: retired cases not in baseline: {unknown[:10]}")
    if present := sorted(allowed & seen):
        raise SystemExit(f"verify: retired cases still present in candidate: {present[:10]}")
    if missing := sorted(required - seen - allowed):
        raise SystemExit(f"verify: required cases missing from candidate: {missing[:10]}")
    if selection["windows"]:
        windows_nodes = set(json.loads((out / "windows/nodes.json").read_bytes()))
        if not seen <= windows_nodes or ("tests" in targets and seen != windows_nodes):
            raise SystemExit("verify: Windows and Linux collected different cases")


def execute(repo, tree, selection, *, replay=False, base=None, allow_removed=()):
    if selection["unknown"]:
        raise SystemExit(f"verify: classify these paths first: {selection['unknown']}")
    if missing := [name for name, (_, stamp) in input_identity(repo, selection).items() if stamp is None]:
        raise SystemExit(f"verify: missing required inputs {', '.join(missing)}, set them in [tests] of {work(repo) / 'harness.toml'}")
    out = run_dir(repo, tree)
    phases = [name for name in ("fast", "slow") if selection[name]]
    capacity = worker_capacity()
    overlap = len(phases) == 2 and capacity >= 3
    ordinary = capacity * 2 // 3 if overlap else capacity
    strict = capacity - ordinary if overlap else capacity

    def run(phase):
        folder = export(repo, tree, Path(temp) / phase)
        python = venv(repo, tree, folder, native=bool(selection["slow"]) or selection["fast"] != [HYGIENE])
        env = environment(repo, phase == "slow") | export_env(repo, folder) | exported_path(folder)
        env["WOZMOD_TRACKED_TREE"] = tree
        env["PYTHONPATH"] = temp + os.pathsep + env["PYTHONPATH"]
        args = list(selection[phase])
        if phase == "slow":
            env |= references(repo, folder, tree, python, selection["steps"])
            workers = min(strict, len(args))
        else:
            args.extend(f"--omit-case={node}" for node in selection["slow"])
            workers = ordinary if args[0] == "tests" or len(selection[phase]) >= 8 else 1
        if workers > 1:
            args.extend(["-n", str(workers), "--dist", "loadgroup"])
        result = pytest(folder, out / phase, args, env, python)
        print(phase, result["verdict"], result["summary"], flush=True)
        return result

    results = {}
    with machine_lock(repo).holding("test", f"verify {tree[:12]}"), temporary_tree(repo) as temp:
        trusted = base or git(repo, "rev-parse", MAIN)
        source = git(repo, "show", f"{trusted}:tools/verify_cases.py", check=False)
        if not source and base:
            raise SystemExit("verify: missing collector on main")
        (Path(temp) / "_wozmod_cases.py").write_text(source or (repo / "tools/verify_cases.py").read_text(encoding="utf-8"),
                                                    encoding="utf-8")
        expected = baseline(repo, trusted, Path(temp)) if selection["fast"] != [HYGIENE] or selection["slow"] else set()
        if overlap:
            with ThreadPoolExecutor(max_workers=2) as pool:
                results.update(zip(phases, pool.map(run, phases), strict=True))
        else:
            for phase in phases:
                results[phase] = run(phase)
                if results[phase]["verdict"] != "pass" and not replay:
                    break
        if selection["windows"] and (replay or all(r["verdict"] == "pass" for r in results.values())):
            folder = export(repo, tree, Path(temp) / "windows")
            results["windows"] = windows(repo, folder, out / "windows")
            print("windows", results["windows"]["summary"], flush=True)
        if results and all(r["verdict"] == "pass" for r in results.values()):
            complete(out, selection, expected, allow_removed)
    if not results:
        raise SystemExit("verify: no tests selected")
    return results


def performance_report(folder: Path, tree: str) -> list[str]:
    """Compare only measured targets. A failed launch or incomplete run cannot diagnose host capacity."""
    junit = folder / "junit.xml"
    if not junit.exists():
        return ["Measurement invalid, no test report"]
    context = [os.uname().nodename, os.uname().release, os.process_cpu_count(),
               os.getenv("WOZMOD_JOBS"), os.getenv("WOZMOD_FONT_PYTHON")]
    checks = {}
    for entry in ET.parse(junit).iterfind(".//testcase/properties/property[@name='performance']"):
        name, target, passed = json.loads(entry.attrib["value"])
        checks[name] = [target, passed]
    path = folder / "performance.json"
    path.write_text(json.dumps(dict(tree=tree, context=context, checks=checks), indent=2), encoding="utf-8")
    messages = [f"Measurements saved in {path}"]
    reference = {}
    if previous := os.getenv("WOZMOD_PERFORMANCE_REFERENCE"):
        baseline = json.loads(Path(previous).read_bytes())
        if baseline["context"] == context and baseline["tree"] != tree:
            reference = baseline["checks"]
        else:
            messages.append("Reference requires the same host and settings and a different tree")
    for name in ("install", "free-melee"):
        if name not in checks:
            status = "invalid measurement"
        else:
            target, passed = checks[name]
            if passed:
                status = "passed"
            elif name not in reference or reference[name][0] != target:
                status = "target missed, no comparable reference"
            elif reference[name][1]:
                status = "regression against reference"
            else:
                status = "host could not meet the target on the reference either"
        messages.append(f"{name}: {status}")
    return messages


def release(repo, tree):
    out = run_dir(repo, tree)
    lock = machine_lock(repo)
    if not os.environ.get("WOZMOD_RELEASE"):
        raise SystemExit("verify: set WOZMOD_RELEASE to the release zips")
    packages = os.pathsep.join(str(Path(path).resolve()) for path in os.environ["WOZMOD_RELEASE"].split(os.pathsep))
    head = git(repo, "rev-parse", "HEAD")
    with temporary_tree(repo) as tmp:
        fresh = Path(tmp) / "fresh-assets"
        fresh.mkdir()
        with lock.holding("build", "release suite"):
            folder = export(repo, tree, Path(tmp) / "release")
            python = venv(repo, tree, folder, native=True)
            env = environment(repo, True) | export_env(repo, folder) | exported_path(folder)
            env.update(WOZMOD_RELEASE=packages, WOZMOD_RELEASE_HEAD=head, WOZMOD_TRACKED_TREE=tree,
                       WOZMOD_FRESH_ASSETS=str(fresh))
            refs = references(repo, folder, tree, python, STEPS)
            parallel = ["-n", str(worker_capacity()), "--dist", "loadgroup"]
            result = pytest(folder, out / "suite", [*parallel, *(f"--omit-case={p}" for p in ALONE)], env | refs, python)
            print(result["summary"], flush=True)
            if result["verdict"] != "pass":
                return 1
            if os.environ.get(WINDOWS) == "1" and windows(repo, folder, out / "windows")["verdict"] != "pass":
                return 1
        with lock.holding("measure", "timed install, worker scheduling and battle"):
            env[lock.HELD] = lock.ALONE
            result = pytest(folder, out / "alone", ["-n0", *ALONE], env, python)
            print(result["summary"])
            if result["verdict"] != "blocked":
                for message in performance_report(out / "alone", tree):
                    print(message)
            return int(result["verdict"] != "pass")


def input_identity(repo, selection):
    """Local, read-only inputs. A replacement, deletion or changed override invalidates an earlier receipt."""
    configured = harness_inputs(repo)
    identity = {}
    for name in selection["inputs"]:
        key = "WOZMOD_" + name
        value = os.environ.get(key, configured.get(key))
        try:
            st = Path(value).stat() if value else None
        except OSError:
            st = None
        identity[key] = [value, [st.st_dev, st.st_ino, st.st_size, st.st_ctime_ns] if st else None]
    return identity


def receipt(repo, base, tree, selection):
    payload = json.dumps(dict(base=base, tree=tree, plan=selection, inputs=input_identity(repo, selection),
                              environment=venv_folder(repo, tree).name), sort_keys=True)
    return work(repo) / "verify/passed" / hashlib.sha256(payload.encode()).hexdigest(), payload


def verify_commit(repo, base, tree, selection, rerun, allow_removed=()):
    path, payload = receipt(repo, base, tree, selection)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not rerun and path.is_file() and path.read_text(encoding="utf-8") == payload:
            print("Already verified", tree)
            return 0
        path.unlink(missing_ok=True)
        if any(r["verdict"] != "pass" for r in execute(repo, tree, selection, base=base,
                                                       allow_removed=allow_removed).values()):
            return 1
        if git(repo, "rev-parse", MAIN) != base:
            raise SystemExit("verify: main moved, rebase and verify again")
        if receipt(repo, base, tree, selection)[1] != payload:
            raise SystemExit("verify: verification inputs changed during the run")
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
            continue
        if git(repo, "for-each-ref", "--count=1", "--contains", new, "--format=%(refname)", "refs/remotes/") or any(
                subprocess.run(["git", "merge-base", "--is-ancestor", new, tip], cwd=repo).returncode == 0
                for tip in pending):
            continue
        base = git(repo, "rev-parse", MAIN)
        if git(repo, "merge-base", base, new, check=False) != base:
            problems.append("rebase onto main before landing")
            continue
        path, payload = receipt(repo, base, tree, plan(repo, base, tree))
        if not path.is_file() or path.read_text(encoding="utf-8") != payload:
            problems.append(f"no current receipt, run tools/verify.py --commit {new}")
    return problems


def _run_mains_verifier(repo: Path, argv: list[str]) -> None:
    """Replace this process with main's verify.py when this file differs from it, so a candidate cannot relax the
    verifier that grants its own receipt."""
    base = git(repo, "rev-parse", MAIN)
    source = git(repo, "show", f"{base}:tools/verify.py")
    if source != Path(__file__).read_text(encoding="utf-8").strip():
        os.execv(sys.executable, [sys.executable, "-c", source, *argv])


def main(argv):
    repo = Path(git(Path.cwd(), "rev-parse", "--show-toplevel"))
    if argv[:1] == ["watch"]:
        os.chdir(repo)
        os.execvp("uv", ["uv", "run", "--extra", "native", "--locked", "python", "tools/watch.py", *argv[1:]])
    if "__file__" in globals() and (argv == ["_gate"] or any(a.split("=")[0] == "--commit" for a in argv)):
        _run_mains_verifier(repo, argv)
    if argv == ["_gate"]:
        problems = gate(repo, sys.stdin.read().splitlines())
        for problem in problems:
            print(problem, file=sys.stderr)
        return int(bool(problems))
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--commit", metavar="REV", help="verify this commit, which must sit on top of main, and record the "
                        "receipt main needs to move to it; without it, a run tests the working tree and cannot authorize a landing")
    parser.add_argument("--plan", action="store_true", help="print the checks and missing inputs, and run nothing")
    parser.add_argument("--rerun", action="store_true", help="with --commit: run again despite a current receipt")
    parser.add_argument("--allow-removed", action="append", default=[], metavar="NODEID",
                        help="name a baseline test nodeid intentionally removed in this candidate (repeatable)")
    parser.add_argument("mode", nargs="?", choices=["ref", "release"], help="ref: build the named steps and run the tests "
                        "that read them; release: the full suite, only at docs/building.md's release step")
    parser.add_argument("steps", nargs="*", help="with ref: text, voices or art (default: all three)")
    args = parser.parse_args(argv)
    if (args.mode and args.commit) or (args.rerun and not args.commit):
        parser.error("use --rerun with --commit, and ref or release separately")
    if args.allow_removed and args.mode:
        parser.error("use --allow-removed without ref or release")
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
        for name, (_, stamp) in input_identity(repo, selection).items():
            if stamp is None:
                print(f"Missing required input {name}")
        return int(bool(selection["unknown"]))
    if args.commit:
        return verify_commit(repo, base, tree, selection, args.rerun, args.allow_removed)
    return int(any(r["verdict"] != "pass" for r in execute(repo, tree, selection,
                                                           allow_removed=args.allow_removed).values()))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
