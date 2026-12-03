"""Offline bridge exercise using Core's real legacy ACTIONED builder."""
from datetime import datetime, timezone

from psycopg.rows import dict_row

from app.services.connector_output_refs import collect_connector_output_refs
from app.services.execution_outcome import ExecutionOutcomeEvent, _record_play_actioned_result
from tests.master_qa.canonical_pg_repository import PgTable

_RESOLVE = "SELECT public.qa_resolve_step_actioned_owner(%s,%s,%s,%s,%s)"
_GUARD = "SELECT public.qa_guard_actioned_recorder(%s,%s,%s,%s,%s,%s,%s)"


def record_owned_legacy_step(pg, cx, scope):
    """Run inside the caller's transaction; unresolved never means legacy."""
    org, _, _, run, step = scope
    route = cx.execute(_RESOLVE, scope).fetchone()[0]
    if route is None:
        return "deferred", None
    if route["owner"] != "legacy":
        return "excluded", None
    receipt = route["receipt_id"]
    # Match receipt-first ordering of the existing guarded writer. Re-resolve
    # under lock so a speculative preread cannot authorize either route.
    if not cx.execute("""
        SELECT id FROM public.write_invoke_idempotency
        WHERE id=%s AND org_id=%s AND authority_run_id=%s FOR UPDATE
    """, (receipt, org, run)).fetchone():
        return "deferred", None
    if cx.execute(_RESOLVE, scope).fetchone()[0] != route:
        return "deferred", None
    gate = cx.execute(_GUARD, (*scope, receipt, "legacy")).fetchone()[0]
    if gate != "owned":
        return gate, None
    prior, = cx.execute("""
        SELECT qa_legacy_actioned_id::text FROM public.core_governed_decision_links
        WHERE org_id=%s AND run_id=%s AND step_row_id=%s AND receipt_id=%s
    """, (org, run, step, receipt)).fetchone()
    if prior:
        return "replay", prior
    with cx.cursor(row_factory=dict_row) as cursor:
        stored = cursor.execute("""
            SELECT s.*, r.workflow_id, r.status AS run_status
            FROM public.workflow_steps s JOIN public.workflow_runs r ON r.id=s.run_id AND r.org_id=s.org_id
            WHERE s.org_id=%s AND s.run_id=%s AND s.id=%s
            FOR SHARE OF s,r
        """, (org, run, step)).fetchone()
    status = stored["run_status"]
    if status not in {"completed", "partial_success", "flagged_for_review"}:
        return "deferred", None
    inserted = []

    class OutcomeTable(PgTable):
        def execute(self):
            result = super().execute()
            assert self.verb == "insert" and len(result.data) == 1
            inserted.append(result.data[0])
            return result

    class RecorderClient:
        def table(self, name):
            assert name in {"workflow_runs", "intelligence_outcome_events"}
            adapter = OutcomeTable if name == "intelligence_outcome_events" else PgTable
            return adapter(pg, name, connection=cx)

    event = ExecutionOutcomeEvent(
        org_id=org, run_id=run, workflow_id=str(stored["workflow_id"]), status=status,
        source="workflow", metadata={"connector_output_refs": collect_connector_output_refs([stored])},
    )
    assert _record_play_actioned_result(RecorderClient(), event, status, datetime.now(timezone.utc).isoformat())
    created, = inserted
    assert created["metadata"]["verification_state"] == "ACTIONED"
    assert created["metadata"].get("nexus_core_receipt_id") is None
    updated = cx.execute("""
        UPDATE public.core_governed_decision_links SET qa_legacy_actioned_id=%s
        WHERE org_id=%s AND run_id=%s AND step_row_id=%s AND receipt_id=%s
          AND qa_actioned_recorder='legacy' AND qa_legacy_actioned_id IS NULL
    """, (created["id"], org, run, step, receipt))
    assert updated.rowcount == 1
    return "recorded", created["id"]
