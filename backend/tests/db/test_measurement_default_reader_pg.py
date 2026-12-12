"""Disposable PostgreSQL validation of the default scoped measurement reader.

Only the external provider response is substituted. SQL projections and scope
filters execute against PostgreSQL, including the real environment insert trigger.
"""
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb
import pytest

from app.services import play_outcome_measurement as measurement, tool_service
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import DDL, ORG, ENV, GOAL, WF

RUN, CONNECTOR = (str(UUID(int=i)) for i in (901, 902))


class Query:
    def __init__(self, db, table):
        self.db, self.table = db, table
        self.columns, self.filters, self.cap = [], [], 2

    def select(self, columns):
        self.columns = columns.split(",")
        return self

    def eq(self, key, value):
        self.filters.append((key, value))
        return self

    def limit(self, cap):
        self.cap = cap
        return self

    def execute(self):
        stmt = sql.SQL("SELECT {} FROM {} WHERE {} LIMIT %s").format(
            sql.SQL(",").join(map(sql.Identifier, self.columns)),
            sql.Identifier(self.table),
            sql.SQL(" AND ").join(sql.Identifier(k) + sql.SQL("=%s") for k, _ in self.filters),
        )
        rows = self.db.execute(stmt, [v for _, v in self.filters] + [self.cap]).fetchall()
        return SimpleNamespace(data=[dict(zip(self.columns, (str(v) if isinstance(v, UUID) else v for v in row))) for row in rows])


@requires_pg
@pytest.mark.parametrize("case", ["exact", "account_changed", "response_changed", "environment_replaced", "missing_binding"])
def test_default_reader_persisted_scope(case, monkeypatch):
    connector_ddl = """CREATE TABLE connectors(id uuid PRIMARY KEY, org_id uuid,
        environment text, status text, deleted_at timestamptz, config jsonb);"""
    trigger = (MIGRATIONS / "20261206202000_bind_workflow_run_environment_at_insert.sql").read_text()
    with pg_cluster(DDL, connector_ddl, trigger) as pg, psycopg.connect(
        host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True
    ) as db:
        db.execute("INSERT INTO environments VALUES (%s,%s,'synthetic',true)", (ENV, ORG))
        binding = {"arguments": {"connector_id": CONNECTOR, "ticket_id": 42},
                   "providerWorkspaceId": 7, "providerClientId": 8}
        definition = {} if case == "missing_binding" else {"_core_objective_binding": binding}
        db.execute("""INSERT INTO workflow_runs(id,org_id,workflow_id,environment,definition_snapshot,parameters)
                      VALUES (%s,%s,%s,'synthetic',%s,'{}')""", (RUN, ORG, WF, Jsonb(definition)))
        db.execute("INSERT INTO connectors VALUES (%s,%s,'synthetic','active',NULL,%s)",
                   (CONNECTOR, ORG, Jsonb({"auth_provider": "managed", "freshservice_workspace_id": 7,
                                           "freshservice_client_id": 99 if case == "account_changed" else 8})))
        if case == "environment_replaced":
            db.execute("DELETE FROM environments WHERE id=%s", (ENV,))
            db.execute("INSERT INTO environments VALUES (%s,%s,'synthetic',true)", (str(UUID(int=903)), ORG))
        client = SimpleNamespace(table=lambda table: Query(db, table))
        row = {"org_id": ORG, "workflow_run_id": RUN, "connector_id": CONNECTOR,
               "metadata": {"objective_id": GOAL}}
        invoke = Mock(return_value=SimpleNamespace(connector_id=CONNECTOR, success=True,
            data={"ticket": {"id": 42, "workspace_id": 7,
                             "client_id": 99 if case == "response_changed" else 8}}))
        monkeypatch.setattr(tool_service, "invoke_tool", invoke)
        monkeypatch.setattr(measurement, "read_params", lambda *a, **k: {})
        if case in {"account_changed", "environment_replaced", "missing_binding"}:
            with pytest.raises(ValueError):
                measurement._default_reader_scope(client, ORG, row)
            invoke.assert_not_called()
            return
        environment, connector, pin = measurement._default_reader_scope(client, ORG, row)
        reader = measurement.tool_reader(client, ORG, object(), environment_name=environment,
                                         connector_id=connector, provider_binding=pin)
        result = reader(SimpleNamespace(read_action="freshservice.tickets.get", baseline_read=False), "42", {})
        assert invoke.call_args.args[0].connector_id == CONNECTOR
        assert invoke.call_args.args[0].environment_name == "synthetic"
        assert (result["current"] is not None) == (case == "exact")
