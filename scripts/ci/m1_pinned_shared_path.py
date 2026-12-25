"""Trace the unheld CREATE crash journey on the pinned M1 candidate.

The registered shared-path tracer follows the dated CRM UPDATE arm, which is
held. This adapter derives a CREATE variant from the candidate's own tracer and
paired runner, outside both checkouts. Every seam must occur exactly the
expected number of times, so candidate drift fails closed. It runs no UPDATE
arm, changes no product file or registered grader, and certifies nothing.
"""
import importlib.util
import json
from pathlib import Path
import sys

UNATTENDED = "scripts/ci/m1-unattended"
SPINE_PATH = f'"$work/{UNATTENDED}/spine_trace.py"'
HELD_CONDITION = 'if [[ "$arm" == update-dated ]]; then\n'
CREATE_CONDITION = 'if [[ "$arm" == crash ]]; then\n'
PROOFS = (("m1-signed-in-clean", "s1-clean"), ("m1-unattended-crash", "s2-create"))


def change(text, old, new, count=1):
    if text.count(old) != count:
        raise ValueError("Pinned harness seam changed: " + old.strip()[:60])
    return text.replace(old, new)


def tracer(source):
    source = change(source, '("hubspot.deals.update", frozenset({"hubspot.deals.get"}))',
                    '("hubspot.deals.create", frozenset({"hubspot.deals.get"}))')
    source = change(source, '"s2-dated": "hubspot"', '"s2-create": "hubspot"')
    # The CREATE harness calls the credit helper itself to observe it. Count
    # only calls made directly by the product's objective composer.
    source = change(source, 'name == "credit_objective_results" and event == "call":',
                    'name == "credit_objective_results" and event == "call" '
                    'and f.f_back and self.file(f.f_back) == COMPOSER:')
    compile(source, "create_spine_trace.py", "exec")
    return source


def runner(source):
    """Move only the tracing blocks of the paired CREATE runner to its crash arm."""
    for body in ('    install -d -m 755 "$scratch/spine-hook"\n',
                 '    as_fixture "$scratch/venv/bin/python" -I "$scratch/spine-hook/sitecustomize.py" s2-dated \\\n'):
        source = change(source, HELD_CONDITION + body, CREATE_CONDITION + body)
    source = change(source, 'sitecustomize.py" s2-dated \\\n', 'sitecustomize.py" s2-create \\\n')
    return change(source, SPINE_PATH, '"${M1_CREATE_TRACER:?}"', 2)


def load_spine(candidate):
    path = Path(candidate).resolve() / UNATTENDED / "spine_trace.py"
    spec = importlib.util.spec_from_file_location("m1_candidate_spine_trace", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def proof(spine, root, artifact, scenario, commit, tree):
    report = json.loads((Path(root) / artifact / "spine-proof.json").read_text())
    if (set(report) != {"schema", "scenario", "candidate", "tree", "checks", "source_digests", "all_stages"}
            or type(report["schema"]) is not int or report["schema"] != 1
            or report["scenario"] != scenario or report["candidate"] != commit or report["tree"] != tree
            or set(report["checks"]) != set(spine.SITES)
            or not all(type(v) is bool for v in report["checks"].values())
            or report["all_stages"] is not all(report["checks"].values())
            or set(report["source_digests"]) != {k for k, v in report["checks"].items() if v}
            or not all(isinstance(v, str) and spine.HEX.fullmatch(v) for v in report["source_digests"].values())):
        raise ValueError("invalid path proof")
    return report


def compare(spine, root, available, commit, tree, run_id, attempt):
    checks = available.get("checks")
    same_run = bool(available.get("scope") == "freshservice-create-only"
                    and available.get("candidate") == commit and available.get("tree") == tree
                    and run_id and available.get("run_id") == run_id
                    and attempt and available.get("attempt") == attempt
                    and isinstance(checks, dict) and checks and all(v is True for v in checks.values()))
    journeys = {scenario: dict.fromkeys(spine.SITES, False) for _, scenario in PROOFS}
    stages = dict.fromkeys(spine.SITES, False)
    try:
        reports = [proof(spine, root, name, scenario, commit, tree) for name, scenario in PROOFS]
        journeys = {r["scenario"]: r["checks"] for r in reports}
        expected = spine.pinned_sources(commit, tree)
        stages = {k: all(r["checks"][k] and r["source_digests"][k] == expected[spine.SITES[k][0]] for r in reports)
                  for k in spine.SITES}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, spine.subprocess.CalledProcessError):
        pass
    return dict(scope="freshservice-clean-and-crm-create-crash", candidate=commit, tree=tree,
                run_id=run_id, attempt=attempt, five_journeys_same_run=same_run,
                journey_stage_checks=journeys, shared_source_stage_checks=stages,
                shared_runtime_path_observed=same_run and all(stages.values()),
                held=["update-approve", "update-recover"], not_run=["update-dated", "full_compare"],
                auto3_certified=False, same_engine_certified=False, gate3_certified=False, m1_certified=False)


def main():
    command, *args = sys.argv[1:]
    if command in ("tracer", "runner"):
        source, target = args
        adapted = {"tracer": tracer, "runner": runner}[command](Path(source).read_text())
        with open(target, "x") as output:
            output.write(adapted)
    elif command == "compare":
        candidate, root, available, *identity = args
        try:
            scoped = json.loads(Path(available).read_text())
        except (OSError, ValueError):
            scoped = {}
        report = compare(load_spine(candidate), root, scoped if isinstance(scoped, dict) else {}, *identity)
        print(json.dumps(report, sort_keys=True))
        raise SystemExit(0 if report["shared_runtime_path_observed"] else 1)
    else:
        raise SystemExit("unknown shared-path operation")


if __name__ == "__main__":
    main()
