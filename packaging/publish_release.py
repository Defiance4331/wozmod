#!/usr/bin/env python3
"""Publish a draft release, once its Windows zip has passed on real Windows in both places.

    uv run python packaging/publish_release.py <version> [--check]

The zip must have passed the GitHub Windows run (.github/workflows/windows.yml, started with the release's tag) and the
session in the local Windows 11 machine (tools/windows_vm.py). Both are tied to the zip in the draft: the machine's
receipt by its SHA-256, the run by the release's commit and by having started after the zip was uploaded. A zip built
again, or a draft moved to another commit, needs both again. When something is missing it names the command that is
still to be run and publishes nothing. --check only looks.

It needs gh, signed in to an account that may publish. GitHub's own Publish button checks none of this.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from windows_vm import receipt

WORKFLOW = "windows.yml"


def run_title(tag: str) -> str:
    """The title of the workflow's run for a release (run-name in windows.yml)."""
    return f"Windows check of {tag}"


def problems(release: dict, runs: list[dict], passed) -> list[str]:
    """Why this release (as GitHub's API gives it) may not be published; [] when it may. runs: the workflow's runs for
    its commit; passed(sha256): whether the local machine passed the zip with that hash."""
    tag, commit = release["tag_name"], release["target_commitish"]
    if not release["draft"]:
        return [f"{tag} is published already"]
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        return [f"the draft is for {commit}, which can move: gh release edit {tag} --target $(git rev-parse HEAD)"]
    name = f"wozmod-{tag.removeprefix('v')}-windows.zip"
    if not (package := next((a for a in release["assets"] if a["name"] == name), None)):
        return [f"the draft holds no {name}"]
    found = []
    if not passed((package["digest"] or "").removeprefix("sha256:")):
        found.append(f"{name} has not passed in the Windows machine: uv run python tools/windows_vm.py build/packaging/{name}")
    # GitHub gives timestamps in UTC, ISO 8601, so they compare as text:
    # https://docs.github.com/en/rest/using-the-rest-api/timezones-and-the-rest-api
    checks = [r for r in runs if r["display_title"] == run_title(tag) and r["head_sha"] == commit
              and r["created_at"] > package["updated_at"]]
    latest = max(checks, key=lambda r: r["created_at"], default=None)
    if latest is None:
        found.append(f"no GitHub Windows run has checked this zip: gh workflow run {WORKFLOW} -f tag={tag}")
    elif latest["conclusion"] != "success":
        found.append(f"the GitHub Windows run is {latest['conclusion'] or latest['status']}: {latest['html_url']}")
    return found


def api(path: str) -> object:
    done = subprocess.run(["gh", "api", f"repos/{{owner}}/{{repo}}/{path}"], capture_output=True, text=True,
                          encoding="utf-8")
    if done.returncode:
        raise SystemExit(f"publish_release: gh api {path}: {done.stderr.strip()}")
    return json.loads(done.stdout)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("version")
    parser.add_argument("--check", action="store_true", help="say what is missing, and publish nothing")
    options = parser.parse_args()
    tag = "v" + options.version.removeprefix("v")
    release = next((r for r in api("releases?per_page=100") if r["tag_name"] == tag), None)
    if release is None:
        raise SystemExit(f"publish_release: GitHub has no release {tag}")
    runs = api(f"actions/workflows/{WORKFLOW}/runs?event=workflow_dispatch&per_page=100"
               f"&head_sha={release['target_commitish']}")["workflow_runs"]
    if found := problems(release, runs, lambda sha256: receipt(sha256).is_file()):
        for line in found:
            print(f"publish_release: {line}", file=sys.stderr)
        return 1
    print(f"{tag} has passed on real Windows")
    if options.check:
        return 0
    return subprocess.run(["gh", "release", "edit", tag, "--draft=false"]).returncode


if __name__ == "__main__":
    sys.exit(main())
