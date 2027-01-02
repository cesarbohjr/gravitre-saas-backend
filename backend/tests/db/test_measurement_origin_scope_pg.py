"""Real SQL counterpart of the reconciled scheduled measurement scope tests.

The disposable cluster runs the original workflow environment-binding trigger.
PostgREST's UUID serialization is mirrored by the small read-only SQL adapter.
"""
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

import psycopg
from psycopg import sql
import pytest

from app.services import play_outcome_measurement as m
from tests.db.pg_harness import MIGRATIONS, pg_cluster, requires_pg
from tests.db.test_goal_environment_handoff_pg import DDL, ORG, ENV, WF

RUN, CONNECTOR, REPLACEMENT = (str(UUID(int=i)) for i in (901, 902, 903))
CONNECTORS = """CREATE TABLE connectors(id uuid PRIMARY KEY, org_id uuid,
    environment text, status text, deleted_at timestamptz);"""


class Query:
    def __init__(self, db, table):
        self.db, self.table = db, table
        self.columns, self.filters, self.cap = [], [], 2

    def select(self, columns):
        self.columns = [part.strip() for part in columns.split(",")]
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
@pytest.mark.parametrize("case", ["exact", "sealed_source", "recreated_workspace", "inactive_connector",
                                  "foreign_receipt", "substituted_response"])
def test_persisted_measurement_scope(case, monkeypatch):
    trigger = (MIGRATIONS / "20261206202000_bind_workflow_run_environment_at_insert.sql").read_text()
    with pg_cluster(DDL, CONNECTORS, trigger) as pg, psycopg.connect(
        host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True
    ) as db:
        db.execute("INSERT INTO environments VALUES (%s,%s,'synthetic',true)", (ENV, ORG))
        db.execute("""INSERT INTO workflow_runs(id,org_id,workflow_id,environment,definition_snapshot,parameters)
                      VALUES (%s,%s,%s,'synthetic','{}','{}')""", (RUN, ORG, WF))
        assert str(db.execute("SELECT environment_id FROM workflow_runs WHERE id=%s", (RUN,)).fetchone()[0]) == ENV
        db.execute("INSERT INTO connectors VALUES (%s,%s,'synthetic',%s,NULL)",
                   (CONNECTOR, ORG, "inactive" if case == "inactive_connector" else "active"))
        if case == "recreated_workspace":
            db.execute("DELETE FROM environments WHERE id=%s", (ENV,))
            db.execute("INSERT INTO environments VALUES (%s,%s,'synthetic',true)", (REPLACEMENT, ORG))
        client = SimpleNamespace(table=lambda table: Query(db, table))
        row = {"org_id": ORG, "workflow_run_id": RUN, "connector_id": CONNECTOR}
        if case in {"sealed_source", "foreign_receipt"}:
            row["connector_id"] = None
            row["metadata"] = {"governed_receipt":{"source":{
                "connector_id": CONNECTOR,
                "environment": "production" if case == "foreign_receipt" else "synthetic",
                "account": "managed_1", "record_id": "42"}}}
        provider = Mock(return_value=SimpleNamespace(connector_id=REPLACEMENT if case == "substituted_response" else CONNECTOR,
                            success=True, data={"ticket":{"id":42}}))
        monkeypatch.setattr("app.services.sealed_read_execution.invoke_compiled_read", provider)
        monkeypatch.setattr(m, "read_params", lambda *a, **k: {})
        if case in {"recreated_workspace", "inactive_connector", "foreign_receipt"}:
            with pytest.raises(m.MeasurementScopeUnavailable):
                m._default_reader(client, ORG, row, SimpleNamespace(), {})
            provider.assert_not_called()
            return
        reader = m._default_reader(client, ORG, row, SimpleNamespace(), {})
        windows = {}
        if case == "sealed_source":
            source = row["metadata"]["governed_receipt"]["source"]
            windows[m.READ_EXPECTED_SOURCE] = source
            provider.return_value.measurement_source = source
        result = reader(SimpleNamespace(read_action="freshservice.tickets.get", baseline_read=False,
                                        key="freshservice-ticket-resolution", read_as_evidence=False, record_from_evidence=False, record_tokens={}), "42", windows)
        provider.assert_called_once()
        assert provider.call_args.args[0].connector_id == CONNECTOR
        assert provider.call_args.args[0].environment_name == "synthetic"
        assert (result["current"] is not None) == (case != "substituted_response")


@requires_pg
@pytest.mark.parametrize("case", ["exact", "account_changed", "response_changed", "environment_replaced", "missing_binding"])
def test_prepared_receipt_uses_persisted_provider_scope(case, monkeypatch):
    """Recover #643's real DB contract with the current receipt-bound reader.

    The SQL adapter reads the stored revision and scope, then the actual managed
    connector verifies its original account and returned record. Only compiled
    transport and vendor network traffic are fixture-bound; no provider writes.
    """
    from psycopg.types.json import Jsonb
    from app.services import managed_service_desk_tools as desk
    from app.services.tool_types import ToolValidationError, NormalizedResult
    from tests.services.test_freshservice_write_binding import Provider, _binding, _source

    trigger = (MIGRATIONS / "20261206202000_bind_workflow_run_environment_at_insert.sql").read_text()
    with pg_cluster(DDL, CONNECTORS, trigger) as pg, psycopg.connect(
        host=pg.host, port=pg.port, dbname="postgres", user="postgres", autocommit=True
    ) as db:
        provider = Provider()
        provider.connector.update(id=CONNECTOR, org_id=ORG, environment="synthetic")
        provider.connection["tags"].update(organization_id=ORG, connector_id=CONNECTOR)
        provider.install(monkeypatch)
        binding = _binding()
        binding["scope"].update(org_id=ORG, environment_name="synthetic")
        binding["arguments"]["connector_id"] = CONNECTOR
        source = _source(connector_id=CONNECTOR, environment="synthetic")
        db.execute("INSERT INTO environments VALUES (%s,%s,'synthetic',true)", (ENV, ORG))
        definition = {} if case == "missing_binding" else {"_core_objective_binding": binding}
        db.execute("""INSERT INTO workflow_runs(id,org_id,workflow_id,environment,definition_snapshot,parameters)
                      VALUES (%s,%s,%s,'synthetic',%s,'{}')""", (RUN, ORG, WF, Jsonb(definition)))
        db.execute("INSERT INTO connectors VALUES (%s,%s,'synthetic','active',NULL)", (CONNECTOR, ORG))
        if case == "environment_replaced":
            db.execute("DELETE FROM environments WHERE id=%s", (ENV,))
            db.execute("INSERT INTO environments VALUES (%s,%s,'synthetic',true)", (REPLACEMENT, ORG))
        elif case == "account_changed":
            provider.connector["config"]["freshservice_client_id"] = 99
        elif case == "response_changed":
            provider.ticket["ticket"]["client_id"] = 99
        client = SimpleNamespace(table=lambda table: Query(db, table))
        row = {"org_id": ORG, "workflow_run_id": RUN, "connector_id": CONNECTOR,
               "metadata": {"objective_id": "fixture-goal", "governed_receipt": {"action": binding["action"], "source": source}}}
        def transport(ctx, action, args):
            assert ctx.connector_id == CONNECTOR and ctx.environment_name == "synthetic"
            assert ctx.expected_measurement_source == source and ctx.expected_measurement_binding == binding
            assert action == "freshservice.tickets.get"
            try:
                return desk._freshservice_tickets_get(ctx, args)
            except ToolValidationError:
                return NormalizedResult(success=False, action=action, connector_id=CONNECTOR)
        read = Mock(side_effect=transport)
        monkeypatch.setattr("app.services.sealed_read_execution.invoke_compiled_read", read)
        monkeypatch.setattr(m, "read_params", lambda *a, **k: {"ticket_id": 4242})
        if case in {"environment_replaced", "missing_binding"}:
            with pytest.raises(m.MeasurementScopeUnavailable):
                m._default_reader(client, ORG, row, SimpleNamespace(), {})
            read.assert_not_called()
            assert provider.calls == []
            return
        reader = m._default_reader(client, ORG, row, SimpleNamespace(nango_secret_key="synthetic"), {})
        result = reader(SimpleNamespace(read_action="freshservice.tickets.get", baseline_read=False,
                                        key="freshservice-ticket-resolution"), "4242", {m.READ_EXPECTED_SOURCE: source})
        read.assert_called_once()
        if case == "exact":
            assert result["current"]["ticket"]["id"] == 4242 and result["measurement_source"] == source
        else:
            assert result == {"current": None, "baseline": None}
        assert provider.calls == ([] if case == "account_changed" else [("GET", "/api/v2/tickets/4242")])
