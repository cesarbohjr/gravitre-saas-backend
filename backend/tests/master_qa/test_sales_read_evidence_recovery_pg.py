"""Core diagnostic evidence remains bounded across a disposable PostgreSQL restart."""

from app.workflows.sales_growth_recipe import diagnose_authenticated_sales_run
from tests.db.pg_harness import requires_pg
from tests.master_qa.test_authenticated_sales_run_diagnosis_pg import ORG_A, RUN, SqlClient, db

pytestmark = requires_pg


def _diagnosis(database):
    response = diagnose_authenticated_sales_run(
        client=SqlClient(database), org_id=ORG_A, environment_name="synthetic", run_id=RUN,
    )
    assert response["runStatus"] == "completed"
    diagnosis = response["diagnosis"]
    assert diagnosis["business_outcome"] == "NOT_MEASURED"
    assert diagnosis["recommended_writes"] == []
    assert diagnosis["execution_status"] == "READ_DIAGNOSTIC_ONLY"
    return diagnosis


def _restart(database):
    before = database.value("SELECT pg_postmaster_start_time()::text")
    database.psql("CHECKPOINT")
    database.restart()
    assert database.value("SELECT pg_postmaster_start_time()::text") != before


def test_completed_run_with_partial_provider_page_stays_unknown_after_database_restart(db):
    db.psql("""
        UPDATE public.workflow_steps
        SET output_snapshot = jsonb_set(output_snapshot, '{coverage,complete}', 'false'::jsonb)
        WHERE step_id='sales-evidence-1'
    """)
    before = _diagnosis(db)
    assert before["status"] == "INSUFFICIENT_VERIFIED_EVIDENCE"
    assert before["observations"] == []
    assert [item["status"] for item in before["findings"]] == ["PARTIAL_READ_NO_TOTAL"]
    _restart(db)
    assert _diagnosis(db) == before
    assert db.value("SELECT count(*) FROM public.workflow_steps") == "1"


def test_complete_provider_observation_retains_original_evidence_and_never_becomes_outcome(db):
    before = _diagnosis(db)
    assert before["status"] == "OBSERVATIONS_AVAILABLE"
    assert len(before["observations"]) == 1
    observation = before["observations"][0]
    assert observation["metric_key"] == "deals_record_count"
    assert observation["source_record_id"] == f"{RUN}:sales-evidence-1:deals:complete-census"
    assert observation["value"] == 1.0
    _restart(db)
    assert _diagnosis(db) == before
    assert db.value("SELECT count(*) FROM public.workflow_runs") == "1"
    assert db.value("SELECT count(*) FROM public.workflow_steps") == "1"
