"""Close the GitHub issues a newly published release fixes, each with a comment that links the release.

A commit that fixes an issue ends with a line such as `Reported in #17` or `Reported in #16 and #17`. GitHub does not
close an issue for that wording, so the issue stays open until players can download the fix. When a release is
published, the close-issues workflow runs this script with the release's tag and page:

    python3 packaging/close_released_issues.py v0.2.2 https://github.com/OWNER/REPO/releases/tag/v0.2.2

It reads the commits since the previous v* tag, and closes each issue they name that is still open. A rerun finds
those issues closed and leaves them alone. It needs only the standard library, git, and gh with GH_TOKEN and
GITHUB_REPOSITORY set, as GitHub Actions sets them.

Before a release, `link_problems` (run by tests/test_release_issue_links.py in `tools/verify.py release`) compares the
issues the version's CHANGELOG section links with the ones this script would close, so a fix the changelog announces
does not stay open, and an issue the changelog never mentions is not closed.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys

REPORTED = re.compile(r"^Reported in (#\d+.*)$", re.MULTILINE)
# A wozmod release's tag. Any other release on the page (a test build, a tool) holds no wozmod fix, so publishing it
# closes nothing.
VERSION_TAG = re.compile(r"v\d+\.\d+\.\d+")


def reported_issues(messages: str) -> list[int]:
    """The issue numbers on the `Reported in` lines of these commit messages, in order, without repeats."""
    numbers = (int(n) for line in REPORTED.findall(messages) for n in re.findall(r"#(\d+)", line))
    return list(dict.fromkeys(numbers))


def _git(*args: str, cwd: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8", cwd=cwd)


def release_messages(end: str, before: str, exclude: str | None = None, cwd: str | None = None) -> str:
    """The messages of the commits in a release that ends at `end`: since the newest v* tag at or before `before`
    (never the tag `exclude`), or every commit for the first release."""
    exclusion = ["--exclude", exclude] if exclude else []
    previous = _git("describe", "--tags", "--abbrev=0", "--match", "v*", *exclusion, before, cwd=cwd)
    span = f"{previous.stdout.strip()}..{end}" if previous.returncode == 0 else end
    log = _git("log", "--format=%B", span, cwd=cwd)
    if log.returncode != 0:
        sys.exit(f"git log {span} failed: {log.stderr.strip()}")
    return log.stdout


def changelog_issues(changelog: str, version: str) -> list[int]:
    """The issue numbers CHANGELOG.md links or mentions in the section of this version (`issues/N` links, `#N`)."""
    section = re.search(rf"^## \[{re.escape(version)}\].*?(?=^## \[|\Z)", changelog, re.MULTILINE | re.DOTALL)
    if section is None:
        sys.exit(f"CHANGELOG.md has no section for version {version}.")
    numbers = (int(n) for a, b in re.findall(r"issues/(\d+)|(?<![\w#&/])#(\d+)\b", section.group())
               for n in (a or b,))
    return sorted(set(numbers))


def link_problems(version: str, changelog: str, cwd: str | None = None, head: str = "HEAD") -> list[str]:
    """What the release of `version` (the commits since the previous v* tag, up to `head`) would get wrong: an issue
    its changelog section links that no commit reports (it would stay open), and one a commit reports that the
    changelog never names (it would close with no word in the changelog). Offline: git and the changelog text."""
    linked = set(changelog_issues(changelog, version))
    reported = set(reported_issues(release_messages(head, head, exclude=f"v{version}", cwd=cwd)))
    problems = [f"#{n}: the changelog links it as fixed in {version}, but no commit since the previous release has a "
                f"`Reported in #{n}` line, so publishing leaves it open. Add that line to the commit that fixes it "
                "(the commit's message, not the changelog), or unlink the issue if it is not fixed."
                for n in sorted(linked - reported)]
    problems += [f"#{n}: a commit since the previous release reports it (`Reported in #{n}`), so publishing closes it, "
                 f"but the {version} changelog section never names it. Link it there "
                 f"(`[#{n}](https://github.com/OWNER/REPO/issues/{n})`), or reword the commit's line if it is "
                 "not fixed in this release." for n in sorted(reported - linked)]
    return problems


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        sys.exit("usage: close_released_issues.py TAG RELEASE_URL")
    tag, url = argv
    if not VERSION_TAG.fullmatch(tag):
        print(f"{tag} is not a wozmod version, so its release fixes no issue.")
        return 0
    repo = os.environ.get("GITHUB_REPOSITORY") or sys.exit("GITHUB_REPOSITORY is not set (OWNER/REPO).")
    failed = False
    for number in reported_issues(release_messages(tag, f"{tag}^")):
        view = subprocess.run(["gh", "api", f"repos/{repo}/issues/{number}"], capture_output=True, text=True, encoding="utf-8")
        if view.returncode != 0:
            print(f"::warning::#{number} is named in a commit but could not be read: {view.stderr.strip()}")
            failed = True
            continue
        issue = json.loads(view.stdout)
        if "pull_request" in issue:
            print(f"::warning::#{number} is a pull request, not an issue; left as it is.")
        elif issue["state"] != "open":
            print(f"#{number} is already closed.")
        else:
            close = subprocess.run(["gh", "issue", "close", str(number), "--repo", repo,
                                    "--comment", f"Fixed in {tag}: {url}"])
            failed |= close.returncode != 0
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
