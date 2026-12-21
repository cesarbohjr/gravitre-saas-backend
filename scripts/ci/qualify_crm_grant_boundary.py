"""Provider-free guards only. Never substitute a grant for the native SQL/Python checks."""
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from psycopg.types.json import Jsonb

from app.outcome_packs.registry import get_recipe
from app.services import objective_capability_binding as binding
from app.services import stale_run_recovery, write_connector_readiness
from app.services.tool_types import ToolValidationError
from qualify_crm_deal_preflight import (
    ACCOUNT, CHANGE, CID, DEAL, ENV, OPEN, ORG, PLAYS, fx, hubspot, install, signed, signed_goal,
)
from qualify_crm_v2_fields import ACTION, no_effect, prepare, revisions

pytestmark = fx.requires_pg
READ, WRITE = "crm.objects.deals.read", "crm.objects.deals.write"
SOURCE = dict(account=ACCOUNT, connector_id=CID, environment=ENV, record_id=DEAL)
ARGS = dict(connector_id=CID, deal_id=DEAL, properties=CHANGE)
FIELDS = [
    {"dealstage": "closedwon"}, {"amount": "12"}, {"closedate": "2027-01-02"},
    {"pipeline": "other"}, {**CHANGE, "dealstage": "closedlost"}, {"hs_next_step": "  "},
    {"hs_next_step": 7}, {"hs_next_step": False}, {"hs_next_step": None}, {}, {"nextStep": "x"},
]


class Refused(ValueError):
    pass


def require(condition, reason):
    if not condition:
        raise Refused(reason)


class Check:
    """An additional veto. Metadata is supplied only by a disposable issuer table."""
    def __init__(self, db, goal, plan, key):
        self.db = db
        self.scope = binding.BindingScope(ORG, ENV, fx.ENV_ID, fx.REQUESTER, goal, plan["id"], key)
        self.rev, = db.execute("SELECT updated_at FROM connectors WHERE id=%s", (CID,)).fetchone()
        assert self.rev
        db.execute("""CREATE TABLE fixture_grant(connector uuid PRIMARY KEY, generation int, reply jsonb,
                      valid_until timestamptz)""")
        db.execute("INSERT INTO fixture_grant VALUES (%s,1,NULL,now())", (CID,))
        self.reply = dict(issuer="hubspot", app_id=71, client_id="fixture", hub_id=int(ACCOUNT),
                          scopes=[READ, WRITE], active=True, token_use="access_token", generation=2)
        self.refresh()

    def refresh(self, **delta):
        # Requested scopes and cached config never change. A replacement response
        # carries no implicit account, scope, or expiration from the previous grant.
        self.db.execute("""UPDATE fixture_grant SET generation=2,reply=%s,
                           valid_until=clock_timestamp() + %s * interval '1 second' WHERE connector=%s""",
                        (Jsonb({**self.reply, **delta}), delta.get("expires", 600), CID))

    def __call__(self, action, args, *, scope, require_open=True):
        require(scope == self.scope and action == ACTION, "scope")
        require(isinstance(args, dict) and set(args) == set(ARGS)
                and args["connector_id"] == CID and args["deal_id"] == DEAL, "target")
        fields = args["properties"]
        require(isinstance(fields, dict) and set(fields) == {"hs_next_step"}
                and type(fields["hs_next_step"]) is str and fields["hs_next_step"].strip(), "fields")
        rows = self.db.execute("""SELECT g.reply, g.generation, g.valid_until > clock_timestamp(),
            d.stage,d.last_activity < now()-interval '30 days'
            FROM fixture_grant g JOIN connectors c ON c.id=g.connector
            JOIN environments e ON e.name=c.environment AND e.org_id=c.org_id AND e.is_active
            JOIN fixture_deal d ON d.account=c.config->>'hub_id' AND d.id=%s
            JOIN goals o ON o.id=%s AND o.org_id=c.org_id
            JOIN organization_members m ON m.org_id=c.org_id AND m.user_id=%s
            WHERE c.org_id=%s AND c.id=%s AND c.vendor='hubspot' AND c.status='active'
              AND c.environment=%s AND e.id=%s AND c.updated_at=%s AND d.account=%s
              AND m.role IN ('admin','owner') AND c.deleted_at IS NULL
              AND o.success_metrics->'contract'->>'environmentId'=e.id::text
              AND o.success_metrics->'contract'->>'sourceSystem'='hubspot'
              AND o.success_metrics->'contract'->>'verificationRecipe'='crm-deal-progress'
              AND o.success_metrics->'contract'->>'metricKey'='deals_won'""",
            (DEAL, scope.objective_id, scope.actor_id, ORG, CID, ENV, fx.ENV_ID, self.rev, ACCOUNT)).fetchall()
        require(len(rows) == 1 and revisions(self.db, scope.objective_id) == [(scope.revision_id, None)], "binding")
        grant, generation, fresh, stage, stalled = rows[0]
        require(isinstance(grant, dict) and fresh and grant.get("active") is True
                and grant.get("generation") == generation and grant.get("token_use") == "access_token"
                and grant.get("issuer") == "hubspot" and grant.get("app_id") == 71
                and grant.get("client_id") == "fixture" and grant.get("hub_id") == int(ACCOUNT)
                and isinstance(grant.get("scopes"), list)
                and READ in grant["scopes"] and WRITE in grant["scopes"], "grant")
        require(not require_open or (stage == OPEN and stalled), "eligibility")


DRIFT = [dict(scopes=[READ]), dict(scopes=[WRITE]), dict(scopes=None), dict(hub_id=23502),
         dict(hub_id=None), dict(issuer="other"), dict(app_id=72), dict(client_id="other"),
         dict(active=False), dict(active=None), dict(expires=-1), dict(generation=1), dict(token_use="refresh_token")]


@pytest.mark.parametrize("key", PLAYS)
def test_confirmation(monkeypatch, key, record_property):
    with signed_goal(monkeypatch) as setup:
        db, client, _, http, member, _, reads, route, goal, plan = setup
        install(db, client, http, member, key, goal)
        prepare(db, client, monkeypatch)
        guard = Check(db, goal, plan, key)
        original = binding.bind_governed_write_input
        delegated = []

        def guarded(client, settings, *, scope, selected):
            try:
                require(selected.connector_id == CID, "target")
                guard(selected.action, {"connector_id": selected.connector_id, **selected.arguments}, scope=scope)
            except Refused as exc:
                raise binding.CapabilityBindingRequired("fixture veto " + str(exc)) from exc
            delegated.append(scope)
            return original(client, settings, scope=scope, selected=selected)

        monkeypatch.setattr(binding, "bind_governed_write_input", guarded)

        def confirm(fields, **extra):
            body = dict(revisionId=plan["id"], playKey=key, action=ACTION, connectorId=CID,
                        arguments=dict(deal_id=DEAL, properties=fields), confirmed=True)
            result = http.post(f"{route}/{goal}/inputs/confirm", headers=member, json={**body, **extra})
            assert result.status_code == 200 and result.json()["dispatchable"] is False
            return result.json()

        reads.clear()
        for fields in FIELDS:
            assert confirm(fields)["reason"] == "fixture veto fields"
        for delta in DRIFT:
            guard.refresh(**delta)
            assert confirm(CHANGE)["reason"] == "fixture veto grant"
        guard.refresh()
        assert confirm(CHANGE, arguments=dict(deal_id="other", properties=CHANGE))["reason"] == "fixture veto target"
        assert confirm(CHANGE, connectorId=fx.OTHER_CONNECTOR)["reason"] == "fixture veto target"
        assert confirm(CHANGE, action="hubspot.deals.update_stage")["reason"] == "fixture veto scope"
        assert not delegated and not reads
        with db.transaction(force_rollback=True):
            db.execute("UPDATE connectors SET updated_at=updated_at+interval '1 minute' WHERE id=%s", (CID,))
            assert confirm(CHANGE)["reason"] == "fixture veto binding"
        with db.transaction(force_rollback=True):
            db.execute("UPDATE fixture_deal SET last_activity=now()")
            assert confirm(CHANGE)["reason"] == "fixture veto eligibility"
        assert not delegated
        with psycopg.connect(db.info.dsn, autocommit=True) as audit:
            assert revisions(audit, goal) == [(plan["id"], None)]
            no_effect(audit)
        result = confirm(CHANGE)
        assert delegated == [guard.scope]
        with psycopg.connect(db.info.dsn, autocommit=True) as audit:
            no_effect(audit)
            if result["status"] != "prepared":
                assert revisions(audit, goal) == [(plan["id"], None)] and not reads
                assert audit.execute("SELECT count(*) FROM audit_events WHERE action='goal.inputs_confirmed'").fetchone() == (0,)
                assert result.get("reason") == "Select an authorized managed connector"
                record_property("boundary", "29 vetoes; valid staged grant stopped by native managed check; zero effects")
        assert result["status"] == "prepared", "valid staged grant did not prepare v2"
        assert reads == [OPEN]
        record_property("boundary", "native prepared only; dispatch not assessed")


def ordinary_setup(db, settings):
    # Separate database, existing ordinary Play, never fall back from a failed confirmation.
    db.execute("""UPDATE connectors SET updated_at=clock_timestamp(), config=(config-'auth_provider') ||
          jsonb_build_object('auth_type','oauth','oauth_provider','hubspot','oauth_environment',environment)
          WHERE id=%s AND config->>'auth_provider'='oauth'""", (CID,))
    db.execute("INSERT INTO auth.users(id) VALUES (%s)", (fx.SECOND,))
    db.execute("INSERT INTO organization_members(org_id,user_id,role) VALUES (%s,%s,'admin')", (ORG, fx.SECOND))
    assert len({fx.REQUESTER, fx.REVIEWER, fx.SECOND}) == 3
    return signed(fx.SECOND, settings)


def ordinary_parameters(params):
    # Only the two canonical, resolved routing annotations may accompany
    # approved arguments. The connector stays in the exact target comparison.
    data = dict(params)
    require(data.pop("_capability_resolved_from", "crm.deal.update") == "crm.deal.update", "capability")
    require(data.pop("_capability_resolved_vendor", "hubspot") == "hubspot", "vendor")
    return data


def receipt(db, run):
    (identity, args, generation, committed), = db.execute("""SELECT id::text,original_args,
        claim_generation,dispatch_committed_at FROM write_invoke_idempotency
        WHERE org_id=%s AND authority_run_id=%s AND connector_id=%s AND invoke_action=%s
        AND status='completed' AND dispatch_claim_generation=claim_generation""",
        (ORG, run, CID, ACTION)).fetchall()
    assert committed and args.get("_approved_measurement_source") == SOURCE
    assert db.execute("SELECT count(*) FROM write_invoke_idempotency").fetchone() == (1,)
    assert db.execute("SELECT writes,stage,next_step FROM fixture_deal").fetchall() == [
        (1, OPEN, CHANGE["hs_next_step"])]
    return identity, args, generation, committed


def check_recovery(db, client, settings, guard, run, original, reads, monkeypatch):
    # Use the actual stored context on a fresh connection, no update to receipt state.
    identity, args, generation, committed = original
    def recover():
        current = receipt(db, run)
        require(current == original, "identity")
        source = args.get("_approved_measurement_source")
        require(source == SOURCE, "source")
        params = {k: v for k, v in args.items()
                  if k not in ("_approved_measurement_source", "_gravitre_recovery_environment")}
        params = ordinary_parameters(params)
        guard(ACTION, params, scope=guard.scope, require_open=False)
        require(params == ARGS, "arguments")
        return stale_run_recovery._reconcile_from_recovery_context(
            {"id": run, "org_id": ORG, "environment": ENV, "triggered_by": fx.REQUESTER},
            {"step_type": "connector"},
            {"id": identity, "invoke_action": ACTION, "connector_id": CID, "original_args": args,
             "claim_generation": generation, "dispatch_committed_at": committed}, client, settings)
    reads.clear()
    for delta in DRIFT:
        guard.refresh(**delta)
        with pytest.raises(Refused, match="grant"):
            recover()
    assert not reads
    guard.refresh()
    # The older transport always returns the next step. Also force the
    # response to contain exactly what the catalog GET requested.
    projected = []
    raw = hubspot._request
    def requested_only(method, path, *a, **kw):
        assert method == "GET" and path == "/crm/v3/objects/deals/" + DEAL
        row = raw(method, path, *a, **kw)
        names = set(kw["params"]["properties"].split(","))
        projected.append("hs_next_step" in names)
        row["properties"] = {k: v for k, v in row["properties"].items() if k in names}
        return row

    with monkeypatch.context() as restricted:
        restricted.setattr(hubspot, "_request", requested_only)
        missing = recover()
        assert len(projected) == 1
        if projected[0]:
            assert missing.state == "applied" and missing.resource_id == DEAL
        else:
            assert (missing.state, missing.detail) == ("unknown", "requested_field_unobserved")
        assert receipt(db, run) == original
    reads.clear()
    result = recover()
    assert reads == [OPEN] and receipt(db, run) == original
    return result, missing.state


def check_outcomes(db, client, settings, guard, run, original, monkeypatch, reads):
    # GET observations only. Simulate a downstream rule triggered by this edit,
    # then repeat with missing provenance. Never issue a terminal update.
    identity, _, _, committed = original
    (action_id, meta), = db.execute("""SELECT id::text,metadata FROM intelligence_outcome_events
        WHERE workflow_run_id=%s AND metadata->>'verification_state'='ACTIONED'""", (run,)).fetchall()
    assert meta["governed_receipt"]["receiptId"] == identity
    assert meta["governed_receipt"]["source"] == SOURCE
    assert db.execute("SELECT count(*) FROM strategy_performance_records").fetchone() == (0,)
    assert db.execute("SELECT count(*) FROM intelligence_learning_signals").fetchone() == (0,)
    before = revisions(db, guard.scope.objective_id)
    raw = hubspot._request
    def observation(method, path, *args, **kwargs):
        assert method == "GET"
        row = raw(method, path, *args, **kwargs)
        if path == "/crm/v3/objects/deals/" + DEAL:
            assert row["properties"]["hs_next_step"] == CHANGE["hs_next_step"]
            if simulate_transition:
                row["properties"].update(dealstage="closedwon", hs_is_closed="true", hs_is_closed_won="true")
        return row
    monkeypatch.setattr(hubspot, "_request", observation)
    reader = fx.measurement.tool_reader(client, ORG, settings, environment_name=ENV, connector_id=CID)
    observed = []
    (parent, generation, at), = db.execute(
        "SELECT parent::text,generation,changed_at FROM fixture_automation").fetchall()
    assert (parent, generation) == (identity, original[2]) and committed <= at < committed + timedelta(hours=25)
    effect = (parent, generation)
    metrics = {"crm-deal-progress": "deals_won", "crm-deal-close-timing": "average_deal_size"}

    def filtered(recipe, record, windows):
        guard(ACTION, ARGS, scope=guard.scope, require_open=False)
        current = reader(recipe, record, windows)
        assert record == DEAL and current["measurement_source"] == SOURCE
        stage = current["current"]["evidence"]["stage_outcome"]
        if stage == "open":
            return current
        # A single receipt can feed multiple recipes. No consumer gets a
        # self-triggered or unresolved transition, even for another metric.
        assert stage == "won" and recipe.key in metrics
        contribution, = [c for c in recipe.contributions if c.metric_key == metrics[recipe.key]]
        raw_decision = fx.measurement.evaluate_contribution(contribution, current, authority_action=ACTION)
        assert raw_decision.decision == "success"
        cause = "self" if effect == (identity, original[2]) else "unknown"
        observed.append((recipe.key, cause))
        return {}

    # The guard admits an unchanged, observed open record. Do not score it.
    simulate_transition = False
    for recipe_key in metrics:
        _, recipe = get_recipe(recipe_key)
        record = filtered(recipe, DEAL, {fx.measurement.READ_EXPECTED_SOURCE: SOURCE})
        assert record["current"]["evidence"]["stage_outcome"] == "open"
    assert not observed
    simulate_transition = True
    for hours, cause in ((25, "self"), (26, "unknown"), (27, "unknown")):
        if cause == "unknown":
            effect = None
        reads.clear()
        summary = fx.measurement.measure_pending_play_results(
            client, org_id=ORG, settings=settings, reader=filtered, now=committed + timedelta(hours=hours))
        assert summary["scanned"] == 1 and not summary["errors"]
        assert reads and sorted(observed[-2:]) == sorted((name, cause) for name in metrics)
        assert any(g["outcomeId"] == action_id and g["message"].startswith("deals_won:")
                   and g["kind"] == "evidence_gap" for g in summary["exceptions"])
        assert db.execute("""SELECT count(*) FROM intelligence_outcome_events WHERE
            metadata->>'verified_from_actioned_outcome_id'=%s AND metadata->>'metric_key'='deals_won'""",
            (action_id,)).fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM strategy_performance_records").fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM intelligence_learning_signals").fetchone() == (0,)
        assert db.execute("""SELECT count(*) FROM intelligence_outcome_events WHERE
            metadata->>'verified_from_actioned_outcome_id'=%s""", (action_id,)).fetchone() == (0,)
        assert revisions(db, guard.scope.objective_id) == before
        assert receipt(db, run) == original
    assert len(observed) == 6


@pytest.mark.parametrize("key", PLAYS)
@pytest.mark.parametrize("mode", ["revoke", "readback"])
def test_ordinary(monkeypatch, record_property, key, mode):
    with signed_goal(monkeypatch) as setup:
        db, client, settings, http, member, reviewer, reads, route, goal, plan = setup
        approver = ordinary_setup(db, settings)
        workflow = install(db, client, http, member, key, goal)
        guard = Check(db, goal, plan, key)
        start = http.post(f"{route}/{goal}/execute", json={}, headers=member)
        assert start.status_code == 200 and start.json()["started"] == [key]
        (run, wf, status), = db.execute("SELECT id::text,workflow_id::text,status FROM workflow_runs").fetchall()
        assert (wf, status) == (workflow, "pending_approval")
        path = f"/api/workflows/runs/{run}"
        assert http.post(path + "/approve", json={}, headers=member).status_code == 403
        review = http.post(path + "/approve", json={}, headers=reviewer)
        assert review.status_code == 200 and review.json()["status"] == "awaiting_approval"
        def parameters():
            return db.execute("SELECT parameters FROM workflow_runs WHERE id=%s", (run,)).fetchone()[0]
        shown, = parameters()["_graph_execution"]["approval_context"]["proposed_writes"]
        assert shown["arguments"] == ARGS and shown["invoke_action"] == ACTION
        guard(ACTION, shown["arguments"], scope=guard.scope)
        checks = []
        # Observable response from a disposable automation tied to the exact
        # committed invoke. It can only be created by a successful next-step edit.
        db.execute("""CREATE TABLE fixture_automation AS
            SELECT id AS parent, dispatch_claim_generation AS generation,
                   dispatch_committed_at AS changed_at FROM write_invoke_idempotency WITH NO DATA""")
        db.execute("""CREATE FUNCTION fixture_auto() RETURNS trigger LANGUAGE plpgsql AS $automation$
          BEGIN
            INSERT INTO fixture_automation
              SELECT id,dispatch_claim_generation,clock_timestamp()
              FROM write_invoke_idempotency
              WHERE dispatch_committed_at IS NOT NULL AND dispatch_claim_generation=claim_generation
                AND invoke_action='hubspot.deals.update'
                AND original_args#>>'{properties,hs_next_step}'=NEW.next_step
                AND original_args#>>'{_approved_measurement_source,record_id}'=NEW.id
                AND original_args#>>'{_approved_measurement_source,account}'=NEW.account;
            RETURN NEW;
          END; $automation$""")
        db.execute("""CREATE TRIGGER after_next_step AFTER UPDATE OF next_step ON fixture_deal
            FOR EACH ROW WHEN (NEW.next_step IS DISTINCT FROM OLD.next_step) EXECUTE FUNCTION fixture_auto()""")
        original = write_connector_readiness.assert_write_connector_ready
        def checked(ctx, action, params):
            try:
                require(str(ctx.run_id) == run and str(ctx.org_id) == ORG and ctx.environment_name == ENV, "context")
                data = ordinary_parameters(params)
                claim = data.pop("_gravitre_idempotency_key", None)
                require(bool(claim) and db.execute("""SELECT count(*) FROM write_invoke_idempotency
                    WHERE org_id=%s AND authority_run_id=%s AND invoke_action=%s AND connector_id=%s
                    AND idempotency_key=%s AND dispatch_committed_at IS NULL""",
                    (ORG, run, ACTION, CID, claim)).fetchone() == (1,), "claim")
                # Reproduce the first adapter's refusal on this same claimed run.
                # Only the verified transport/routing annotations may differ.
                with pytest.raises(Refused, match="^target$"):
                    guard(action, params, scope=guard.scope)
                require(data == shown["arguments"], "approved")
                guard(action, data, scope=guard.scope)
            except Refused as exc:
                checks.append(str(exc))
                raise ToolValidationError("fixture refusal", code="fixture_refused") from exc
            checks.append("valid")
            return original(ctx, action, params)
        monkeypatch.setattr(write_connector_readiness, "assert_write_connector_ready", checked)
        raw = hubspot._request
        sent = []
        def transport(method, path, *args, **kwargs):
            if method == "PATCH":
                assert checks == ["valid"] and not sent and path == "/crm/v3/objects/deals/" + DEAL
                assert kwargs["json_body"] == {"properties": CHANGE}
                guard(ACTION, {**ARGS, **kwargs["json_body"]}, scope=guard.scope)
                sent.append(method)
            return raw(method, path, *args, **kwargs)
        monkeypatch.setattr(hubspot, "_request", transport)
        decision = {"decision": "approved"}
        assert http.post(path + "/resume", json=decision, headers=member).status_code == 403
        assert not checks and not sent
        if mode == "revoke":
            guard.refresh(active=False)
        completed = http.post(path + "/resume", json=decision, headers=approver)
        with psycopg.connect(db.info.dsn, autocommit=True) as audit:
            if mode == "revoke":
                assert completed.status_code == 200 and completed.json()["status"] == "failed"
                assert audit.execute("SELECT count(*) FROM fixture_automation").fetchone() == (0,)
                assert checks == ["grant"] and not sent
                assert audit.execute("SELECT writes,next_step FROM fixture_deal").fetchall() == [(0, None)]
                assert audit.execute("""SELECT count(*) FROM write_invoke_idempotency
                    WHERE dispatch_committed_at IS NOT NULL OR status='completed'""").fetchone() == (0,)
                assert audit.execute("SELECT count(*) FROM intelligence_outcome_events WHERE metadata ? 'governed_receipt'").fetchone() == (0,)
                record_property("boundary", "revoked after proposal; precommit veto; zero PATCH/dispatch/receipt")
                return
            assert checks == ["valid"]
            assert completed.status_code == 200 and completed.json()["status"] == "completed"
            assert checks == ["valid"] and sent == ["PATCH"]
            sealed, = parameters()[fx.APPROVAL_SCOPE_KEY][fx.GATE_SEALS_KEY]
            assert all(sealed[field] == shown[field] for field in ("arguments", "fingerprint", "invoke_action"))
            assert http.post(path + "/resume", json=decision, headers=approver).status_code == 400
            saved = receipt(audit, run)
            result, projected_state = check_recovery(audit, client, settings, guard, run, saved, reads, monkeypatch)
            check_outcomes(audit, client, settings, guard, run, saved, monkeypatch, reads)
            assert sent == ["PATCH"]
            record_property("boundary", "ordinary only; two approvers; one PATCH/receipt; 13 recovery vetoes; "
                            "both recipes raw success, automatic/unknown/replay zero results/signals/votes; projected GET=" + projected_state + "; full fixture GET=" + result.state)
            assert result.state == "applied" and result.resource_id == DEAL
