"""Read-only recovery checks on the signed ordinary Play receipt. No new write path."""
import pytest

from app.connectors import hubspot_oauth
import qualify_crm_grant_boundary as harness
from qualify_crm_deal_preflight import ACCOUNT, CHANGE, CID, DEAL, ENV, OPEN, ORG, PLAYS, fx, hubspot

pytestmark = fx.requires_pg


@pytest.mark.parametrize("key", PLAYS)
def test_recovery_get(monkeypatch, record_property, key):
    # Keep the original envelopes, guard, approvals, receipt and replay checks.
    prior = harness.check_recovery
    inspected = []

    def probe(db, client, settings, guard, run, original, reads, monkeypatch):
        result, projection = prior(db, client, settings, guard, run, original, reads, monkeypatch)
        assert result.state == "applied"
        receipt_id, args, generation, committed = original
        assert args["_approved_measurement_source"] == harness.SOURCE
        (actor, environment), = db.execute("""SELECT triggered_by::text,environment FROM workflow_runs
            WHERE id=%s AND org_id=%s""", (run, ORG)).fetchall()
        assert (actor, environment) == (fx.REQUESTER, ENV)
        (row,), = db.execute("""SELECT to_jsonb(w) - 'result' - 'claim_token' - 'idempotency_key'
            FROM write_invoke_idempotency w WHERE id=%s AND authority_run_id=%s AND org_id=%s
            AND status='completed' AND recovery_context_bound_at IS NOT NULL
            AND dispatch_claim_generation=claim_generation AND claim_generation=%s""",
            (receipt_id, run, ORG, generation)).fetchall()
        assert row["original_args"] == args
        real = hubspot._request
        requested = []
        text = CHANGE["hs_next_step"]
        expected = {"hs_next_step": text}
        states = {}

        def read(method, path, *pos, **kw):
            assert method == "GET" and path == "/crm/v3/objects/deals/" + DEAL
            raw = real(method, path, *pos, **kw)
            fields = kw["params"]["properties"]
            requested.append(fields)
            projected = {k: v for k, v in raw["properties"].items() if k in fields.split(",")}
            row = {"id": raw["id"], "properties": projected}
            if case == "omitted":
                row["properties"] = {}
            elif case == "changed":
                row["properties"] = {"hs_next_step": "Different"}
            elif case == "case":
                row["properties"] = {"hs_next_step": text.upper()}
            elif case == "space":
                row["properties"] = {"hs_next_step": " " + text}
            elif case == "wrong_type":
                row["properties"] = {"hs_next_step": [text]}
            elif case == "echo":
                row = {"id": DEAL, "metadata": {"properties": expected}}
            elif case == "foreign":
                row = {"id": "9900001", "properties": expected, "metadata": {"id": DEAL}}
            elif case == "invalid_id":
                row = {"id": int(DEAL), "properties": expected}
            elif case == "malformed":
                row = {"id": DEAL, "properties": [expected]}
            elif case == "scope_drift":
                client.db.execute("UPDATE connectors SET updated_at=updated_at+interval '1 minute' WHERE id=%s", (CID,))
            elif case == "account_drift":
                client.db.execute("""UPDATE connectors SET config=jsonb_set(config,'{hub_id}','"23502"')
                           WHERE id=%s""", (CID,))
            return row

        def check(candidate):
            return harness.stale_run_recovery._reconcile_from_recovery_context(
                {"id": run, "org_id": ORG, "environment": environment, "triggered_by": actor},
                {"step_type": "connector"}, candidate, client, settings)

        # Wrong receipt, account or post-refresh grant must stop before the deal GET.
        with monkeypatch.context() as patch:
            patch.setattr(hubspot, "_request", read)
            current = hubspot_oauth.introspect_hubspot_access_token
            for drift in (dict(hub_id="23502"), dict(scopes=["crm.objects.deals.write"]),
                          dict(active=False), dict(expires_in=0), dict(token_use="refresh_token")):
                patch.setattr(hubspot_oauth, "introspect_hubspot_access_token",
                              lambda access: {**current(access), **drift})
                assert check(row).state == "unknown" and not requested
            patch.setattr(hubspot_oauth, "introspect_hubspot_access_token", current)
            for change in (dict(account="23502"), dict(environment="production"),
                           dict(connector_id=fx.OTHER_CONNECTOR), dict(record_id="9900001")):
                other = {**args, "_approved_measurement_source": {**harness.SOURCE, **change}}
                assert check({**row, "original_args": other}).state == "unknown" and not requested
            assert check({**row, "claim_generation": generation + 1}).state == "unknown" and not requested
            assert harness.receipt(db, run) == original
            for case in ("omitted", "changed", "case", "space", "wrong_type", "echo", "foreign",
                         "invalid_id", "malformed", "scope_drift", "account_drift", "exact"):
                assert harness.receipt(db, run) == original
                guard(harness.ACTION, harness.ARGS, scope=guard.scope, require_open=False)
                reads.clear()
                # Changes to connector state here are rolled back in the same
                # session that services catalog reads, independent of the audit connection.
                with client.db.transaction(force_rollback=True):
                    before = len(requested)
                    recon = check(row)
                    assert len(requested) == before + 1 and reads == [OPEN]
                    states[case] = recon.state
                    if case == "exact" and recon.state == "applied":
                        assert recon.resource_id == DEAL and recon.lookup_action == "hubspot.deals.get"
                        assert list(recon.evidence["compared"]) == [
                            dict(field="hs_next_step", sealed=text, observed=text, match=True)]
                assert harness.receipt(db, run) == original
        assert db.execute("SELECT config->>'hub_id' FROM connectors WHERE id=%s", (CID,)).fetchone() == (ACCOUNT,)
        inspected.append((states, projection, requested))
        return result, projection

    monkeypatch.setattr(harness, "check_recovery", probe)
    harness.test_ordinary(monkeypatch, record_property, key, "readback")
    (states, projection, requested), = inspected
    wrong = sorted(label for label, state in states.items() if label != "exact" and state != "unknown")
    projected = requested == ["hs_next_step"] * 12
    record_property("recovery", f"one signed effect and receipt; 10 pre-read refusals; projection={projection}; "
                    f"only_next_step={projected}; exact={states['exact']}; unexpected={','.join(wrong) or 'none'}")
    assert (projected, states["exact"], projection, wrong) == (True, "applied", "applied", [])
