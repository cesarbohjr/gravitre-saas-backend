"""G3-10 configuration only. Observe one ordinary signed revenue plan before installation."""
import json

import psycopg

from qualify_crm_deal_preflight import ACCOUNT, CID, DEAL, ENV, OPEN, ORG, fx, signed_goal

pytestmark = fx.requires_pg
PRIMARY = ("pipeline-progression", "stalled-deal-recovery")


def test_signed_revenue_primary_eligibility(monkeypatch, record_property):
    # The existing fixture creates the signed Goal and a 40-day inactive, open deal.
    # Never install, execute, approve, settle or feed outcomes to the planner here.
    with signed_goal(monkeypatch, dated_sales=True) as case:
        db, _, _, http, member, _, _, route, goal, plan = case
        with db.transaction(), psycopg.connect(db.info.dsn) as observer:
            db.execute("SET TRANSACTION READ ONLY")
            observer.read_only = True
            response = http.get(f"{route}/{goal}/progress", headers=member)
            assert response.status_code == 200
            view = response.json()
            (revision, contract, impact, steps), = observer.execute("""
                SELECT p.id::text, g.success_metrics->'contract', p.estimated_impact, p.proposed_steps
                FROM goals g JOIN goal_plans p ON (p.goal_id, p.org_id) = (g.id, g.org_id)
                WHERE g.id=%s AND g.org_id=%s
            """, (goal, ORG)).fetchall()
            assert view["objectiveId"] == goal and view["revisionId"] == revision == plan["id"]
            assert contract["environmentId"] == impact["environmentId"] == fx.ENV_ID
            assert contract["metricKey"] == view["metricKey"] == "won_revenue"
            assert contract["verificationRecipe"] == "crm-deal-progress"
            assert contract["sourceSystem"] == "hubspot" and contract["sourceRecordType"] == "deal"
            assert contract["target"]["period"] == "week"
            assert observer.execute("""
                SELECT c.id::text, c.config->>'hub_id', d.id, d.stage, d.writes, d.next_step,
                       d.last_activity < now() - interval '30 days'
                FROM connectors c JOIN environments e ON e.org_id=c.org_id AND e.name=c.environment
                LEFT JOIN fixture_deal d ON d.account=c.config->>'hub_id'
                WHERE c.org_id=%s AND c.environment=%s AND e.id=%s AND c.vendor='hubspot'
                    AND e.is_active AND c.status='active' AND c.deleted_at IS NULL
            """, (ORG, ENV, fx.ENV_ID)).fetchall() == [(CID, ACCOUNT, DEAL, OPEN, 0, None, True)]
            assert steps == plan["proposed_steps"]
            order = [s["playKey"] for s in steps]
            assert len(order) == len(set(order))
            assert order == [s["playKey"] for s in view["plan"]]
            record_property("context", json.dumps(dict(goal=goal, revision=revision,
                workspace=fx.ENV_ID, metric=view["metricKey"], order=order)))
            for key in PRIMARY:
                assert key in order, (key, order, impact.get("unlocks"))
                i = order.index(key)
                for step in (steps[i], view["plan"][i]):
                    assert step["status"] == "ready", key
                    assert step["movesPrimary"] is True, key
                    assert step["measurementEligibility"] == "receipt_required", key
                    assert {"capability": "crm.deal.update", "approval": "always"} in step["approvals"]
                    assert step["capabilityActions"]["crm.pipeline.open.read"]
                    assert step["capabilityVendors"]["crm.pipeline.open.read"] == "hubspot"
                    assert step["capabilityVendors"]["crm.deal.update"] == "hubspot"
                    assert step["capabilityActions"]["crm.deal.update"] == "hubspot.deals.update"
                    assert any(r["recipe"] == contract["verificationRecipe"] and
                               r["sourceSystem"] == contract["sourceSystem"] for r in step["measurement"])
                assert steps[i] == view["plan"][i]
                step = steps[i]
                record_property(key, json.dumps(dict(position=i + 1, status=step["status"],
                    measurement=step["measurementEligibility"], actions=step["capabilityActions"],
                    approvals=step["approvals"])))
            assert steps[order.index(PRIMARY[0])]["capabilityActions"]["crm.pipeline.open.read"] == (
                steps[order.index(PRIMARY[1])]["capabilityActions"]["crm.pipeline.open.read"])
            counts = observer.execute("""
                SELECT (SELECT count(*) FROM play_installations), (SELECT count(*) FROM play_runs),
                       (SELECT count(*) FROM workflow_runs), (SELECT count(*) FROM run_approvals),
                       (SELECT count(*) FROM write_invoke_idempotency),
                       (SELECT count(*) FROM intelligence_outcome_events),
                       (SELECT count(*) FROM intelligence_learning_signals),
                       (SELECT count(*) FROM strategy_performance_records)
            """).fetchone()
            assert counts == (0,) * 8
            assert not (impact.get("strategySelection") or {}).get("learningCandidateIds")
            record_property("counts", json.dumps(counts))
