"""Acts recorded by a database function reach the table the Audit page reads, once (DEC-008)."""
from __future__ import annotations

import re
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg.rows import dict_row

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

MIGRATION = (MIGRATIONS / "20261230155000_audit_copy_of_database_acts.sql").read_text()
COPIED = set(re.findall(r"'((?:goal|objective)\.[a-z_.]+)'", MIGRATION))
TABLES = """
    DO $$ BEGIN CREATE ROLE anon; CREATE ROLE authenticated; CREATE ROLE service_role; EXCEPTION WHEN duplicate_object THEN NULL; END $$;
    CREATE TABLE public.audit_events (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, action text NOT NULL, actor_id uuid NOT NULL,
        resource_type text NOT NULL, resource_id uuid NOT NULL, metadata jsonb, created_at timestamptz NOT NULL DEFAULT now());
    CREATE TABLE public.audit_logs (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, action text NOT NULL, actor_id uuid, actor text,
        resource_type text, resource_id uuid, details jsonb NOT NULL DEFAULT '{}'::jsonb, severity text NOT NULL DEFAULT 'info', created_at timestamptz NOT NULL DEFAULT now());
    GRANT SELECT, INSERT ON public.audit_events, public.audit_logs TO service_role;
"""


def written_by_the_database() -> set[str]:
    found = set()
    for path in MIGRATIONS.glob("*.sql"):
        text = path.read_text()
        for at in re.finditer(r"INSERT INTO (?:public\.)?audit_events\s*\(", text, re.I):
            acts = re.findall(r"'([a-z_]+\.[a-z_.]+)'", text[at.start():at.start() + 400])
            assert acts, f"{path.name} records an act this test can't read"
            found.add(acts[0])
    return found


WAIVED = "objective.nexus_review.not_applicable"
# Code that writes audit_events itself, and why the Audit page does or doesn't show it.
DIRECT = {"app/workflows/audit.py": "writes both", "app/services/objective_single_write.py": "copied: a waived review",
          "app/services/voice_acoustic_signal.py": "not copied on purpose: unvalidated signals from a person's voice"}


def test_every_act_only_the_database_records_is_listed():
    assert written_by_the_database() | {WAIVED} == COPIED


def test_every_direct_write_in_the_application_is_accounted_for():
    root = Path(__file__).resolve().parents[2]
    writes = re.compile(r"""table\(\s*["']audit_events["']\s*\)\s*\.(?:insert|upsert)|insert_once\(\s*\w+,\s*["']audit_events["']""")
    assert {str(p.relative_to(root)) for p in (root / "app").rglob("*.py") if writes.search(p.read_text())} == set(DIRECT)
    text = (root / "app/services/objective_single_write.py").read_text()
    assert f'AUDIT_ACTION = "{WAIVED}"' in text and "write_audit_event" not in text
    assert "voice.acoustic" not in "".join(COPIED)


CONSENT = "objective.continuation_consented"


def test_the_application_writes_only_the_consent_itself():
    """It writes to both tables, so an act it writes must not be copied. It never gives the consent the database's evidence field."""
    app = Path(__file__).resolve().parents[2] / "app"
    named = {p.name: p.read_text() for p in app.rglob("*.py") if any(f'"{act}"' in p.read_text() or f"'{act}'" in p.read_text() for act in COPIED)}
    assert set(named) == {"objective_continuation.py", "objective_intervention_policy.py", "objective_single_write.py"}
    assert "write_audit_event" not in named["objective_intervention_policy.py"]
    calls = re.findall(r"write_audit_event\(client.*?\}\)", named["objective_continuation.py"], re.S)
    assert sum("CONSENT_AUDIT_ACTION" in call for call in calls) == 1 and not any("targetEvidenceFingerprint" in call for call in calls)


@requires_pg
@pytest.mark.parametrize("act", sorted(COPIED))
def test_the_act_is_copied_once_with_its_person_time_and_details(act):
    org, person, thing = uuid4(), uuid4(), uuid4()
    with pg_cluster(TABLES, MIGRATION, MIGRATION) as pg, psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True, row_factory=dict_row) as db:
        db.execute("SET ROLE service_role")
        db.execute("INSERT INTO audit_events (org_id, action, actor_id, resource_type, resource_id, metadata, created_at) VALUES (%s, %s, %s, 'goal', %s, '{\"targetEvidenceFingerprint\": \"f\"}', '2026-12-01')", (org, act, person, thing))
        db.execute("INSERT INTO audit_events (org_id, action, actor_id, resource_type, resource_id) VALUES (%s, 'workflow.run.started', %s, 'workflow_run', %s)", (org, person, thing))
        db.execute("INSERT INTO audit_events (org_id, action, actor_id, resource_type, resource_id, metadata) VALUES (%s, %s, %s, 'goal', %s, '{\"mode\": \"m\"}')", (org, CONSENT, person, thing))  # The application's own.
        kept = db.execute("SELECT id, org_id, action, actor_id, resource_type, resource_id, metadata AS details, created_at FROM audit_events WHERE action = %s AND metadata ? 'targetEvidenceFingerprint'", (act,)).fetchall()
        assert db.execute("SELECT id, org_id, action, actor_id, resource_type, resource_id, details, created_at FROM audit_logs").fetchall() == kept and len(kept) == 1


@requires_pg
def test_a_repeated_waiver_is_copied_once():
    values = (uuid4(), uuid4(), WAIVED, uuid4(), uuid4())
    with pg_cluster(TABLES, MIGRATION) as pg, psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True) as db:
        for _ in range(2):  # As a restarted worker does.
            db.execute("INSERT INTO audit_events (id, org_id, action, actor_id, resource_type, resource_id) VALUES (%s, %s, %s, %s, 'workflow_run', %s) ON CONFLICT (id) DO NOTHING", values)
        assert db.execute("SELECT count(*) FROM audit_logs").fetchone()[0] == 1


@requires_pg
def test_an_act_whose_copy_fails_is_not_recorded_as_done():
    with pg_cluster(TABLES, MIGRATION) as pg, psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True) as db:
        db.execute("ALTER TABLE audit_logs ADD CONSTRAINT no CHECK (action <> 'goal.promoted')")
        with pytest.raises(psycopg.errors.CheckViolation):
            db.execute("INSERT INTO audit_events (org_id, action, actor_id, resource_type, resource_id) VALUES (%s, 'goal.promoted', %s, 'goal', %s)", (uuid4(), uuid4(), uuid4()))
        assert db.execute("SELECT count(*) FROM audit_events").fetchone()[0] == 0
