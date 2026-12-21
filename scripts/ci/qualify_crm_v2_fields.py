"""Disposable v2 confirmation boundary only. Never approve, dispatch or score a deal."""
from types import SimpleNamespace

import psycopg
import pytest
from psycopg.types.json import Jsonb

from qualify_crm_deal_preflight import ACCOUNT, CHANGE, CID, DEAL, OPEN, ORG, PLAYS, fx, hubspot, install, signed_goal

pytestmark = fx.requires_pg
ACTION = "hubspot.deals.update"
RPC = "confirm_objective_governed_write_binding"


def prepare(db, client, patch):
    # The installed in-run case has no lifetime columns on environments and uses
    # OAuth. The v2 contract requires a managed connector and a current revision.
    db.execute("ALTER TABLE environments ADD COLUMN IF NOT EXISTS created_at timestamptz DEFAULT now()")
    db.execute("ALTER TABLE goal_plans ADD COLUMN IF NOT EXISTS required_agents uuid[]")
    assert db.execute("""UPDATE connectors SET config=config || '{"auth_provider":"managed"}'::jsonb,
        created_at=clock_timestamp(),updated_at=clock_timestamp()
        WHERE id=%s AND org_id=%s AND config->>'hub_id'=%s""", (CID, ORG, ACCOUNT)).rowcount == 1
    db.execute((fx.MIGRATIONS / "20261218120000_confirm_objective_governed_write_binding.sql").read_text())
    previous = client.rpc

    def rpc(name, args):
        if name != RPC:
            return previous(name, args)
        keys = ("p_org", "p_actor", "p_env", "p_env_name", "p_objective", "p_expected",
                "p_connector", "p_selection", "p_binding")
        assert set(args) == set(keys)

        def execute():
            params = [args[k] for k in keys[:-1]]
            params.append(Jsonb(args["p_binding"]) if args["p_binding"] is not None else None)
            row = db.execute("SELECT public.confirm_objective_governed_write_binding("
                             "%s,%s,%s,%s,%s,%s,%s,%s,%s)", params).fetchone()
            return SimpleNamespace(data=row[0])
        return SimpleNamespace(execute=execute)

    patch.setattr(client, "rpc", rpc)
    transport = hubspot._request

    def reads_only(method, path, *args, **kwargs):
        if method != "GET" or path != "/crm/v3/objects/deals/" + DEAL:
            pytest.fail("confirmation must only read the original deal")
        return transport(method, path, *args, **kwargs)

    patch.setattr(hubspot, "_request", reads_only)


def no_effect(db):
    assert db.execute("""SELECT (SELECT count(*) FROM play_runs), (SELECT count(*) FROM workflow_runs),
        (SELECT count(*) FROM run_approvals), (SELECT count(*) FROM write_invoke_idempotency),
        (SELECT count(*) FROM strategy_performance_records), (SELECT count(*) FROM intelligence_outcome_events),
        (SELECT writes FROM fixture_deal), (SELECT next_step FROM fixture_deal)""").fetchone() == (0,)*7 + (None,)


def revisions(db, goal):
    return db.execute("""SELECT id::text,estimated_impact->'capabilityInputBinding'
        FROM goal_plans WHERE org_id=%s AND goal_id=%s ORDER BY created_at,id""", (ORG, goal)).fetchall()


@pytest.mark.parametrize("key", PLAYS)
@pytest.mark.parametrize("mode", ["control", "refusal"])
def test_signed_v2_confirmation(monkeypatch, record_property, key, mode):
    with signed_goal(monkeypatch) as setup:
        db, client, _, http, member, _, reads, route, goal, plan = setup
        install(db, client, http, member, key, goal)
        prepare(db, client, monkeypatch)
        url = f"{route}/{goal}/inputs/confirm"
        assert db.execute("""SELECT id,account,stage,last_activity<now()-interval '30 days'
                             FROM fixture_deal""").fetchall() == [(DEAL, ACCOUNT, OPEN, True)]
        assert revisions(db, goal) == [(plan["id"], None)]
        no_effect(db)

        def confirm(properties, **changes):
            body = {"revisionId": plan["id"], "playKey": key, "action": ACTION, "confirmed": True,
                    "connectorId": CID, "arguments": {"deal_id": DEAL, "properties": properties}, **changes}
            response = http.post(url, json=body, headers=member)
            assert response.status_code == 200
            result = response.json()
            assert result["dispatchable"] is False
            return result

        with psycopg.connect(db.info.dsn, autocommit=True) as audit:
            if mode == "control":
                assert confirm(CHANGE, connectorId=fx.OTHER_CONNECTOR)["status"] == "clarification_required"
                assert confirm(CHANGE, action="hubspot.deals.update_stage")["status"] == "clarification_required"
                assert confirm(CHANGE, action="hubspot.sequences.enroll")["status"] == "clarification_required"
                assert revisions(audit, goal) == [(plan["id"], None)]
                reads.clear()
                prepared = confirm(CHANGE)
                assert prepared["status"] == "prepared", prepared.get("reason")
                assert reads == [OPEN]
                replay = confirm(CHANGE)
                assert replay["status"] == "replayed" and replay["revisionId"] == prepared["revisionId"]
                assert confirm({"hs_next_step": "Different"})["status"] == "clarification_required"
                rows = dict(revisions(audit, goal))
                assert set(rows) == {plan["id"], prepared["revisionId"]}
                binding = rows[prepared["revisionId"]]
                assert binding["version"] == 2 and binding["scope"]["play_key"] == key
                assert binding["record_id"] == DEAL and binding["connector_id"] == CID
                assert binding["arguments"] == {"connector_id": CID, "deal_id": DEAL, "properties": CHANGE}
                assert binding["action"] == ACTION and binding["read_action"] == "hubspot.deals.get"
                assert audit.execute("""SELECT count(*) FROM audit_events WHERE org_id=%s
                    AND action='goal.inputs_confirmed' AND resource_id=%s""", (ORG, goal)).fetchone() == (1,)
                no_effect(audit)
                record_property("fields", "one next-step revision and audit, pinned GET, replay stable, no dispatch")
                return

            # Never commit a disallowed proposal. The outer test transaction
            # rolls back the real confirmation RPC even on an unexpected accept.
            probes = {"terminal": {"dealstage": "closedwon"}, "amount": {"amount": "50"},
                      "close_date": {"closedate": "2026-12-21"}, "other": {"pipeline": "other"},
                      "mixed": {**CHANGE, "dealstage": "closedlost"}, "blank": {"hs_next_step": " "},
                      "already_closed": CHANGE}
            admitted = []
            for label, properties in probes.items():
                with db.transaction(force_rollback=True):
                    if label == "already_closed":
                        # A closed read observation only. Never mutate even the simulated deal.
                        observed = hubspot._request

                        def closed(*args, **kwargs):
                            row = observed(*args, **kwargs)
                            row["properties"].update(dealstage="closedlost", hs_is_closed="true")
                            return row

                        monkeypatch.setattr(hubspot, "_request", closed)
                    reads.clear()
                    result = confirm(properties)
                    if result["status"] == "prepared":
                        admitted.append(label)
                        assert reads == [OPEN]
                        assert dict(revisions(db, goal))[result["revisionId"]]["arguments"]["properties"] == properties
                    else:
                        assert result["status"] == "clarification_required"
                    no_effect(db)
                assert revisions(audit, goal) == [(plan["id"], None)]
                assert audit.execute("SELECT count(*) FROM audit_events WHERE action='goal.inputs_confirmed'").fetchone() == (0,)
                no_effect(audit)
            record_property("fields", "unexpectedly prepared=" + ",".join(admitted) + ", all rolled back, no dispatch")
            assert not admitted, "out-of-scope v2 confirmation must refuse before approval"
