"""Record pytest's complete, parameterized selection before the first result arrives."""
import json
from pathlib import Path

import pytest
from _pytest.junitxml import mangle_test_address


def pytest_addoption(parser):
    parser.addoption("--record-cases", type=Path)
    parser.addoption("--omit-case", action="append", default=[])


def matches(node, target):
    """Whether node is target or a case in it. pytest's --deselect takes any prefix, so test_one would also match
    test_one_more; this does not."""
    return node == target or node.startswith((target + "::", target + "["))


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_collection_modifyitems(config, items):
    omitted = config.option.omit_case
    if omitted:
        items[:] = [item for item in items if not any(matches(item.nodeid, target) for target in omitted)]
    selected = sorted(map(id, items))
    yield
    if selected != sorted(map(id, items)):
        raise pytest.UsageError("pytest changed the planned selection during collection")


def record(config, ids):
    """Write the cases of ids to the --record-cases file as pytest's JUnit report names them, xdist group included, and
    their node ids without the group to nodes.json beside it."""
    ids = list(ids)
    expected, nodes = [], []
    for node in ids:
        plain, at, group = node.rpartition("@")
        nodes.append(plain if at and "]" not in group else node)
        *parents, name = mangle_test_address(node)
        expected.append(".".join(parents) + "::" + name)
    for target in config.args:
        if target.split("::")[0].endswith(".py") and not any(matches(n, target) for n in nodes):
            raise pytest.UsageError(f"no cases collected for {target}")
    path = config.option.record_cases
    if path.is_file() and json.loads(path.read_text(encoding="utf-8")) != expected:
        raise pytest.UsageError("workers collected different case lists")
    path.write_text(json.dumps(expected), encoding="utf-8")
    path.with_name("nodes.json").write_text(json.dumps(nodes), encoding="utf-8")


def pytest_collection_finish(session):
    config = session.config
    if not hasattr(config, "workerinput") and not getattr(config.option, "numprocesses", None):
        record(config, (item.nodeid for item in session.items))


@pytest.hookimpl(optionalhook=True)
def pytest_xdist_node_collection_finished(node, ids):
    record(node.config, ids)
