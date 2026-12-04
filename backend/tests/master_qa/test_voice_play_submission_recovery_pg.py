"""Offline proof of read-only restart reconciliation with canonical Play rows.

No live offer, dispatch retry, migration, or new execution entry point is
enabled here. A missing or uncertain correlation does not authorize a retry.
"""
from dataclasses import dataclass, replace
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest

from app.services.core_partial_play_outcome import _exact_environment_id
from app.workflows import repository
from tests.db.pg_harness import requires_pg
from tests.db.test_domain_event_outbox_pg import ORG, USER
from tests.master_qa.canonical_pg_repository import PgRepositoryClient, canonical_pg_cluster

pytestmark = requires_pg


@dataclass(frozen=True)
class _Submission:
    org: str
    actor: str
    environment_id: str
    environment_name: str
    conversation: str
    play_run: str
    workflow: str


def _read_existing(pg, scope):
    """Fixture reader: observe only; never manufacture approval or start a run."""
    if _exact_environment_id(PgRepositoryClient(pg), org_id=scope.org,
                             name=scope.environment_name, pinned_id=scope.environment_id) is None:
        return ("unresolved", None)
    with psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres") as c:
        rows = c.execute("""
            SELECT r.id::text, r.status, r.approval_status
              FROM public.workflow_runs r
              JOIN public.play_runs p ON p.id::text=r.parameters#>>'{play,run_id}'
               AND p.org_id=r.org_id AND p.created_by=r.triggered_by
              JOIN public.environments e ON e.id=r.environment_id AND e.org_id=r.org_id
             WHERE p.id=%s AND p.org_id=%s AND p.created_by=%s
               AND p.metadata->>'conversation_id'=%s
               AND e.id=%s AND e.name=%s AND e.is_active IS TRUE AND r.environment=e.name
               AND r.workflow_id=%s AND r.run_type='execute'
               AND r.parameters#>>'{play,execution_authority}'='canonical_workflow_runtime'
               AND p.play_key=r.parameters#>>'{play,key}'
             LIMIT 2
        """, (scope.play_run, scope.org, scope.actor, scope.conversation, scope.environment_id,
              scope.environment_name, scope.workflow)).fetchall()
    if len(rows) != 1:
        return ("unresolved", None)
    run_id, status, approval = rows[0]
    if status == approval == "pending_approval":
        return ("awaiting_approval", run_id)
    # This slice does not interpret or repair other lifecycle states.
    return ("unresolved", None)


@pytest.fixture
def submission(monkeypatch):
    with canonical_pg_cluster() as pg:
        env_id, wf, play, conversation = map(str, (uuid4(), uuid4(), uuid4(), uuid4()))
        pg.psql("""
            CREATE TABLE public.environments (
                id uuid PRIMARY KEY, org_id uuid NOT NULL, name text NOT NULL,
                is_active boolean NOT NULL DEFAULT true, UNIQUE(org_id,name)
            );
            ALTER TABLE public.workflow_runs ADD COLUMN environment_id uuid
                REFERENCES public.environments(id) ON DELETE SET NULL;
        """)
        client = PgRepositoryClient(pg)
        client.table("environments").insert(dict(id=env_id, org_id=ORG, name="synthetic", is_active=True)).execute()
        client.table("workflows").insert(dict(id=wf, org_id=ORG, name="Play restart fixture")).execute()
        client.table("play_runs").insert(dict(
            id=play, org_id=ORG, created_by=USER, status="running", play_key="sales-review",
            workflow_run_ids=[], metadata={"conversation_id": conversation},
        )).execute()
        # Reuse the existing opt-in environment binding in the canonical writer
        # in this disposable fixture only; no production settings are touched.
        monkeypatch.setattr("app.config.get_settings", lambda: SimpleNamespace(
            app_env="test", core_partial_play_step_outcomes_enabled=True,
            nexus_durable_core_handoff_enabled=False,
        ))
        yield pg, _Submission(ORG, USER, env_id, "synthetic", conversation, play, wf)


def _create(pg, scope):
    r = repository.create_execute_run(
        PgRepositoryClient(pg), scope.org, scope.workflow, scope.actor,
        {"steps": []}, {"play": {
            "key": "sales-review", "run_id": scope.play_run, "execution_authority": "canonical_workflow_runtime",
        }},
        "offline-play-submission", "pending_approval", "pending_approval", 1, ["admin"],
        environment_name=scope.environment_name,
    )
    assert r["environment_id"] == scope.environment_id
    return r["id"]


def test_submission_restart_before_and_after_canonical_workflow_commit(submission):
    pg, scope = submission
    assert _read_existing(pg, scope) == ("unresolved", None)
    assert pg.value("SELECT count(*) FROM public.workflow_runs") == "0"
    run_id = _create(pg, scope)
    # The workflow is committed; the later play_runs workflow ID projection
    # never ran. Read through new independent connections without resubmitting.
    assert pg.value("SELECT workflow_run_ids FROM public.play_runs") == "[]"
    assert _read_existing(pg, scope) == ("awaiting_approval", run_id)
    assert _read_existing(pg, scope) == ("awaiting_approval", run_id)
    assert pg.value("SELECT count(*) FROM public.workflow_runs") == "1"
    assert pg.value("SELECT count(*) FROM public.run_approvals") == "0"
    assert pg.value("SELECT count(*) FROM public.domain_event_outbox") == "0"


@pytest.mark.parametrize("field", ["org", "actor", "environment_id", "conversation", "workflow"])
def test_restart_requires_original_submission_scope(submission, field):
    pg, scope = submission
    _create(pg, scope)
    assert _read_existing(pg, replace(scope, **{field: str(uuid4())})) == ("unresolved", None)


def test_restart_does_not_adopt_same_named_recreated_environment(submission):
    pg, scope = submission
    _create(pg, scope)
    c = PgRepositoryClient(pg)
    with psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres") as tx:
        assert tx.execute("DELETE FROM public.environments WHERE id=%s", (scope.environment_id,)).rowcount == 1
    replacement = str(uuid4())
    c.table("environments").insert(dict(id=replacement, org_id=scope.org, name=scope.environment_name,
                                       is_active=True)).execute()
    assert _read_existing(pg, scope) == ("unresolved", None)
    assert _read_existing(pg, replace(scope, environment_id=replacement)) == ("unresolved", None)
    assert pg.value("SELECT count(*) FROM public.workflow_runs") == "1"


def test_restart_never_selects_between_duplicate_correlations(submission):
    pg, scope = submission
    assert _create(pg, scope) != _create(pg, scope)
    assert _read_existing(pg, scope) == ("unresolved", None)
    assert pg.value("SELECT count(*) FROM public.run_approvals") == "0"


def test_restart_rejects_deactivated_environment(submission):
    pg, scope = submission
    _create(pg, scope)
    PgRepositoryClient(pg).table("environments").update({"is_active": False}).eq(
        "id", scope.environment_id,
    ).execute()
    assert _read_existing(pg, scope) == ("unresolved", None)
    assert pg.value("SELECT count(*) FROM public.workflow_runs") == "1"
    assert pg.value("SELECT count(*) FROM public.run_approvals") == "0"


@pytest.fixture
def unreserved_submission(submission):
    pg, scope = submission
    with psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres") as tx:
        assert tx.execute("DELETE FROM public.play_runs WHERE id=%s", (scope.play_run,)).rowcount == 1
    return pg, scope


def _reserve(pg, scope, client=None):
    from app.core.durable_insert import insert_once

    if _exact_environment_id(PgRepositoryClient(pg), org_id=scope.org,
                             name=scope.environment_name, pinned_id=scope.environment_id) is None:
        return False, False
    return insert_once(
        client or PgRepositoryClient(pg), "play_runs", {
            "id": scope.play_run, "org_id": scope.org, "created_by": scope.actor,
            "play_key": "sales-review", "status": "pending", "workflow_run_ids": [],
            "metadata": {
                "conversation_id": scope.conversation,
                "environment_id": scope.environment_id,
                "workflow_id": scope.workflow,
                "execution_authority": "canonical_workflow_runtime",
            },
        },
        identity=("org_id", "created_by", "play_key", "metadata"),
    )


def _reserve_then_submit(pg, scope):
    acknowledged, created = _reserve(pg, scope)
    if not acknowledged:
        return ("unresolved", None)
    if created:
        return ("created", _create(pg, scope))
    return _read_existing(pg, scope)


def test_competing_reservations_only_one_enters_canonical_creation(unreserved_submission):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    pg, scope = unreserved_submission
    barrier = Barrier(2)

    def attempt():
        barrier.wait(timeout=5)
        return _reserve_then_submit(pg, scope)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(attempt) for _ in range(2)]
        results = [future.result(timeout=15) for future in futures]
    winner, = [run_id for state, run_id in results if state == "created"]
    loser, = [row for row in results if row[0] != "created"]
    assert loser in {("unresolved", None), ("awaiting_approval", winner)}
    assert _reserve_then_submit(pg, scope) == ("awaiting_approval", winner)
    assert pg.value("SELECT count(*) FROM public.workflow_runs") == "1"
    assert pg.value("SELECT count(*) FROM public.run_approvals") == "0"


def test_reservation_survives_lost_worker_before_workflow_commit(unreserved_submission):
    pg, scope = unreserved_submission
    assert _reserve(pg, scope) == (True, True)
    # Winner stops after reservation, before reaching canonical creation.
    assert _reserve_then_submit(pg, scope) == ("unresolved", None)
    assert pg.value("SELECT count(*) FROM public.play_runs") == "1"
    assert pg.value("SELECT count(*) FROM public.workflow_runs") == "0"


def test_reservation_reconciles_after_commit_without_play_projection(unreserved_submission):
    pg, scope = unreserved_submission
    assert _reserve(pg, scope) == (True, True)
    run_id = _create(pg, scope)
    assert pg.value("SELECT workflow_run_ids FROM public.play_runs") == "[]"
    assert _reserve_then_submit(pg, scope) == ("awaiting_approval", run_id)
    assert pg.value("SELECT count(*) FROM public.workflow_runs") == "1"
    assert pg.value("SELECT count(*) FROM public.run_approvals") == "0"
    assert pg.value("SELECT count(*) FROM public.domain_event_outbox") == "0"


def test_reservation_ack_loss_cannot_authorize_a_fresh_dispatch(unreserved_submission):
    pg, scope = unreserved_submission

    class LostReply:
        def table(self, name):
            real = PgRepositoryClient(pg).table(name)

            class InsertThenLoseReply:
                def insert(self, row):
                    real.insert(row)
                    return self

                def execute(self):
                    real.execute()
                    raise TimeoutError("fixture drops the acknowledgement after commit")

            return InsertThenLoseReply()

    with pytest.raises(TimeoutError, match="after commit"):
        _reserve(pg, scope, LostReply())
    assert _reserve_then_submit(pg, scope) == ("unresolved", None)
    assert pg.value("SELECT count(*) FROM public.play_runs") == "1"
    assert pg.value("SELECT count(*) FROM public.workflow_runs") == "0"


def test_conflicting_reservation_identity_is_not_acknowledged(unreserved_submission):
    pg, scope = unreserved_submission
    assert _reserve(pg, scope) == (True, True)
    for field in ("actor", "conversation", "workflow"):
        conflicting = replace(scope, **{field: str(uuid4())})
        assert _reserve(pg, conflicting) == (False, False)
        assert _reserve_then_submit(pg, conflicting) == ("unresolved", None)
    assert pg.value("SELECT count(*) FROM public.play_runs") == "1"
    assert pg.value("SELECT count(*) FROM public.workflow_runs") == "0"
