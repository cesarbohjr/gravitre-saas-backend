"""NEXUS-DG-001. Exercise the registered installed Goal with a disposable reviewer."""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from psycopg import sql

from app.services.decision_intelligence_service import DecisionIntelligenceService, ScopedRecommendationOption
from app.services.nexus_pending_review import build_pending_goal_reviewer
from app.services.nexus_planner_decision import DecisionScope, PlannerDecision
from app.services.providers.provider_tool_router import resolve_provider_for_model
from tests.db import test_installed_sla_rescue_pg as installed
from tests.db.pg_harness import MIGRATIONS, requires_pg
from tests.db.test_installed_sla_rescue_pg import ENV_ID, ORG, REQUESTER, WRITE
from tests.db.test_installed_sla_rescue_pg import pack_definition as pack_definition
from tests.db.test_nexus_decision_genome_chain_pg import _learning_sql

pytestmark = requires_pg
REGISTER = "register_nexus_observed_handoff"
OBSERVED = "observed_recommendation_for_receipt"
DEFAULT = "policy_default_recommendation_for_receipt"
ATTEST = "attest_nexus_moderated_model_call"


class ReviewProbe:
    write_action = WRITE
    read_action = installed.READ
    service_reads_and_registration = {REGISTER, OBSERVED, DEFAULT}

    def __init__(self, observed):
        self.observed = observed
        self.expected = str(uuid4()) if observed else None
        self.decision, self.call, self.grant = (str(uuid4()) for _ in range(3))
        self.targets, self.executed = [], []

    @staticmethod
    def schema():
        # The shared fixture's run_approvals omits created_at. Production
        # (20250204000006) has it, and the plan-revision proof requires an
        # approval timestamp at or before the committed write.
        return ["ALTER TABLE run_approvals ADD COLUMN created_at timestamptz NOT NULL DEFAULT now()",
                *_learning_sql(),
                (MIGRATIONS / "20261212110000_objective_actioned_observed_recommendation.sql").read_text(),
                (MIGRATIONS / "20261215182000_nexus_policy_default_receipt_lineage.sql").read_text(),
                (MIGRATIONS / "20261220063000_require_consent_for_observed_receipt.sql").read_text()]

    def request(self, db, name, args, *, attestor=False):
        assert name in ({ATTEST} if attestor else self.service_reads_and_registration)
        role = "gravitre_model_attestor" if attestor else "service_role"

        def execute():
            stmt = sql.SQL("SELECT public.{}({})").format(sql.Identifier(name), sql.SQL(", ").join(
                sql.SQL("{} => %s").format(sql.Identifier(key)) for key in args))
            with db.transaction():
                db.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role)))
                value, = db.execute(stmt, tuple(args.values())).fetchone()
            self.executed.append((name, value))
            return SimpleNamespace(data=value)

        return SimpleNamespace(execute=execute)

    def install(self, app, db):
        # Both arms use the same eligible synthetic scope. Only one reviewer
        # observes a selection. Neither fixture writes a handoff or a vote.
        segment, model = "support:objective_review", "gpt-4.1-mini"
        db.execute("""INSERT INTO nexus_exact_learning_consent
            (grant_id,org_id,environment_id,consumer,policy_version,segment_key,granted_at,expires_at)
            VALUES(%s,%s,%s,'model-selector','v1',%s,now()-interval '1 minute',now()+interval '1 hour')""",
                   (self.grant, ORG, ENV_ID, segment))
        advisory = app.state.goal_recommendation_reviewer
        scope = DecisionScope(ORG, installed.ENVIRONMENT, "model-selector", "v1", segment, "llm:fast")
        provider = resolve_provider_for_model(model)
        assert provider

        async def decide(target):
            return PlannerDecision(self.decision, target.environment_id, scope, model)

        async def options(target):
            selected = ScopedRecommendationOption(ORG, self.expected, self.write_action, "Resolve pending ticket")
            other = ScopedRecommendationOption(ORG, "alternative", self.read_action, "Read ticket status")
            return (selected, other), selected

        async def complete(*args, **kwargs):
            assert kwargs["org_id"] == ORG and kwargs["model_override"] == model and kwargs["use_cache"] is False
            db.execute("""INSERT INTO model_calls(id,org_id,task_type,provider,model_name)
                          VALUES(%s,%s,'decision_reasoning',%s,%s)""", (self.call, ORG, provider, model))
            return SimpleNamespace(cache_hit=False, model_call_id=self.call, model=model, provider=provider,
                                   parsed={"recommendation_id": self.expected})

        reviewer = build_pending_goal_reviewer(
            resolve_decision=decide, resolve_shortlist=options,
            reviewer=DecisionIntelligenceService(SimpleNamespace()), router=SimpleNamespace(complete=complete),
            attestor_client=SimpleNamespace(rpc=lambda name, args: self.request(db, name, args, attestor=True)),
        ) if self.observed else advisory

        async def review(target):
            self.targets.append(target)
            return await reviewer(target)

        app.state.goal_recommendation_reviewer = review

    def pending(self, db, run, goal, revision, snapshot):
        self.goal, self.revision = goal, revision
        assert len(self.targets) == 1, [(s["type"], s.get("config", {}).get("action")) for s in snapshot["steps"]]
        target, = self.targets
        assert (target.org_id, target.environment_id, target.actor_id, target.run_id,
                target.objective_id, target.plan_revision, target.action_key) == (
                    ORG, ENV_ID, REQUESTER, run, goal, revision, self.write_action)
        assert self.executed == ([(ATTEST, True), (REGISTER, "pinned")] if self.observed else [])
        rows = db.execute("""SELECT h.step_row_id::text,h.decision_id::text,h.observed_model_call_id::text,
                h.observed_recommendation_id,p.grant_id::text FROM core_planner_step_handoffs h
                LEFT JOIN nexus_step_consent_pins p USING(step_row_id)""").fetchall()
        assert rows == ([(target.step_row_id, self.decision, self.call, self.expected, self.grant)]
                        if self.observed else [])

    @staticmethod
    def written(db, run):
        # Do not infer verification from dispatch. Check both durable fences
        # before the interrupted worker's recovery picks this run up.
        writes = db.execute("""SELECT status, dispatch_committed_at IS NOT NULL,
            dispatch_claim_generation=claim_generation, original_args ? '_approved_measurement_source',
            ARRAY(SELECT jsonb_object_keys(original_args) ORDER BY 1)
            FROM write_invoke_idempotency WHERE org_id=%s AND authority_run_id=%s AND invoke_action=%s""",
                            (ORG, run, WRITE)).fetchall()
        step, = db.execute("""SELECT status, error_code, output_snapshot#>>'{verification,detail}',
            output_snapshot#>>'{verification,method}',output_snapshot#>>'{verification,read_action}',
            output_snapshot#>>'{verification,verified}' FROM workflow_steps
            WHERE org_id=%s AND run_id=%s AND step_id='sla-approved-status-update'""", (ORG, run)).fetchall()
        if len(writes) != 1 or writes[0][:4] != ("completed", True, True, True) or step[3:] != (
                "sdk_field_assert", installed.READ, "true"):
            pytest.fail(f"Sealed SDK verification: step={step}, receipt state and argument names={writes}")

    def measured(self, client, action, verified, receipt, http, headers, settings):
        assert (OBSERVED, self.expected) in self.executed
        if not self.observed:
            assert (DEFAULT, None) in self.executed
        assert action.get("recommendation_id") == verified.get("recommendation_id") == self.expected
        rows = client.db.execute("SELECT org_id::text,outcome_polarity,metadata FROM strategy_performance_records").fetchall()
        assert len(rows) == 1
        org, polarity, vote = rows[0]
        assert (org, polarity, vote["verified_result_id"], vote["governed_receipt_id"]) == (
            ORG, "win", verified["id"], receipt)
        assert vote.get("verified_recommendation_id") == self.expected
        assert vote["plan_revision_id"] == self.revision and vote["decision_id"] is None
        assert vote["objective_id"] == self.goal and vote["measurement_environment_id"] == ENV_ID
        if self.observed:
            assert client.db.execute("""SELECT count(*) FROM nexus_exact_learning_consent
                WHERE grant_id=%s AND org_id=%s AND environment_id=%s AND revoked_at IS NULL
                AND granted_at<=now() AND expires_at>now()""", (self.grant, ORG, ENV_ID)).fetchone() == (1,)

        def progress():
            response = http.get(f"/api/goals/objectives/{self.goal}/progress", headers=headers)
            assert response.status_code == 200
            result = response.json()
            assert result["attributedToObjective"][installed.METRIC] == 1.0
            return result["revisionId"], result["planHistory"], result["plan"]

        from app.services.objective_capability_composer import replan_due_objectives
        from app.services.verified_play_learning import deliver_verified_play_learning

        assert progress()[0] == self.revision
        tick = replan_due_objectives(client, org_id=ORG, settings=settings)
        saved = progress()
        assert tick["scanned"] == 1
        assert tick["replanned"] == int(saved[0] != self.revision)
        assert len(saved[1]) == 1 + tick["replanned"]
        assert deliver_verified_play_learning(client, ORG, verified["id"]) == "complete"
        assert replan_due_objectives(client, org_id=ORG, settings=settings) == {"scanned": 1, "replanned": 0}
        assert progress() == saved
        assert client.db.execute("SELECT org_id::text,outcome_polarity,metadata FROM strategy_performance_records").fetchall() == rows
        self.successors = tick["replanned"]


@pytest.mark.parametrize("arm", ["observed", "advisory"])
def test_installed_recommendation_lineage(monkeypatch, arm, request):
    monkeypatch.setattr(installed, "ENVIRONMENT", "staging")
    probe = ReviewProbe(arm == "observed")
    installed.run_installed_sla_rescue(
        monkeypatch, interrupt=True, triggered=True, restart=False, review_probe=probe,
        dated_goal={"statement": "Rescue 10 tickets this year", "metricKey": "tickets_rescued",
                    "definitionConfirmed": True, "target": 10})
    request.node.user_properties.append(("scheduled_successors", str(probe.successors)))
