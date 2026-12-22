"""packaging/windows_check.py: what counts as a pass of the suite on real Windows."""

from __future__ import annotations

import importlib.util
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("windows_check", REPO / "packaging/windows_check.py")
windows_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(windows_check)

RAN = '<properties><property name="only_on" value="real_windows"/></properties>'


def _problems(folder: Path, cases: dict[str, str]) -> list[str]:
    junit = folder / "junit.xml"
    junit.write_text("<testsuites><testsuite>" + "".join(
        f'<testcase classname="t" name="{name}">{inside}</testcase>' for name, inside in cases.items())
        + "</testsuite></testsuites>", encoding="utf-8")
    return windows_check.problems(junit)


def test_a_windows_run_passes_only_when_the_tests_meant_for_windows_ran(tmp_path):
    """Bug: the runner is taken for Wine, or a tool a test needs is missing there, so the tests that only real Windows
    can run are skipped and the run is green all the same."""
    expected = {"plain": "", "posix": '<skipped message="Linux only: fcntl"/>',
                "game": '<skipped message="set WOZMOD_GAME to the stock game folder"/>'}
    assert _problems(tmp_path, {**expected, "acl": RAN}) == []
    assert _problems(tmp_path, expected) == ["no real_windows test ran"]
    wine, tool = "Windows only, not Wine: access lists", "needs the script launcher"
    assert _problems(tmp_path, {"acl": f'{RAN}<skipped message="{wine}"/>', "tool": f'<skipped message="{tool}"/>',
                                "bad": "<failure/>", "broken": "<error/>", "ran": RAN}) == [
        f"skipped: t::acl: {wine}", f"skipped: t::tool: {tool}", "failed: t::bad", "failed: t::broken"]
