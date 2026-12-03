"""Offline-only consumer of Core's original terminal outbox event."""
import asyncio
import subprocess
import sys

import psycopg
from psycopg.rows import dict_row


_CHILD = r"""
import os
from pathlib import Path
import sys

import psycopg

from app.services import domain_events as de
from app.services.nexus_trusted_outcome_recorder import record_trusted_play_action
from tests.db.pg_harness import Pg
from tests.db.test_domain_event_outbox_pg import _PsqlRpcClient
from tests.master_qa.nexus_recorder_owner_proof import run_guarded_fixture_writer

host, port, mode, expected_receipt = sys.argv[1:]
pg = Pg(Path("."), [])
pg.host, pg.port = host, port
transport = _PsqlRpcClient(pg)

def consume(_, event):
    assert event["aggregate_type"] == "workflow_run"
    org, run = event["org_id"], event["aggregate_id"]
    # Discover only from the persisted Core link belonging to this outbox
    # aggregate. The worker receives no client-supplied step/environment ID.
    with psycopg.connect(host=host, port=port, dbname="postgres", user="postgres") as cx:
        row, = cx.execute(
            '''
            SELECT l.environment_id::text, l.environment, l.step_row_id::text, l.receipt_id::text
            FROM public.core_governed_decision_links l
            JOIN public.workflow_runs r ON r.id=l.run_id AND r.org_id=l.org_id
            WHERE l.org_id=%s AND l.run_id=%s AND r.status='completed'
              AND l.qa_actioned_recorder='receipt'
            ''', (org, run),
        ).fetchall()
    env_id, label, step, receipt = row
    assert receipt == expected_receipt  # assertion only; not a lookup input
    args = (org, env_id, label, run, step, receipt)
    def record(client):
        return record_trusted_play_action(client, org_id=org, environment_id=env_id,
                                          environment=label, receipt_id=receipt)
    status, outcome = run_guarded_fixture_writer(pg, args, "receipt", record)
    assert status == "owned" and outcome
    if mode == "crash":
        # Receipt transaction was committed by the context manager above.
        # Exit before the relay learns whether this handler returned.
        os._exit(86)
    assert mode == "recover"
    print(outcome, flush=True)
    assert transport.rpc("complete_domain_event", {
        "p_id": event["id"], "p_worker": "qa-recorder-crash",
        "p_delivered_handlers": ["qa_exact_actioned"],
    }).execute().data is False

if mode != "inactive":
    de.register_domain_event_handler(de.EVENT_EXECUTION_OUTCOME_FINALIZED, "qa_exact_actioned", consume)
result = de.DomainEventRelay(transport, worker_id="qa-recorder-" + mode).run_once()
if mode == "recover":
    assert (result.claimed, result.delivered, result.errors) == (1, 1, [])
else:
    assert mode in {"inactive", "busy", "drained"} and result.claimed == 0
"""


async def prove_recorder_before_terminal_ack(pg, *, org, run_id, receipt_id):
    """Use the original trigger-created row without manually replaying it."""
    opts = dict(host=pg.host, port=pg.port, dbname="postgres", user="postgres")
    def read_outbox():
        with psycopg.connect(**opts, row_factory=dict_row) as cx:
            row, = cx.execute("""
                SELECT e.id,e.status,e.attempts,e.lease_owner,e.delivered_handlers,e.delivered_at,
                       r.parameters->>'outcome_finalized' AS run_finalized
                  FROM public.domain_event_outbox e
                  JOIN public.workflow_runs r ON r.id::text=e.aggregate_id AND r.org_id=e.org_id
                 WHERE e.event_type='execution.outcome_finalized' AND e.org_id=%s AND r.id=%s
            """, (org, run_id)).fetchall()
            return row

    def actioned():
        with psycopg.connect(**opts) as cx:
            return cx.execute("""
                SELECT e.id::text FROM public.nexus_trusted_play_outcome_links l
                JOIN public.intelligence_outcome_events e ON e.id=l.actioned_id
                WHERE l.receipt_id=%s AND e.org_id=%s AND e.workflow_run_id=%s
                  AND e.metadata->>'verification_state'='ACTIONED'
                  AND e.metadata->'verified'='false'::jsonb
            """, (receipt_id, org, run_id)).fetchall()

    def child(mode, code=0):
        result = subprocess.run(
            [sys.executable, "-c", _CHILD, pg.host, str(pg.port), mode, receipt_id],
            capture_output=True, text=True, timeout=24,
        )
        assert result.returncode == code, (mode, result.returncode, result.stderr)
        return result.stdout.strip()

    first = read_outbox()
    assert first["status"] == "pending" and first["attempts"] == 0 and first["run_finalized"] == "true"
    assert actioned() == []
    await asyncio.to_thread(child, "inactive")
    assert read_outbox() == first and actioned() == []
    await asyncio.to_thread(child, "crash", 86)
    (action_id,), = actioned()
    leased = read_outbox()
    assert (leased["status"], leased["attempts"], leased["lease_owner"]) == ("processing", 1, "qa-recorder-crash")
    assert leased["delivered_handlers"] == [] and leased["delivered_at"] is None
    await asyncio.to_thread(child, "busy")
    assert read_outbox() == leased and actioned() == [(action_id,)]
    # Expire only the crash worker's disposable lease. Claim, fencing and
    # acknowledgement still run through the original production RPCs.
    with psycopg.connect(**opts) as cx:
        assert cx.execute("""
            UPDATE public.domain_event_outbox SET lease_expires_at=now()-interval '1 second'
            WHERE id=%s AND status='processing' AND lease_owner='qa-recorder-crash'
        """, (first["id"],)).rowcount == 1
    assert await asyncio.to_thread(child, "recover") == action_id
    settled = read_outbox()
    assert (settled["id"], settled["status"], settled["attempts"], settled["lease_owner"]) == (
        first["id"], "delivered", 2, None,
    )
    assert settled["delivered_handlers"] == ["qa_exact_actioned"] and settled["delivered_at"]
    await asyncio.to_thread(child, "drained")
    assert read_outbox() == settled and actioned() == [(action_id,)]
    assert pg.value("SELECT count(*) FROM public.nexus_pending_verified_receipt_evidence") == "0"
    return action_id
