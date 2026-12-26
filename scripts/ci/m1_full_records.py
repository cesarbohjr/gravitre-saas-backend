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
            "conversation_messages", "session_messages")
SECRET_KEY = re.compile(r"token|secret|passw|authorization|api_?key|credential|cookie|jwt|private_?key", re.I)
PATTERNS = (
    (re.compile(r"eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]*"), "[jwt]"),
    (re.compile(r"(?i)\bbearer\s+[\w.~+/=-]{8,}"), "[bearer]"),
    (re.compile(r"\b(?:sk|sbp|ghp|ghs|xox[a-z])[-_][\w-]{12,}"), "[key]"),
    (re.compile(r"(?i)\b(postgres(?:ql)?|https?|redis)://[^\s/@\"']+@"), r"\1://[credentials]@"),
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "[address]"),
)


def redact(value, key=""):
    if isinstance(value, dict):
        return {redact(k): redact(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v, key) for v in value]
    if isinstance(value, str):
        if SECRET_KEY.search(key):
            return "[redacted]" if value else value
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


def export(query, config, files, identity):
    tables = collect(query)
    if not tables["workflow_runs"] or not tables["audit_events"]:
        raise SystemExit("The journey left no run or event log to export")
    record = {**identity, "synthetic": True, "m1_certified": False,
              "row_counts": {name: len(rows) for name, rows in tables.items()},
              "tables": redact(tables),
              "driver": {Path(f).name: redact(json.loads(Path(f).read_text())) for f in files}}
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
