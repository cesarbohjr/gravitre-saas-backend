"""Scheduled recovery must never guess a production readback environment."""
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.schedulers.write_recovery_scheduler import resolve_run_bound_recovery_context
from app.services.write_recovery_worker import process_due_write_recoveries


ROW = dict(org_id="tenant", idempotency_key="write", connector_id="connector",
           invoke_action="hubspot.contacts.create", recovery_lease_token="lease",
           original_args={"email": "fixture@example.invalid"})


class Store:
    def __init__(self):
        self.rows = {
            "write_invoke_idempotency": [ROW | {"authority_run_id": "run", "status": "uncertain"}],
            "workflow_runs": [{"id": "run", "org_id": "tenant", "environment": "sandbox"}],
            "connectors": [{"id": "connector", "org_id": "tenant", "environment": "sandbox",
                            "status": "connected", "deleted_at": None}],
        }
        self.lookups = []
        self.rpcs = []

    def table(self, name):
        store = self
        class Query:
            def __init__(self):
                self.filters = {}

            def select(self, columns):
                self.columns = tuple(columns.split(","))
                return self

            def eq(self, key, value):
                self.filters[key] = value
                return self

            def limit(self, n):
                self.n = n
                return self

            def execute(self):
                store.lookups.append((name, self.filters.copy(), self.columns))
                rows = [row for row in store.rows[name]
                        if all(row.get(k) == v for k, v in self.filters.items())]
                return SimpleNamespace(data=[{k: row.get(k) for k in self.columns} for row in rows[:self.n]])
        return Query()

    def rpc(self, name, args):
        self.rpcs.append((name, args))
        rows = [ROW] if name == "claim_due_write_recoveries" else {"outcome": "deferred"}
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=rows))


def _scoped(store, org="tenant", connector="connector", key="write", lease="lease"):
    return resolve_run_bound_recovery_context(SimpleNamespace(), store, org, connector, key, lease)


def test_scheduler_recovers_an_exact_nonproduction_context_without_credentials():
    store = Store()
    ctx = _scoped(store)
    assert ctx and (ctx.org_id, ctx.connector_id, ctx.run_id, ctx.environment_name) == (
        "tenant", "connector", "run", "sandbox",
    )
    assert store.lookups == [
        ("write_invoke_idempotency", {"org_id": "tenant", "idempotency_key": "write", "status": "uncertain",
                                     "recovery_lease_token": "lease"}, ("authority_run_id", "connector_id")),
        ("workflow_runs", {"org_id": "tenant", "id": "run"}, ("id", "environment")),
        ("connectors", {"org_id": "tenant", "id": "connector", "environment": "sandbox"},
         ("id", "environment", "status", "deleted_at")),
    ]


@pytest.mark.parametrize(("table", "override"), [
    ("write_invoke_idempotency", {"authority_run_id": None}),
    ("write_invoke_idempotency", {"recovery_lease_token": "replaced"}),
    ("write_invoke_idempotency", {"connector_id": "different"}),
    ("workflow_runs", {"org_id": "another-tenant"}),
    ("workflow_runs", {"environment": None}),
    ("workflow_runs", {"environment": " sandbox"}),
    ("connectors", {"org_id": "another-tenant"}),
    ("connectors", {"environment": "production"}),
    ("connectors", {"deleted_at": "2026-12-01T00:00:00Z"}),
    ("connectors", {"status": "disconnected"}),
])
def test_scheduler_defers_unbound_or_mismatched_environment_before_readback(table, override):
    store = Store()
    store.rows[table][0].update(override)
    with patch("app.services.write_recovery_worker.recover_uncertain_write") as provider:
        result = process_due_write_recoveries(
            service_client=store, leased_context_factory=lambda *args: _scoped(store, *args),
        )
    provider.assert_not_called()
    assert result == {"seen": 1, "completed": 0, "not_applied": 0, "unknown": 1, "rejected": 0, "error": 0}
    assert store.rpcs[-1] == (
        "defer_leased_write_recovery",
        {"p_org_id": "tenant", "p_key": "write", "p_lease_token": "lease"},
    )


def test_poller_carries_exact_environment_into_recovery():
    from app.services.write_recovery_service import RecoveryResult

    store = Store()
    with patch("app.services.write_recovery_worker.recover_uncertain_write",
               return_value=RecoveryResult("completed", "verified_fixture")) as readback:
        result = process_due_write_recoveries(
            service_client=store, leased_context_factory=lambda *args: _scoped(store, *args),
        )
    assert result["completed"] == 1
    ctx = readback.call_args.kwargs["ctx"]
    assert (ctx.environment_name, ctx.run_id, ctx.connector_id) == ("sandbox", "run", "connector")
    assert readback.call_args.kwargs["recovery_lease_token"] == "lease"
    assert [name for name, _ in store.rpcs] == ["claim_due_write_recoveries"]
