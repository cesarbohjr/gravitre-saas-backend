"""Signed CRM receipts and the approved comparison's native selection/dispatch prerequisite."""
from contextlib import contextmanager
import json
import time
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import psycopg
import pytest
from psycopg.types.json import Jsonb

from app.connectors import connector_availability_service, hubspot, hubspot_oauth
from app.services import business_metrics_service
from tests.db import test_installed_sla_rescue_pg as fx
from tests.db.test_installed_sla_recommendation_pg import ReviewProbe

ORG, ENV, CID = fx.ORG, "staging", fx.CONNECTOR
ACCOUNT, DEAL = "23501", "9001000"
CHANGE = {"hs_next_step": "Schedule a follow-up"}
PLAYS = {"pipeline-progression": "growth-pipeline", "stalled-deal-recovery": "sales-pipeline"}
OPEN = "appointmentscheduled"


def signed(actor, settings):
    now = int(time.time())
    token = jwt.encode({"sub": actor, "aud": settings.jwt_audience, "iss": settings.jwt_issuer,
                        "iat": now, "exp": now + 300}, settings.supabase_jwt_secret, algorithm="HS256")
    return {"Authorization": f"Bearer {token}", "x-org-id": ORG, "x-environment": ENV}


def application(patch, client, settings):
    def noop(*args, **kwargs):
        pass

    async def advisory_only(_target):
        return None

    metrics = business_metrics_service.compute_business_metrics
    fx.local_services(patch, client, triggered=False)
    patch.setattr(business_metrics_service, "compute_business_metrics", metrics)
    patch.setattr("app.config.get_settings", lambda: settings)
    patch.setattr(fx.goals, "shared_service_client", lambda *a, **kw: client)
    patch.setattr(fx.workflows, "get_supabase_client", lambda _: client)
    for module in ("app.billing.service", "app.marketplace.service", fx.workflows.__name__):
        patch.setattr(module + ".get_plan_for_org", lambda *_: {"workflow_runs_included": 0})
    for name in ("emit_execute_approval_recorded", "emit_execute_approved", "emit_execute_started",
                 "emit_execute_rejected", "require_feature", "write_audit_event"):
        patch.setattr(fx.workflows, name, noop)
    patch.setattr(fx.repository, "mirror_legacy_run_to_contract", noop)
    patch.setattr("app.services.approval_record_service.finalize_contract_approval", noop)
    patch.setattr("app.services.transparency_service.record_human_override", noop)
    patch.setattr("app.connectors.rate_limit.enforce_rate_limit", noop)
    patch.setattr("app.workflows.audit.write_audit_event", noop)
    app = fx.FastAPI()
    app.state.goal_recommendation_reviewer = advisory_only
    for module in (fx.goals, fx.workflows, fx.plays):
        app.include_router(module.router)
        app.dependency_overrides[module.get_settings] = lambda: settings
    app.include_router(fx.workflows.approvals_router)
    return fx.TestClient(app)


def transport(patch, db, *, deal_clock=None, reread=False):
    # Separate simulated provider state. A write can only set the next step.
    if not reread:
        db.execute("""CREATE TABLE fixture_deal(account text, id text, stage text, writes int,
                    next_step text, last_activity timestamptz, PRIMARY KEY(account,id))""")
        db.execute("INSERT INTO fixture_deal VALUES (%s,%s,%s,0,NULL,%s)",
                   (ACCOUNT, DEAL, OPEN, (deal_clock or datetime.now(UTC)) - timedelta(days=40)))
    observed, reads = [], []

    def credentials(client, connector_id, settings, *, org_id):
        if (str(org_id), str(connector_id)) != (ORG, CID):
            return None
        return {"access_token": "synthetic-only", "hub_id": ACCOUNT, "hub_domain": None,
                "user_id": None, "app_id": None, "expires_at": int(time.time()) + 3600,
                "scopes": ["crm.objects.deals.read", "crm.objects.deals.write"]}

    for module in (hubspot_oauth, connector_availability_service):
        patch.setattr(module, "load_oauth_tokens", credentials)
    patch.setattr(hubspot_oauth, "introspect_hubspot_access_token",
                  lambda _: credentials(None, CID, None, org_id=ORG))

    def request(method, path, access_token, *, json_body=None, **kw):
        assert access_token == "synthetic-only"
        if (method, path) == ("GET", "/crm/v3/pipelines/deals"):
            return {"results": [{"id": "default", "stages": [
                {"id": key, "label": key, "metadata": {"isClosed": str(key != OPEN).lower(), "probability": prob}}
                for key, prob in ((OPEN, "0.3"), ("closedwon", "1"), ("closedlost", "0"))]}]}
        detail = f"/crm/v3/objects/deals/{DEAL}"
        if reread:
            assert method == "GET" and path == detail
        if method == "PATCH":
            assert path == detail and kw["retries"] == 0 and json_body == {"properties": CHANGE}
            assert db.execute("UPDATE fixture_deal SET next_step=%s,writes=writes+1 "
                              "WHERE account=%s AND id=%s AND stage=%s AND writes=0",
                              (json_body["properties"]["hs_next_step"], ACCOUNT, DEAL, OPEN)).rowcount == 1
        stage, updated, step = db.execute(
            "SELECT stage,last_activity,next_step FROM fixture_deal WHERE account=%s AND id=%s",
            (ACCOUNT, DEAL)).fetchone()
        created = (updated - timedelta(days=20)).isoformat()
        properties = {"dealname": "Stalled fixture", "pipeline": "default", "dealstage": stage,
                      "createdate": created, "amount": "1000", "deal_currency_code": "USD",
                      "hs_is_closed": str(stage != OPEN).lower(), "hs_is_closed_won": str(stage == "closedwon").lower()}
        if reread:
            closed, = db.execute("SELECT closed_at FROM fixture_deal WHERE account=%s AND id=%s",
                                 (ACCOUNT, DEAL)).fetchone()
            if closed:
                properties["closedate"] = closed.isoformat()
                updated = closed
        if step:
            properties["hs_next_step"] = step
        deal = {"id": DEAL, "properties": properties, "createdAt": created, "updatedAt": updated.isoformat()}
        if (method, path) == ("POST", "/crm/v3/objects/deals/search"):
            observed.append(deal)
            return {"results": [deal], "total": 1}
        assert path == detail and method in {"GET", "PATCH"}, (method, path)
        if method == "GET":
            reads.append(stage)
        return deal

    async def analysis(*args, **kwargs):
        row = observed[-1]
        assert row["properties"]["dealstage"] == OPEN
        assert datetime.fromisoformat(row["updatedAt"]) < datetime.now(UTC) - timedelta(days=30)
        return {"source_output": {"answer": json.dumps({"deal_id": row["id"], "properties": CHANGE}),
                                  "summary": "Follow up", "tool_calls": []}, "summary": "Follow up"}

    patch.setattr(hubspot, "_request", request)
    patch.setattr(fx.handlers, "execute_agent_step_with_handoff", analysis)
    return reads


def install(db, client, http, headers, key, goal, *, pack=None):
    recipe = next(p for p in fx.get_pack(pack or PLAYS[key]).raw_config["plays"] if p["key"] == key)
    asset = str(uuid4())
    db.execute("""INSERT INTO marketplace_assets
        (id,org_id,slug,title,asset_type,status,visibility,config,required_connectors)
        VALUES (%s,%s,%s,%s,'play','published','private',%s,%s)""",
        (asset, ORG, key, recipe["name"], Jsonb(recipe), Jsonb([{"connectorType": "hubspot", "required": True}])))
    result = fx.install_asset(client, ORG, asset, actor_id=fx.REQUESTER, environment_name=ENV)
    assert result["installed"] and result["connectorChecklist"][0]["connected"]
    entities = result["entities"]
    response = http.put(f"/api/plays/{key}/installation", headers=headers, json={
        "playVersion": entities["playVersion"], "goalId": goal,
        "operatingMode": "ACT WITH APPROVAL", "status": "active"})
    assert response.status_code == 200, response.text
    assert response.json()["installation"]["id"] == entities["playInstallationId"]
    return entities["workflowId"]


@contextmanager
def signed_goal(monkeypatch, *, deal_clock=None, discovery=False, dated_sales=False):
    migrations = ("20261116160849_atomic_workflow_run_parameters.sql",
                  "20261116161807_atomic_outcome_and_monotonic_receipts.sql",
                  "20261206202000_bind_workflow_run_environment_at_insert.sql",
                  "20261012024141_domain_event_outbox.sql", "20261013020000_domain_event_claim_handled_types.sql")
    with fx.pg_cluster(*fx.s1._schema(), fx.SCHEMA_ADDITIONS, fx.SCHEMA,
                       *((fx.MIGRATIONS / m).read_text() for m in migrations),
                       *fx.projection_schema(), *ReviewProbe.schema(),
                       "CREATE TABLE IF NOT EXISTS org_metric_definitions(org_id uuid, metric_key text)") as pg, psycopg.connect(
            host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as db:
        pg.meter, pg.review_probe = None, ReviewProbe(False)
        client = fx.InstalledClient(db, pg)
        db.execute("INSERT INTO auth.users(id) VALUES (%s),(%s)", (fx.REQUESTER, fx.REVIEWER))
        db.execute("INSERT INTO organizations VALUES (%s,NULL)", (ORG,))
        db.execute("INSERT INTO environments VALUES (%s,%s,%s,true)", (fx.ENV_ID, ORG, ENV))
        for user in (fx.REQUESTER, fx.REVIEWER):
            db.execute("INSERT INTO organization_members VALUES (%s,%s,'admin')", (ORG, user))
        db.execute("ALTER TABLE organization_members ADD COLUMN created_at timestamptz DEFAULT now()")
        for connector, org, account in ((CID, ORG, ACCOUNT), (fx.OTHER_CONNECTOR, fx.OTHER_ORG, "23502")):
            db.execute("INSERT INTO connectors(id,org_id,environment,vendor,type,status,config) "
                       "VALUES (%s,%s,%s,'hubspot','hubspot','active',%s)",
                       (connector, org, ENV, Jsonb({"hub_id": account, "auth_provider": "oauth"})))
        if discovery:
            # Synthetic stored-auth response for the discovery read only.
            db.execute("INSERT INTO connectors(id,org_id,environment,vendor,type,status,config) "
                       "VALUES (%s,%s,%s,'apollo','apollo','active','{}')", (fx.SECOND, ORG, ENV))

            def local_auth(_client, org_id, connector_id, _settings, *, environment_name=None):
                assert (org_id, str(connector_id), environment_name) == (ORG, fx.SECOND, ENV)
                return "connected"

            monkeypatch.setattr("app.services.apollo_tools.apollo_connection_auth_status", local_auth)
        db.execute("SET request.jwt.claim.role='service_role'")
        settings = fx.Settings(app_env="test", supabase_url="http://127.0.0.1:1", supabase_anon_key="fixture",
                               supabase_service_role_key="fixture", supabase_jwt_secret="disposable-local-signing-fixture-only",
                               connector_secrets_encryption_key="a"*64, hubspot_client_id="fixture",
                               hubspot_client_secret="fixture", disable_execute=False, disable_connectors=False
                               ).model_copy(update={"objective_verified_reuse_qualification_enabled": True,
                                                    "objective_verified_reuse_qualification_org_id": ORG,
                                                    "objective_verified_reuse_qualification_environment_id": fx.ENV_ID})
        http = application(monkeypatch, client, settings)
        reads = transport(monkeypatch, db, deal_clock=deal_clock)
        member, reviewer = signed(fx.REQUESTER, settings), signed(fx.REVIEWER, settings)
        route = "/api/goals/objectives"
        body = {"statement": "Win 3 deals per week", "definitionConfirmed": True,
                "metricKey": "deals_won", "target": 3, "period": "week"}
        if dated_sales:
            body = {"statement": "Win USD 10000 in revenue next week", "definitionConfirmed": True,
                    "metricKey": "won_revenue", "target": 10000, "targetCurrency": "USD", "period": "week"}
        assert http.post(route, json=body).status_code == 401
        assert http.post(route, json=body, headers={**member, "x-org-id": fx.OTHER_ORG}).status_code == 403
        created = http.post(route, json=body, headers=member)
        assert created.status_code == 200, created.text
        goal = created.json()["objectiveId"]
        contract, = db.execute("SELECT success_metrics->'contract' FROM goals WHERE id=%s AND org_id=%s",
                               (goal, ORG)).fetchone()
        assert (contract["metricKey"], contract["verificationRecipe"], contract["sourceSystem"],
                contract["environmentId"]) == ("won_revenue" if dated_sales else "deals_won",
                                                "crm-deal-progress", "hubspot", fx.ENV_ID)
        plan = fx.composer.load_objective(client, ORG, goal)["plan"]
        steps = {s["playKey"]: s for s in plan["proposed_steps"]}
        for candidate in (("pipeline-progression",) if dated_sales else PLAYS):
            assert candidate in steps and steps[candidate]["status"] == "ready", steps
            assert {"approval": "always", "capability": "crm.deal.update"} in steps[candidate]["approvals"]
        yield db, client, settings, http, member, reviewer, reads, route, goal, plan


@pytest.mark.parametrize("key", PLAYS)
def test_signed_deal(monkeypatch, key):
    with signed_goal(monkeypatch) as case:
        db, client, settings, http, member, reviewer, reads, route, goal, _ = case
        progress = http.get(f"{route}/{goal}/progress", headers=member)
        assert progress.status_code == 200
        selected, = [s for s in progress.json()["plan"] if s["playKey"] == key]
        assert selected["measurementEligibility"] == "receipt_required" and selected["movesPrimary"]
        workflow = install(db, client, http, member, key, goal)
        started = http.post(f"{route}/{goal}/execute", json={}, headers=member)
        assert started.status_code == 200 and started.json()["started"] == [key], started.text
        (run, wf, state), = db.execute("SELECT id::text,workflow_id::text,status FROM workflow_runs").fetchall()
        assert (wf, state) == (workflow, "pending_approval")
        path = f"/api/workflows/runs/{run}"
        assert http.post(path + "/approve", json={}, headers=member).status_code == 403
        response = http.post(path + "/approve", json={}, headers=reviewer)
        assert response.status_code == 200 and response.json()["status"] == "awaiting_approval", response.text

        def parameters():
            return db.execute("SELECT parameters FROM workflow_runs WHERE id=%s", (run,)).fetchone()[0]

        shown, = parameters()["_graph_execution"]["approval_context"]["proposed_writes"]
        assert shown["arguments"] == {"connector_id": CID, "deal_id": DEAL, "properties": CHANGE}
        assert shown["invoke_action"] == "hubspot.deals.update"
        approve = {"decision": "approved"}
        assert http.post(path + "/resume", json=approve, headers=member).status_code == 403
        assert db.execute("SELECT stage,writes FROM fixture_deal").fetchall() == [(OPEN, 0)]
        assert db.execute("SELECT count(*) FROM write_invoke_idempotency").fetchone() == (0,)
        completed = http.post(path + "/resume", json=approve, headers=reviewer)
        assert completed.status_code == 200 and completed.json()["status"] == "completed", completed.text
        sealed, = parameters()[fx.APPROVAL_SCOPE_KEY][fx.GATE_SEALS_KEY]
        for field in ("invoke_action", "arguments", "fingerprint"):
            assert sealed[field] == shown[field]
        assert http.post(path + "/resume", json=approve, headers=reviewer).status_code == 400
        with psycopg.connect(db.info.dsn, autocommit=True) as fresh:
            verify(fresh, client, settings, reads, run, key)


def verify(fresh, client, settings, reads, run, key):
    def receipt():
        return fresh.execute("""SELECT id::text,original_args->'_approved_measurement_source'
            FROM write_invoke_idempotency WHERE org_id=%s AND authority_run_id=%s AND status='completed'
            AND invoke_action='hubspot.deals.update' AND connector_id=%s AND dispatch_committed_at IS NOT NULL
            AND dispatch_claim_generation=claim_generation""", (ORG, run, CID)).fetchall()

    assert fresh.execute("SELECT stage,writes,next_step FROM fixture_deal").fetchall() == [
        (OPEN, 1, CHANGE["hs_next_step"])]
    (identity, source), = receipt()
    assert source == {"account": ACCOUNT, "connector_id": CID, "environment": ENV, "record_id": DEAL}
    (action_id, action), = fresh.execute("""SELECT id::text,metadata FROM intelligence_outcome_events
        WHERE workflow_run_id=%s AND metadata->>'verification_state'='ACTIONED'""", (run,)).fetchall()
    assert action["governed_receipt"]["receiptId"] == identity
    assert action["governed_receipt"]["source"] == source

    def results():
        return fresh.execute("""SELECT id::text,metadata FROM intelligence_outcome_events
            WHERE workflow_run_id=%s AND metadata->>'metric_key'='deals_won'
            AND metadata->>'verified_from_actioned_outcome_id'=%s""", (run, action_id)).fetchall()

    now = datetime.now(UTC)

    def tick(hours):
        return fx.measurement.measure_pending_play_results(
            client, org_id=ORG, settings=settings, now=now + timedelta(hours=hours))

    reads.clear()
    summary = tick(26)
    assert OPEN in reads and not results(), summary
    # External transition only, after the open read. Same record number on
    # another account cannot verify the original receipt.
    won = key == "pipeline-progression"
    final = "closedwon" if won else "closedlost"
    fresh.execute("UPDATE fixture_deal SET stage=%s", (final,))
    fresh.execute("UPDATE connectors SET config=jsonb_set(config,'{hub_id}',to_jsonb('23502'::text)) WHERE id=%s", (CID,))
    mismatch = tick(48)
    assert mismatch["scanned"] == 1 and not mismatch["errors"] and not results(), mismatch
    assert any(gap["kind"] == "evidence_gap" and gap["outcomeId"] == action_id
               and gap["message"].endswith("approved measurement source unavailable")
               for gap in mismatch["exceptions"]), mismatch
    fresh.execute("UPDATE connectors SET config=jsonb_set(config,'{hub_id}',to_jsonb(%s::text)) WHERE id=%s", (ACCOUNT, CID))
    reads.clear()
    summary = tick(72)
    assert final in reads and len(results()) == 1, summary
    (event, metadata), = results()
    assert metadata["verification_state"] == ("VERIFIED SUCCESS" if won else "VERIFIED FAILURE")
    assert metadata["counted_in_total"] is won
    assert metadata["measurement_source"] == source and metadata["recipe_key"] == "crm-deal-progress"
    assert metadata["governed_receipt"]["receiptId"] == identity and metadata["play_key"] == key
    tick(96)
    assert results() == [(event, metadata)] and receipt() == [(identity, source)]
    assert fresh.execute("SELECT count(*) FROM write_invoke_idempotency").fetchone() == (1,)
    assert fresh.execute("SELECT writes FROM fixture_deal").fetchall() == [(1,)]


def test_comparison_entry_and_stop_rule(monkeypatch, record_property):
    """Ledger 5ae7c7ee §1. No outcomes may be generated until the choice can execute alone."""
    from app.services.objective_decision_lineage import plan_decision_id

    clock = datetime(2026, 12, 20, 12, tzinfo=UTC)
    with signed_goal(monkeypatch, deal_clock=clock) as case:
        db, client, _, http, member, _, _, route, goal, plan = case
        workflows = {key: install(db, client, http, member, key, goal) for key in PLAYS}
        assert len(set(workflows.values())) == 2
        with psycopg.connect(db.info.dsn, autocommit=True) as fresh:
            (revision, persisted), = fresh.execute(
                "SELECT id::text,proposed_steps FROM goal_plans WHERE org_id=%s AND goal_id=%s",
                (ORG, goal)).fetchall()
            assert revision == plan["id"] and persisted == plan["proposed_steps"]
            ordered = [step["playKey"] for step in persisted]
            assert len(ordered) == len(set(ordered)) and set(PLAYS) <= set(ordered)
            for step in persisted:
                if step["playKey"] in PLAYS:
                    assert step["movesPrimary"] and step["status"] == "ready"
                    assert step["capabilityActions"]["crm.deal.update"] == "hubspot.deals.update"
                    assert step["capabilityVendors"]["crm.pipeline.open.read"] == "hubspot"
            installs = dict(fresh.execute(
                "SELECT play_key,id::text FROM play_installations WHERE org_id=%s AND goal_id=%s "
                "AND environment_name=%s AND status='active' AND operating_mode='ACT WITH APPROVAL'",
                (ORG, goal, ENV)).fetchall())
            assert installs.keys() == PLAYS.keys()
            assert fresh.execute("SELECT last_activity,stage,writes FROM fixture_deal").fetchall() == [
                (clock - timedelta(days=40), OPEN, 0)]

            def no_effects():
                assert fresh.execute("SELECT stage,writes,next_step FROM fixture_deal").fetchall() == [(OPEN, 0, None)]
                assert fresh.execute("""SELECT (SELECT count(*) FROM write_invoke_idempotency),
                    (SELECT count(*) FROM intelligence_outcome_events),
                    (SELECT count(*) FROM strategy_performance_records),
                    (SELECT count(*) FROM run_approvals),
                    (SELECT count(*) FROM goal_plans)""").fetchone() == (0, 0, 0, 0, 1)

            no_effects()
            default = ordered[0]
            evidence = {"deal_clock": clock.isoformat(), "ordered": ordered, "active": sorted(installs),
                        "default": default, "started": [], "pending": [], "wins": None}
            if default not in PLAYS:
                evidence["stop"] = "other_native_choice"
            else:
                # A direct Play invocation cannot carry the Goal claim. Do not
                # attach fabricated lineage or make the sibling unavailable.
                decision = plan_decision_id(org_id=ORG, objective_id=goal, revision_id=revision, step_key=default)
                manual = http.post(f"/api/plays/{default}/runs", headers=member, json={
                    "installationId": installs[default], "objectiveId": goal,
                    "planRevisionId": revision, "decisionId": decision})
                assert manual.status_code == 400 and "only on Objective execution" in manual.json()["detail"]
                assert fresh.execute("SELECT count(*) FROM play_runs").fetchone() == (0,)
                response = http.post(f"{route}/{goal}/execute", headers=member,
                                     json={"revisionId": revision, "decisionId": decision})
                assert response.status_code == 200, response.status_code
                started = response.json()["started"]
                reservations = fresh.execute("""SELECT play_key,metadata,to_jsonb(workflow_run_ids)
                    FROM play_runs WHERE org_id=%s""", (ORG,)).fetchall()
                pending = fresh.execute("""SELECT id::text,workflow_id::text,status FROM workflow_runs
                    WHERE org_id=%s""", (ORG,)).fetchall()
                assert len(started) == len(reservations) == len(pending)
                assert {r[0] for r in reservations} == set(started) <= set(PLAYS)
                assert started and started[0] == default
                for play, metadata, linked in reservations:
                    assert metadata["objective_id"] == goal and metadata["plan_revision_id"] == revision
                    assert metadata["decision_id"] == plan_decision_id(
                        org_id=ORG, objective_id=goal, revision_id=revision, step_key=play)
                    assert len(linked) == 1 and (linked[0], workflows[play], "pending_approval") in pending
                evidence.update(started=started, pending=sorted(r[0] for r in reservations),
                                manual_status=manual.status_code, objective_status=response.status_code)
                if started != [default]:
                    evidence["stop"] = "multiple_native_dispatches"
                else:
                    assert not any(s["state"] == "not_started" and s["playKey"] in PLAYS
                                   for s in response.json()["steps"])
                    evidence["stop"] = None
            no_effects()
            evidence["status"] = "INCONCLUSIVE" if evidence["stop"] else "READY_FOR_HISTORY"
            evidence.update(approvals=0, writes=0, receipts=0, outcomes=0, votes=0)
            record_property("crm_entry", json.dumps(evidence, sort_keys=True))


@pytest.mark.parametrize("key,capability,action", [
    ("deal-risk-review", "crm.task.create", "hubspot.notes.create"),
    ("multi-thread-buying-committee", "crm.contact.create", "hubspot.contacts.create"),
], ids=["task", "contact"])
def test_signed_unmeasurable_write(monkeypatch, key, capability, action):
    """A KPI tag cannot authorize measured Goal execution for another object."""
    with signed_goal(monkeypatch, discovery=capability == "crm.contact.create") as case:
        db, client, _, http, member, _, _, route, goal, plan = case
        install(db, client, http, member, key, goal, pack="sales-pipeline")
        url = f"{route}/{goal}"
        view = http.get(url + "/progress", headers=member)
        assert view.status_code == 200, view.status_code
        displayed, = [s for s in view.json()["plan"] if s["playKey"] == key]
        with psycopg.connect(db.info.dsn, autocommit=True) as fresh:
            (steps,), = fresh.execute("SELECT proposed_steps FROM goal_plans WHERE org_id=%s AND goal_id=%s",
                                      (ORG, goal)).fetchall()
            stored, = [s for s in steps if s["playKey"] == key]
            assert stored["capabilityActions"][capability] == action
            assert [s["playKey"] for s in steps] == [s["playKey"] for s in view.json()["plan"]]
            if key == "deal-risk-review":
                assert steps[0]["playKey"] == key
            result = http.post(url + "/execute", headers=member, json={"revisionId": plan["id"]})
            assert result.status_code == 200, result.status_code
            request, = [s for s in result.json()["steps"] if s["playKey"] == key]
            counts = fresh.execute("""SELECT (SELECT count(*) FROM play_runs), (SELECT count(*) FROM workflow_runs),
                (SELECT count(*) FROM run_approvals), (SELECT count(*) FROM write_invoke_idempotency),
                (SELECT count(*) FROM intelligence_outcome_events), (SELECT writes FROM fixture_deal)""").fetchone()
            observed = (stored["status"], displayed["movesPrimary"], request["state"], counts)
            assert not result.json()["started"] and counts == (0, 0, 0, 0, 0, 0), observed
            assert request["state"] == "not_started", observed
            assert displayed.get("measurementEligibility") == stored.get("measurementEligibility") == "advisory", observed
            assert not displayed["movesPrimary"] and not stored["movesPrimary"]
            assert not any(r["recipe"] == "crm-deal-progress" for r in stored["measurement"])
            # A pre-classification plan must also fail closed. Do not rewrite its rows.
            legacy = {k: v for k, v in stored.items() if k != "measurementEligibility"}
            legacy["movesPrimary"] = True
            contract, = fresh.execute("SELECT success_metrics->'contract' FROM goals WHERE id=%s", (goal,)).fetchone()
            restored, = fx.composer.measurement_steps([legacy], contract)
            assert restored["measurementEligibility"] == "advisory" and legacy["movesPrimary"]


def test_registered_measurement_scope():
    from app.outcome_packs.registry import metric_definition

    def project(metric, play, cap, action, vendor, **overrides):
        definition = metric_definition(metric)
        contract = {"metricKey": metric, "sourceSystem": definition["source_system"],
                    "sourceRecordType": definition["source_record_type"],
                    "verificationRecipe": definition["verification_recipe"], **overrides}
        step = {"playKey": play, "capabilityActions": {cap: action}, "capabilityVendors": {cap: vendor}}
        return fx.composer.measurement_steps([step], contract)[0]["measurementEligibility"]

    deal = ("pipeline-progression", "crm.deal.update", "hubspot.deals.update", "hubspot")
    assert project("deals_won", *deal) == "receipt_required"
    assert project("won_revenue", *deal) == "receipt_required"
    assert project("deals_won", *deal, verificationRecipe="crm-deal-close-timing") == "advisory"
    assert project("deals_won", *deal, sourceSystem="salesforce") == "advisory"
    assert project("deals_won", *deal, sourceRecordType="contact") == "advisory"
    assert project("deals_won", *deal[:3], "salesforce") == "advisory"
    assert project("deals_won", *deal[:2], "salesforce.opportunities.update", "salesforce") == "advisory"
    assert project("qualified_leads", "decision-maker-discovery", "crm.contact.create",
                   "hubspot.contacts.create", "hubspot") == "receipt_required"
    assert project("opportunities_created", "forecast-hygiene", "crm.deal.update",
                   "hubspot.deals.update", "hubspot") == "advisory"
    assert project("tickets_rescued", "sla-rescue", "support.ticket.update",
                   "freshservice.tickets.update_status", "freshservice") == "receipt_required"

    # Cross-system intent cannot elevate advice or inherit another source's receipt.
    contract = {"metricKey": "deals_won", "verificationRecipe": "crm-deal-progress",
                "sourceRecordType": "deal", "sourceSystem": "hubspot"}
    step = {"playKey": deal[0], "name": "Progress", "status": "ready", "movesPrimary": True,
            "capabilityActions": {deal[1]: "salesforce.opportunities.update"},
            "capabilityVendors": {deal[1]: "salesforce"}, "measurement": [{"recipe": "crm-deal-progress"}]}
    install = {deal[0]: {"id": "installed", "operating_mode": "ACT WITH APPROVAL"}}
    cross, = fx.composer.measurement_steps([step], contract)
    assert cross["movesPrimary"] and cross["measurementEligibility"] == "advisory"
    assert cross["measurement"] == []
    assert fx.composer.execution_requests([cross], install, "goal")[0]["state"] == "not_started"
    for previous in ("supporting", "advisory"):
        drifted = {**step, "measurementEligibility": previous, "capabilityActions": {deal[1]: deal[2]},
                   "capabilityVendors": {deal[1]: deal[3]}}
        projected, = fx.composer.measurement_steps([drifted], contract)
        assert projected["measurementEligibility"] == "advisory" and not projected["movesPrimary"]
        assert fx.composer.execution_requests([projected], install, "goal")[0]["state"] == "not_started"
