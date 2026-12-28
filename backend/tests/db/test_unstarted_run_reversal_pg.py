"""A run that never started is not charged for: the reversal, once, on real PostgreSQL."""
from __future__ import annotations

import concurrent.futures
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
  run_id uuid NOT NULL REFERENCES public.workflow_runs(id) ON DELETE CASCADE, status text NOT NULL DEFAULT 'pending', started_at timestamptz);
CREATE TABLE public.write_invoke_idempotency (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), authority_run_id uuid);
GRANT SELECT, INSERT, UPDATE, DELETE ON public.workflow_runs, public.workflow_steps, public.write_invoke_idempotency TO service_role;
GRANT SELECT ON public.organizations TO service_role;
"""


@pytest.fixture(scope="module")
def pg():
    with pg_cluster(BOOTSTRAP, TABLES, (MIGRATIONS / "20261016032048_atomic_usage_all_sources.sql").read_text(),
                    (MIGRATIONS / "20261229120000_reverse_unstarted_run_charges.sql").read_text()) as server:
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
