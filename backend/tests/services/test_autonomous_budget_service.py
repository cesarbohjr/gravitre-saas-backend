"""STA-109: autonomous run budgets."""
from __future__ import annotations

from unittest.mock import MagicMock, patch
from concurrent.futures import ThreadPoolExecutor
from threading import Lock, Barrier
from app.outcome_packs.memory_store import MemoryStore, MemoryStoreError

import pytest

from app.services.autonomous_budget_service import (
    AutonomousBudgetExceededError,
    build_budget_status,
    check_autonomous_budget,
    get_effective_budgets,
    record_autonomous_usage,
    record_autonomous_llm_usage,
    update_operator_run_budgets,
)


def _chainable(data: list | None = None) -> MagicMock:
    mock = MagicMock()
    mock.select.return_value = mock
    mock.eq.return_value = mock
    mock.limit.return_value = mock
    mock.update.return_value = mock
    mock.upsert.return_value = mock
    mock.execute.return_value = MagicMock(data=data or [], error=None)
    return mock


def test_effective_budgets_prefers_operator_over_org_defaults():
    client = MagicMock()

    def table_side_effect(name: str):
        if name == "organizations":
            return _chainable(
                [
                    {
                        "settings": {
                            "enterprise": {
                                "autonomousRunBudgets": {
                                    "maxActionsPerDay": 100,
                                    "maxTokensPerDay": 50000,
                                    "maxSpendUsdPerDay": 25,
                                }
                            }
                        }
                    }
                ]
            )
        return _chainable()

    client.table.side_effect = table_side_effect
    operator = {
        "id": "op-1",
        "auto_run_max_actions_per_day": 10,
        "auto_run_max_tokens_per_day": None,
        "auto_run_max_spend_usd_per_day": 5,
    }
    budgets = get_effective_budgets(client, "org-1", operator)
    assert budgets["maxActionsPerDay"] == 10
    assert budgets["maxTokensPerDay"] == 50000
    assert budgets["maxSpendUsdPerDay"] == 5


def test_check_budget_blocks_when_actions_exceeded():
    client = MagicMock()

    def table_side_effect(name: str):
        if name == "organizations":
            return _chainable([{"settings": {}}])
        if name == "operator_autonomous_usage_daily":
            return _chainable([{"action_count": 10, "token_count": 0, "spend_usd": 0}])
        return _chainable()

    client.table.side_effect = table_side_effect
    operator = {"id": "op-1", "auto_run_max_actions_per_day": 10}
    with pytest.raises(AutonomousBudgetExceededError) as exc:
        check_autonomous_budget(client, "org-1", operator, projected_actions=1)
    assert exc.value.dimension == "actions"


def test_record_autonomous_usage_creates_and_increments_daily_row():
    client = MemoryStore()
    client.tables["organizations"] = [{"id": "org-1", "settings": {}}]
    record_autonomous_usage(client, "org-1", "op-1", actions=2, tokens=100, spend_usd=1.5)
    record_autonomous_usage(client, "org-1", "op-1", actions=1, tokens=50, spend_usd=.3)
    payload, = client.rows("operator_autonomous_usage_daily")
    assert payload["action_count"] == 3
    assert payload["token_count"] == 150
    assert payload["spend_usd"] == 1.8


def test_build_budget_status_returns_limits_and_usage():
    client = MagicMock()

    def table_side_effect(name: str):
        if name == "organizations":
            return _chainable([{"settings": {}}])
        if name == "operator_autonomous_usage_daily":
            return _chainable([{"action_count": 3, "token_count": 500, "spend_usd": 0.25}])
        return _chainable()

    client.table.side_effect = table_side_effect
    operator = {"id": "op-1", "auto_run_max_actions_per_day": 20}
    status = build_budget_status(client, "org-1", operator)
    assert status["limits"]["maxActionsPerDay"] == 20
    assert status["usageToday"]["actions"] == 3.0


def test_record_autonomous_llm_usage_increments_tokens_and_spend():
    client = MemoryStore()
    client.tables["organizations"] = [{"id": "org-1", "settings": {}}]
    record_autonomous_llm_usage(client, "org-1", "op-1", input_tokens=100, output_tokens=50, spend_usd=0.42)
    payload, = client.rows("operator_autonomous_usage_daily")
    assert payload["token_count"] == 150
    assert payload["spend_usd"] == 0.42


def test_update_operator_run_budgets_writes_audit():
    client = MagicMock()
    operators = _chainable(
        [
            {
                "id": "op-1",
                "auto_run_max_actions_per_day": 5,
                "auto_run_max_tokens_per_day": 1000,
                "auto_run_max_spend_usd_per_day": 2,
            }
        ]
    )
    client.table.side_effect = lambda name: operators if name == "operators" else _chainable([])

    with patch("app.services.autonomous_budget_service.write_audit_event"):
        updated = update_operator_run_budgets(
            client,
            org_id="org-1",
            operator_id="op-1",
            max_actions_per_day=5,
            max_tokens_per_day=1000,
            max_spend_usd_per_day=2,
            actor_id="user-1",
        )
    assert updated["auto_run_max_actions_per_day"] == 5

class ConcurrentUsageStore(MemoryStore):
    """Model the real composite unique key and atomic filtered UPDATE."""
    def __init__(self, *, cap=1):
        super().__init__()
        self.lock = Lock()
        self.barrier = Barrier(2)
        self.reads = 0
        self.tables["operators"] = [{"id": "op", "org_id": "org", "status": "active",
            "execution_mode": "auto_trusted_scopes", "auto_run_max_actions_per_day": cap}]
        self.tables["organizations"] = [{"id": "org", "settings": {}}]

    def table(self, name):
        query = super().table(name)
        original = query.execute
        def execute():
            wait = False
            with self.lock:
                if name == "operator_autonomous_usage_daily":
                    if query.op == "insert":
                        keys = ("org_id", "operator_id", "usage_date")
                        if any(all(row[k] == query.payload[k] for k in keys) for row in self.rows(name)):
                            raise MemoryStoreError("23505", "duplicate daily row")
                    if query.op == "select" and self.reads < 2:
                        self.reads += 1
                        wait = True
                result = original()
            if wait:
                self.barrier.wait(timeout=5)
            return result
        query.execute = execute
        return query


@pytest.mark.parametrize("seeded", [False, True])
def test_two_workers_contend_for_last_action_without_overspending(seeded):
    from app.services.autonomous_budget_service import reserve_autonomous_usage, _utc_today
    store = ConcurrentUsageStore(cap=1)
    if seeded:
        store.tables["operator_autonomous_usage_daily"] = [{"id": "daily", "org_id": "org",
            "operator_id": "op", "usage_date": _utc_today().isoformat(), "action_count": 0,
            "token_count": 0, "spend_usd": 0.0}]
    def run():
        try:
            reserve_autonomous_usage(store, "org", "op", actions=1)
            return "admitted"
        except AutonomousBudgetExceededError:
            return "blocked"
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: run(), range(2))) == ["admitted", "blocked"]
    assert store.rows("operator_autonomous_usage_daily")[0]["action_count"] == 1


def test_parallel_usage_updates_do_not_erase_any_dimension():
    store = ConcurrentUsageStore()
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _: record_autonomous_usage(store, "org", "op", actions=1, tokens=7, spend_usd=.01), range(2)))
    row, = store.rows("operator_autonomous_usage_daily")
    assert (row["action_count"], row["token_count"], row["spend_usd"]) == (2, 14, .02)


@pytest.mark.parametrize("cap", [float("nan"), float("inf"), -1, "bad", True, 2.5])
def test_invalid_configured_cap_fails_closed(cap):
    from app.services.autonomous_budget_service import AutonomousBudgetUnavailableError
    store = MemoryStore()
    store.tables["organizations"] = [{"id": "org", "settings": {}}]
    with pytest.raises(AutonomousBudgetUnavailableError):
        get_effective_budgets(store, "org", {"id": "op", "auto_run_max_actions_per_day": cap})
