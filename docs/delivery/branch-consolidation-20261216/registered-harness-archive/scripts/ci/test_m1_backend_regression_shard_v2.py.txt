import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

spec = importlib.util.spec_from_file_location("shard", Path(__file__).with_name("m1-backend-regression-shard-v2.py"))
shard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shard)


class Report:
    def __init__(self, nodeid, when, outcome):
        self.nodeid = nodeid
        self.when = when
        self.outcome = outcome
        self.failed = outcome == "failed"


class SubtestReport(Report):
    pass


def mechanism(nodes):
    engine = shard.RegressionShard(0, 1)
    items = [SimpleNamespace(nodeid=node) for node in nodes]
    engine.pytest_collection_modifyitems(SimpleNamespace(hook=SimpleNamespace(pytest_deselected=lambda **kw: None)), items)
    engine.pytest_collection_finish(SimpleNamespace(items=items))
    return engine


def complete(engine, node, setup="passed", call="passed", teardown="passed"):
    engine.pytest_runtest_logreport(Report(node, "setup", setup))
    if setup == "passed":
        engine.pytest_runtest_logreport(Report(node, "call", call))
    engine.pytest_runtest_logreport(Report(node, "teardown", teardown))


def evidence(engine):
    return {"exit": 0, **engine.summarize()}


def test_auxiliary_pass_does_not_inflate_inventory():
    e = mechanism(["a"])
    e.pytest_runtest_logreport(SubtestReport("a", "call", "passed"))
    complete(e, "a")
    result = evidence(e)
    assert result["executed"] == 1 and result["auxiliary_reports"] == {"passed": 1}
    assert shard.shard_pass(result)


def test_auxiliary_failure_cannot_be_ignored():
    e = mechanism(["a"])
    e.pytest_runtest_logreport(SubtestReport("a", "call", "failed"))
    complete(e, "a")
    assert not shard.shard_pass(evidence(e))


@pytest.mark.parametrize("fault", ["missing", "duplicate", "unexpected", "selection", "teardown_error"])
def test_fail_closed_on_inventory_or_phase_fault(fault):
    e = mechanism(["a", "b"])
    complete(e, "a", teardown="failed" if fault == "teardown_error" else "passed")
    if fault != "missing":
        complete(e, "b")
    if fault == "duplicate":
        complete(e, "b")
    if fault == "unexpected":
        complete(e, "c")
    if fault == "selection":
        e.final_selection.pop()
    assert not shard.shard_pass(evidence(e))


def test_setup_skip_is_accounted_but_not_claimed_as_pass():
    e = mechanism(["a"])
    complete(e, "a", setup="skipped")
    result = evidence(e)
    assert shard.shard_pass(result)
    assert result["skipped"] == 1
    assert result["skipped_ids"] == [shard.digest("a")]
