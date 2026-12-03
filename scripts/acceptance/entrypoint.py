"""Run a narrow acceptance suite in an isolated, immutable source checkout."""
import argparse
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

ROOT = pathlib.Path("/src")
OUT = pathlib.Path("/evidence")
SUITES = {
    "core": [
        ("compiler", [sys.executable, "scripts/build-canonical-workflows.py", "--root", ".", "--check"], ".", None),
        ("compiler-tests", [sys.executable, "-m", "unittest", "discover", "-s", "scripts/tests", "-p", "test_canonical_workflows.py"], ".", None),
        ("routing-tests", [sys.executable, "-m", "unittest", "discover", "-s", "scripts/tests", "-p", "test_workflow_event_router.py"], ".", None),
        ("lineage", ["tests/master_qa/test_joined_agent_play_approval_step_pg.py", "--capture=tee-sys"], "backend", 14),
        ("partial-step-outcomes", ["tests/master_qa/test_core_partial_play_outcome_pg.py"], "backend", 11),
        ("scoped-reader", ["tests/db/test_nexus_exact_scope_state_reader_pg.py"], "backend", 1),
        ("canonical-router-parity", ["tests/services/test_domain_intelligence_wave_ab.py::test_intelligence_router_remains_single_hot_path_orchestrator"], "backend", 1),
        ("typed-spoken-parity", ["tests/services/test_phase3_one_brain_contract.py"], "backend", 1125),
        ("runtime-disposition", ["tests/ml/test_model_inventory_visibility.py","tests/services/test_council_workflow_service.py","tests/services/test_swarm_coordinator_service.py","tests/services/test_domain_retrieval_wave_c.py","tests/services/test_cognitive_turn_kernel.py"], "backend", 86),
        ("sales-benchmark", ["tests/master_qa/test_nexus_sales_benchmark.py"], "backend", 28),
        ("sales-evidence", ["tests/master_qa/test_nexus_sales_evidence.py"], "backend", 12),
        ("sales-reconciliation", ["tests/master_qa/test_nexus_sales_reconciliation.py"], "backend", 23),
        ("sales-transport", ["tests/master_qa/test_nexus_sales_transport.py"], "backend", 6),
        ("sales-billing-evidence", ["tests/master_qa/test_nexus_sales_billing_evidence.py"], "backend", 19),
        ("retrieval-memory-runtime", ["tests/master_qa/test_nexus_retrieval_memory_runtime.py"], "backend", 16),
        ("advisory-outcome-provenance", ["tests/services/test_nexus_outcome_provenance.py"], "backend", 12),
        ("workspace-twin-reporting", ["tests/services/test_workspace_changes.py", "tests/scenarios/test_workspace_changes_answer.py"], "backend", 40),
        ("workflow-model-execution-evidence", ["tests/ml/test_feature_extraction.py", "tests/ml/test_workflow_run_evidence_scope.py"], "backend", 6),
        ("bottleneck-execution-evidence", ["tests/services/test_process_bottleneck_execution_scope.py", "tests/services/test_process_mining_suggest_only.py::test_legacy_sequence_without_matching_current_execution_cannot_write_inventory"], "backend", 7),
        ("slow-step-review-only", ["tests/services/test_nexus_slow_step_review_only.py", "tests/test_optimization_suggestions_v10_1.py"], "backend", 9),
        ("rag-retrieval-regression", ["tests/services/test_rag_service.py"], "backend", 6),
        ("recovery", ["tests/services/test_dec011_real_postgres_wakeup.py"], "backend", 5),
    ],
    "voice": [
        ("pipeline", ["tests/e2e/voice_scenarios/test_voice_scenarios.py", "-k", "test_v2_full_pipeline"], "backend", 6),
        ("governance", ["tests/services/test_speculative_brain_side_effects.py", "tests/services/test_speculative_execution.py", "tests/services/pipecat_voice/test_provider_turn_adoption.py"], "backend", 1),
    ],
    "nexus": [
        ("learning", ["tests/db/test_nexus_versioned_strategy_learning_pg.py"], "backend", 6),
        ("learning-decision", ["tests/db/test_nexus_verified_learning_decision_pg.py"], "backend", 1),
        ("learning-planner-reuse", ["tests/db/test_nexus_planner_learning_reuse_pg.py"], "backend", 2),
        ("provenance", ["tests/services/test_nexus_outcome_provenance.py", "tests/services/test_nexus_prediction_crm_provenance.py"], "backend", 1),
    ],
}

def execute(name, args, cwd, expected):
    xml = OUT / (name + ".xml")
    command = args if expected is None else [sys.executable, "-m", "pytest", "-vv", "-rs", "-p", "no:cacheprovider", *args, "--junitxml=" + str(xml)]
    start = time.monotonic()
    with (OUT / (name + ".log")).open("w") as log:
        try:
            result = subprocess.run(command, cwd=ROOT / cwd, stdout=log, stderr=subprocess.STDOUT, timeout=1800)
            code = result.returncode
        except subprocess.TimeoutExpired:
            code = 124
    record = {"name": name, "command": command, "exit": code, "seconds": round(time.monotonic() - start, 3), "passed": code == 0}
    if expected is not None:
        try:
            cases = list(ET.parse(xml).getroot().iter("testcase"))
            counts = {k: sum(c.find(k) is not None for c in cases) for k in ("failure", "error", "skipped")}
            record.update(cases=len(cases), **counts)
            # Suites with an exact named case count must not silently shrink.
            record["passed"] &= (len(cases) == expected if expected > 1 else len(cases) >= 1) and not any(counts.values())
        except (OSError, ET.ParseError):
            record["passed"] = False
    print(json.dumps(record), flush=True)
    return record

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("suite", choices=(*SUITES, "integrated"))
    parser.add_argument("--source-sha", required=True)
    args = parser.parse_args()
    if not __import__("re").fullmatch("[0-9a-f]{40}", args.source_sha):
        raise SystemExit("Full source commit SHA required")
    if os.environ.get("GRAVITRE_ACCEPTANCE_ISOLATED") != "1":
        raise SystemExit("Use the network-disabled acceptance container")
    OUT.mkdir(exist_ok=True)
    (OUT / "source-sha.txt").write_text(args.source_sha + "\n")
    (OUT / "dependency-versions.txt").write_text(subprocess.check_output([sys.executable, "-m", "pip", "freeze"], text=True))
    for tool in (["ffmpeg", "-version"], ["/usr/lib/postgresql/15/bin/postgres", "--version"], ["redis-server", "--version"]):
        subprocess.run(tool, check=True, stdout=subprocess.DEVNULL)
    # Both services are private to this container, not the host or production.
    subprocess.run(["runuser", "-u", "postgres", "--", "/usr/lib/postgresql/15/bin/initdb", "-D", "/tmp/acceptance-pg", "-A", "trust"], check=True)
    subprocess.run(["runuser", "-u", "postgres", "--", "/usr/lib/postgresql/15/bin/pg_ctl", "-D", "/tmp/acceptance-pg", "-o", "-h 127.0.0.1 -p 55432 -k /tmp", "-w", "-l", "/tmp/acceptance-pg.log", "start"], check=True)
    subprocess.run(["/usr/lib/postgresql/15/bin/createdb", "-h", "127.0.0.1", "-p", "55432", "-U", "postgres", "dec011"], check=True)
    subprocess.run(["redis-server", "--bind", "127.0.0.1", "--port", "56379", "--save", "", "--appendonly", "no", "--daemonize", "yes"], check=True)
    os.environ.update(DEC011_TEST_POSTGRES_DSN="postgresql://postgres@127.0.0.1:55432/dec011", DEC011_TEST_REDIS_URL="redis://127.0.0.1:56379/0")
    tracks = list(SUITES) if args.suite == "integrated" else [args.suite]
    records = [execute(*spec) for track in tracks for spec in SUITES[track]]
    report = {"source_sha": args.source_sha, "suite": args.suite, "scope": "offline synthetic and disposable PostgreSQL/Redis; not live certification", "passed": all(x["passed"] for x in records), "checks": records}
    if args.suite == "integrated":
        report["tracks"] = tracks
    (OUT / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    return 0 if report["passed"] else 1

if __name__ == "__main__":
    raise SystemExit(main())
