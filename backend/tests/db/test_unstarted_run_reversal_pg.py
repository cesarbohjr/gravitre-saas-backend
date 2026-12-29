"""A run that never started is not charged for: the reversal, once, on real PostgreSQL."""
from __future__ import annotations

import concurrent.futures
import json
import uuid

import pytest

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_assistant_usage_atomic_pg import BOOTSTRAP, ORG_A, ORG_B

pytestmark = requires_pg
TABLES = f"""
CREATE TABLE public.organizations (id uuid PRIMARY KEY);
INSERT INTO public.organizations VALUES ('{ORG_A}'), ('{ORG_B}');
ALTER TABLE public.usage_tracking ADD COLUMN stripe_reported_at timestamptz, ADD COLUMN created_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE public.overage_usage ADD COLUMN created_at timestamptz NOT NULL DEFAULT now();
CREATE TABLE public.workflow_runs (id uuid PRIMARY KEY, org_id uuid NOT NULL, status text NOT NULL,
  parameters jsonb, completed_at timestamptz, error_message text);
CREATE TABLE public.workflow_steps (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id uuid NOT NULL REFERENCES public.workflow_runs(id) ON DELETE CASCADE, status text NOT NULL DEFAULT 'pending', started_at timestamptz,
  input_snapshot jsonb, output_snapshot jsonb);
CREATE TABLE public.write_invoke_idempotency (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), authority_run_id uuid);
GRANT SELECT, INSERT, UPDATE, DELETE ON public.workflow_runs, public.workflow_steps, public.write_invoke_idempotency TO service_role;
GRANT SELECT ON public.organizations TO service_role;
"""


@pytest.fixture(scope="module")
def pg():
    with pg_cluster(BOOTSTRAP, TABLES, (MIGRATIONS / "20261016032048_atomic_usage_all_sources.sql").read_text(),
                    (MIGRATIONS / "20261229120000_reverse_unstarted_run_charges.sql").read_text(),
                    (MIGRATIONS / "20261229150000_settle_cancelled_unstarted_runs.sql").read_text(),
                    (MIGRATIONS / "20261230100000_run_charge_settled_note.sql").read_text()) as server:
        yield server


@pytest.fixture(autouse=True)
def _clean(pg):
    pg.psql("TRUNCATE public.usage_tracking, public.overage_usage, public.workflow_steps, public.write_invoke_idempotency,"
            " public.run_charge_reversals, public.workflow_runs CASCADE;")


def run(pg, status="pending_approval", org=ORG_A, parameters="{}", set_running="5 hours ago"):
    made = str(uuid.uuid4())
    pg.psql(f"INSERT INTO public.workflow_runs VALUES ('{made}', '{org}', '{status}', '{parameters}');")
    if status == "running":
        pg.psql(f"UPDATE public.workflow_runs SET running_since = now() - interval '{set_running.removesuffix(' ago')}' WHERE id='{made}';")
    return made


def charge(pg, run_id, included=0, org=ORG_A, key="", check=True, month="'2026-12-01', '2099-12-31'"):
    return pg.psql("SET ROLE service_role; SELECT public.record_usage_with_overage_atomic("
                   f"'{org}', 'production', 'workflow_runs', 1, {month}, {included}, "
                   f"'{org}:workflow_run:{run_id}{key}', NULL, NULL, NULL, NULL, 'workflow_run', '{run_id}');", check=check)


def close(pg, run_id, was="pending_approval", org=ORG_A):
    return pg.value(f"SET ROLE service_role; SELECT public.close_unstarted_run('{org}', '{run_id}', '{was}', 'stopped', now() - interval '1 hour');")


def reason(pg):
    return pg.value("SELECT reason FROM public.run_charge_reversals;")


def entries(pg, table, org=ORG_A):
    """How many entries, and what they add up to."""
    return pg.value(f"SELECT count(*) || ':' || coalesce(sum(quantity), 0) FROM public.{table} WHERE org_id='{org}';")


def status(pg, run_id):
    return pg.value(f"SELECT status FROM public.workflow_runs WHERE id='{run_id}';")


@pytest.mark.parametrize("was", ["pending_approval", "running"])
def test_the_charge_is_taken_back_once_however_often_recovery_runs(pg, was):
    charge(pg, "earlier", 1)
    made = run(pg, was)
    pg.psql(f"INSERT INTO public.workflow_steps (run_id) VALUES ('{made}');")
    charge(pg, made, 1)
    assert (entries(pg, "usage_tracking"), entries(pg, "overage_usage")) == ("2:2", "1:1")
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        said = sorted(pool.map(lambda _: close(pg, made, was), range(8)))
    assert said == ["already"] * 7 + ["reversed"]
    assert close(pg, made, was) == "already" and status(pg, made) == "failed"
    assert (entries(pg, "usage_tracking"), entries(pg, "overage_usage")) == ("3:1", "2:0")
    assert pg.value("SELECT usage_quantity || ':' || overage_quantity FROM public.run_charge_reversals;") == "1:1"


def test_a_run_with_no_saved_charge_gets_no_reversal_and_no_late_charge(pg):
    made = run(pg)
    assert close(pg, made) == "nothing_charged"
    late = charge(pg, made, check=False)
    assert late.returncode != 0 and "closed before it started" in late.stdout + late.stderr
    assert entries(pg, "usage_tracking") == "0:0"


def test_another_runs_extra_cost_is_left_for_a_person_when_it_may_be_due_to_this_one(pg):
    first, second = run(pg), run(pg)
    charge(pg, first, 1)
    charge(pg, second, 1)  # Over the allowance, maybe only because of the first.
    assert close(pg, first) == "refund_due" and "later run" in reason(pg) and status(pg, first) == "failed"
    assert (entries(pg, "usage_tracking"), entries(pg, "overage_usage")) == ("2:2", "1:1")


def test_once_the_later_run_is_taken_back_the_earlier_one_can_be(pg):
    first, second = run(pg), run(pg)
    charge(pg, first, 1)
    charge(pg, second, 1)
    assert close(pg, second) == "reversed" and close(pg, first) == "reversed"
    assert (entries(pg, "usage_tracking"), entries(pg, "overage_usage")) == ("4:0", "2:0")


def test_a_usage_entry_saved_without_its_extra_cost_never_takes_another_runs(pg):
    """Without atomic billing a kill between the two saves leaves this; a raised allowance looks the same."""
    charge(pg, "one", 1)
    charge(pg, "two", 1)
    pg.psql("UPDATE public.overage_usage SET created_at = now() - interval '1 day';")
    made = run(pg)
    charge(pg, made, 1)
    pg.psql(f"DELETE FROM public.overage_usage WHERE idempotency_key LIKE '%{made}:overage';")
    assert close(pg, made) == "reversed"
    assert (entries(pg, "usage_tracking"), entries(pg, "overage_usage")) == ("4:2", "1:1")


def test_a_charge_from_a_month_that_has_ended_is_for_a_person(pg):
    made = run(pg)
    charge(pg, made, month="'2026-06-01', '2026-06-30'")
    assert close(pg, made) == "refund_due" and "period has ended" in reason(pg)
    assert entries(pg, "usage_tracking") == "1:1" and status(pg, made) == "failed"


def test_an_old_run_set_running_a_moment_ago_is_left_alone(pg):
    made = run(pg)
    charge(pg, made)
    pg.psql(f"UPDATE public.workflow_runs SET status='running' WHERE id='{made}';")
    assert close(pg, made, "running") == "changed" and status(pg, made) == "running"
    pg.psql(f"UPDATE public.workflow_runs SET running_since = now() - interval '5 hours' WHERE id='{made}';")
    assert close(pg, made, "running") == "reversed"


@pytest.mark.parametrize("trace", ["step", "finish_time"])
def test_a_run_that_began_and_lost_its_steps_to_a_retry_is_held(pg, trace):
    made = run(pg, "running")
    charge(pg, made)
    if trace == "step":
        pg.psql(f"INSERT INTO public.workflow_steps (run_id, status, started_at) VALUES ('{made}', 'failed', now());"
                f"SET ROLE service_role; DELETE FROM public.workflow_steps WHERE run_id='{made}';")
    else:
        pg.psql(f"UPDATE public.workflow_runs SET completed_at = now() WHERE id='{made}';")
    assert close(pg, made, "running") == "held" and entries(pg, "usage_tracking") == "1:1"


def test_deleting_a_run_with_its_steps_still_works(pg):
    made = run(pg, "running")
    pg.psql(f"INSERT INTO public.workflow_steps (run_id, status, started_at) VALUES ('{made}', 'failed', now());"
            f"DELETE FROM public.workflow_runs WHERE id='{made}';")
    assert status(pg, made) == ""


def test_a_run_that_began_keeps_its_charge(pg):
    made = run(pg, "running")
    charge(pg, made)
    pg.psql(f"INSERT INTO public.workflow_steps (run_id, status, started_at) VALUES ('{made}', 'running', now());")
    assert close(pg, made, "running") == "started"
    assert status(pg, made) == "running" and entries(pg, "usage_tracking") == "1:1"
    assert pg.value("SELECT count(*) FROM public.run_charge_reversals;") == "0"


@pytest.mark.parametrize("sign", ["progress", "receipt", "two_charges"])
def test_a_run_nobody_can_be_sure_about_is_held_and_not_refunded(pg, sign):
    made = run(pg, "running", parameters='{"_graph_execution": {}}' if sign == "progress" else "{}")
    charge(pg, made)
    if sign == "receipt":
        pg.psql(f"INSERT INTO public.write_invoke_idempotency (authority_run_id) VALUES ('{made}');")
    if sign == "two_charges":
        charge(pg, made, key=":other-month")
    before = entries(pg, "usage_tracking")
    assert close(pg, made, "running") == "held" and close(pg, made, "running") == "already"
    assert status(pg, made) == "flagged_for_review" and entries(pg, "usage_tracking") == before
    said = pg.value(f"SELECT error_message FROM public.workflow_runs WHERE id='{made}';")
    assert "can't tell" in said and "stopped" != said


def test_a_charge_already_with_stripe_is_marked_for_a_refund_not_credited(pg):
    made = run(pg)
    charge(pg, made)
    pg.psql("UPDATE public.usage_tracking SET stripe_reported_at = now();")
    assert close(pg, made) == "refund_due"
    assert entries(pg, "usage_tracking") == "1:1" and status(pg, made) == "failed"


def test_nothing_can_begin_once_it_is_closed(pg):
    made = run(pg, "running")
    pg.psql(f"INSERT INTO public.workflow_steps (run_id) VALUES ('{made}');")
    assert close(pg, made, "running") == "nothing_charged"
    for late in (f"INSERT INTO public.workflow_steps (run_id, status) VALUES ('{made}', 'running');",
                 f"UPDATE public.workflow_steps SET status='running', started_at=now() WHERE run_id='{made}';"):
        refused = pg.psql("SET ROLE service_role; " + late, check=False)
        assert refused.returncode != 0 and "closed before it started" in refused.stdout + refused.stderr


def test_a_first_step_and_the_closing_never_both_win(pg):
    for _ in range(12):
        made = run(pg, "running")
        charge(pg, made)
        begin = ("SET ROLE service_role; INSERT INTO public.workflow_steps (run_id, status, started_at) "
                 f"VALUES ('{made}', 'running', now());")
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            step, closed = pool.submit(pg.psql, begin, check=False), pool.submit(close, pg, made, "running")
            assert (closed.result(), step.result().returncode == 0) in {("started", True), ("reversed", False)}


def test_another_workspace_or_a_signed_in_person_cannot_close_it(pg):
    made = run(pg)
    charge(pg, made)
    assert close(pg, made, org=ORG_B) == "changed" and close(pg, made, "running") == "changed"
    for ask in (f"SELECT public.close_unstarted_run('{ORG_A}', '{made}', 'pending_approval', 'x', now());",
                "SELECT * FROM public.run_charge_reversals;"):
        denied = pg.psql("SET ROLE authenticated; " + ask, check=False)
        assert denied.returncode != 0 and "permission denied" in denied.stdout + denied.stderr
    assert status(pg, made) == "pending_approval" and entries(pg, "usage_tracking") == "1:1"


def cancel(pg, run_id):
    """As every way of rejecting or cancelling a run ends: its status and the time are saved together."""
    pg.psql(f"SET ROLE service_role; UPDATE public.workflow_runs SET status='cancelled', completed_at=now() WHERE id='{run_id}';")


def outcomes(pg):
    return pg.value("SELECT string_agg(outcome, ',' ORDER BY outcome) FROM public.run_charge_reversals;")


@pytest.mark.parametrize("was", ["pending_approval", "running", "paused"])
def test_a_run_cancelled_before_it_starts_gives_back_its_charge_once(pg, was):
    charge(pg, "earlier", 1)
    made = run(pg, was)
    pg.psql(f"INSERT INTO public.workflow_steps (run_id) VALUES ('{made}');")
    charge(pg, made, 1)
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda n: cancel(pg, made) if n % 2 else close(pg, made, "running"), range(8)))
    cancel(pg, made)
    assert (entries(pg, "usage_tracking"), entries(pg, "overage_usage")) == ("3:1", "2:0")
    assert status(pg, made) in ({"cancelled", "failed"} if was == "running" else {"cancelled"}) and outcomes(pg) == "reversed"
    assert close(pg, made) == "already"


def test_a_cancelled_run_no_longer_uses_up_the_allowance(pg):
    first, second = run(pg), run(pg)
    charge(pg, first, 1)
    cancel(pg, first)
    charge(pg, second, 1)
    assert (entries(pg, "usage_tracking"), entries(pg, "overage_usage")) == ("3:1", "0:0")


def test_a_run_cancelled_after_it_began_keeps_its_charge(pg):
    charge(pg, "earlier", 1)
    made = run(pg, "running")
    charge(pg, made, 1)
    pg.psql(f"INSERT INTO public.workflow_steps (run_id, status, started_at) VALUES ('{made}', 'completed', now());")
    cancel(pg, made)
    assert (entries(pg, "usage_tracking"), entries(pg, "overage_usage"), outcomes(pg)) == ("2:2", "1:1", "")


@pytest.mark.parametrize("sign", ["progress", "removed", "receipt"])
def test_a_cancelled_run_nobody_can_be_sure_about_is_held(pg, sign):
    made = run(pg, "running", parameters='{"_graph_execution": {}}' if sign == "progress" else "{}")
    charge(pg, made)
    if sign == "removed":
        pg.psql(f"UPDATE public.workflow_runs SET started_step_removed = true WHERE id='{made}';")
    if sign == "receipt":
        pg.psql(f"INSERT INTO public.write_invoke_idempotency (authority_run_id) VALUES ('{made}');")
    cancel(pg, made)
    assert (entries(pg, "usage_tracking"), outcomes(pg), status(pg, made)) == ("1:1", "held", "cancelled")


def test_a_cancelled_run_already_with_stripe_is_marked_for_a_refund(pg):
    made = run(pg)
    charge(pg, made)
    pg.psql("UPDATE public.usage_tracking SET stripe_reported_at = now();")
    cancel(pg, made)
    assert (entries(pg, "usage_tracking"), outcomes(pg)) == ("1:1", "refund_due")


def test_a_late_charge_or_first_step_of_a_cancelled_run_is_refused(pg):
    made = run(pg)
    cancel(pg, made)
    assert outcomes(pg) == "nothing_charged" and charge(pg, made, check=False).returncode != 0
    assert pg.psql(f"INSERT INTO public.workflow_steps (run_id, status) VALUES ('{made}', 'running');", check=False).returncode != 0
    assert entries(pg, "usage_tracking") == "0:0"


def test_cancelling_and_a_first_step_never_both_win(pg):
    for _ in range(12):
        made = run(pg, "running")
        charge(pg, made)
        pg.psql(f"INSERT INTO public.workflow_steps (run_id) VALUES ('{made}');")
        start = f"UPDATE public.workflow_steps SET status='running', started_at=now() WHERE run_id='{made}';"
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            began, ended = pool.submit(pg.psql, start, check=False), pool.submit(cancel, pg, made)
            ended.result()
        kept = pg.value(f"SELECT count(*) FROM public.run_charge_reversals WHERE run_id='{made}';") == "0"
        assert kept == (began.result().returncode == 0)


def test_cancelling_one_workspaces_run_leaves_anothers_charges(pg):
    mine, theirs = run(pg), run(pg, org=ORG_B)
    charge(pg, mine)
    charge(pg, theirs, org=ORG_B)
    cancel(pg, mine)
    assert (entries(pg, "usage_tracking"), entries(pg, "usage_tracking", ORG_B)) == ("2:0", "1:1")


def test_a_rejection_that_is_undone_takes_nothing_back(pg):
    made = run(pg)
    charge(pg, made)
    pg.psql(f"BEGIN; UPDATE public.workflow_runs SET status='cancelled' WHERE id='{made}'; ROLLBACK;")
    assert (entries(pg, "usage_tracking"), outcomes(pg), status(pg, made)) == ("1:1", "", "pending_approval")


GATE = '{"approved": %s, "decision": "%s", "comment": null, "approval_context": {"on_reject": "stop"}}'
SAVED = '{"_graph_execution": {"paused_at_node": "ok", "node_outputs": %s}}'


def step(pg, run_id, output, given="{}", state="completed"):
    pg.psql(f"INSERT INTO public.workflow_steps (run_id, status, started_at, input_snapshot, output_snapshot)"
            f" VALUES ('{run_id}', '{state}', now(), {'NULL' if given is None else repr(given)}, '{output}');")


def fail(pg, run_id):
    pg.psql(f"SET ROLE service_role; UPDATE public.workflow_runs SET status='failed', completed_at=now() WHERE id='{run_id}';")


@pytest.mark.parametrize("before", ["{}", '{"start": {"passthrough": true, "node_type": "trigger"}}',
                                    '{"ok": {"awaiting_approval": true, "approval_context": {}}}'])
@pytest.mark.parametrize("answer", ["rejected", "expired"])
def test_a_no_at_an_approval_step_with_nothing_run_gives_the_charge_back(pg, answer, before):
    charge(pg, "earlier", 1)
    made = run(pg, "running", parameters=SAVED % before)
    charge(pg, made, 1)
    step(pg, made, GATE % ("true", "approved"))  # An earlier approval in the same run is not work either.
    step(pg, made, GATE % ("false", answer))
    fail(pg, made)
    fail(pg, made)
    assert (entries(pg, "usage_tracking"), entries(pg, "overage_usage"), outcomes(pg), status(pg, made)) == ("3:1", "2:0", "reversed", "failed")


@pytest.mark.parametrize("work", ["step", "running", "looks like a decision", "looks like one, input not saved"])
def test_a_no_after_a_step_really_ran_keeps_the_charge(pg, work):
    made = run(pg, "running", parameters=SAVED % "{}")
    charge(pg, made)
    if work == "looks like a decision":  # A real step was given something to work with.
        step(pg, made, GATE % ("false", "rejected"), given='{"ticket_id": 4242}')
    elif work == "looks like one, input not saved":  # A tool chose this output, on the path that never saves an input.
        step(pg, made, GATE % ("false", "rejected"), given=None)
    else:
        step(pg, made, "{}", state="running" if work == "running" else "completed")
    step(pg, made, GATE % ("false", "rejected"))
    fail(pg, made)
    assert (entries(pg, "usage_tracking"), outcomes(pg)) == ("1:1", "")


def test_a_no_with_a_result_nobody_can_explain_is_held(pg):
    made = run(pg, "running", parameters=SAVED % '{"lookup": {"rows": 3}}')
    charge(pg, made)
    step(pg, made, GATE % ("false", "rejected"))
    fail(pg, made)
    assert (entries(pg, "usage_tracking"), outcomes(pg)) == ("1:1", "held")


def test_a_run_that_only_failed_is_not_settled(pg):
    made = run(pg, "running")
    charge(pg, made)
    fail(pg, made)
    assert (entries(pg, "usage_tracking"), outcomes(pg)) == ("1:1", "")


def test_a_run_paused_before_its_first_step_and_cancelled_gives_the_charge_back(pg):
    made = run(pg, "paused", parameters=SAVED % "{}")
    charge(pg, made)
    cancel(pg, made)
    assert (entries(pg, "usage_tracking"), outcomes(pg)) == ("2:0", "reversed")


def test_extra_cost_saved_after_the_run_was_cancelled_is_refused(pg):
    """Without USAGE_ATOMIC_ENABLED a run's extra cost is saved on its own, after its usage."""
    made = run(pg)
    charge(pg, made)
    cancel(pg, made)
    late = pg.psql("INSERT INTO public.overage_usage (org_id, environment, metric_type, quantity, period_start, period_end, idempotency_key)"
                   f" VALUES ('{ORG_A}', 'production', 'workflow_runs', 1, '2026-12-01', '2099-12-31', '{ORG_A}:workflow_run:{made}:2026-12-01:overage');", check=False)
    assert "closed before it started" in late.stderr and entries(pg, "overage_usage") == "0:0"


def test_a_new_step_and_a_slow_cancellation_do_not_wait_for_each_other(pg):
    made = run(pg, "running")
    charge(pg, made)
    slow = (f"BEGIN; SELECT id FROM public.workflow_runs WHERE id='{made}' FOR UPDATE; SELECT pg_sleep(1.5);"
            f" UPDATE public.workflow_runs SET status='cancelled' WHERE id='{made}'; COMMIT;")
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        ended = pool.submit(pg.psql, slow, check=False)
        pg.psql("SELECT pg_sleep(0.4);")
        began = pool.submit(pg.psql, f"INSERT INTO public.workflow_steps (run_id, status) VALUES ('{made}', 'running');", check=False)
        assert ended.result().returncode == 0, ended.result().stderr
    assert "closed before it started" in began.result().stderr and (status(pg, made), outcomes(pg)) == ("cancelled", "reversed")


def test_only_who_settled_it_and_when_can_be_changed(pg):
    made = run(pg, "running", parameters='{"_graph_execution": {}}')
    charge(pg, made)
    cancel(pg, made)
    settle = "SET ROLE service_role; UPDATE public.run_charge_reversals SET settled_at=now(), settled_by=gen_random_uuid(), settled_note='Refunded';"
    assert outcomes(pg) == "held" and pg.psql(settle).returncode == 0
    assert "permission denied" in pg.psql("SET ROLE service_role; UPDATE public.run_charge_reversals SET outcome='reversed';", check=False).stderr


@pytest.mark.parametrize("answer", ["rejected", "expired"])
def test_the_database_recognises_the_decision_the_engine_really_saves(pg, monkeypatch, answer):
    from types import SimpleNamespace

    from app.workflows import execution_engine_runtime as engine

    saved = {}
    monkeypatch.setattr(engine, "_node_to_step", lambda *_a: None)
    monkeypatch.setattr(engine, "_start_step_row", lambda _ctx, **row: "id")
    monkeypatch.setattr(engine, "update_step", lambda **row: saved.update(row))
    monkeypatch.setattr(engine, "merge_run_parameters", lambda *_a: None)
    monkeypatch.setattr(engine, "_finalize_run", lambda _ctx, **ended: ended["final_status"])
    monkeypatch.setattr(engine, "_hand_objective_back", lambda *_a: None)
    ctx = SimpleNamespace(graph=SimpleNamespace(nodes_by_id={"ok": {"name": "Approve"}}), edge_dicts=[], step_index=0, client=None,
                          run_id="r", node_outputs={})
    if answer == "expired":
        assert engine._expire_gate(ctx, "ok", {"on_reject": "stop"}, None) == "failed"
    else:
        monkeypatch.setattr(engine, "_route_is_upstream", lambda *_a: False)
        assert engine._route_upstream_on_reject(ctx, [], batch_index=0, paused_at="ok", approval_context={"on_reject": "route_upstream"}, comment="no") == "failed"
    made = run(pg, "running", parameters=SAVED % "{}")
    charge(pg, made)
    step(pg, made, json.dumps(saved["output_snapshot"]), given=json.dumps(saved["input_snapshot"]))
    fail(pg, made)
    assert outcomes(pg) == "reversed"


def test_charges_left_for_a_person_are_reported_until_someone_settles_them(caplog):
    from app.services.interrupted_start_recovery import report_charges_for_a_person

    class Db:
        rows = [{"run_id": "r1", "outcome": "held", "settled_at": None}, {"run_id": "r2", "outcome": "refund_due", "settled_at": "2026-12-28"}]

        def __getattr__(self, name):
            if name == "is_":
                return lambda column, _null: self._only([r for r in self.rows if r[column] is None])
            return lambda *_a, **_k: self

        def _only(self, rows):
            self.found = rows
            return self

        def execute(self):
            return type("Answer", (), {"data": self.found})

    db = Db()
    with caplog.at_level("ERROR"):
        assert report_charges_for_a_person(db) == 1
    db.rows[0]["settled_at"] = "2026-12-28"
    assert report_charges_for_a_person(db) == 0
