"""The next event of each workflow, from a real PostgreSQL: in order, one per workflow, never two callers with the same one."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

pytestmark = requires_pg

BASE = """
CREATE ROLE anon; CREATE ROLE authenticated; CREATE ROLE service_role BYPASSRLS;
CREATE TABLE public.organizations (id uuid PRIMARY KEY);
CREATE TABLE public.workflow_defs (id uuid PRIMARY KEY, org_id uuid);
CREATE TABLE public.workflow_runs (id uuid DEFAULT gen_random_uuid(), org_id uuid, workflow_id uuid, run_type text, status text);
GRANT SELECT ON public.workflow_runs TO service_role;
"""
MIGRATION = (MIGRATIONS / "20261230200000_workflow_held_events.sql").read_text()


def _id(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012d}"


def _event(name: str, org: int, workflow: int) -> str:
    return ("INSERT INTO public.workflow_held_events (id, org_id, workflow_id, environment, trigger_type, source, event_id, actor_id, parameters) "
            f"VALUES (gen_random_uuid(), '{_id(org)}', '{_id(workflow)}', 'production', 'webhook', 't', '{name}', '{_id(9)}', '{{}}');")


def _claim(pg, limit: int = 10, per_workspace: int = 10) -> list[str]:
    said = pg.value(f"SET ROLE service_role; SELECT coalesce(string_agg(event_id, ',' ORDER BY position), '') FROM public.claim_held_workflow_events({limit}, {per_workspace});")
    return [name for name in said.splitlines()[-1].split(",") if name] if said else []


def test_events_start_in_order_one_per_workflow_and_workspaces_take_turns():
    with pg_cluster() as pg:
        pg.psql(BASE + "".join(f"INSERT INTO public.organizations VALUES ('{_id(o)}');" for o in (1, 2)))
        pg.psql("".join(f"INSERT INTO public.workflow_defs VALUES ('{_id(w)}', '{_id(o)}');" for w, o in ((11, 1), (12, 1), (13, 1), (21, 2))))
        pg.psql(MIGRATION + MIGRATION)  # Safe to run again.
        pg.psql(_event("a1", 1, 11) + _event("a2", 1, 11) + _event("b1", 1, 12) + _event("busy", 1, 13) + _event("z1", 2, 21))
        pg.psql(f"INSERT INTO public.workflow_runs (org_id, workflow_id, run_type, status) VALUES ('{_id(1)}', '{_id(13)}', 'execute', 'pending_approval'), "
                f"('{_id(1)}', '{_id(11)}', 'dry_run', 'running'), ('{_id(2)}', '{_id(21)}', 'execute', 'completed');")
        # The other workspace's only event comes before this one's second workflow, though it arrived last.
        assert sorted(_claim(pg, 2)) == ["a1", "z1"]
        assert _claim(pg) == ["b1"]
        assert _claim(pg) == []  # a2 waits behind a1, which hasn't started yet, and one workflow has a run waiting.
        pg.psql("UPDATE public.workflow_held_events SET status = 'started' WHERE event_id = 'a1'; UPDATE public.workflow_runs SET status = 'completed';")
        assert sorted(_claim(pg)) == ["a2", "busy"]
        # Put back for later, an event keeps its place: the one behind it doesn't pass it.
        pg.psql("UPDATE public.workflow_held_events SET status = 'waiting', next_try_at = now() + interval '1 hour' WHERE event_id = 'a2';" + _event("a3", 1, 11))
        assert _claim(pg) == []


def test_many_callers_never_get_the_same_event_or_two_of_one_workflow():
    with pg_cluster() as pg:
        pg.psql(BASE + f"INSERT INTO public.organizations VALUES ('{_id(1)}');" + "".join(f"INSERT INTO public.workflow_defs VALUES ('{_id(w)}', '{_id(1)}');" for w in range(10, 16)))
        pg.psql(MIGRATION + "".join(_event(f"{w}-{n}", 1, w) for n in range(3) for w in range(10, 16)))
        with ThreadPoolExecutor(8) as pool:
            got = [name for names in pool.map(lambda _: _claim(pg, 2), range(16)) for name in names]
        assert len(got) == len(set(got)) and set(got) <= {f"{w}-0" for w in range(10, 16)}
        while more := _claim(pg):
            got += more
        assert sorted(got) == sorted(f"{w}-0" for w in range(10, 16))


def test_one_workspace_neither_takes_every_turn_nor_every_place():
    with pg_cluster() as pg:
        pg.psql(BASE + "".join(f"INSERT INTO public.organizations VALUES ('{_id(o)}');" for o in (1, 2)))
        pg.psql("".join(f"INSERT INTO public.workflow_defs VALUES ('{_id(w)}', '{_id(1 if w < 20 else 2)}');" for w in (10, 11, 12, 20)))
        pg.psql(MIGRATION + _event("a0", 1, 10) + _event("a1", 1, 11) + _event("a2", 1, 12) + _event("b0", 2, 20))
        assert _claim(pg, 1, 2) == ["a0"]
        pg.psql("UPDATE public.workflow_held_events SET status = 'started' WHERE event_id = 'a0';")
        assert _claim(pg, 1, 2) == ["b0"]  # It arrived last, and its workspace has had no turn.
        assert _claim(pg, 10, 2) == ["a1", "a2"]
        pg.psql("UPDATE public.workflow_held_events SET status = 'waiting' WHERE event_id = 'a2';")
        assert _claim(pg, 10, 1) == []


def test_a_long_line_does_not_slow_the_claim():
    with pg_cluster() as pg:
        pg.psql(BASE + f"INSERT INTO public.organizations VALUES ('{_id(1)}'); INSERT INTO public.workflow_defs VALUES ('{_id(11)}', '{_id(1)}');" + MIGRATION)
        pg.psql("INSERT INTO public.workflow_held_events (id, org_id, workflow_id, environment, trigger_type, source, event_id, actor_id) "
                f"SELECT gen_random_uuid(), '{_id(1)}', '{_id(11)}', 'production', 'webhook', 't', n::text, '{_id(9)}' FROM generate_series(1, 50000) n;")
        pg.psql("SET statement_timeout = '3s'; SELECT * FROM public.claim_held_workflow_events(4, 2);")
        assert pg.value("SELECT event_id FROM public.workflow_held_events WHERE status = 'starting';") == "1"


def test_only_the_backend_may_read_or_claim():
    with pg_cluster() as pg:
        pg.psql(BASE + MIGRATION)
        for role in ("anon", "authenticated"):
            for sql in ("SELECT * FROM public.workflow_held_events", "SELECT * FROM public.claim_held_workflow_events(1, 1)"):
                assert "permission denied" in pg.psql(f"SET ROLE {role}; {sql};", check=False).stderr
