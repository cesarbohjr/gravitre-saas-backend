"""Export full Gate 3 records from one disposable, synthetic journey.

The registered reducers publish counts and booleans. A reviewer also needs the
rows behind them: runs, steps, approvals, receipts, scheduler and event log,
measurement and verdict. Read-only. Identifiers and times stay; credentials and
addresses are replaced, and nothing is written if a known secret survives.
"""
import argparse
import json
import re
import subprocess
from pathlib import Path

REQUIRED = ("goals", "goal_plans", "workflow_runs", "workflow_steps", "run_approvals",
            "write_invoke_idempotency", "audit_events", "play_runs", "strategy_performance_records")
OPTIONAL = ("play_installations", "workflow_schedules", "domain_event_outbox", "approvals",
            "agent_action_outcomes", "intelligence_outcome_events", "intelligence_learning_signals",
            "conversation_messages", "session_messages", "conversations", "goal_plan_revisions",
            "nexus_model_call_attestations", "nexus_model_call_custody", "nexus_step_consent_pins",
            "core_governed_decision_links", "core_planner_step_handoffs", "workflow_recovery_leases",
            "connectors", "organizations", "organization_members", "msp_clients", "msp_delegations",
            "decisions", "work_objects", "work_object_events", "model_calls")
COUNTS = ("SELECT coalesce(json_object_agg(table_name, (xpath('/row/c/text()', query_to_xml(format("
          "'SELECT count(*) AS c FROM public.%I', table_name), false, true, '')))[1]::text::bigint), '{}') "
          "FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'")
SECRET_KEY = re.compile(r"token|secret|passw|authorization|api_?key|credential|cookie|jwt|private_?key", re.I)
PATTERNS = (
    (re.compile(r"eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]*"), "[jwt]"),
    (re.compile(r"(?i)\bbearer\s+[\w.~+/=-]{8,}"), "[bearer]"),
    (re.compile(r"\b(?:(?:sk|sbp|gh[opsru]|whsec|xox[a-z])[-_][\w-]{12,}|A[KS]IA[0-9A-Z]{16})"), "[key]"),
    (re.compile(r"(?i)\b(postgres(?:ql)?|https?|redis)://[^\s/@\"']+@"), r"\1://[credentials]@"),
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "[address]"),
)


def redact(value, key="", secret=False):
    """Text under a secret-named key goes, at any depth, including inside JSON kept as text."""
    secret = secret or bool(SECRET_KEY.search(key))
    if isinstance(value, dict):
        return {redact(k): redact(v, k, secret) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v, key, secret) for v in value]
    if isinstance(value, str):
        if secret:
            return "[redacted]" if value else value
        if value.lstrip()[:1] in ("{", "["):
            try:
                nested = json.loads(value)
            except ValueError:
                pass
            else:
                cleaned = redact(nested)
                return value if cleaned == nested else json.dumps(cleaned, sort_keys=True)
        for pattern, label in PATTERNS:
            value = pattern.sub(label, value)
    return value


def assert_clean(text, config):
    secrets = [v for k, v in config.items() if k != "API_URL" and isinstance(v, str)]
    if not secrets or any(s in text for s in secrets) or any(p.search(text) for p, _ in PATTERNS[:3]):
        raise SystemExit("Refusing to publish records: a credential survived redaction")


def psql_reader(command):
    def query(sql):
        out = subprocess.run([*command, "-XqAt", "-v", "ON_ERROR_STOP=1", "-c", sql],
                             capture_output=True, text=True, check=True).stdout
        return json.loads(out)
    return query


def collect(query):
    present = set(query("SELECT coalesce(json_agg(table_name), '[]') FROM information_schema.tables "
                        "WHERE table_schema='public'"))
    missing = [t for t in REQUIRED if t not in present]
    if missing:
        raise SystemExit("Required record tables are absent: " + ", ".join(missing))
    return {t: query(f"SELECT coalesce(json_agg(to_jsonb(r)), '[]') FROM public.{t} r")
            for t in (*REQUIRED, *OPTIONAL) if t in present}


def read_driver(path):
    text = Path(path).read_text()
    return [json.loads(line) for line in text.splitlines()] if str(path).endswith(".jsonl") else json.loads(text)


def after_objective(requests):
    """Product API requests that were not reads, after each accepted objective, by its submitter and by others."""
    out = []
    for label in sorted({r["evidence"] for r in requests}):
        rows = sorted((r for r in requests if r["evidence"] == label), key=lambda r: r["started_at"])
        for sent in rows:
            if (sent["method"], sent["path"]) == ("POST", "/api/goals/objectives") and sent["status"] in (200, 201):
                later = [r for r in rows if r["started_at"] > sent["at"] and r["method"] != "GET"]
                out.append({"evidence": label, "objective_at": sent["at"], "submitter": sent["user_id"],
                            "by_submitter": [r for r in later if r["user_id"] == sent["user_id"]],
                            "by_others": [r for r in later if r["user_id"] != sent["user_id"]]})
    return out


def export(query, config, files, identity):
    tables = collect(query)
    if not tables["workflow_runs"] or not tables["audit_events"]:
        raise SystemExit("The journey left no run or event log to export")
    driver = {Path(f).name: read_driver(f) for f in files}
    record = {**identity, "synthetic": True, "m1_certified": False,
              "row_counts": {name: len(rows) for name, rows in tables.items()},
              "all_table_counts": query(COUNTS), "absent_tables": [t for t in OPTIONAL if t not in tables],
              "tables": redact(tables), "driver": redact(driver),
              "requests_after_objective": redact(after_objective(driver.get("raw-requests.jsonl", []))),
              "scenario_criteria": {name: case["s2"] for name, case in driver.items()
                                    if isinstance(case, dict) and isinstance(case.get("s2"), dict)}}
    text = json.dumps(record, indent=1, sort_keys=True, default=str)
    assert_clean(text, config)
    return text + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("config", "journey", "sha", "tree", "out"):
        parser.add_argument("--" + flag, required=True)
    parser.add_argument("files", nargs="+")
    args = parser.parse_args()
    reader = psql_reader(["docker", "exec", "-e", "PGOPTIONS=-cdefault_transaction_read_only=on",
                          "supabase_db_stack", "psql", "-h", "/var/run/postgresql", "-U", "postgres", "-d", "postgres"])
    text = export(reader, json.loads(Path(args.config).read_text()), args.files,
                  {"journey": args.journey, "candidate": args.sha, "tree": args.tree})
    Path(args.out).write_text(text)
