"""Exercise the actual signed Objective and installed workflow without a live inference call."""
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from psycopg.types.json import Jsonb

from app.ml import workflow_deadline as deadline
from app.ml.training_consent import SETTINGS_KEY, training_disclosure
from app.services import objective_ticket_trigger as admission
from app.services.objective_decision_lineage import plan_decision_id
from tests.db import test_installed_sla_rescue_pg as installed
from tests.db.pg_harness import requires_pg
from tests.db.test_installed_sla_rescue_pg import pack_definition as pack_definition

pytestmark = requires_pg


def permission(db, state):
    disclosure = training_disclosure(deadline.MODEL)
    record = {"state": state, "scope_digest": disclosure["scope_digest"],
              "sharing_scope": disclosure["sharing_scope"], "actor_id": installed.REQUESTER,
              "recorded_at": datetime.now(UTC).isoformat()}
    db.execute("UPDATE organizations SET settings=%s WHERE id=%s",
               (Jsonb({SETTINGS_KEY: {deadline.MODEL: record}}), installed.ORG))


def test_signed_goal_prestart_abstention_and_terminal_timing(monkeypatch):
    # Reuse the installed signed trigger, both approvals and the original interrupted
    # finalization. Observe the authorized reservation just before the run insert.
    original = admission.TicketTrigger.reconnect
    infer = AsyncMock(side_effect=AssertionError("observed-run models cannot score pre-start"))
    monkeypatch.setattr("app.ml.model_catalog.infer_catalog_capability", infer)
    frozen = []
    checked = []

    def capture(trigger, client, claim, **kwargs):
        prior = original(trigger, client, claim, **kwargs)
        assert prior is None and not frozen
        db = client.db
        assert db.execute("SELECT count(*) FROM workflow_runs").fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM workflow_steps").fetchone() == (0,)
        assert db.execute("SELECT sum(writes) FROM fixture_source").fetchone() == (0,)

        def unknown(candidate=claim):
            answer = deadline.capture(client, trigger, candidate)
            assert answer.forecast == "unknown" and answer.option is None

        unknown()
        permission(db, "approved")
        evidence = deadline.capture(client, trigger, claim)
        option = evidence.option
        assert option is not None, "eligible reservation did not yield a frozen option"
        assert evidence.forecast == "unknown"
        assert option.org == installed.ORG and option.workspace == installed.ENV_ID
        assert option.environment == installed.ENVIRONMENT and option.actor == installed.REQUESTER
        assert option.version == str(trigger.scope.version_id) and option.workflow == trigger.event.workflow_id
        assert option.step_count == len(kwargs["definition"]["steps"]) > 0
        assert option.decision == plan_decision_id(org_id=installed.ORG, objective_id=option.goal,
                                                   revision_id=option.revision, step_key=installed.PLAY)
        assert option.permission_at <= option.decision_at < option.deadline_exclusive
        assert option.deadline_exclusive == datetime(option.decision_at.year + 1, 1, 1, tzinfo=UTC)
        assert set(asdict(option)) == {
            "org", "workspace", "environment", "actor", "goal", "revision", "decision", "play_run",
            "installation", "workflow", "version", "run", "permission_scope", "permission_at",
            "decision_at", "deadline_exclusive", "step_count", "input_digest",
        }
        assert deadline.evaluate(client, trigger, claim, evidence) is None
        for field in ("org_id", "environment_id", "revision", "actor_id", "objective_id"):
            unknown(replace(claim, **{field: str(uuid4())}))

        # Each counterfactual rolls back before Core resumes its unchanged insert.
        for statement in (
            "UPDATE organizations SET settings=settings #- '{model_training_consents,workflow_duration_forecaster,scope_digest}'",
            "UPDATE goals SET success_metrics=success_metrics #- '{contract,target,window}'",
            "UPDATE goal_plans SET proposed_steps='[]'",
            "UPDATE environments SET is_active=false",
            "UPDATE workflow_active_versions SET active_version_id=gen_random_uuid()",
            "UPDATE play_installations SET status='paused'",
            "UPDATE organization_members SET role='viewer'",
        ):
            with db.transaction(force_rollback=True):
                assert db.execute(statement).rowcount > 0
                unknown()
        with db.transaction(force_rollback=True):
            permission(db, "revoked")
            unknown()
        frozen.append((trigger, claim, evidence, asdict(option)))
        return prior

    def check(restored, run_id):
        trigger, claim, evidence, before = frozen[0]
        db = restored.db
        option = evidence.option
        assert option.run == run_id
        assert deadline.capture(restored, trigger, claim).option is None
        observed = deadline.evaluate(restored, trigger, claim, evidence)
        assert observed is not None and observed.run == run_id
        start, end, elapsed = db.execute(
            "SELECT created_at, completed_at, completed_at-created_at FROM workflow_runs "
            "WHERE id=%s AND org_id=%s AND environment_id=%s AND workflow_version_id=%s "
            "AND status='completed' AND approval_status='approved'",
            (run_id, option.org, option.workspace, option.version),
        ).fetchone()
        assert option.decision_at <= start < end
        assert (observed.created_at, observed.completed_at, observed.elapsed) == (start, end, elapsed)
        assert elapsed > timedelta(0) and observed.completed_in_window == (end < option.deadline_exclusive)
        for statement in (
            "UPDATE workflow_runs SET completed_at=created_at",
            "UPDATE workflow_runs SET completed_at=now()+interval '1 day'",
            "UPDATE workflow_runs SET workflow_version_id=gen_random_uuid()",
            "UPDATE workflow_runs SET parameters=parameters #- '{play,decision_id}'",
            "UPDATE play_runs SET workflow_run_ids='{}'",
            "UPDATE environments SET is_active=false",
            "UPDATE goal_plans SET proposed_steps='[]'",
        ):
            with db.transaction(force_rollback=True):
                assert db.execute(statement).rowcount == 1
                assert deadline.evaluate(restored, trigger, claim, evidence) is None
        # A run that started before the frozen decision is not this option's run, even
        # with every other field intact and its completion still after its start.
        with db.transaction(force_rollback=True):
            assert db.execute("UPDATE workflow_runs SET created_at=%s WHERE id=%s",
                              (option.decision_at - timedelta(seconds=1), run_id)).rowcount == 1
            assert deadline.evaluate(restored, trigger, claim, evidence) is None
        with db.transaction(force_rollback=True):
            permission(db, "revoked")
            assert deadline.evaluate(restored, trigger, claim, evidence) is None
            permission(db, "approved")
            assert deadline.evaluate(restored, trigger, claim, evidence) is None
        assert deadline.evaluate(restored, trigger, claim, evidence) == observed
        assert asdict(option) == before and evidence.forecast == "unknown"
        checked.append(run_id)

    monkeypatch.setattr(admission.TicketTrigger, "reconnect", capture)
    installed.run_installed_sla_rescue(monkeypatch, interrupt=True, triggered=True, restart=False,
        dated_goal={"statement": "Rescue 10 tickets this year", "metricKey": "tickets_rescued",
                    "definitionConfirmed": True, "target": 10}, after_recovery=check)
    assert len(frozen) == len(checked) == 1
    infer.assert_not_called()


def _observer(host, port, phase, org, actor, environment, workspace, play_run):
    """Fresh interpreter. Only scoped identifiers cross the process boundary."""
    import os

    import psycopg

    from app.workflows.audit import write_audit_event

    with psycopg.connect(host=host, port=int(port), user="postgres", dbname="postgres", autocommit=True) as db, (
            pytest.MonkeyPatch.context()) as patch:
        db.execute("SET request.jwt.claim.role='service_role'")
        client = installed.InstalledClient(db, None)
        infer = AsyncMock(side_effect=AssertionError("no pre-start learner"))
        patch.setattr("app.ml.model_catalog.infer_catalog_capability", infer)
        patch.setattr("app.workflows.audit._schedule_siem_dispatch", lambda *_: None)
        scope = deadline.ObserverScope(org, actor, environment, workspace, play_run)

        if phase in {"volatile", "commit"}:
            trigger, claim, event_id, admitted = deadline._lineage(client, scope)
            frozen = deadline.capture(client, trigger, claim)
            assert frozen.option is not None and frozen.forecast == "unknown"
            assert db.execute("SELECT count(*) FROM workflow_runs").fetchone() == (0,)
            if phase == "volatile":
                infer.assert_not_called()
                os._exit(71)  # Old in-memory capture is lost.
            stamp = deadline.observation_stamp(frozen.option, event_id, admitted)
            assert set(stamp) == {"version", "observed_us", "binding"}
            assert len(stamp["binding"]) == 64
            for _ in range(2):
                assert write_audit_event(client, org, actor, deadline.OBSERVED, "play_run", play_run,
                                         stamp, delivery_id=scope.delivery_id)
            assert deadline.reopen(client, scope, pending=True) == frozen
            infer.assert_not_called()
            os._exit(72)  # The parent has not yet inserted the target workflow.

        if phase == "lost":
            db.execute("SET default_transaction_read_only=on")
            # Same positive recovery requirement as after commit. Only absence
            # of the original stamp is expected here, never a replacement clock.
            deadline._lineage(client, scope)
            assert db.execute("SELECT count(*) FROM audit_events WHERE action=%s",
                              (deadline.OBSERVED,)).fetchone() == (0,)
            assert deadline.reopen(client, scope, pending=True).option is None
            infer.assert_not_called()
            return

        assert phase == "evaluate"
        for statement in (
            "DELETE FROM audit_events WHERE action='workflow.deadline_input_observed'",
            "UPDATE audit_logs SET details='{}' WHERE action='workflow.deadline_input_observed'",
            "UPDATE audit_events SET created_at=now() WHERE action='workflow.deadline_input_observed'",
            "UPDATE domain_event_outbox SET payload=payload-'claim_digest' "
            "WHERE event_type='objective.sla_rescue_requested'",
            "DELETE FROM webhook_event_receipts",
            "UPDATE organization_members SET role='viewer'",
            "UPDATE environments SET is_active=false",
            "UPDATE organizations SET settings='{}'",
            "UPDATE organizations SET settings=jsonb_set(settings,"
            "'{model_training_consents,workflow_duration_forecaster,state}', '\"revoked\"')",
            "UPDATE organizations SET settings=jsonb_set(settings,"
            "'{model_training_consents,workflow_duration_forecaster,recorded_at}',to_jsonb(now()))",
            "UPDATE goals SET success_metrics=jsonb_set(success_metrics,'{contract,target,value}','11')",
            "UPDATE goal_plans SET proposed_steps='[]'",
            "UPDATE play_runs SET metadata=metadata-'decision_id'",
            "UPDATE play_runs SET installation_id=gen_random_uuid()",
            "UPDATE workflow_active_versions SET active_version_id=gen_random_uuid()",
            "UPDATE workflow_runs SET workflow_version_id=gen_random_uuid()",
            "UPDATE workflow_runs SET triggered_by=gen_random_uuid()",
            "UPDATE play_runs SET workflow_run_ids=ARRAY[gen_random_uuid()]",
        ):
            with db.transaction(force_rollback=True):
                assert db.execute(statement).rowcount > 0, statement
                assert deadline.reopen(client, scope, pending=False).option is None, statement
                assert deadline.recovered_timing(client, scope) is None, statement

        db.execute("SET default_transaction_read_only=on")
        other, = db.execute("SELECT user_id::text FROM organization_members WHERE user_id<>%s", (actor,)).fetchone()
        for wrong in (replace(scope, org=str(uuid4())), replace(scope, actor=other),
                      replace(scope, workspace=str(uuid4())), replace(scope, environment="other"),
                      replace(scope, play_run=str(uuid4()))):
            assert deadline.recovered_timing(client, wrong) is None
        evidence = deadline.reopen(client, scope, pending=False)
        assert evidence.forecast == "unknown" and evidence.option is not None
        assert deadline.reopen(client, scope, pending=True).option is None
        assert db.execute("SELECT success_metrics #>> '{contract,target,value}' FROM goals "
                          "WHERE id=%s", (evidence.option.goal,)).fetchone()[0] in ("10", "10.0")
        timing = deadline.recovered_timing(client, scope)
        assert timing is not None
        (run, start, end, elapsed), = db.execute(
            "SELECT id::text,created_at,completed_at,completed_at-created_at FROM workflow_runs "
            "WHERE org_id=%s AND environment_id=%s AND triggered_by=%s AND workflow_version_id=%s "
            "AND status='completed' AND approval_status='approved'",
            (org, workspace, actor, evidence.option.version),
        ).fetchall()
        assert timing.run == run == evidence.option.run
        assert (timing.created_at, timing.completed_at, timing.elapsed) == (start, end, elapsed)
        assert evidence.option.decision_at <= start < end
        assert timing.completed_in_window == (end < evidence.option.deadline_exclusive)
        assert deadline.recovered_timing(client, scope) == timing
        infer.assert_not_called()


def test_signed_goal_observer_process_restart(monkeypatch):
    import subprocess
    import sys

    phases = []
    original = admission.TicketTrigger.reconnect

    def child(db, phase, expected=0):
        (play_run,), = db.execute("SELECT id::text FROM play_runs WHERE org_id=%s AND created_by=%s",
                                 (installed.ORG, installed.REQUESTER)).fetchall()
        result = subprocess.run([
            sys.executable, "-c",
            "import sys; from tests.db.test_workflow_deadline_pg import _observer; _observer(*sys.argv[1:])",
            db.info.host, str(db.info.port), phase, installed.ORG, installed.REQUESTER,
            installed.ENVIRONMENT, installed.ENV_ID, play_run,
        ], timeout=90, capture_output=True, text=True, check=False)
        frames = [s.strip() for s in result.stderr.splitlines() if 'File "' in s and "workflow_deadline" in s]
        assert result.returncode == expected, (phase, result.returncode, frames[-3:])
        phases.append(phase)

    def capture(trigger, client, claim, **kwargs):
        prior = original(trigger, client, claim, **kwargs)
        assert prior is None and not phases
        permission(client.db, "approved")
        child(client.db, "volatile", 71)
        child(client.db, "lost")
        child(client.db, "commit", 72)
        assert client.db.execute("SELECT count(*) FROM workflow_runs").fetchone() == (0,)
        for table in ("audit_logs", "audit_events"):
            assert client.db.execute(f"SELECT count(*) FROM {table} WHERE action=%s",
                                     (deadline.OBSERVED,)).fetchone() == (1,)
        return prior

    def check(restored, run_id):
        db = restored.db
        before = db.execute("SELECT id FROM intelligence_outcome_events ORDER BY id").fetchall()
        child(db, "evaluate")
        assert db.execute("SELECT id FROM intelligence_outcome_events ORDER BY id").fetchall() == before
        assert db.execute("SELECT sum(writes) FROM fixture_source").fetchone() == (1,)

    monkeypatch.setattr(admission.TicketTrigger, "reconnect", capture)
    installed.run_installed_sla_rescue(monkeypatch, interrupt=True, triggered=True, restart=False,
        dated_goal={"statement": "Rescue 10 tickets this year", "metricKey": "tickets_rescued",
                    "definitionConfirmed": True, "target": 10}, after_recovery=check)
    assert phases == ["volatile", "lost", "commit", "evaluate"]
