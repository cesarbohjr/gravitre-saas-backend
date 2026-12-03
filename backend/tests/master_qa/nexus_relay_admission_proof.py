"""Offline-only bridge from the existing outbox to dark evidence admission.

The subscriber and its SQL lookup belong only to this disposable fixture. The
test does not register an application handler, choose a production recorder,
or update a planner. PostgreSQL and the relay's lease/ack RPCs are real.
"""
import asyncio
import json
import subprocess
import sys

import psycopg


_PROGRAM = """
import os
from pathlib import Path
import sys

import psycopg
from psycopg.rows import dict_row

from app.services import domain_events as de
from app.services.core_governed_decision_repository import DecisionScope
from app.services.nexus_verified_receipt_evidence import admit_verified_receipt_evidence
from tests.db.pg_harness import Pg
from tests.db.test_domain_event_outbox_pg import _PsqlRpcClient
from tests.master_qa.canonical_pg_repository import PgRepositoryClient

host, port, mode, event_id, receipt_id, measured_id = sys.argv[1:]
pg = Pg(Path("."), [])
pg.host, pg.port = host, port
relay_client = _PsqlRpcClient(pg)
evidence_client = PgRepositoryClient(pg)

def consume(_, event):
    assert str(event["id"]) == event_id
    assert event["aggregate_type"] == "workflow_run"
    # Only the durable outbox aggregate is used for discovery. The fixture's
    # SQL observer has database-owner reads; the real admission RPC still
    # authorizes and revalidates the result as service_role.
    with psycopg.connect(host=host, port=port, dbname="postgres", user="postgres",
                         row_factory=dict_row) as cx:
        row, = cx.execute(
            '''
            SELECT l.org_id::text AS org_id, l.environment, l.consumer,
                   l.policy_version, l.segment_key, l.selected_key,
                   l.environment_id::text AS environment_id,
                   l.receipt_id::text AS receipt_id, m.id::text AS measured_id
              FROM public.core_governed_decision_links l
              JOIN public.nexus_trusted_play_outcome_links a ON a.receipt_id = l.receipt_id
              JOIN public.intelligence_outcome_events m ON m.org_id = l.org_id
               AND m.workflow_run_id = l.run_id
               AND m.metadata->>'verified_from_actioned_outcome_id' = a.actioned_id::text
             WHERE l.org_id = %s AND l.run_id = %s
               AND m.outcome_event = 'play_business_result'
               AND m.metadata->>'metric_key' = 'qualified_leads'
            ''', (event["org_id"], event["aggregate_id"]),
        ).fetchall()
    args = {k: row.pop(k) for k in ("environment_id", "receipt_id", "measured_id")}
    assert args["receipt_id"] == receipt_id and args["measured_id"] == measured_id
    result = admit_verified_receipt_evidence(evidence_client, DecisionScope(**row), **args)
    if mode == "crash":
        assert result == "admitted", result
        # Commit is already visible in the separate evidence-client connection.
        # Leave the handler before it returns or the relay calls its ack RPC.
        os._exit(84)
    assert mode == "recover" and result == "duplicate", result
    assert event["lease_owner"] == "qa-nexus-recover"
    assert relay_client.rpc("complete_domain_event", {
        "p_id": event["id"], "p_worker": "qa-nexus-crash",
        "p_delivered_handlers": ["qa_nexus_evidence_admission"],
    }).execute().data is False

if mode != "inactive":
    de.register_domain_event_handler(
        de.EVENT_EXECUTION_OUTCOME_FINALIZED, "qa_nexus_evidence_admission", consume,
    )
r = de.DomainEventRelay(relay_client, worker_id="qa-nexus-" + mode).run_once()
if mode == "recover":
    assert (r.claimed, r.delivered, r.retried, r.lease_lost, r.errors) == (1, 1, 0, 0, [])
else:
    assert mode in {"inactive", "busy", "drained"} and r.claimed == 0, r.as_dict()
"""


async def prove_admission_before_relay_ack(pg, *, org, run_id, receipt_id, measured_id):
    """Replay the existing terminal row and kill the subscriber after commit."""
    connect = dict(host=pg.host, port=pg.port, dbname="postgres", user="postgres")
    with psycopg.connect(**connect) as cx:
        (event_id, initial_attempts), = cx.execute(
            """UPDATE public.domain_event_outbox
                  SET status='pending', available_at=now(), delivered_at=NULL,
                      delivered_handlers='{}'::text[]
                WHERE org_id=%s AND aggregate_id=%s AND status='delivered'
                  AND event_type='execution.outcome_finalized'
            RETURNING id, attempts""", (org, run_id),
        ).fetchall()

    def run_child(mode, expected):
        result = subprocess.run(
            [sys.executable, "-c", _PROGRAM, pg.host, str(pg.port), mode,
             str(event_id), receipt_id, measured_id],
            capture_output=True, text=True, timeout=24,
        )
        assert result.returncode == expected, (mode, result.returncode, result.stderr)

    def outbox():
        return json.loads(pg.value(
            "SELECT row_to_json(e) FROM public.domain_event_outbox e WHERE id=" + str(event_id)
        ))

    def admitted_rows():
        return json.loads(pg.value(
            "SELECT coalesce(json_agg(row_to_json(e)), '[]') "
            "FROM public.nexus_pending_verified_receipt_evidence e"
        ))

    pending = outbox()
    assert pending["status"] == "pending" and admitted_rows() == []
    await asyncio.to_thread(run_child, "inactive", 0)
    assert outbox() == pending and admitted_rows() == []
    await asyncio.to_thread(run_child, "crash", 84)
    (staged,) = admitted_rows()
    assert (staged["receipt_id"], staged["measured_id"]) == (receipt_id, measured_id)
    interrupted = outbox()
    assert interrupted["status"] == "processing" and interrupted["lease_owner"] == "qa-nexus-crash"
    assert interrupted["attempts"] == initial_attempts + 1
    assert interrupted["delivered_handlers"] == [] and interrupted["delivered_at"] is None
    await asyncio.to_thread(run_child, "busy", 0)
    assert outbox() == interrupted and admitted_rows() == [staged]

    # Move the disposable lease clock only. Real claim SQL handles the expiry.
    with psycopg.connect(**connect) as cx:
        assert cx.execute(
            "UPDATE public.domain_event_outbox SET lease_expires_at=now()-interval '1 second' "
            "WHERE id=%s AND status='processing' AND lease_owner='qa-nexus-crash'",
            (event_id,),
        ).rowcount == 1
    await asyncio.to_thread(run_child, "recover", 0)
    settled = outbox()
    assert settled["event_id"] == interrupted["event_id"]
    assert settled["attempts"] == initial_attempts + 2
    assert settled["status"] == "delivered" and settled["lease_owner"] is None
    assert settled["delivered_at"] and settled["delivered_handlers"] == ["qa_nexus_evidence_admission"]
    await asyncio.to_thread(run_child, "drained", 0)
    assert outbox() == settled and admitted_rows() == [staged]
