"""The refusal that keeps a busy workflow's event for a later try is recognised by the index's name in the database's own words."""
from __future__ import annotations

from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg

from app.services.event_triggered_runs import ONE_OPEN_RUN_INDEX, _another_run_is_open

pytestmark = requires_pg


def test_the_database_names_the_index_when_it_refuses_a_second_open_run():
    with pg_cluster() as pg:
        pg.psql("CREATE TABLE public.workflow_runs (id serial, org_id int, workflow_id int, run_type text, status text);"
                + (MIGRATIONS / "20250219000001_phase5_concurrency_hardening.sql").read_text().split(";")[0] + ";")
        run = "INSERT INTO public.workflow_runs (org_id, workflow_id, run_type, status) VALUES (1, 1, 'execute', '{}');"
        pg.psql(run.format("running"))
        refused = pg.psql("\\set VERBOSITY verbose\n" + run.format("pending_approval"), check=False).stderr
        assert "23505" in refused and ONE_OPEN_RUN_INDEX in refused.split("DETAIL")[0]
        error = Exception(refused)
        error.code = "23505"
        assert _another_run_is_open(error)
        pg.psql("UPDATE public.workflow_runs SET status = 'completed';" + run.format("running"))
