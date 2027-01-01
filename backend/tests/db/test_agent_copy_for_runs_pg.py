"""An agent made, changed, stopped or deleted through the API is the one that runs (real PostgreSQL and PostgREST).

Agents are kept in two tables. Runs, instructions and handoffs read ``agents``. The copy to it named a column the table doesn't have, so it
was refused each time and nobody was told: an instruction for such an agent couldn't be saved, and stopping an agent made on the website
didn't reach its jobs. The columns below are those of the migrations on 1 January 2027."""
from __future__ import annotations

from contextlib import ExitStack

import httpx
import pytest
from postgrest import SyncPostgrestClient

from app.operators import repository
from app.operators.agent_intelligence import resolve_agent_record
from tests.db.pg_harness import pg_cluster, requires_pg
from tests.db.test_workflow_create_contract_mirror_pg import _postgrest

pytestmark = requires_pg

ORG, OTHER = "11111111-1111-4111-8111-111111111111", "99999999-1111-4111-8111-111111111111"
CRM, CHAT, FOREIGN = (f"33333333-3333-4333-8333-33333333333{n}" for n in range(3))
TUNED, THEIRS = (f"44444444-4444-4444-8444-44444444444{n}" for n in range(2))

SCHEMA = f"""
    CREATE ROLE wf_api;
    CREATE TABLE agents(id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, name text NOT NULL DEFAULT '', purpose text, role text, model text,
      capabilities jsonb NOT NULL DEFAULT '[]', systems jsonb NOT NULL DEFAULT '[]', guardrails jsonb NOT NULL DEFAULT '[]', config jsonb NOT NULL DEFAULT '{{}}',
      status text NOT NULL DEFAULT 'active' CHECK (status IN ('draft', 'active', 'inactive', 'error')), created_by uuid, created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(), department text, personality jsonb NOT NULL DEFAULT '{{}}', stats jsonb NOT NULL DEFAULT '{{}}', last_action text,
      last_action_time timestamptz, trained_model_id uuid, avatar_url text, icon varchar, avatar_color varchar, voice_profile jsonb NOT NULL DEFAULT '{{}}', parent_agent_id uuid);
    CREATE TABLE operators(id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, name text NOT NULL, description text,
      status text NOT NULL CHECK (status IN ('draft', 'active', 'inactive')), system_prompt text, allowed_environments text[] NOT NULL DEFAULT '{{}}',
      requires_admin boolean NOT NULL DEFAULT false, requires_approval boolean NOT NULL DEFAULT false, approval_roles text[] NOT NULL DEFAULT '{{}}', created_by uuid,
      created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(), role text, capabilities jsonb NOT NULL DEFAULT '[]',
      config jsonb NOT NULL DEFAULT '{{}}', active_version_id uuid, environment_id uuid, total_runs int NOT NULL DEFAULT 0, success_rate numeric NOT NULL DEFAULT 0,
      avg_duration text, deleted_at timestamptz, icon varchar, avatar_color varchar, execution_mode text NOT NULL DEFAULT 'plan_only',
      auto_execute_trusted_scopes jsonb NOT NULL DEFAULT '[]', auto_execute_enabled_at timestamptz, auto_execute_enabled_by uuid, avatar_url text,
      auto_run_max_actions_per_day int, auto_run_max_tokens_per_day int, auto_run_max_spend_usd_per_day numeric);
    CREATE TABLE connectors(id uuid PRIMARY KEY, org_id uuid NOT NULL, name text, vendor text, type text, status text, config jsonb, environment text, updated_at timestamptz);
    CREATE TABLE trained_models(id uuid PRIMARY KEY, org_id uuid NOT NULL);
    INSERT INTO trained_models VALUES ('{TUNED}', '{ORG}'), ('{THEIRS}', '{OTHER}');
    CREATE TABLE operator_connector_bindings(org_id uuid NOT NULL, operator_id uuid NOT NULL, connector_id uuid NOT NULL);
    INSERT INTO connectors(id, org_id, type, status, environment) VALUES ('{CRM}', '{ORG}', 'HubSpot', 'active', 'production'),
      ('{CHAT}', '{ORG}', 'slack', 'active', 'production'), ('{FOREIGN}', '{OTHER}', 'stripe', 'active', 'production');
    GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO wf_api;
"""


@pytest.fixture(scope="module")
def db():
    with pytest.MonkeyPatch.context() as env, ExitStack() as stack:
        env.setenv("GRAVITRE_PG_LOOPBACK", "1")
        pg = stack.enter_context(pg_cluster(SCHEMA))
        http = stack.enter_context(httpx.Client(trust_env=False))
        yield stack.enter_context(SyncPostgrestClient(_postgrest(stack, pg), http_client=http))


def _made(db, **more):
    return repository.create_operator(db, ORG, {"name": "Assistant", "description": "Answers questions", "status": "active", "role": "Helper",
                                                "config": {"department": "sales", "model": "auto", "permitted_tools": ["t1"]}, **more}, None)["id"]


def _row(db, agent):
    rows = db.table("agents").select("*").eq("id", agent).execute().data
    return rows[0] if rows else None


def test_an_agent_made_through_the_api_is_there_for_runs_and_instructions(db):
    row = _row(db, _made(db))
    assert (row["org_id"], row["name"], row["purpose"], row["role"], row["status"], row["department"], row["model"]) == (
        ORG, "Assistant", "Answers questions", "Helper", "active", "sales", "auto")
    assert row["config"]["permitted_tools"] == ["t1"] and row["systems"] == []


def test_an_edit_copies_what_changed_and_leaves_what_the_website_saved(db):
    agent = _made(db)
    db.table("agents").update({"systems": ["slack"], "guardrails": ["Never discount"], "purpose": "From the website", "voice_profile": {"voice": "v"}}).eq("id", agent).execute()
    repository.update_operator(db, ORG, agent, {"name": "Renamed", "description": None, "config": {"permitted_tools": ["t2"]}})
    row = _row(db, agent)
    assert (row["name"], row["config"]) == ("Renamed", {"permitted_tools": ["t2"]})
    assert (row["systems"], row["guardrails"], row["purpose"], row["voice_profile"]) == (["slack"], ["Never discount"], "From the website", {"voice": "v"})


def test_stopping_an_agent_reaches_what_its_jobs_check(db):
    agent = _made(db)
    repository.update_operator(db, ORG, agent, {"status": "inactive"})
    assert resolve_agent_record(db, ORG, agent)["status"] == "inactive"


def test_an_agent_that_was_never_copied_keeps_its_apps_when_it_is(db):
    agent = _made(db)
    repository.set_operator_connectors(db, ORG, agent, [CRM])
    db.table("agents").delete().eq("id", agent).execute()
    before = resolve_agent_record(db, ORG, agent)["systems"]
    repository.update_operator(db, ORG, agent, {"name": "Renamed"})
    assert _row(db, agent) and resolve_agent_record(db, ORG, agent)["systems"] == before == ["hubspot"]


def test_linking_apps_limits_a_run_to_them_and_unlinking_never_widens(db):
    agent = _made(db)
    repository.set_operator_connectors(db, ORG, agent, [CRM, CHAT, FOREIGN])
    assert _row(db, agent)["systems"] == ["hubspot", "slack"]  # Not another workspace's.
    repository.set_operator_connectors(db, ORG, agent, [CHAT])
    assert _row(db, agent)["systems"] == ["slack"]
    repository.set_operator_connectors(db, ORG, agent, [])
    assert _row(db, agent)["systems"] == ["slack"]


def test_another_workspaces_agent_is_not_touched(db):
    agent = _made(db)
    theirs = {"id": agent, "name": "Taken", "status": "inactive", "config": {}}
    assert repository.change_agent_for_runs(db, OTHER, theirs, {"name": "Taken", "status": "inactive"}) is False
    repository.copy_new_agent_for_runs(db, OTHER, theirs)
    row = _row(db, agent)
    assert (row["org_id"], row["name"], row["status"]) == (ORG, "Assistant", "active")


def _ran(db, agent):
    row = resolve_agent_record(db, ORG, agent)
    return row["model"], row["trained_model_id"]


@pytest.mark.parametrize("copied", [True, False])
def test_changing_the_model_changes_what_runs(db, copied):
    agent = _made(db, config={"model": "model-a", "trained_model_id": TUNED})
    assert _ran(db, agent) == ("model-a", TUNED)
    if not copied:
        db.table("agents").delete().eq("id", agent).execute()
    repository.update_operator(db, ORG, agent, {"config": {"model": "model-b"}})
    assert _ran(db, agent) == ("model-b", None)


@pytest.mark.parametrize("model", [THEIRS, "00000000-0000-4000-8000-000000000000", "not an id"])
def test_a_trained_model_that_is_not_ours_is_left_out_and_the_rest_is_copied(db, model):
    agent = _made(db, config={"trained_model_id": model, "model": "model-a"})
    assert _ran(db, agent) == ("model-a", None)


def test_an_edit_to_one_setting_keeps_a_limit_saved_only_where_it_runs(db):
    agent = _made(db)
    config = {**_row(db, agent)["config"], "guardrail_limits": {"max_actions_per_hour": 5}, "reference_folders": [{"id": "f"}]}
    db.table("agents").update({"config": config}).eq("id", agent).execute()
    before = repository.get_operator(db, ORG, agent)["config"]
    repository.update_operator(db, ORG, agent, {"config": {**before, "response_style": "short"}})
    assert _row(db, agent)["config"] == {**config, "response_style": "short"}
    repository.update_operator(db, ORG, agent, {"config": {**before, "permitted_tools": []}})
    assert _row(db, agent)["config"] == {**config, "permitted_tools": []}


def test_a_stop_that_does_not_reach_the_runs_is_not_reported_as_done(db):
    agent = _made(db)

    class Refuses:
        def table(self, name):
            if name == "agents":
                raise RuntimeError("no answer")
            return db.table(name)

    with pytest.raises(RuntimeError):
        repository.update_operator(Refuses(), ORG, agent, {"status": "inactive"})
    assert repository.get_operator(db, ORG, agent)["status"] == "active"


@pytest.mark.parametrize("copied", [True, False])
def test_a_deleted_agent_neither_runs_nor_comes_back(db, copied):
    agent = _made(db)
    if not copied:
        db.table("agents").delete().eq("id", agent).execute()
    assert repository.change_agent_for_runs(db, ORG, repository.get_operator(db, ORG, agent), {"status": "inactive"}) is copied
    assert repository.was_deleted(db, ORG, agent) is False
    db.table("operators").update({"deleted_at": "2027-01-01", "status": "inactive"}).eq("id", agent).execute()
    assert bool(_row(db, agent)) is copied and repository.was_deleted(db, ORG, agent)
    assert resolve_agent_record(db, ORG, agent) is None


def test_removing_a_marketplace_agent_stops_it(db):
    from app.marketplace import support

    agent = _made(db)
    assert support._deactivate_install_entities(db, ORG, entity_type="agent", entity_id=agent, metadata={})["agents"] == [agent]
    assert _row(db, agent)["status"] == "inactive" and resolve_agent_record(db, ORG, agent) is None


def test_making_it_again_with_its_id_updates_it(db):
    """A Marketplace install keeps an agent's id."""
    agent = _made(db)
    assert _made(db, id=agent, name="Installed again") == agent and _row(db, agent)["name"] == "Installed again"


def test_an_agent_installed_again_after_removal_runs_and_can_be_opened_and_listed(db):
    from app.marketplace import support

    agent = _made(db)
    support._deactivate_install_entities(db, ORG, entity_type="agent", entity_id=agent, metadata={})
    assert repository.get_operator(db, ORG, agent) is None
    _made(db, id=agent)
    assert resolve_agent_record(db, ORG, agent)["status"] == "active"
    assert repository.get_operator(db, ORG, agent)["status"] == "active" and not repository.was_deleted(db, ORG, agent)
    assert agent in {row["id"] for row in repository.list_operators(db, ORG)}
