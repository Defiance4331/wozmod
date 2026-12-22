"""packaging/publish_release.py: a draft is published only when its own Windows zip has passed on real Windows."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

pytestmark = pytest.mark.linux_only("releases are published from the Linux machine that builds them")
REPO = Path(__file__).resolve().parents[1]
COMMIT, HASH, ZIP = "a" * 40, "b" * 64, "wozmod-1.2.3-windows.zip"


@pytest.fixture(scope="module")
def publish():
    spec = importlib.util.spec_from_file_location("publish_release", REPO / "packaging/publish_release.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _release(**changes) -> dict:
    return {"tag_name": "v1.2.3", "draft": True, "target_commitish": COMMIT,
            "assets": [{"name": "wozmod-1.2.3-linux.zip", "digest": "sha256:" + "c" * 64, "updated_at": "2026-01-02T00:00:09Z"},
                       {"name": ZIP, "digest": "sha256:" + HASH, "updated_at": "2026-01-02T00:00:00Z"}]} | changes


def _run(**changes) -> dict:
    return {"display_title": "Windows check of v1.2.3", "head_sha": COMMIT, "created_at": "2026-01-02T00:00:05Z",
            "status": "completed", "conclusion": "success", "html_url": "https://example.invalid/run"} | changes


def test_a_draft_is_published_only_with_both_passes_of_its_own_zip(publish):
    """Bug: a pass of another zip counts (one built before the last fix, another version's, or the Linux zip's), so a
    Windows zip that never ran on Windows is published."""
    def says(release=None, runs=None, passed=HASH) -> list[str]:
        found = publish.problems(release or _release(), [_run()] if runs is None else runs, lambda sha256: sha256 == passed)
        return ["machine" if "Windows machine" in line else "run" if "GitHub Windows run" in line else line for line in found]

    seen = {
        "both": says(),
        "another zip in the machine": says(passed="d" * 64),
        "no run": says(runs=[]),
        "a run before the upload": says(runs=[_run(created_at="2026-01-01T23:59:59Z")]),
        "another release's run": says(runs=[_run(display_title="Windows check of v1.2.4")]),
        "a push run": says(runs=[_run(display_title="Windows check")]),
        "another commit's run": says(runs=[_run(head_sha="e" * 40)]),
        "a later run that failed": says(runs=[_run(created_at="2026-01-02T00:00:07Z", conclusion="failure"), _run()]),
        "a run still going": says(runs=[_run(status="in_progress", conclusion=None)]),
        "neither": says(runs=[], passed=None),
    }
    assert seen == {"both": [], "another zip in the machine": ["machine"], "no run": ["run"], "a run before the upload": ["run"],
                    "another release's run": ["run"], "a push run": ["run"], "another commit's run": ["run"],
                    "a later run that failed": ["run"], "a run still going": ["run"], "neither": ["machine", "run"]}
    refused = [says(_release(target_commitish="main")), says(_release(draft=False)), says(_release(assets=[]))]
    assert [len(found) for found in refused] == [1, 1, 1]


def test_the_workflow_gives_its_run_the_title_the_check_looks_for(publish):
    """Bug: the run's title in the workflow is reworded, so no run is ever found and every release is refused."""
    workflow = (REPO / ".github/workflows" / publish.WORKFLOW).read_text(encoding="utf-8")
    assert f"format('{publish.run_title('{0}')}', inputs.tag)" in workflow
