"""Refusal-only proof. Never grant native authority, approve, dispatch or refill credentials."""
from dataclasses import asdict
from types import SimpleNamespace

import psycopg
import pytest
from psycopg.types.json import Jsonb

from app.connectors import hubspot_oauth
from app.services import objective_capability_binding as binding
from app.services.approval_action_binding import digest_plan_args
from app.services.tool_types import ToolValidationError
from tests.db import test_objective_governed_write_binding_pg as rpc
from qualify_crm_deal_preflight import ACCOUNT, CHANGE, CID, DEAL, ENV, ORG, PLAYS, fx, install, signed_goal
from qualify_crm_v2_fields import ACTION, no_effect, prepare, revisions

pytestmark = fx.requires_pg
READ = "hubspot.deals.get"
SCOPES = ["crm.objects.deals.read", "crm.objects.deals.write"]


def untrusted(scope, connector, revision):
    # This input is deliberately NOT grant authority, even for the right actor and deal.
    args = {"connector_id": connector, "deal_id": DEAL, "properties": CHANGE}
    return {**binding.GovernedWriteBinding(
        scope, ACTION, connector, revision, args, DEAL, READ, "a" * 64).seal(),
        "grant": {"active": True, "hub_id": ACCOUNT, "scopes": SCOPES,
                  "connector_revision": revision, "generation": 1, "issuer": "hubspot"}}


@pytest.mark.parametrize("key", PLAYS)
def test_native_refusal(monkeypatch, record_property, key):
    with signed_goal(monkeypatch) as setup:
        db, client, settings, http, member, _, reads, route, goal, plan = setup
        install(db, client, http, member, key, goal)
        prepare(db, client, monkeypatch)
        scope = binding.BindingScope(ORG, ENV, fx.ENV_ID, fx.REQUESTER, goal, plan["id"], key)
        stamp = db.execute("SELECT updated_at FROM connectors WHERE id=%s", (CID,)).fetchone()[0].isoformat()
        candidate = untrusted(scope, CID, stamp)
        ctx = SimpleNamespace(client=client, settings=settings, org_id=ORG, environment_name=ENV, connector_id=CID)
        marker = dict(candidate, connectorRevision=stamp, recordId=DEAL, readAction=READ, observedDigest="a"*64)
        reads.clear()
        def unavailable(*a, **kw):
            pytest.fail("no provider validation or refresh permitted in a metadata-only check")
        monkeypatch.setattr(hubspot_oauth, "refresh_hubspot_token", unavailable)
        monkeypatch.setattr(hubspot_oauth, "introspect_hubspot_access_token", unavailable)
        args = {"deal_id": DEAL, "properties": CHANGE}
        body = dict(revisionId=plan["id"], playKey=key, action=ACTION, connectorId=CID,
                    arguments=args, confirmed=True)
        with psycopg.connect(db.info.dsn, autocommit=True) as audit:
            for drift in ({}, {"generation": 2}, {"scopes": SCOPES[:1]}, {"active": False},
                          {"hub_id": "23502"}, {"expires_in": 0}):
                # Rotate only the cached, non-secret metadata. The real connector remains native.
                with db.transaction(force_rollback=True):
                    metadata = {**candidate["grant"], **drift}
                    db.execute("UPDATE connectors SET config=config||%s::jsonb WHERE id=%s",
                               (Jsonb(metadata), CID))
                    reply = http.post(f"{route}/{goal}/inputs/confirm", headers=member, json=body)
                    assert reply.status_code == 200 and reply.json()["status"] == "clarification_required"
                    assert reply.json()["dispatchable"] is False
                    assert reply.json()["reason"] == "Select an authorized managed connector"
                    with pytest.raises(binding.CapabilityBindingRequired, match="authorized managed"):
                        binding.recheck_prepared_connector(client, scope, marker)
                    with pytest.raises(ToolValidationError) as refused:
                        binding.verify_governed_write_before_dispatch(ctx, marker["arguments"], marker)
                    assert refused.value.code == "governed_binding_connector"
                    assert revisions(db, goal) == [(plan["id"], None)]
                    no_effect(db)
            assert not reads
            assert revisions(audit, goal) == [(plan["id"], None)]
            assert audit.execute("SELECT count(*) FROM audit_events WHERE action='goal.inputs_confirmed'").fetchone() == (0,)
            no_effect(audit)
        record_property("native", "six cached shapes refused by signed confirm, execute recheck and dispatch guard; zero effects")


def test_locked_native_refusal(record_property):
    # Use the repository's disposable role/DDL fixture and the actual locked RPC.
    with rpc.pg_cluster(rpc.DDL, rpc.SCHEMA, rpc.MIGRATION.read_text()) as pg, psycopg.connect(
            host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True) as setup:
        org, actor, env, goal, plan, connector = rpc.ORG, rpc.ACTOR, rpc.ENV, rpc.GOAL, rpc.PLAN, rpc.CONNECTOR
        key = "pipeline-progression"
        scope = binding.BindingScope(org, ENV, env, actor, goal, plan, key)
        config = {"auth_type": "oauth", "oauth_provider": "hubspot", "oauth_environment": ENV, "hub_id": ACCOUNT}
        setup.execute("INSERT INTO organization_members VALUES (%s,%s,'admin')", (org, actor))
        setup.execute("INSERT INTO environments(id,org_id,name,is_active) VALUES (%s,%s,%s,true)", (env, org, ENV))
        contract = {"environmentId": env, "metricKey": "deals_won", "sourceSystem": "hubspot",
                    "verificationRecipe": "crm-deal-progress"}
        setup.execute("INSERT INTO goals VALUES (%s,%s,'objective',%s,'planned')", (goal, org, Jsonb({"contract": contract})))
        steps = Jsonb([{"playKey": key, "capabilityActions": {"update": ACTION},
                        "capabilityVendors": {"update": "hubspot"}}])
        setup.execute("INSERT INTO goal_plans(id,org_id,goal_id,estimated_impact,proposed_steps) VALUES (%s,%s,%s,%s,%s)",
                      (plan, org, goal, Jsonb({"environmentId": env, "revision": 1}), steps))
        stamp, = setup.execute("""INSERT INTO connectors(id,org_id,environment,type,vendor,status,config)
            VALUES (%s,%s,%s,'hubspot','hubspot','active',%s) RETURNING updated_at""",
            (connector, org, ENV, Jsonb(config))).fetchone()
        candidate = untrusted(scope, connector, stamp.isoformat())
        selected = binding.GovernedWriteInput(connector, ACTION, {"deal_id": DEAL, "properties": CHANGE})
        selection = digest_plan_args({"version": 2, "scope": asdict(scope), "selected": asdict(selected)})

        def call(db, payload):
            with db.transaction():
                db.execute("SET LOCAL ROLE service_role")
                assert db.execute("SELECT current_user").fetchone() == ("service_role",)
                return db.execute("""SELECT public.confirm_objective_governed_write_binding(
                    %s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (org, actor, env, ENV, goal, plan, connector, selection,
                     Jsonb(payload) if payload is not None else None)).fetchone()[0]

        with psycopg.connect(setup.info.dsn, autocommit=True) as caller:
            assert call(caller, candidate) is None
            assert setup.execute("SELECT count(*) FROM goal_plans").fetchone() == (1,)
            # A stored legacy successor is negative input only. No preparer,
            # provider, receipt or learning evidence is inferred from this row.
            impact = dict(revision=2, environmentId=env, bindingParentId=plan, bindingSelection=selection,
                          capabilityInputBinding=candidate, bindingDispatchable=False)
            setup.execute("INSERT INTO goal_plans(org_id,goal_id,estimated_impact,proposed_steps) VALUES (%s,%s,%s,%s)",
                          (org, goal, Jsonb(impact), steps))
            for drift in ({}, {"generation": 2}, {"scopes": []}, {"hub_id": "23502"}, {"active": False}):
                setup.execute("UPDATE connectors SET config=%s WHERE id=%s",
                              (Jsonb({**config, **candidate["grant"], **drift}), connector))
                assert call(caller, None) is None
                assert call(caller, candidate) is None
            assert setup.execute("SELECT count(*) FROM goal_plans").fetchone() == (2,)
            assert setup.execute("SELECT count(*) FROM audit_events").fetchone() == (0,)
        record_property("native", "service_role SQL: first input and ten legacy replay probes refused; no successor/audit")
