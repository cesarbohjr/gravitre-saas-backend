"""The before-and-after rule of docs/delivery/m1-gap-ledger.md, as scripts/ci/m2/before_after.py applies it."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from runpy import run_path

import pytest

rule = run_path(str(Path(__file__).resolve().parents[3] / "scripts/ci/m2/before_after.py"), run_name="rule")
PARTS = ("idle", "steady", "burst")


def part(name: str, seconds: float) -> dict:
    return {"samples_s": {key: [seconds] * 24 for where, key in rule["TIMES"].values() if where == name} | {"to_shown": [seconds] * 24},
            "scheduled": {"read": [10, 10, 0]}, "errors": {"rate": 0}, "chats": [50, 50], "source_checks": 50 * (name == "steady"),
            "changes": {"approved": 34, "verified_once": 34, "watched": 24, "sent_as_approved": True},
            "runs": {"kept": 44, "all": 44, "started": 44, "by_status": {"completed": 44}}}


def machines(after: float = 0.7) -> list[dict]:
    def one(order: list[str]) -> dict:
        return {"before_and_after": {"order": order, "seen_from_another_workspace": [], "turns": [
            {"how": how, "charge_faults": [], **{p: part(p, after if how == "after" else 1.0) for p in PARTS}} for how in order]}}
    return [one(order) for order in (["after", "before", "before", "after"], ["before", "after", "after", "before"]) * 2]


def test_a_tenth_faster_in_every_pair_passes():
    told = rule["verdict"](machines())
    assert told["passed"] and not told["faults_after"] and {t["result"] for t in told["times"].values()} == {"faster"}


@pytest.mark.parametrize("after", [0.95, 1.0, 1.3])
def test_no_clear_gain_does_not_pass(after):
    assert not rule["verdict"](machines(after))["passed"]


def test_one_slower_time_does_not_pass():
    made = machines()
    for machine in made:
        for turn in machine["before_and_after"]["turns"]:
            if turn["how"] == "after":
                turn["steady"]["samples_s"]["simple"] = [2.0] * 24
    told = rule["verdict"](made)
    assert not told["passed"] and told["times"]["first useful reply, simple, steady"]["result"] == "slower"


@pytest.mark.parametrize(("path", "value"), [
    (("chats",), [50, 49]), (("runs", "all"), 45), (("runs", "kept"), 43), (("changes", "verified_once"), 33), (("changes", "sent_as_approved"), False),
    (("changes", "watched"), 25), (("source_checks",), 1), (("errors", "rate"), 0.02), (("scheduled", "read"), [10, 9, 0]), (("samples_s", "to_shown"), [0.1] * 3)])
def test_work_this_build_dropped_never_passes(path, value):
    made = machines()
    at = made[0]["before_and_after"]["turns"][0]["burst"]
    for key in path[:-1]:
        at = at[key]
    at[path[-1]] = value
    assert not rule["verdict"](made)["passed"]


@pytest.mark.parametrize("spoil", [
    lambda m: m.update(broke="stopped"), lambda m: m["turns"].pop(), lambda m: m["seen_from_another_workspace"].append("page"),
    lambda m: m["turns"][0]["charge_faults"].append("twice")])
def test_an_incomplete_leaking_or_miscounted_machine_never_passes(spoil):
    made = machines()
    spoil(made[0]["before_and_after"])
    assert not rule["verdict"](made)["passed"]


def test_what_the_older_build_dropped_is_told_but_does_not_block():
    made = deepcopy(machines())
    made[0]["before_and_after"]["turns"][1]["burst"]["chats"] = [50, 49]
    told = rule["verdict"](made)
    assert told["passed"] and told["faults_before"]
