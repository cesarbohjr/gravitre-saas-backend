"""Use one exact Nexus receipt/consent migration chain across joined PostgreSQL gates."""
from tests.db.pg_harness import MIGRATIONS


NEXUS_JOINED_EVIDENCE_MIGRATIONS = (
    "20261203015033_nexus_verified_receipt_evidence.sql",
    "20261203015800_nexus_trusted_outcome_consent.sql",
    "20261203022600_nexus_pin_exact_consent.sql",
    "20261203081607_nexus_verify_observed_model_call.sql",
    "20261203083826_nexus_order_provider_retention_lock.sql",
    "20261204100000_nexus_admission_observed_time.sql",
    "20261204100500_nexus_require_recorder_owned_admission.sql",
    "20261204101000_nexus_preserve_recorder_replay_provenance.sql",
    "20261204101500_nexus_snapshot_pinned_consent_window.sql",
    "20261204102500_nexus_admit_only_accounted_recipe_outcomes.sql",
    "20261204103000_nexus_require_exact_causal_measurement.sql",
    "20261204103500_nexus_retained_receipt_replay_claims.sql",
    "20261204104000_nexus_preserve_core_objective_and_retention_order.sql",
    "20261208051000_deny_offline_objective_learning_admission.sql",
)
LATEST_NEXUS_JOINED_EVIDENCE_MIGRATION = NEXUS_JOINED_EVIDENCE_MIGRATIONS[-1]


def install_nexus_joined_evidence_schema(pg):
    """Load the current authority on a disposable Core substrate."""
    log_sql = (MIGRATIONS / "20260429013000_ai_services_layer.sql").read_text()
    pg.psql(log_sql.split("CREATE TABLE IF NOT EXISTS decisions", 1)[0])
    pg.psql("ALTER TABLE public.model_calls ADD COLUMN agent_id uuid, ADD COLUMN trained_model_id uuid, "
            "ADD COLUMN trained_model_version integer, ADD COLUMN used_fallback boolean DEFAULT false; "
            "GRANT SELECT, INSERT, UPDATE ON public.model_calls TO service_role;")
    # Fail loudly when a new admission definition lands without the fixture
    # adopting it. An older function can pass a superficial raw-input rejection.
    admission_signatures = (
        "CREATE FUNCTION public.admit_nexus_verified_receipt_evidence(",
        "CREATE OR REPLACE FUNCTION public.admit_nexus_verified_receipt_evidence(",
    )
    admission_definitions = {
        source.name for source in MIGRATIONS.glob("*.sql")
        if any(source_line.startswith(admission_signatures)
               for source_line in source.read_text().splitlines())
    }
    assert admission_definitions <= set(NEXUS_JOINED_EVIDENCE_MIGRATIONS), (
        admission_definitions - set(NEXUS_JOINED_EVIDENCE_MIGRATIONS)
    )
    for migration in NEXUS_JOINED_EVIDENCE_MIGRATIONS:
        pg.psql((MIGRATIONS / migration).read_text())


def prove_direct_voice_outcome_cannot_learn(pg, *, org_id, environment_id, run_id):
    """Check the same verified direct write all the way through the current dark gate."""
    from dataclasses import replace

    import psycopg

    from app.services.core_governed_decision_repository import DecisionScope, read_settled_decision
    from app.services.nexus_trusted_outcome_recorder import record_trusted_play_action
    from app.services.nexus_verified_receipt_evidence import admit_verified_receipt_evidence
    from tests.master_qa.canonical_pg_repository import PgRepositoryClient

    with psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres") as db:
        (receipt_id,), = db.execute(
            "SELECT id FROM public.write_invoke_idempotency WHERE org_id=%s AND status='completed'",
            (org_id,),
        ).fetchall()
        (outcome_id,), = db.execute(
            "SELECT id FROM public.intelligence_outcome_events WHERE org_id=%s AND workflow_run_id=%s",
            (org_id, run_id),
        ).fetchall()
        db.execute(
            "INSERT INTO public.nexus_scoped_llm_state VALUES "
            "(%s,'model-selector','v2','sales:objective_review','llm:standard',5,0,1,now()+interval '1 hour')",
            (environment_id,),
        )

    client = PgRepositoryClient(pg)
    scope = DecisionScope(org_id, "synthetic", "model-selector", "v2", "sales:objective_review", "llm:standard")
    receipt = str(receipt_id)
    planner_query = "SELECT jsonb_agg(to_jsonb(s) ORDER BY strategy_key)::text FROM public.nexus_scoped_llm_state s"
    original_state = pg.value(planner_query)
    assert original_state
    assert pg.value("SELECT count(*) FROM public.core_governed_decision_links") == "0"
    assert read_settled_decision(client, scope, receipt_id=receipt, environment_id=environment_id) is None
    assert record_trusted_play_action(
        client, org_id=org_id, environment_id=environment_id, environment=scope.environment, receipt_id=receipt,
    ) is None
    for candidate in (scope, replace(scope, environment="different-environment")):
        assert admit_verified_receipt_evidence(
            client, candidate, environment_id=environment_id, receipt_id=receipt, measured_id=str(outcome_id),
        ) == "rejected"
    with psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres") as db:
        db.execute("SET LOCAL request.jwt.claim.role = 'service_role'")
        assert db.execute(
            "SELECT public.lock_nexus_learning_eligibility(%s,%s,%s,%s)",
            (org_id, environment_id, scope.environment, receipt_id),
        ).fetchone()[0] is None

    for table in (
        "nexus_trusted_play_outcome_links",
        "nexus_trusted_action_receipt_claims",
        "nexus_measured_evidence_receipt_claims",
        "nexus_pending_verified_receipt_evidence",
    ):
        assert pg.value(f"SELECT count(*) FROM public.{table}") == "0", table
    assert pg.value(planner_query) == original_state
