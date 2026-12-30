"""tools/verify.py: how a run names its tree, which tree a verdict counts for, where the policy comes from and which
checks a diff triggers."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

pytestmark = pytest.mark.linux_only("tools/verify.py locks with fcntl and runs on the Linux machine that drives Wine")
if sys.platform == "linux":
    import verify

REPO = Path(__file__).resolve().parents[1]


from synthetic import git_repo, git_run


def _git(repo: Path, *arguments: str) -> str:
    return git_run(repo, *arguments).stdout


def _repository(root: Path, files: dict[str, str]) -> Path:
    return git_repo(root, files, gitignore="work/\nignored/\n")


def test_the_tree_name_holds_untracked_files_and_not_ignored_ones(tmp_path):
    """Bug: the name is the index's tree (a new, untracked test file leaves it unchanged, so the verdict of the tree
    without it is reused), or it holds ignored files (every build in work/ renames the tree), or naming the tree
    stages the files in the checkout's own index."""
    repo = _repository(tmp_path / "repo", {"a.py": "a"})
    clean = verify.tree_id(repo)
    (repo / "ignored").mkdir()
    (repo / "ignored/build.bin").write_text("built", encoding="utf-8")
    ignored = verify.tree_id(repo)
    (repo / "new_test.py").write_text("new", encoding="utf-8")
    untracked = verify.tree_id(repo)
    assert (clean == _git(repo, "rev-parse", "HEAD^{tree}").strip(), ignored == clean, untracked != clean) == (
        True, True, True)
    assert _git(repo, "status", "--porcelain") == "?? new_test.py\n"


def test_a_run_a_signal_stopped_is_no_verdict(tmp_path):
    """Bug: pytest killed mid-run (a stopped replay or verify) returns a negative code, which reads as a failed run, so
    the tree is recorded red for no fault of its own and every later call reuses that verdict."""
    killed = ["sh", "-c", "kill -TERM $$", "sh"]
    with pytest.raises(SystemExit, match="stopped by signal 15; nothing is recorded"):
        verify.pytest(tmp_path, tmp_path / "out", [], dict(os.environ), killed)


def test_the_tools_of_an_export_use_the_main_checkouts_work_folder(tmp_path):
    """Bug: a run on an export (no .git) takes the export's own empty work/ for the machine's, so a check that reads
    what the machine keeps there (the ASR transcripts, the caches) fails on every export and passes in a checkout."""
    folders = {"export": tmp_path / "main/work/verify/trees/TREE.1", "elsewhere": tmp_path / "copy"}
    found = {}
    for name, folder in folders.items():
        (folder / "tools").mkdir(parents=True)
        shutil.copy2(REPO / "tools/checkout.py", folder / "tools/checkout.py")
        found[name] = subprocess.run([sys.executable, "-c", "import checkout; print(checkout.work())"],
                                     cwd=folder / "tools", capture_output=True, encoding="utf-8").stdout.strip()
    assert found == {"export": str(tmp_path / "main/work"), "elsewhere": str(tmp_path / "copy/work")}


def test_only_exported_voice_checks_get_the_matching_release_encoder(tmp_path):
    import json

    repo = _repository(tmp_path / "repo", {"tracked": "x"})
    program = repo / "work/release-assets/encoder"
    program.parent.mkdir(parents=True)
    program.write_bytes(b"fast")
    pin = {"file": program.name, "size": 4, "sha256": hashlib.sha256(program.read_bytes()).hexdigest()}
    folder = tmp_path / "export"
    for tree in (repo, folder):
        (tree / "packaging").mkdir(parents=True)
        (tree / "packaging/pins.json").write_text(json.dumps({"ffmpeg": {"linux": pin}}), encoding="utf-8")
    verify.prepare_reference(repo, repo, ["voices"])
    assert not (repo / "ffmpeg").exists()
    target = folder / "ffmpeg/bin/ffmpeg"
    verify.prepare_reference(repo, folder, ["art"])
    assert not target.exists()
    program.write_bytes(b"oops")
    verify.prepare_reference(repo, folder, ["voices"])
    assert not target.exists()
    program.write_bytes(b"fast")
    env = verify.prepare_reference(repo, folder, ["voices"])
    program.write_bytes(b"next")
    assert target.read_bytes() == b"fast" and os.access(target, os.X_OK)
    assert env["PATH"] == os.environ["PATH"]


def test_two_runs_that_need_the_same_step_key_at_once_build_it_once(tmp_path):
    """Bug: two reference runs at once (builds share the machine) build one step key into the same KEY.partial, so the
    second deletes the first's half-made build, or one of them fails to rename it into place."""
    import threading

    folder = tmp_path / "tree"
    (folder / "tests").mkdir(parents=True)
    log = tmp_path / "builds.log"
    (folder / "reference.py").write_text(
        f"import sys, time\nfrom pathlib import Path\nopen({str(log)!r}, 'a').write('built\\n')\ntime.sleep(0.5)\n"
        "p = Path(sys.argv[2])\n(p / 'out').mkdir()\n(p / 'out/file').write_bytes(b'good')\n"
        "(p / 'trace.jsonl').write_bytes(b'{}')\n(p / 'unread.json').write_bytes(b'{\"stock\":[]}')\n", encoding="utf-8")
    found, errors = [], []

    def run():
        try:
            found.append(verify.build([sys.executable], folder, "text", "KEY", "TREE", dict(os.environ), tmp_path / "b"))
        except BaseException as error:
            errors.append(error)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert (errors, sorted(how.split(" in ")[0] for _, how in found), log.read_text(encoding="utf-8").split()) == \
        ([], ["built", "reused"], ["built"])
    made = tmp_path / "b/text/KEY"
    assert (made / "out").is_dir()
    os.utime(made, (1, 1))
    run()
    assert made.stat().st_mtime > 1 and log.read_text(encoding="utf-8").split() == ["built"]
    (made / "out/file").write_bytes(b"oops")
    run()
    assert not errors and (made / "out/file").read_bytes() == b"good"
    assert log.read_text(encoding="utf-8").split() == ["built", "built"]


def test_each_side_builds_against_a_lettering_bundle_rendered_for_its_own_recipe(tmp_path):
    """Bug: both sides of a change to data/art/lettering.json get the machine's bundle, so the side it was not rendered
    for fails its art build (the merge base's "bundle recipe SHA-256 mismatch"), or a matching bundle is rendered
    again on every run."""
    import json
    import zipfile

    repo = _repository(tmp_path / "repo", {"data/art/lettering.json": "old recipe"})
    machine = tmp_path / "lettering.zip"
    with zipfile.ZipFile(machine, "w") as archive:
        archive.writestr("index.json", json.dumps({"recipe_sha256": hashlib.sha256(b"old recipe").hexdigest()}))
    renders = tmp_path / "renders.log"
    render = [sys.executable, "-c", f"import sys; open({str(renders)!r}, 'a').write(sys.argv[4] + '\\n'); "
              "open(sys.argv[4], 'w').write('bundle')"]
    env = {"WOZMOD_LETTERING": str(machine), "WOZMOD_DONORS": str(tmp_path)}
    assert verify.side_lettering(repo, repo, render, env) is None
    changed = tmp_path / "changed"
    (changed / "data/art").mkdir(parents=True)
    (changed / "data/art/lettering.json").write_text("new recipe", encoding="utf-8")
    first = verify.side_lettering(repo, changed, render, env)
    assert first == str(verify.work(repo) / f"verify/builds/lettering/{hashlib.sha256(b'new recipe').hexdigest()}.zip")
    assert (verify.side_lettering(repo, changed, render, env), Path(first).read_text(encoding="utf-8")) == \
        (first, "bundle")
    assert len(renders.read_text(encoding="utf-8").split()) == 1


@pytest.mark.parametrize(("path", "steps"), [
    ("README.md", []), ("tools/verify.py", []), ("runtime/sub/file.c", []),
    ("data/text/rows.json", ["text"]), ("data/art/lettering.json", ["art"]),
    ("src/wozmod/voices/lips.py", ["voices"]), ("native/src/pixels.rs", ["art"]),
    ("src/wozmod/install/steps.py", ["art", "text", "voices"]),
])
def test_landing_builds_only_outputs_consumed_by_selected_checks(path, steps, monkeypatch):
    monkeypatch.delenv("WOZMOD_WINDOWS", raising=False)
    policy = tomllib.loads((REPO / verify.POLICY).read_text(encoding="utf-8"))
    plan = verify.select(policy, [path], set())
    assert all(row["from"] for row in policy["row"])
    assert plan["steps"] == steps and not plan["unknown"] and not plan["windows"]
    assert ("tests/test_stock_pieces.py::test_the_steps_read_exactly_the_committed_pieces" in plan["slow"]) == (len(steps) == 3)
    assert ("tests/test_voices_lips_learned.py" in plan["slow"]) == path.endswith("lips.py")
    assert not any("time_budget" in node for node in plan["slow"])
    if path == "README.md":
        assert plan["fast"] == [verify.HYGIENE]


def test_a_rename_checks_both_areas_with_the_original_policy(tmp_path):
    policy = 'version = 2\nfast = []\n[[row]]\nname = "old"\npaths = ["data/old/*"]\nrun = ["a"]\n'
    repo = _repository(tmp_path / "repo", {verify.POLICY: policy, "data/old/a": "a"})
    (repo / "data/old/a").rename(repo / "data/new")
    (repo / verify.POLICY).write_text("version = 2\nfast = []", encoding="utf-8")
    plan = verify.plan(repo, "main", verify.tree_id(repo))
    assert plan["slow"] == ["a"] and plan["unknown"] == ["data/new"]


def test_reference_keys_match_install_and_text_needs_no_lettering(tmp_path, monkeypatch):
    import reference
    from wozmod.install import step_keys

    bundle = tmp_path / "lettering.zip"
    bundle.write_bytes(b"synthetic lettering")
    monkeypatch.setenv("WOZMOD_LETTERING", str(bundle))
    expected = {step: record["key"] for step, record in step_keys.keys(toolchain=step_keys.live_toolchain()).items()}
    assert reference.keys(verify.STEPS) == expected
    monkeypatch.setattr(reference.resources, "ffmpeg", lambda: pytest.fail("unrelated ffmpeg probe"))
    assert reference.keys(["art"]) == {"art": expected["art"]}
    bundle.unlink()
    assert reference.keys(["text"]) == {"text": expected["text"]}


def test_release_isolates_measurements_and_does_not_start_windows_by_default(tmp_path, monkeypatch):
    import machine_lock

    repo = _repository(tmp_path / "repo", {"tests/test_suite.py": "def test_suite(): pass"})
    monkeypatch.delenv("WOZMOD_WINDOWS", raising=False)
    monkeypatch.setenv("WOZMOD_RELEASE", "packages")
    monkeypatch.setenv("WOZMOD_REFERENCE_ART", "stale")
    monkeypatch.delenv(machine_lock.HELD, raising=False)
    monkeypatch.setattr(machine_lock, "work", lambda: repo / "work")
    monkeypatch.setattr(verify, "venv", lambda *args, **kwargs: [sys.executable])
    monkeypatch.setattr(verify, "references", lambda *args: {"WOZMOD_REFERENCE_ART": "fresh"})
    seen = []

    def check(folder, out, args, env, python):
        assert folder != repo and (folder / "tests/test_suite.py").exists()
        assert env["WOZMOD_RELEASE_HEAD"] == _git(repo, "rev-parse", "HEAD").strip()
        assert env["WOZMOD_RELEASE"] == str(Path("packages").resolve()) and env["WOZMOD_STRICT_SELECTION"] == "1"
        seen.append((env[machine_lock.HELD], env.get("WOZMOD_REFERENCE_ART"), env.get("WOZMOD_FRESH_ASSETS"), args))
        return {"summary": "ok", "verdict": "pass"}

    monkeypatch.setattr(verify, "pytest", check)
    assert verify.release(repo, verify.tree_id(repo)) == 0
    suite, measured = seen
    assert suite[:2] == ("build", "fresh") and suite[2] and suite[2] == measured[2]
    assert all(f"--omit-case={path}" in suite[3] for path in verify.ALONE)
    assert measured[:2] == ("measure", None) and measured[3] == ["-n0", *verify.ALONE]


def test_references_builds_multiple_steps_concurrently(tmp_path, monkeypatch):
    """Bug: verify.references builds text, voices and art sequentially, adding their wall times together instead of
    overlapping them as the installer does."""
    import threading

    barrier = threading.Barrier(3, timeout=5)
    monkeypatch.setattr(verify, "prepare_reference", lambda repo, folder, names: {})
    monkeypatch.setattr(verify, "side_lettering", lambda repo, folder, python, env: None)
    monkeypatch.setattr(verify, "step_keys", lambda python, folder, env, names: {name: f"k-{name}" for name in names})

    def concurrent_build(python, folder, name, key, tree, env, builds):
        barrier.wait()
        return tmp_path / name, "built in 0 s"

    monkeypatch.setattr(verify, "build", concurrent_build)
    result = verify.references(tmp_path, tmp_path, "tree", [sys.executable], ("text", "voices", "art"))
    assert result == {f"WOZMOD_REFERENCE_{name.upper()}": str(tmp_path / name) for name in ("text", "voices", "art")}


@pytest.mark.parametrize(("path", "required"), [
    ("tools/frame_tie_oracle.py", "tests"),
    ("tests/test_voices_events.py", "ref voices"),
    ("tests/test_voices_lips_learned.py", "SEPARATOR"),
    ("runtime/display_fit.h", "tests/test_runtime_edits.py::test_the_icon_nudge_makes_both_upgrade_skills_panels_as_version_101_draws_them"),
])
def test_changing_a_consumer_or_tool_keeps_its_checks_active(path, required):
    policy = tomllib.loads((REPO / verify.POLICY).read_text(encoding="utf-8"))
    plan = verify.select(policy, [path], {path})
    assert required in plan["fast"] + plan["slow"] + plan["inputs"] + ["ref " + s for s in plan["steps"]]


def test_a_partial_or_duplicated_case_report_cannot_pass(tmp_path):
    junit = tmp_path / "junit.xml"
    one = '<testcase classname="test_file" name="test_one"/>'
    two = '<testcase classname="test_file" name="test_two"/>'
    (tmp_path / "cases.json").write_text('["test_file::test_one", "test_file::test_two"]', encoding="utf-8")
    skipped = two.replace("/>", "><skipped/></testcase>")
    for rows, verdict in [(one + two, "pass"), (one, "blocked"), (one * 2, "blocked"),
                          (one + two * 2, "blocked"), (one + skipped, "blocked")]:
        junit.write_text(f"<testsuite>{rows}</testsuite>", encoding="utf-8")
        assert verify.outcome(junit, 0)["verdict"] == verdict


def test_changing_a_required_input_invalidates_the_receipt(tmp_path, monkeypatch):
    repo = _repository(tmp_path / "repo", {"tracked": "content"})
    source = tmp_path / "fixture"
    source.write_bytes(b"one")
    monkeypatch.setenv("WOZMOD_FIXTURE", str(source))
    plan = {"inputs": ["FIXTURE"]}
    first = verify.receipt(repo, "main", "HEAD", plan)
    other = tmp_path / "replacement"
    other.write_bytes(b"two")
    other.replace(source)
    assert first != verify.receipt(repo, "main", "HEAD", plan)


def test_removed_or_repeated_parameters_cannot_be_covered_by_another_case(tmp_path):
    fast, slow = tmp_path / "fast", tmp_path / "slow"
    fast.mkdir()
    slow.mkdir()
    selection = {"fast": ["tests"], "slow": ["tests/test_a.py::test_value[2]"], "windows": False}
    (fast / "nodes.json").write_text('["tests/test_a.py::test_value[1]"]', encoding="utf-8")
    required = {"tests/test_a.py::test_value[1]", "tests/test_a.py::test_value[2]"}
    for rows in ('[]', '["tests/test_a.py::test_value[1]"]'):
        (slow / "nodes.json").write_text(rows, encoding="utf-8")
        with pytest.raises(SystemExit):
            verify.complete(tmp_path, selection, required)
    (slow / "nodes.json").write_text('["tests/test_a.py::test_value[2]"]', encoding="utf-8")
    verify.complete(tmp_path, selection, required)


def test_explicitly_retired_cases_must_match_the_actual_removals(tmp_path):
    """Bug: --allow-removed lets a stale or unknown nodeid pass silently, or lets an unlisted missing case slip by."""
    fast = tmp_path / "fast"
    fast.mkdir()
    selection = {"fast": ["tests"], "slow": [], "windows": False}
    (fast / "nodes.json").write_text('["tests/test_a.py::test_keep"]', encoding="utf-8")
    required = {"tests/test_a.py::test_keep", "tests/test_a.py::test_retired"}
    verify.complete(tmp_path, selection, required, allow_removed=["tests/test_a.py::test_retired"])
    with pytest.raises(SystemExit, match="retired cases not in baseline"):
        verify.complete(tmp_path, selection, required,
                        allow_removed=["tests/test_a.py::test_retired", "tests/test_a.py::test_unknown"])
    with pytest.raises(SystemExit, match="retired cases still present"):
        verify.complete(tmp_path, selection, required,
                        allow_removed=["tests/test_a.py::test_retired", "tests/test_a.py::test_keep"])
    with pytest.raises(SystemExit, match="required cases missing"):
        verify.complete(tmp_path, selection, required, allow_removed=[])
