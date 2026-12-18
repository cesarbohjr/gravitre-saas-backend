"""Nexus N4 gap 5: one scheduled run per (schedule, fire window) on disposable PostgreSQL."""
from __future__ import annotations

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

pytestmark = requires_pg
MIGRATION = MIGRATIONS / "20261218110000_workflow_runs_schedule_window_unique.sql"
ORG = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
SCHEDULE = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
BOOT = """
CREATE TABLE public.workflow_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(), org_id uuid NOT NULL, schedule_id uuid,
    trigger_type text, parameters jsonb);
"""


def _insert(window: str | None, *, trigger: str = "schedule", schedule: str | None = SCHEDULE) -> str:
    params = "NULL" if window is None else f"""'{{"schedule_window": "{window}"}}'::jsonb"""
    sched = "NULL" if schedule is None else f"'{schedule}'"
    return (f"INSERT INTO public.workflow_runs (org_id, schedule_id, trigger_type, parameters) "
            f"VALUES ('{ORG}', {sched}, '{trigger}', {params});")


def test_a_second_run_for_the_same_window_is_refused():
    with pg_cluster(BOOT, MIGRATION.read_text()) as pg:
        pg.psql(_insert("w1"))
        second = pg.psql(_insert("w1"), check=False)
        assert second.returncode != 0 and "workflow_runs_schedule_window_uidx" in second.stderr
        pg.psql(_insert("w2"))
        assert pg.value("SELECT count(*) FROM public.workflow_runs;") == "2"


def test_runs_outside_the_scope_are_not_constrained():
    with pg_cluster(BOOT, MIGRATION.read_text()) as pg:
        for _ in range(2):
            pg.psql(_insert("w1", trigger="manual"))
            pg.psql(_insert(None))
            pg.psql(_insert("w1", schedule=None))
        assert pg.value("SELECT count(*) FROM public.workflow_runs;") == "6"


def test_existing_duplicates_stop_the_migration_without_deleting_history():
    with pg_cluster(BOOT, _insert("w1") + _insert("w1")) as pg:
        result = pg.psql(MIGRATION.read_text(), check=False)
        assert result.returncode != 0 and "duplicated schedule windows" in result.stderr
        assert pg.value("SELECT count(*) FROM public.workflow_runs;") == "2"
        assert pg.value("SELECT count(*) FROM pg_indexes WHERE indexname = 'workflow_runs_schedule_window_uidx';") == "0"
