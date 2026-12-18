"""D08: the connector-neutral confirmation RPC, on a disposable Postgres.

``confirm_objective_governed_write_binding`` applies v1's organization, administrator,
environment, revision, connector and plan-step checks with the connector's system
taken from the action key, and persists only typed v2 metadata.
"""
from uuid import UUID

import psycopg
import pytest
from psycopg.types.json import Jsonb

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import ACTOR, DDL, ENV, GOAL, ORG, PLAN

CONNECTOR = str(UUID(int=81))
OTHER_ORG = str(UUID(int=99))
UPDATE = "freshservice.tickets.update_status"
CREATE = "hubspot.contacts.create"
SCHEMA = """
CREATE TABLE organization_members (org_id uuid,user_id uuid,role text);
CREATE TABLE connectors (id uuid PRIMARY KEY, org_id uuid, environment text, type text, vendor text,
    status text, config jsonb, created_at timestamptz DEFAULT '2026-12-02', updated_at timestamptz DEFAULT '2026-12-03', deleted_at timestamptz);
ALTER TABLE goal_plans ALTER COLUMN id SET DEFAULT gen_random_uuid(),
    ADD COLUMN required_connectors text[], ADD COLUMN required_agents uuid[], ADD COLUMN approval_gates jsonb;
CREATE TABLE audit_events(org_id uuid,actor_id uuid,action text,resource_type text,resource_id uuid,metadata jsonb);
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO service_role;
-- Supabase's default privileges give every API role EXECUTE on new functions.
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT EXECUTE ON FUNCTIONS TO anon, authenticated, service_role;
"""
MIGRATION = MIGRATIONS / "20261218120000_confirm_objective_governed_write_binding.sql"
SELECTION = "a" * 64


def _binding(**over):
    body = {
        "version": 2, "action": UPDATE, "connector_id": CONNECTOR,
        "connector_revision": "2026-12-03T00:00:00+00:00",
        "arguments": {"ticket_id": 42, "status": 4, "connector_id": CONNECTOR},
        "record_id": "42", "read_action": "freshservice.tickets.get", "observed_digest": "b" * 64,
        "scope": {"org_id": ORG, "actor_id": ACTOR, "environment_id": ENV, "environment_name": "synthetic",
                  "objective_id": GOAL, "revision_id": PLAN, "play_key": "play-1"},
        "digest": "c" * 64, "extra": "dropped",
    }
    for key, value in over.items():
        if key.startswith("scope_"):
            body["scope"][key[6:]] = value
        else:
            body[key] = value
    return body


@requires_pg
def test_v2_confirmation_rpc():
    with pg_cluster(DDL, SCHEMA, MIGRATION.read_text()) as pg, psycopg.connect(
        host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True
    ) as db:
        db.execute("INSERT INTO organization_members VALUES (%s,%s,'admin')", (ORG, ACTOR))
        db.execute("INSERT INTO environments(id,org_id,name,is_active) VALUES (%s,%s,'synthetic',true)", (ENV, ORG))
        db.execute("INSERT INTO goals VALUES (%s,%s,'objective',%s,'planned')", (GOAL, ORG, Jsonb({"contract": {"environmentId": ENV}})))
        db.execute("INSERT INTO goal_plans(id,org_id,goal_id,estimated_impact,proposed_steps) VALUES (%s,%s,%s,%s,%s)",
                   (PLAN, ORG, GOAL, Jsonb({"revision": 1, "environmentId": ENV}),
                    Jsonb([{"playKey": "play-1", "capabilityActions": {"w": UPDATE, "c": CREATE},
                            "capabilityVendors": {"w": "freshservice", "c": "hubspot"}}])))
        db.execute("INSERT INTO connectors(id,org_id,environment,type,status,config) VALUES (%s,%s,'synthetic','freshservice','active',%s)",
                   (CONNECTOR, ORG, Jsonb({"auth_provider": "managed"})))

        def call(binding, *, actor=ACTOR, selection=SELECTION, expected=PLAN, org=ORG, role="service_role"):
            db.execute(f"SET ROLE {role}")
            try:
                return db.execute(
                    "SELECT confirm_objective_governed_write_binding(%s,%s,%s,'synthetic',%s,%s,%s,%s,%s)",
                    (org, actor, ENV, GOAL, expected, CONNECTOR, selection, Jsonb(binding) if binding is not None else None),
                ).fetchone()[0]
            finally:
                db.execute("RESET ROLE")

        def plans():
            return db.execute("SELECT count(*) FROM goal_plans").fetchone()[0]

        # Only the backend may call it, despite Supabase's default EXECUTE grants.
        signature = "confirm_objective_governed_write_binding(uuid,uuid,uuid,text,uuid,uuid,uuid,text,jsonb)"
        for role, allowed in (("authenticated", False), ("anon", False), ("public", False), ("service_role", True)):
            assert db.execute("SELECT has_function_privilege(%s, %s, 'EXECUTE')",
                              (role, signature)).fetchone() == (allowed,), role
        for role in ("authenticated", "anon"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                call(_binding(), role=role)

        refusals = [
            _binding(version=1),
            # The plan proposes this write, but the selected connector is another system's.
            _binding(action=CREATE, arguments={"email": "a@example.test", "connector_id": CONNECTOR},
                     record_id=None, read_action=None, observed_digest=None),
            _binding(action="not-an-action"),
            _binding(connector_id=str(UUID(int=82))),
            _binding(connector_revision="2026-12-04T00:00:00+00:00"),
            _binding(arguments={"ticket_id": 42, "connector_id": str(UUID(int=82))}),
            _binding(arguments=[1]),
            _binding(arguments={"blob": "x" * 17_000}),
            _binding(record_id=42),                                         # record id is text
            _binding(record_id=None),                                       # record, read and digest go together
            _binding(read_action="hubspot.contacts.get"),
            _binding(observed_digest="not-hex"),
            _binding(scope_play_key="play-2"),
            _binding(scope_environment_id=GOAL),
            _binding(scope_actor_id=OTHER_ORG),
            _binding(scope_revision_id=GOAL),
        ]
        for refused in refusals:
            assert call(refused) is None, refused
        assert call(_binding(), selection="short") is None
        assert call(_binding(), actor=OTHER_ORG) is None                    # not an admin
        assert call(_binding(), org=OTHER_ORG) is None
        assert call(None) is None
        db.execute("UPDATE connectors SET config='{\"auth_provider\":\"api_key\"}'")
        assert call(_binding()) is None
        db.execute("UPDATE connectors SET config='{\"auth_provider\":\"managed\"}'")
        assert plans() == 1

        prepared = call(_binding())
        assert prepared["status"] == "prepared"
        row = db.execute("SELECT estimated_impact FROM goal_plans WHERE id=%s", (prepared["revisionId"],)).fetchone()[0]
        sealed = row["capabilityInputBinding"]
        assert row["bindingDispatchable"] is False and row["bindingParentId"] == PLAN and row["revision"] == 2
        assert "extra" not in sealed and "digest" not in sealed and sealed["version"] == 2
        assert (sealed["action"], sealed["record_id"], sealed["arguments"]["status"]) == (UPDATE, "42", 4)
        assert db.execute("SELECT metadata->>'bindingVersion' FROM audit_events").fetchone() == ("2",)

        # An exact replay against the old parent reads the prepared revision back.
        assert call(None) == {"status": "replayed", "revisionId": prepared["revisionId"]}
        assert call(None, selection="d" * 64) is None
        assert plans() == 2

        # A v1 confirmation never replays as v2.
        db.execute("UPDATE goal_plans SET estimated_impact = jsonb_set(estimated_impact,'{capabilityInputBinding,version}','1') WHERE id=%s",
                   (prepared["revisionId"],))
        assert call(None) is None
