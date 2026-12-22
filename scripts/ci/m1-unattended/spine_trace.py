"""Disposable signed-in shared-spine observer. Never imported by the product.

Profile only allowlisted candidate Python call sites; retain hashed UUIDs in the
private stack and publish no IDs, statements, payloads, arguments or credentials.
Successful registered journey evidence is independently required by the reducer.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
from uuid import UUID

COMPOSER = "app/services/objective_capability_composer.py"
GOALS = "app/routers/goals.py"
RUNS = "app/routers/workflows.py"
TOOLS = "app/services/tool_service.py"
GATE = "app/services/canvas_write_gate.py"
RECEIPTS = "app/services/objective_outcome_receipts.py"
MEASURE = "app/services/play_outcome_measurement.py"
SITES = {
    "plan": (COMPOSER, "plan_objective"),
    "strategy": (COMPOSER, "recommend_plan"),
    "objective_execution": (GOALS, "_execute_objective"),
    "run_approval": (RUNS, "approve_run"),
    "write_authority": (GATE, "require_approved_authority_run"),
    "write_invoke": (TOOLS, "invoke_tool"),
    "committed_receipt": (RECEIPTS, "committed_receipt_row"),
    "measurement": (MEASURE, "measure_actioned_row"),
    "independent_read": (TOOLS, "invoke_tool"),
    "measurement_decision": (MEASURE, "_write_decision"),
    "objective_credit": (RECEIPTS, "credit_objective_results"),
}
ACTIONS = {
    "freshservice": ("freshservice.tickets.update_status", frozenset({"freshservice.tickets.get"})),
    "hubspot": ("hubspot.deals.update", frozenset({"hubspot.deals.get"})),
}
HEX = re.compile(r"[a-f0-9]{64}\Z")
UUID_RE = re.compile(r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}\Z")
FIELDS = {"stage", "org", "objective", "run", "source", "action"}


def ident(value):
    if not isinstance(value, (str, UUID)):
        return None
    value = str(value).lower()
    if not UUID_RE.fullmatch(value):
        return None
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def _row_scope(row):
    if not isinstance(row, dict):
        return None, None, None
    meta = row.get("metadata")
    meta = meta if isinstance(meta, dict) else {}
    return ident(row.get("org_id")), ident(meta.get("objective_id")), ident(row.get("workflow_run_id"))


class Observer:
    def __init__(self, backend, directory):
        self.root = str(Path(backend).resolve()) + "/"
        self.directory = Path(directory)
        self.fd = os.open(self.directory / f"trace-{os.getpid()}.jsonl",
                          os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        self.seen = set()
        self.hashes = {}
        self.names = {name for _, name in SITES.values()}

    def file(self, frame):
        filename = frame.f_code.co_filename
        return filename[len(self.root):] if filename.startswith(self.root) else None

    def ancestor(self, frame, path, name):
        frame = frame.f_back
        while frame:
            if frame.f_code.co_name == name and self.file(frame) == path:
                return frame.f_locals
            frame = frame.f_back
        return {}

    def emit(self, stage, frame, org, objective=None, run=None, action=None):
        if not org:
            return
        path, name = SITES[stage]
        if (self.file(frame), frame.f_code.co_name) != (path, name):
            return
        if path not in self.hashes:
            self.hashes[path] = hashlib.sha256(Path(self.root + path).read_bytes()).hexdigest()
        record = dict(stage=stage, org=org, objective=objective, run=run,
                      source=self.hashes[path], action=action)
        line = json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n"
        if line in self.seen:
            return
        if len(self.seen) >= 4096:
            raise RuntimeError("bounded shared-spine trace exceeded")
        self.seen.add(line)
        os.write(self.fd, line.encode("ascii"))

    def __call__(self, frame, event, result):
        if event not in ("call", "return") or frame.f_code.co_name not in self.names:
            return
        path, name = self.file(frame), frame.f_code.co_name
        if (path, name) not in SITES.values():
            return
        try:
            self.observe(frame, event, result, path, name)
        except Exception:
            # The observer cannot authorize or interrupt product work. Any
            # collector failure makes architectural evidence incomplete.
            os.write(self.fd, b'{"error":true}\n')
            sys.setprofile(None)

    def observe(self, f, event, result, path, name):
        loc = f.f_locals
        org = ident(loc.get("org_id"))
        obj = ident(loc.get("objective_id"))
        run = ident(loc.get("run_id"))
        if path == COMPOSER and name in ("plan_objective", "recommend_plan"):
            if event != ("return" if name == "plan_objective" else "call"):
                return
            scope = self.ancestor(f, COMPOSER, "replan_objective")
            # Compare the actual same-objective planner via its existing replan
            # entry point (S1 manual, S2 scheduler), not an unrelated preview.
            if name == "plan_objective" and not (isinstance(result, dict) and result.get("plan")):
                return
            if name == "recommend_plan":
                plan = self.ancestor(f, COMPOSER, "plan_objective")
                if ident(plan.get("org_id")) != ident(scope.get("org_id")):
                    return
            if ident(scope.get("org_id")) and ident(scope.get("objective_id")):
                self.emit("plan" if name == "plan_objective" else "strategy", f,
                          ident(scope["org_id"]), ident(scope["objective_id"]))
        elif path == GOALS and event == "call":
            member = loc.get("member")
            if isinstance(member, tuple) and len(member) == 3:
                self.emit("objective_execution", f, ident(member[1]), obj)
        elif path == RUNS and event == "call":
            self.emit("run_approval", f, org, run=run)
        elif path == GATE and event == "return" and isinstance(result, dict) and result:
            parent = self.ancestor(f, TOOLS, "invoke_tool")
            action = parent.get("action")
            if action in {v[0] for v in ACTIONS.values()}:
                self.emit("write_authority", f, org, run=run, action=action)
        elif path == TOOLS and event == "call":
            ctx, action = loc.get("ctx"), loc.get("action")
            ctx_org = ident(getattr(ctx, "org_id", None))
            if action in {v[0] for v in ACTIONS.values()}:
                self.emit("write_invoke", f, ctx_org,
                          run=ident(getattr(ctx, "run_id", None)), action=action)
            elif action in set().union(*(v[1] for v in ACTIONS.values())):
                scope = self.ancestor(f, MEASURE, "measure_actioned_row")
                row_org, row_obj, row_run = _row_scope(scope.get("row"))
                if ctx_org and ctx_org == row_org == ident(scope.get("org_id")):
                    self.emit("independent_read", f, row_org, row_obj, row_run, action)
        elif path == RECEIPTS and name == "committed_receipt_row" and event == "return":
            action = loc.get("action")
            if (isinstance(result, dict) and ident(result.get("authority_run_id")) == run
                    and ident(result.get("org_id")) == org and result.get("status") == "completed"
                    and result.get("invoke_action") == action and action in {v[0] for v in ACTIONS.values()}):
                self.emit("committed_receipt", f, org, run=run, action=action)
        elif path == MEASURE and event == "call":
            row = loc.get("row") if name == "measure_actioned_row" else loc.get("actioned")
            row_org, row_obj, row_run = _row_scope(row)
            # Require the actual product measurement job as ancestor, including
            # for its decision writer. A fixture calling an isolated helper is
            # not sufficient evidence of the registered runtime.
            job = self.ancestor(f, MEASURE, "measure_pending_play_results")
            if job and row_org == org and (job.get("org_id") is None or ident(job["org_id"]) == org):
                self.emit("measurement" if name == "measure_actioned_row" else "measurement_decision",
                          f, org, row_obj, row_run)
        elif path == RECEIPTS and name == "credit_objective_results" and event == "call":
            for row in loc.get("rows") or []:
                row_org, row_obj, row_run = _row_scope(row)
                if obj and obj == row_obj and row_run:
                    self.emit("objective_credit", f, row_org, obj, row_run)


def install():
    root, target = os.environ.get("M1_SPINE_BACKEND"), os.environ.get("M1_SPINE_TRACE_DIR")
    if root and target:
        observer = Observer(root, target)
        threading.setprofile(observer)
        sys.setprofile(observer)



# The immutable restart driver prepends its fixture directory to PYTHONPATH.
# Its original sitecustomize owns the loopback-only CRM redirect; Python
# imports only that first sitecustomize in each restarted interpreter.
FIXTURE_STARTUP_SHA256 = "585df4eb7dbace4f3b2fa293d68db25b15282fd713dc951873fc445ab47b6411"


def attach_fixture_startup(fixture, hook):
    """Compose the two startup hooks in the disposable archive only."""
    startup = Path(fixture) / "sitecustomize.py"
    original = startup.read_bytes()
    if hashlib.sha256(original).hexdigest() != FIXTURE_STARTUP_SHA256:
        raise ValueError("unexpected pinned CRM fixture startup")
    observer = Path(hook) / "m1_spine_observer.py"
    observer.write_bytes(Path(__file__).read_bytes())
    composed = original + (
        b"\n# Preserve the original redirect; also trace restarted interpreters.\n"
        b"if os.environ.get('M1_SPINE_BACKEND') and os.environ.get('M1_SPINE_TRACE_DIR'):\n"
        b"    from m1_spine_observer import install as install_spine_observer\n"
        b"    install_spine_observer()\n"
    )
    compile(composed, str(startup), "exec")
    startup.write_bytes(composed)


def _read_trace(directory):
    events = []
    for file in sorted(Path(directory).glob("trace-*.jsonl")):
        if file.stat().st_size > 2_000_000:
            raise ValueError("trace too large")
        for line in file.read_text().splitlines():
            r = json.loads(line)
            if (not isinstance(r, dict) or set(r) != FIELDS or r["stage"] not in SITES
                    or not isinstance(r["org"], str) or not HEX.fullmatch(r["org"])
                    or not isinstance(r["source"], str) or not HEX.fullmatch(r["source"])
                    or any(v is not None and (not isinstance(v, str) or not HEX.fullmatch(v))
                           for v in [r["run"], r["objective"]])
                    or r["action"] not in {None, *(v[0] for v in ACTIONS.values()),
                                            *set().union(*(v[1] for v in ACTIONS.values()))}):
                raise ValueError("malformed trace")
            events.append(r)
    if not events:
        raise ValueError("missing trace")
    return events


def scenario_ids(scenario, raw):
    if scenario == "s1-clean":
        scope, run = raw["sla_scope"], raw["run"]
        # The signed S1 driver supplies both bindings from the persisted run.
        # Missing organization evidence must never fall back to the observed trace.
        objective, org = ident(scope["objective_id"]), ident(run["org_id"])
        if not org or not objective or ident(run.get("objective_id")) != objective:
            raise ValueError("incomplete or inconsistent S1 run scope")
        return objective, ident(run["id"]), ident(run["id"]), org
    # The original immutable oracle binds the submitted objective by ID in its
    # registered step. Never infer it from an unrelated plan or control journey.
    reason = raw["steps"]["G3-1_submit_objective"]["reason"]
    match = re.fullmatch(r"objective ([a-f0-9-]+) saved", reason)
    return (ident(match.group(1)) if match else None,
            ident(raw["gated_run_outcome"]["run_id"]), ident(raw["research"]["approved_run"]["id"]), None)


def summarize(scenario, raw, rows):
    vendor = {"s1-clean": "freshservice", "s2-dated": "hubspot"}[scenario]
    write, reads = ACTIONS[vendor]
    obj, run, approval_run, expected_org = scenario_ids(scenario, raw)
    if not all((obj, run, approval_run)):
        raise ValueError("missing original objective/run")
    orgs = {r["org"] for r in rows if r["stage"] == "objective_execution" and r["objective"] == obj}
    if len(orgs) != 1 or (expected_org and orgs != {expected_org}):
        raise ValueError("ambiguous executed objective organization")
    org = orgs.pop()
    sources = {}
    checks = {}
    for stage in SITES:
        matching = [r for r in rows if r["stage"] == stage and r["org"] == org]
        if stage in ("plan", "strategy", "objective_execution"):
            matching = [r for r in matching if r["objective"] == obj]
        elif stage == "run_approval":
            matching = [r for r in matching if r["run"] == approval_run]
        elif stage in ("write_authority", "write_invoke", "committed_receipt"):
            matching = [r for r in matching if r["run"] == run and r["action"] == write]
        else:
            matching = [r for r in matching if r["run"] == run and r["objective"] == obj]
            if stage == "independent_read":
                matching = [r for r in matching if r["action"] in reads]
        hashes = {r["source"] for r in matching}
        checks[stage] = len(hashes) == 1
        if checks[stage]:
            sources[stage] = hashes.pop()
    return dict(checks=checks, source_digests=sources, all_stages=all(checks.values()))


def pinned_sources(candidate, tree):
    """Bind both observations to the immutable backend blobs, even on replay."""
    if not all(isinstance(v, str) and re.fullmatch(r"[a-f0-9]{40}", v)
               for v in (candidate, tree)):
        raise ValueError("invalid source pin")
    repo = Path(__file__).resolve().parents[3]

    def git(*args):
        return subprocess.check_output(["git", "--no-replace-objects", *args],
                                       cwd=repo, stderr=subprocess.DEVNULL)

    if git("cat-file", "-t", candidate).strip() != b"commit" or (
        git("rev-parse", candidate + "^{tree}").strip() != tree.encode("ascii")
    ):
        raise ValueError("candidate and tree disagree")
    return {path: hashlib.sha256(git("cat-file", "blob", f"{tree}:backend/{path}")).hexdigest()
            for path in {path for path, _ in SITES.values()}}


def compare(root, pair, candidate, tree):
    required = set(SITES)
    reports = {}
    stage_ok = dict.fromkeys(SITES, False)
    try:
        for name, scenario in (("m1-signed-in-clean", "s1-clean"),
                               ("m1-unattended-update-dated", "s2-dated")):
            report = json.loads((Path(root) / name / "spine-proof.json").read_text())
            if (set(report) != {"schema", "scenario", "candidate", "tree", "checks",
                                "source_digests", "all_stages"}
                    or type(report["schema"]) is not int or report["schema"] != 1
                    or report["scenario"] != scenario or report["candidate"] != candidate
                    or report["tree"] != tree or set(report["checks"]) != required
                    or not all(type(v) is bool for v in report["checks"].values())
                    or report["all_stages"] is not all(report["checks"].values())
                    or set(report["source_digests"]) != {k for k,v in report["checks"].items() if v}
                    or not all(isinstance(v, str) and HEX.fullmatch(v) for v in report["source_digests"].values())):
                raise ValueError("invalid path proof")
            reports[scenario] = report
        left, right = reports["s1-clean"], reports["s2-dated"]
        expected = pinned_sources(candidate, tree)
        stage_ok = {k: left["checks"][k] is True and right["checks"][k] is True
                    and left["source_digests"].get(k) == right["source_digests"].get(k) == expected[SITES[k][0]]
                    for k in SITES}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.CalledProcessError):
        pass
    same_run = all(pair.get(k) is True for k in ("registered_journeys_same_pin",
        "dated_unattended_nonconnector_autonomy_same_pin", "actions_run_exact",
        "distinct_disposable_stacks", "dated_disposable_stack_proof"))
    return dict(candidate=candidate, tree=tree, registered_same_run_journeys=same_run,
                shared_source_stage_checks=stage_ok,
                shared_runtime_path_observed=same_run and all(stage_ok.values()),
                # AUTO-3b/c require separately qualified architecture and
                # connector-definition extension evidence, plus review.
                auto3_certified=False, same_engine_certified=False, m1_certified=False)


def main():
    if sys.argv[1] == "attach-child":
        _, _, fixture, hook = sys.argv
        attach_fixture_startup(fixture, hook)
        return
    if sys.argv[1] == "compare":
        _, _, root, pair_path, candidate, tree = sys.argv
        try:
            pair = json.loads(Path(pair_path).read_text())
            if not isinstance(pair, dict):
                pair = {}
        except (OSError, ValueError):
            pair = {}
        report = compare(root, pair, candidate, tree)
        print(json.dumps(report, sort_keys=True))
        raise SystemExit(0 if report["shared_runtime_path_observed"] else 1)
    _, scenario, raw_path, trace_dir, candidate, tree = sys.argv
    report = dict(schema=1, scenario=scenario, candidate=candidate, tree=tree,
                  checks=dict.fromkeys(SITES, False), source_digests={}, all_stages=False)
    try:
        report.update(summarize(scenario, json.loads(Path(raw_path).read_text()), _read_trace(trace_dir)))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass  # fail closed with bounded, non-sensitive diagnostics
    print(json.dumps(report, sort_keys=True))


if __name__ == "sitecustomize":
    install()
elif __name__ == "__main__":
    main()
