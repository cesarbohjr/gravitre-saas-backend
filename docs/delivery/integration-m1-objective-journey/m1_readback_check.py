"""Read-only snapshots for the disposable M1 journey.

Take a snapshot at each actual operation boundary. Never manufacture a replay
by taking both snapshots in this module. The CLI only re-evaluates a captured
JSON bundle for diagnostics and cannot certify M1.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def snapshot(db_url: str, org_id: str, provider_snapshot) -> dict[str, Any]:
    import psycopg
    from psycopg.rows import dict_row

    # Read the whole disposable org, not just the expected run. A duplicate
    # receipt or measurement under a new run must be visible to the verdict.
    with psycopg.connect(db_url, row_factory=dict_row) as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        receipts = db.execute("""SELECT id::text, authority_run_id::text, invoke_action, status, idempotency_key,
            claim_generation, dispatch_claim_generation, dispatch_committed_at::text, connector_id::text,
            jsonb_build_object('settlement', result->>'settlement') AS result
            FROM write_invoke_idempotency WHERE org_id=%s ORDER BY id""", (org_id,)).fetchall()
        runs = db.execute("""SELECT id::text, status FROM workflow_runs WHERE org_id=%s ORDER BY id""",
                          (org_id,)).fetchall()
        ledger = db.execute("""SELECT id::text, outcome_event, recommendation_id::text,
            workflow_run_id::text, jsonb_build_object(
                'verification_state', metadata->'verification_state', 'objective_id', metadata->'objective_id',
                'objective_credit_basis', metadata->'objective_credit_basis',
                'governed_receipt', metadata->'governed_receipt',
                'source_record_candidates', metadata->'source_record_candidates',
                'verified_from_actioned_outcome_id', metadata->'verified_from_actioned_outcome_id',
                'verified_result_id', metadata->'verified_result_id', 'metric_key', metadata->'metric_key',
                'counted_in_total', metadata->'counted_in_total', 'delta_value', metadata->'delta_value',
                'claim_key', metadata->'claim_key', 'decision_key', metadata->'decision_key',
                'source_of_record_verified', metadata->'source_of_record_verified',
                'provider_acceptance_is_business_verification', metadata->'provider_acceptance_is_business_verification',
                'verification_method', metadata->'verification_method', 'recorded_at', metadata->'recorded_at',
                'evidence_ids', metadata->'evidence_ids', 'measurement_source', metadata->'measurement_source',
                'recommendation_id', metadata->'recommendation_id') AS metadata
            FROM intelligence_outcome_events
            WHERE org_id=%s AND (metadata ? 'verification_state' OR outcome_event='play_business_result')
            ORDER BY id""", (org_id,)).fetchall()
    return {"provider_writes": provider_snapshot()["writes"], "receipts": receipts, "runs": runs, "ledger": ledger}


if __name__ == "__main__":
    from m1_acceptance import evaluate

    data = json.loads(Path(sys.argv[1]).read_text())
    print(json.dumps(evaluate({**data, "source": "fixture"}), indent=2))
