"""PostgreSQL itself copies what a run's agents are set to, with the run."""
from __future__ import annotations

import json

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

pytestmark = requires_pg

BASE = """
CREATE ROLE anon; CREATE ROLE authenticated; CREATE ROLE service_role BYPASSRLS;
CREATE TABLE public.organizations (id uuid PRIMARY KEY);
CREATE TABLE public.agents (id uuid PRIMARY KEY, org_id uuid, name text, purpose text, role text, model text, systems jsonb DEFAULT '[]',
  config jsonb DEFAULT '{}', trained_model_id uuid, department text, capabilities jsonb, guardrails jsonb, voice_profile jsonb);
CREATE TABLE public.agent_tool_permissions (org_id uuid, agent_id uuid, connector_id uuid, connector_type text, scopes text[], expires_at timestamptz);
CREATE TABLE public.agent_knowledge_assignments (id uuid DEFAULT gen_random_uuid(), org_id uuid, agent_id uuid, source_id text, created_at timestamptz DEFAULT now());
CREATE TABLE public.agent_identity_records (org_id uuid, agent_id uuid, trust_level text);
CREATE TABLE public.agent_delegation_grants (id uuid DEFAULT gen_random_uuid(), org_id uuid, grantee_agent_id uuid, expires_at timestamptz, revoked_at timestamptz);
CREATE TABLE public.custom_instructions (id uuid DEFAULT gen_random_uuid(), org_id uuid, agent_id uuid, name text, content text, kind text, department text,
  is_active boolean, updated_at timestamptz DEFAULT now());
CREATE TABLE public.workflow_runs (id uuid PRIMARY KEY, org_id uuid, run_type text, status text, definition_snapshot jsonb);
GRANT ALL ON public.workflow_runs TO service_role, authenticated;
"""
MIGRATION = (MIGRATIONS / "20261230220000_workflow_run_agents.sql").read_text()

EVERYONE = ["agent11", "agent12", "agent13", "agent14", "agent15"]


def _id(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012d}"


def _run(n: int, definition: dict, kind: str = "execute", status: str = "pending_approval", role: str = "service_role") -> str:
    return (f"SET ROLE {role}; INSERT INTO public.workflow_runs VALUES ('{_id(n)}', '{_id(1)}', '{kind}', '{status}', '{json.dumps(definition)}'); RESET ROLE;")


def _names(pg, n: int) -> list[str]:
    said = pg.value(f"SELECT coalesce((SELECT string_agg(value->>'name', ',' ORDER BY value->>'name') FROM public.workflow_run_agents, jsonb_each(agents) WHERE run_id = '{_id(n)}'), '-');")
    return [] if said == "-" else said.split(",")


def test_a_run_keeps_its_agents_settings_from_the_moment_it_is_created():
    steps = {"steps": [{"type": "agent", "config": {"agentId": _id(11)}, "metadata": {"next_agent_id": _id(12)}},
                       {"type": "council", "config": {"agentIds": [_id(13)]}}, {"type": "agent", "config": {"agent_id": _id(21)}},
                       {"type": "agent", "operator_id": _id(14).upper()}, {"type": "agent", "metadata": {"nextAgentId": _id(15)}},
                       {"type": "agent", "config": {"agent_id": "not-an-id"}}, {"type": "agent", "config": {"agent_id": None}}]}
    with pg_cluster() as pg:
        pg.psql(BASE + "".join(f"INSERT INTO public.organizations VALUES ('{_id(o)}');" for o in (1, 2)))
        pg.psql("".join(f"INSERT INTO public.agents (id, org_id, name, purpose) VALUES ('{_id(a)}', '{_id(o)}', 'agent{a}', 'old');" for a, o in ((11, 1), (12, 1), (13, 1), (14, 1), (15, 1), (21, 2))))
        pg.psql(f"INSERT INTO public.agent_tool_permissions VALUES ('{_id(1)}', '{_id(11)}', NULL, 'hubspot', '{{hubspot:*}}', NULL);"
                f"INSERT INTO public.agent_knowledge_assignments (org_id, agent_id, source_id) VALUES ('{_id(1)}', '{_id(11)}', 'folder');"
                f"INSERT INTO public.custom_instructions (org_id, name, content, kind, is_active) VALUES ('{_id(1)}', 'n', 'mine', 'guidance', true), ('{_id(1)}', 'n', 'off', 'guidance', false), ('{_id(2)}', 'n', 'theirs', 'guidance', true);")
        pg.psql(f"INSERT INTO public.agent_identity_records VALUES ('{_id(1)}', '{_id(11)}', 'read_only');"
                f"INSERT INTO public.agent_delegation_grants (org_id, grantee_agent_id, expires_at, revoked_at) VALUES ('{_id(1)}', '{_id(11)}', now() + interval '1 day', NULL),"
                f" ('{_id(1)}', '{_id(11)}', now() + interval '1 day', now()), ('{_id(1)}', '{_id(11)}', now() - interval '1 day', NULL);")
        waiting = dict(enumerate(("pending_approval", "awaiting_approval", "running", "verifying", "paused"), start=50))
        pg.psql("".join(_run(n, steps, status=status) for n, status in {**waiting, 31: "completed"}.items()))  # Open, and finished, before the change.
        pg.psql(MIGRATION + MIGRATION)
        assert all(_names(pg, n) == EVERYONE for n in waiting) and _names(pg, 31) == []

        pg.psql(_run(40, steps) + _run(41, steps, kind="dry_run") + _run(42, {"steps": [{"type": "http"}]}) + _run(43, steps, role="authenticated"))
        pg.psql(f"UPDATE public.agents SET purpose = 'new'; DELETE FROM public.agent_tool_permissions; UPDATE public.custom_instructions SET content = 'changed';"
                f"SELECT public.copy_workflow_run_agents('{_id(40)}', '{_id(1)}', '{json.dumps(steps)}');")
        assert _names(pg, 40) == _names(pg, 43) == EVERYONE  # Never another workspace's agent.
        assert _names(pg, 41) == _names(pg, 42) == []
        kept = json.loads(pg.value(f"SELECT jsonb_build_object('a', agents->'{_id(11)}', 'i', instructions) FROM public.workflow_run_agents WHERE run_id = '{_id(40)}';"))
        assert kept["a"]["purpose"] == "old" and kept["a"]["tool_permissions"][0]["scopes"] == ["hubspot:*"]
        assert kept["a"]["identity"]["trust_level"] == "read_only" and len(kept["a"]["delegations"]) == 1  # Not one revoked or over.
        assert kept["a"]["knowledge"][0]["source_id"] == "folder" and [i["content"] for i in kept["i"]] == ["mine"]

        for role in ("anon", "authenticated"):  # Nobody reads it, or has it written, but the backend.
            assert "permission denied" in pg.psql(f"SET ROLE {role}; SELECT * FROM public.workflow_run_agents;", check=False).stderr
            assert "permission denied" in pg.psql(f"SET ROLE {role}; SELECT public.copy_workflow_run_agents('{_id(40)}', '{_id(1)}', '{{}}');", check=False).stderr
        pg.psql(f"DELETE FROM public.workflow_runs WHERE id = '{_id(40)}';")
        assert _names(pg, 40) == []


def test_a_run_keeps_the_workspaces_approval_rules_from_when_it_started():
    """Removing a rule while the run waits leaves the run's own copy as it was. A run already open gets the rules as they are."""
    later = (MIGRATIONS / "20261230240000_runs_keep_their_approval_rules.sql").read_text()
    steps = {"steps": [{"type": "agent", "config": {"agentId": _id(11)}}]}
    with pg_cluster() as pg:
        pg.psql(BASE + "ALTER TABLE public.organizations ADD COLUMN settings jsonb DEFAULT '{}';"
                "CREATE TABLE public.hitl_policies (id uuid DEFAULT gen_random_uuid(), org_id uuid, name text, enabled boolean, action_kinds text[], created_at timestamptz DEFAULT now());"
                f"INSERT INTO public.organizations VALUES ('{_id(1)}', '{{\"approvalRules\": {{\"twoApprovalsHighRisk\": true}}, \"other\": 1}}'), ('{_id(2)}', '{{}}');"
                f"INSERT INTO public.agents (id, org_id, name) VALUES ('{_id(11)}', '{_id(1)}', 'a');"
                f"INSERT INTO public.hitl_policies (org_id, name, enabled) VALUES ('{_id(1)}', 'ours', true), ('{_id(1)}', 'off', false), ('{_id(2)}', 'theirs', true);")
        pg.psql(MIGRATION + _run(50, steps) + _run(51, steps))
        pg.psql(f"UPDATE public.workflow_runs SET status = 'completed' WHERE id = '{_id(51)}';")
        pg.psql(later + later + _run(52, steps))
        pg.psql("DELETE FROM public.hitl_policies; UPDATE public.organizations SET settings = '{}';"
                f"SELECT public.copy_workflow_run_agents('{_id(52)}', '{_id(1)}', '{json.dumps(steps)}');")

        def kept(n: int):
            return json.loads(pg.value(f"SELECT coalesce(approval, 'null') FROM public.workflow_run_agents WHERE run_id = '{_id(n)}';"))

        for run in (50, 52):
            assert kept(run)["rules"] == {"twoApprovalsHighRisk": True} and [p["name"] for p in kept(run)["policies"]] == ["ours"]
        assert kept(51) is None  # Finished before: nothing left to hold it to.
        assert "permission denied" in pg.psql(f"SET ROLE authenticated; SELECT public.approval_rules_of('{_id(1)}');", check=False).stderr
