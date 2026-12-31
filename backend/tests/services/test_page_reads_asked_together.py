"""The Goal and Approvals pages ask related questions as one. On a real database behind its real REST server, each page must
show exactly what it showed when it asked them apart, for the same person, and never another workspace's rows."""
import os
import socket
import subprocess
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import jwt
import psycopg
import pytest
from postgrest.exceptions import APIError
from psycopg.types.json import Jsonb
from supabase import ClientOptions, create_client

from app.core.asked_once import asked_again, asked_once, asked_together
from app.routers import workflows
from app.services import approvals_page, objective_capability_composer as composer, objective_execution_scope as scope, objective_run_readback as readback
from tests.audit_reader_pg_transport import tcp_pg_cluster
from tests.db.pg_harness import PG_BIN

POSTGREST = os.environ.get("GRAVITRE_POSTGREST_BIN")
pytestmark = pytest.mark.skipif(not POSTGREST or PG_BIN is None, reason="Real PostgREST and PostgreSQL binaries required")
ORG, OTHER, ME, YOU, GOAL, ENV, FLOW = (str(UUID(int=i)) for i in range(1, 8))
NOW = datetime(2026, 12, 30, tzinfo=timezone.utc)
TABLES = """
CREATE TABLE organizations (id uuid PRIMARY KEY, settings jsonb, parent_org_id uuid REFERENCES organizations);
CREATE TABLE billing_plans (code text PRIMARY KEY, name text, features jsonb, is_active boolean DEFAULT true);
CREATE TABLE org_billing (org_id uuid PRIMARY KEY REFERENCES organizations, plan_code text, billed_by_org_id uuid REFERENCES organizations);
CREATE TABLE org_billing_overrides (org_id uuid PRIMARY KEY REFERENCES organizations, approvals boolean);
CREATE TABLE organization_members (org_id uuid REFERENCES organizations, user_id uuid, role text, PRIMARY KEY (org_id, user_id));
CREATE TABLE approval_policies (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid REFERENCES organizations, workflow_id uuid,
    required_approvals int, approver_roles text[], run_types text[]);
CREATE TABLE goals (id uuid PRIMARY KEY, org_id uuid REFERENCES organizations, category text, objective text, status text DEFAULT 'active',
    success_metrics jsonb, created_at timestamptz);
CREATE TABLE goal_plans (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid REFERENCES organizations, goal_id uuid REFERENCES goals,
    estimated_impact jsonb, proposed_steps jsonb, created_at timestamptz);
CREATE TABLE play_runs (id uuid PRIMARY KEY, org_id uuid, metadata jsonb, workflow_run_ids text[], created_by uuid, installation_id uuid,
    play_key text, trigger_type text, operating_mode text, selected_goal_revision uuid);
CREATE TABLE environments (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid, name text, is_active boolean DEFAULT true);
CREATE TABLE workflow_runs (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid, workflow_id uuid, created_at timestamptz, required_approvals int DEFAULT 1,
    approval_status text DEFAULT 'pending_approval', status text DEFAULT 'pending_approval', triggered_by uuid, trigger_type text, environment text DEFAULT 'production',
    environment_id uuid, parameters jsonb, definition_snapshot jsonb, run_type text DEFAULT 'execute', approver_roles text[]);
CREATE TABLE workflow_steps (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), run_id uuid REFERENCES workflow_runs, org_id uuid, step_id text,
    step_index int, status text, started_at timestamptz, output_snapshot jsonb);
CREATE TABLE write_invoke_idempotency (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid, authority_run_id uuid, status text, dispatch_committed_at timestamptz, updated_at timestamptz);
CREATE TABLE workflow_defs (id uuid PRIMARY KEY, org_id uuid, name text);
CREATE TABLE users (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), auth_user_id uuid, email text, full_name text);
CREATE TABLE approvals (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid, title text, description text, type text, priority text DEFAULT 'medium',
    status text DEFAULT 'pending', requested_by uuid, requested_at timestamptz, reviewed_by uuid, reviewed_at timestamptz, context jsonb, run_id uuid);
CREATE TABLE decision_queue_states (org_id uuid, approval_id uuid, snoozed_until timestamptz, snoozed_by uuid, delegated_to uuid, delegated_by uuid,
    delegated_at timestamptz, delegate_note text, edited_by uuid, edited_at timestamptz);
CREATE TABLE run_approvals (run_id uuid REFERENCES workflow_runs, org_id uuid, approver_id uuid, status text, comment text, created_at timestamptz);
CREATE TABLE hitl_policies (id uuid, org_id uuid, name text, enabled boolean, scope_type text, action_kinds text[], approver_roles text[], required_approvals int);
CREATE TABLE org_metric_definitions (id uuid, org_id uuid, metric_key text, label text, formula text, source_system text, owner text, created_at timestamptz);
CREATE TABLE intelligence_outcome_events (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid, outcome_event text, entity_type text, entity_id text,
    workflow_id uuid, workflow_run_id uuid, agent_id uuid, connector_id uuid, confidence_score float8, before_value float8, after_value float8,
    measured_at timestamptz, measurement_status text, metadata jsonb, created_at timestamptz);
"""


@pytest.fixture(scope="module")
def stack():
    with tcp_pg_cluster() as pg, psycopg.connect(host=pg.host, port=pg.port, user="postgres", dbname="postgres", autocommit=True) as conn:
        conn.execute("CREATE ROLE reader NOLOGIN; CREATE ROLE door LOGIN NOINHERIT; GRANT reader TO door;" + TABLES
                     + "GRANT SELECT ON ALL TABLES IN SCHEMA public TO reader")
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        secret, asked = "s" * 48, []
        env = {**{k: v for k, v in os.environ.items() if not k.startswith("PGRST_")}, "PGRST_DB_SCHEMAS": "public", "PGRST_DB_ANON_ROLE": "reader",
               "PGRST_DB_URI": f"postgresql://door@127.0.0.1:{pg.port}/postgres", "PGRST_JWT_SECRET": secret,
               "PGRST_SERVER_HOST": "127.0.0.1", "PGRST_SERVER_PORT": str(port), "PGRST_DB_MAX_ROWS": "1000"}
        server = subprocess.Popen([POSTGREST], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            with httpx.Client(trust_env=False, timeout=5, event_hooks={"request": [lambda r: asked.append(str(r.url))]}) as http:
                base = f"http://127.0.0.1:{port}"
                for _ in range(100):
                    try:
                        if http.get(base + "/goals?limit=0").status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.1)
                else:
                    pytest.fail("PostgREST did not become ready")
                token = jwt.encode({"role": "reader", "exp": int(time.time()) + 600}, secret, algorithm="HS256")
                client = create_client(base, token, options=ClientOptions(httpx_client=http, auto_refresh_token=False, persist_session=False))
                client.rest_url = base
                yield client, conn, asked
        finally:
            server.terminate()
            server.wait(timeout=10)


@pytest.fixture
def world(stack):
    client, conn, asked = stack
    names = [r[0] for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")]
    conn.execute(f"TRUNCATE {', '.join(names)}")

    def put(table, **row):
        cells = {k: Jsonb(v) if isinstance(v, dict) else v for k, v in row.items()}
        conn.execute(f"INSERT INTO {table} ({', '.join(cells)}) VALUES ({', '.join(['%s'] * len(cells))})", list(cells.values()))

    for org in (ORG, OTHER):  # Its own time to decide.
        put("organizations", id=org, settings={"whose": org, "approvalRules": {"sla": "1h"}, "timezone": "UTC"})
    asked.clear()
    return SimpleNamespace(client=client, conn=conn, asked=asked, put=put)


def goal(world, plans, metrics=None):
    world.put("goals", id=GOAL, org_id=ORG, category="objective", objective="Fewer breaches", created_at=NOW - timedelta(days=9),
              success_metrics=metrics or {"contract": {"environmentId": ENV, "metricKey": "sla_compliance", "successMetrics": ["sla_compliance"],
                                                       "target": {"period": "week", "value": 5}}})
    for i in range(plans):
        world.put("goal_plans", org_id=ORG, goal_id=GOAL, created_at=NOW + timedelta(minutes=i),
                  estimated_impact={"revision": i, "reason": f"r{i}", "environmentId": ENV})


def without(found):
    return found and {k: v for k, v in found.items() if k != "planRows"}


@pytest.mark.parametrize("plans", [0, 1, 25])
def test_a_goal_comes_with_the_plans_it_had_when_asked_apart(world, plans):
    goal(world, plans)
    world.put("goal_plans", org_id=OTHER, goal_id=GOAL, created_at=NOW + timedelta(days=1), estimated_impact={"revision": 99})  # Not this workspace's.
    apart = composer.load_objective(world.client, ORG, GOAL)
    world.asked.clear()
    with asked_once():
        together = composer.load_objective(world.client, ORG, GOAL)
        assert composer.load_objective(world.client, OTHER, GOAL) is None
    assert apart == without(together) and len(apart["planHistory"]) == min(plans, 20) and "99" not in str(apart["planHistory"])
    assert len(world.asked) == 2 and "planRows" not in apart


def test_a_promoted_goal_still_finds_its_own_line_of_plans(world):
    goal(world, 25, {"promotion": {"revisionId": "root"}, "contract": {"environmentId": ENV}})
    world.put("goal_plans", org_id=ORG, goal_id=GOAL, created_at=NOW - timedelta(days=5), estimated_impact={"promotionRootId": "root", "environmentId": ENV, "revision": 3})
    apart = composer.load_objective(world.client, ORG, GOAL)
    with asked_once():
        assert without(composer.load_objective(world.client, ORG, GOAL)) == apart
    assert apart["planHistory"] == [{"revision": 3, "reason": None}]


def test_a_database_that_does_not_know_the_link_is_asked_apart(world, monkeypatch):
    goal(world, 2)
    world.conn.execute("ALTER TABLE goal_plans DROP CONSTRAINT goal_plans_goal_id_fkey; NOTIFY pgrst, 'reload schema'")
    try:
        for _ in range(50):
            try:
                world.client.table("goals").select("id,goal_plans(id)").execute()
            except APIError as exc:
                assert exc.code == "PGRST200"
                break
            time.sleep(0.1)
        with asked_once():
            assert composer.load_objective(world.client, ORG, GOAL)["plan"]["estimated_impact"]["revision"] == 1
    finally:
        world.conn.execute("ALTER TABLE goal_plans ADD CONSTRAINT goal_plans_goal_id_fkey FOREIGN KEY (goal_id) REFERENCES goals; NOTIFY pgrst, 'reload schema'")
        for _ in range(50):
            try:
                world.client.table("goals").select("id,goal_plans(id)").execute()
                break
            except APIError:
                time.sleep(0.1)


def test_any_other_refusal_is_not_hidden(world):
    with asked_once(), pytest.raises(APIError):
        composer.load_objective(world.client, ORG, "not-an-id")


def test_an_environment_is_the_same_one_by_name_and_by_id(world):
    off, elsewhere = str(uuid4()), str(uuid4())
    world.put("environments", id=ENV, org_id=ORG, name="production")
    world.put("environments", id=off, org_id=ORG, name="staging", is_active=False)
    world.put("environments", id=elsewhere, org_id=OTHER, name="production")
    for name in ("twice", "twice"):
        world.put("environments", org_id=ORG, name=name)

    def read():
        return ([scope.active_environment_id(world.client, ORG, n) for n in ("production", "staging", "twice", "none")],
                [scope.active_environment_name(world.client, ORG, i) for i in (ENV, off, elsewhere)])

    apart = read()
    world.asked.clear()
    with asked_once():
        assert read() == apart == ([ENV, None, None, None], ["production", None, None])
        assert asked_together(world.client)
        with asked_again():
            assert asked_together(world.client)
            world.conn.execute("UPDATE environments SET is_active = false WHERE id = %s", [ENV])
            assert scope.active_environment_id(world.client, ORG, "production") is None  # A second look still sees the change.
    assert not asked_together(world.client)


def test_more_environments_than_one_answer_holds_are_asked_for_one_by_one(world, monkeypatch):
    monkeypatch.setattr(scope, "_MANY", 2)
    for name in ("a", "b", "c"):
        world.put("environments", org_id=ORG, name=name)
    with asked_once():
        assert scope.active_environment_id(world.client, ORG, "c")


@pytest.mark.parametrize("made", [2, 60])
def test_results_count_in_the_window_they_counted_in(world, made):
    """The Goal was made inside the metric's 7 days, or before them. Only results since each window's start may count in it."""
    goal(world, 1)
    world.conn.execute("UPDATE goals SET created_at = %s", [NOW - timedelta(days=made)])
    world.put("environments", id=ENV, org_id=ORG, name="production")
    for days in (1, 3, 30, 90):
        for org in (ORG, OTHER):
            world.put("intelligence_outcome_events", org_id=org, outcome_event="play_business_result", created_at=NOW - timedelta(days=days), workflow_run_id=uuid4(),
                      metadata={"metric_key": "sla_compliance", "verification_state": "VERIFIED SUCCESS", "objective_id": GOAL, "delta": days, "environment_id": ENV,
                                "unit": "percent", "source_record_id": str(days)})
    seen = []

    def read(monkey):
        from app.services import business_metrics_service as metrics

        both = []
        monkey.setattr(metrics, "workspace_play_results", lambda _c, _o, rows, **_k: both.append([r["metadata"]["delta"] for r in rows]) or rows)
        found = composer.objective_progress(world.client, ORG, GOAL, decision_at=NOW)
        seen.append([sorted(b) for b in both])
        return found

    with pytest.MonkeyPatch.context() as monkey:
        apart = read(monkey)
        world.asked.clear()
        with asked_once():
            assert read(monkey) == apart
    assert apart and seen[0] == seen[1] == [[1, 3], [1] if made == 2 else [1, 3, 30]]
    assert sum("intelligence_outcome_events" in url for url in world.asked) == 1


SEALED = {
    "for the current plan": (0, None, lambda right: {"_core_objective_binding": {"scope": right}, "steps": ["a long plan"]}),
    "for an older plan": (3, True, lambda right: {"_core_objective_binding": {"scope": right}}),
    "for a plan older than the twenty read with the goal": (23, True, lambda right: {"_core_objective_binding": {"scope": right}}),
    "for another workspace": (0, True, lambda right: {"_core_objective_binding": {"scope": {**right, "org_id": OTHER}}}),
    "with a mark that makes no sense": (0, True, lambda right: {"_core_objective_binding": "x"}),
    "without a mark": (0, None, lambda right: {"steps": []}),
    "with no snapshot": (0, None, lambda right: None),
    "with a list": (0, None, lambda right: Jsonb([1])),
}


@pytest.mark.parametrize("how", SEALED)
def test_a_goals_runs_and_whether_their_plan_changed_are_the_same_either_way(world, how):
    plan, changed, snapshot = SEALED[how]
    goal(world, 25)
    world.put("environments", id=ENV, org_id=ORG, name="production")
    world.conn.execute("UPDATE goal_plans SET proposed_steps = %s", [Jsonb([{"playKey": "p", "status": "ready"}])])
    made_from = [str(r[0]) for r in world.conn.execute("SELECT id FROM goal_plans ORDER BY created_at DESC")][plan]
    run, installed, canonical = str(uuid4()), str(uuid4()), {"execution_authority": "canonical_workflow_runtime"}
    claim = scope.ObjectivePlayClaim(ORG, ENV, YOU, GOAL, made_from, "a" * 64, "b" * 64, 0)
    world.put("play_runs", id=claim.run_id, org_id=ORG, workflow_run_ids=[run], created_by=YOU, installation_id=installed, play_key="p",
              metadata={"objective_id": GOAL, "objective_execution": claim.marker(), **canonical})
    world.put("workflow_runs", id=run, org_id=ORG, workflow_id=FLOW, created_at=NOW, triggered_by=YOU, environment_id=ENV,
              definition_snapshot=snapshot({"org_id": ORG, "objective_id": GOAL, "revision_id": made_from}),
              parameters={"_core_objective_environment": ENV, "play": {"objective_id": GOAL, "run_id": claim.run_id, "key": "p", "installation_id": installed, **canonical}})

    def read():
        world.asked.clear()
        return readback._links(world.client, ORG, "production", composer.load_objective(world.client, ORG, GOAL), None, ME), len(world.asked)

    apart, before = read()
    with asked_once():
        together, now = read()
    assert together == apart and not apart["partial"] and now < before
    assert not any("/workflow_runs" in url and "definition_snapshot&" in url.replace("%2C", "&") for url in world.asked)  # Never the whole plan.
    [shown] = apart["runs"]
    assert shown["planRevisionId"] == made_from and shown.get("planChanged") == changed


@pytest.mark.parametrize("status,decision,listed", [
    ("pending_approval", "pending", ["pending"]), ("awaiting_approval", "pending", ["pending"]), ("cancelled", "pending", []),
    ("failed", "pending", []), ("cancelled", "rejected", ["rejected"]), ("completed", "approved", ["approved"]),
])
def test_a_run_that_ended_while_it_waited_asks_nobody_to_decide(world, status, decision, listed):
    goal(world, 1)
    world.put("environments", id=ENV, org_id=ORG, name="production")
    world.conn.execute("UPDATE goal_plans SET proposed_steps = %s", [Jsonb([{"playKey": "p", "status": "ready"}])])
    made_from = str(world.conn.execute("SELECT id FROM goal_plans").fetchone()[0])
    run, installed, canonical = str(uuid4()), str(uuid4()), {"execution_authority": "canonical_workflow_runtime"}
    claim = scope.ObjectivePlayClaim(ORG, ENV, YOU, GOAL, made_from, "a" * 64, "b" * 64, 0)
    world.put("play_runs", id=claim.run_id, org_id=ORG, workflow_run_ids=[run], created_by=YOU, installation_id=installed, play_key="p",
              metadata={"objective_id": GOAL, "objective_execution": claim.marker(), **canonical})
    world.put("workflow_runs", id=run, org_id=ORG, workflow_id=FLOW, created_at=NOW, triggered_by=YOU, environment_id=ENV, status=status,
              parameters={"_core_objective_environment": ENV, "play": {"objective_id": GOAL, "run_id": claim.run_id, "key": "p", "installation_id": installed, **canonical}})
    world.put("approvals", org_id=ORG, title="t", type="workflow", run_id=run, status=decision, requested_by=YOU, requested_at=NOW)
    [shown] = readback._links(world.client, ORG, "production", composer.load_objective(world.client, ORG, GOAL), None, ME)["runs"]
    assert shown["status"] == status and [a["status"] for a in shown["approvals"]] == listed


LATER, EARLIER = NOW + timedelta(seconds=2), NOW - timedelta(seconds=2)


@pytest.mark.parametrize("steps,write,stage", [
    ([], None, "queued"),
    ([("pending", None)], None, "queued"),
    ([("completed", NOW), ("pending", None)], None, None),  # Under way, or resumed: not waiting to start.
    ([("running", NOW)], None, None),
    ([("running", NOW)], (ORG, "in_progress", LATER), None),  # About to be sent.
    ([("running", NOW)], (ORG, "in_progress", LATER, LATER), "waiting_on_app"),  # Sent, not answered.
    ([("running", NOW)], (OTHER, "in_progress", LATER, LATER), None),
    ([("running", NOW)], (ORG, "uncertain", LATER, LATER), None),  # The app never answered: no longer waiting.
    ([("running", NOW)], (ORG, "completed", EARLIER), None),  # An earlier step's change.
    ([("running", NOW)], (OTHER, "completed", LATER), None),
    ([("completed", NOW), ("running", NOW)], (ORG, "completed", LATER), "verifying"),
    ([("running", NOW), ("running", NOW)], (ORG, "completed", LATER), None),  # Which one it was can't be told.
])
def test_a_running_run_says_when_it_is_queued_waiting_on_the_app_or_checking(world, steps, write, stage):
    run = str(uuid4())
    world.put("workflow_runs", id=run, org_id=ORG, workflow_id=FLOW, status="running", approval_status="approved", created_at=NOW)
    for i, (status, started) in enumerate(steps):
        world.put("workflow_steps", run_id=run, org_id=ORG, step_id=f"s{i}", step_index=i, status=status, started_at=started)
    if write:
        world.put("write_invoke_idempotency", org_id=write[0], authority_run_id=run, status=write[1], updated_at=write[2],
                  dispatch_committed_at=(write[3:] or (None,))[0])
    assert readback.run_stages(world.client, ORG, [{"id": run, "status": "running"}]) == ({run: stage} if stage else {})
    world.asked.clear()
    assert readback.run_stages(world.client, ORG, [{"id": run, "status": "completed"}]) == {} and not world.asked  # Nothing is read for the rest.


def test_each_run_in_a_list_keeps_its_own_stage_and_the_list_is_read_once(world):
    runs = {name: str(uuid4()) for name in ("queued", "checking", "later", "theirs", "done")}
    for name, run in runs.items():
        world.put("workflow_runs", id=run, org_id=ORG, workflow_id=FLOW, status="completed" if name == "done" else "running")
        if name != "queued":
            world.put("workflow_steps", run_id=run, org_id=ORG, step_id="s", step_index=0, status="running",
                      started_at=NOW + timedelta(seconds=9) if name == "later" else NOW)
    # After the first run's step began, but before its own: it belongs to an earlier step.
    for name, org in (("checking", ORG), ("later", ORG), ("theirs", OTHER), ("done", ORG)):
        world.put("write_invoke_idempotency", org_id=org, authority_run_id=runs[name], status="completed", updated_at=LATER)
    world.asked.clear()
    found = readback.run_stages(world.client, ORG, [{"id": r, "status": "completed" if n == "done" else "running"} for n, r in runs.items()])
    assert found == {runs["queued"]: "queued", runs["checking"]: "verifying"} and len(world.asked) == 2


def test_a_run_is_only_said_to_be_running_when_its_steps_cannot_be_read(world):
    world.conn.execute("REVOKE SELECT ON workflow_steps FROM reader")
    try:
        assert readback.run_stages(world.client, ORG, [{"id": str(uuid4()), "status": "running"}]) == {}
    finally:
        world.conn.execute("GRANT SELECT ON workflow_steps TO reader")


def page(world, viewer=ME, **asked):
    ask = {"status": None, "priority": None, "type": None, **asked}
    settings = SimpleNamespace(approval_sla_minutes_high=60, approval_sla_minutes_medium=240)
    with asked_once(), pytest.MonkeyPatch.context() as monkey:
        monkey.setattr(workflows, "get_supabase_client", lambda _s: world.client)
        found = workflows._approvals_page({"user_id": viewer}, ORG, "production", settings, ask["status"], ask["priority"], ask["type"])["approvals"]
    return [{k: v for k, v in item.items() if k != "sla_minutes_remaining"} for item in found]


def queue(world):
    for org in (ORG, OTHER):
        world.put("org_billing", org_id=org, plan_code="command", billed_by_org_id=OTHER)
        world.put("approval_policies", org_id=org, workflow_id=FLOW, required_approvals=1 if org == ORG else 9, approver_roles=["admin"], run_types=["execute"])
        for user, role in ((ME, "admin" if org == ORG else "viewer"), (YOU, "viewer" if org == ORG else "owner")):
            world.put("organization_members", org_id=org, user_id=user, role=role)
        for i in range(3):
            run = uuid4()
            world.put("workflow_runs", id=run, org_id=org, workflow_id=FLOW, created_at=NOW - timedelta(hours=i), triggered_by=YOU, parameters={"n": i})
            world.put("run_approvals", run_id=run, org_id=org, approver_id=YOU, status="approved", created_at=NOW)
        for i, status in enumerate(("approved", "rejected")):
            world.put("approvals", org_id=org, title=f"past of {org}", type="extension_write", status=status, requested_by=YOU, requested_at=NOW, context={"n": i})
        for i, kind in enumerate(("connector_chat", "mcp_tool", "extension_write", "extension_workflow", "something_else")):
            world.put("approvals", org_id=org, title=f"{kind} of {org}", type=kind, requested_by=YOU, requested_at=NOW - timedelta(minutes=i), context={"confirmation_token": "x"})
    world.put("workflow_defs", id=FLOW, org_id=ORG, name="Weekly report")
    world.put("users", auth_user_id=YOU, email="you@example.test", full_name="You Too")


@pytest.mark.parametrize("asked", [{}, {"status": "history"}, {"type": "workflow"}, {"type": "connector"}, {"priority": "high"}], ids=str)
@pytest.mark.parametrize("viewer", [ME, YOU, str(uuid4()), None], ids=["admin", "viewer", "stranger", "nobody"])
def test_the_approvals_page_shows_what_it_showed_when_asked_apart(world, monkeypatch, viewer, asked):
    queue(world)
    world.asked.clear()
    together, calls = page(world, viewer, **asked), len(world.asked)
    monkeypatch.setattr(approvals_page, "workspace_facts", lambda *_a: None)
    world.asked.clear()
    assert page(world, viewer, **asked) == together
    assert OTHER not in str(together) and "confirmation_token" not in str(together)
    if asked.get("status") == "history":
        assert [i["title"] for i in together] == [f"past of {ORG}"] * 2
    if viewer:
        assert calls < len(world.asked)
    if not asked:
        assert len(together) == 7 and {i["sla_minutes"] for i in together} == {60}
        assert {i["viewer_can_approve"] for i in together if i["gate_type"] == "execute"} == {{ME: True, YOU: False, None: None}.get(viewer, False)}


@pytest.mark.parametrize("asked, listed", [({}, 1), ({"status": "history"}, 0), ({"status": "pending_approval"}, 0)], ids=str)
def test_a_run_stopped_partway_is_listed_apart_so_no_app_offers_to_approve_its_start(world, monkeypatch, asked, listed):
    queue(world)
    before, run, step = page(world), str(uuid4()), str(uuid4())
    for org, id_ in ((ORG, run), (OTHER, str(uuid4()))):
        world.put("workflow_runs", id=id_, org_id=org, workflow_id=FLOW, status="awaiting_approval", approval_status="approved", created_at=NOW,
                  triggered_by=YOU, parameters={"paused_at_node": step}, definition_snapshot={"graph": {"nodes": [{"id": step, "name": "Manager check"}]}})
    # Started and still going, or approved and not yet under way: neither waits for a person.
    world.put("workflow_runs", id=str(uuid4()), org_id=ORG, workflow_id=FLOW, status="running", approval_status="approved", created_at=NOW)
    world.put("workflow_runs", id=str(uuid4()), org_id=ORG, workflow_id=FLOW, status="pending_approval", approval_status="approved", created_at=NOW)
    monkeypatch.setattr(workflows, "get_supabase_client", lambda _s: world.client)
    settings = SimpleNamespace(approval_sla_minutes_high=60, approval_sla_minutes_medium=240)
    with asked_once():
        found = workflows._approvals_page({"user_id": ME}, ORG, "production", settings, asked.get("status"), None, None)
    paused = found.get("paused_runs", [])
    assert [(p["run_id"], p["name"], p["step"], p["goal_id"]) for p in paused] == [(run, "Weekly report", "Manager check", None)] * listed
    if not asked:
        assert run not in {i["id"] for i in found["approvals"]} and page(world) == before


def test_many_stopped_runs_do_not_push_a_request_off_the_list(world, monkeypatch):
    queue(world)
    waiting = {i["id"] for i in page(world) if i["gate_type"] == "execute"}
    assert len(waiting) == 3
    for i in range(100):
        world.put("workflow_runs", id=str(uuid4()), org_id=ORG, workflow_id=FLOW, status=("awaiting_approval", "pending_approval")[i % 2],
                  approval_status="approved", created_at=NOW + timedelta(minutes=i))
    assert {i["id"] for i in page(world) if i["gate_type"] == "execute"} == waiting


def test_the_workspace_facts_are_this_workspaces_and_this_viewers_and_new_each_time(world):
    queue(world)
    assert approvals_page.workspace_facts(world.client, ORG, ME) is None  # Only while the page is read.
    with asked_once():
        facts_are_right(world)


def facts_are_right(world):
    facts = approvals_page.workspace_facts(world.client, ORG, ME)
    assert facts["settings"]["whose"] == ORG and facts["role"] == "admin" and facts["billing"]["org_id"] == ORG
    assert [p["required_approvals"] for p in facts["policies"]] == [1] and facts["overrides"] is None
    world.conn.execute("UPDATE organization_members SET role = 'viewer' WHERE org_id = %s AND user_id = %s", [ORG, ME])
    world.conn.execute("UPDATE org_billing SET plan_code = 'free' WHERE org_id = %s", [ORG])
    with asked_once():  # The next request.
        later = approvals_page.workspace_facts(world.client, ORG, ME)
    assert later["role"] == "viewer" and later["billing"]["plan_code"] == "free"
    assert approvals_page.workspace_facts(world.client, ORG, str(uuid4()))["role"] is None
    assert approvals_page.workspace_facts(world.client, str(uuid4()), ME) is None and approvals_page.workspace_facts(world.client, ORG, None) is None


@pytest.mark.parametrize("many", [60, 120])
def test_a_long_queue_of_one_kind_does_not_hide_the_other(world, many):
    queue(world)
    for i in range(many):
        world.put("approvals", org_id=ORG, type="connector_chat", title="Many", requested_at=NOW + timedelta(minutes=i), requested_by=YOU)
    kinds = [i["title"].split(" ")[0] for i in page(world, type="connector")]
    assert kinds.count("Many") == 50 and "extension_write" in kinds


def test_a_workspace_without_approvals_is_refused_either_way(world):
    from fastapi import HTTPException

    queue(world)
    world.put("org_billing_overrides", org_id=ORG, approvals=False)
    refused = []
    for facts in (approvals_page.workspace_facts, lambda *_a: None):
        with pytest.MonkeyPatch.context() as monkey:
            monkey.setattr(approvals_page, "workspace_facts", facts)
            try:
                page(world)
                refused.append(False)
            except HTTPException as exc:
                refused.append(exc.status_code)
    assert refused == [403, 403]


def test_chat_reads_a_goal_with_fewer_questions_and_checks_membership_every_time(world, monkeypatch):
    from contextlib import nullcontext

    from app.services import objective_progress_read as progress

    goal(world, 3)
    world.put("environments", id=ENV, org_id=ORG, name="production")
    world.put("organization_members", org_id=ORG, user_id=ME, role="member")
    monkeypatch.setattr("app.services.business_metrics_service.compute_business_metrics", lambda *_a, **_k: {"metrics": []})

    def read(which, actor=ME, org=ORG):
        world.asked.clear()
        found = progress.assistant_objective_progress(world.client, org_id=org, environment_name="production", actor_id=actor,
                                                      conversation_id="c", turn_id="t", objective_id=which)
        found["scope"].pop("readAt")
        return found, len(world.asked)

    for which in (GOAL, None):
        with monkeypatch.context() as apart:
            apart.setattr(progress, "asked_once", nullcontext)
            before, many = read(which)
        now, few = read(which)
        assert now == before and "error" not in now and few < many
    assert read(GOAL, YOU)[0]["refusal"] == read(GOAL, ME, OTHER)[0]["refusal"] == progress.ACTOR_NOT_AUTHORIZED
    world.conn.execute("DELETE FROM organization_members")
    assert read(GOAL)[0]["refusal"] == progress.ACTOR_NOT_AUTHORIZED
