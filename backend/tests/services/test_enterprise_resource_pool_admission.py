"""The common tool/model reservation path must fail closed for pooled tenants."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.outcome_packs.memory_store import MemoryStore
from app.services.autonomous_budget_service import (
    reserve_autonomous_usage, record_autonomous_usage, _utc_today,
    AutonomousBudgetExceededError, AutonomousBudgetUnavailableError,
)


def store(response):
    db = MemoryStore()
    db.tables['organizations'] = [{'id': 'org', 'settings': {'enterprise': {'autonomousResourcePool': {'maxActionsPerDay': 1}}}}]
    db.rpc = MagicMock(return_value=SimpleNamespace(execute=lambda: SimpleNamespace(data=response)))
    return db


def receipt(**kw):
    return {'status': 'reserved', 'org_id': 'org', 'operator_id': 'operator', 'usage_date': _utc_today().isoformat(), **kw}


def test_pooled_reservation_and_observed_excess_use_same_transaction():
    db = store(receipt())
    day = reserve_autonomous_usage(db, 'org', 'operator', actions=1, tokens=10, spend_usd=.00001)
    params = db.rpc.call_args.args[1]
    assert params == {'p_org':'org','p_operator':'operator','p_day':day.isoformat(), 'p_actions':1,
                      'p_tokens':10,'p_spend':.0001,'p_enforce':True}
    record_autonomous_usage(db, 'org', 'operator', tokens=1, usage_date=day)
    assert db.rpc.call_args.args[1]['p_enforce'] is False
    assert not db.rows('operator_autonomous_usage_daily')


def test_pool_denial_never_falls_back_to_operator_ledger():
    db = store({'status':'blocked','dimension':'actions','limit':1,'used':1})
    with pytest.raises(AutonomousBudgetExceededError): reserve_autonomous_usage(db, 'org', 'operator', actions=1)
    assert db.rpc.call_count == 1 and not db.rows('operator_autonomous_usage_daily')


@pytest.mark.parametrize('response', [None, {}, receipt(org_id='other'), receipt(operator_id='other'), receipt(usage_date='2020-01-01')])
def test_invalid_or_cross_scope_pool_receipt_denies_execution(response):
    db = store(response)
    with pytest.raises(AutonomousBudgetUnavailableError): reserve_autonomous_usage(db, 'org', 'operator', actions=1)
    assert db.rpc.call_count == 1 and not db.rows('operator_autonomous_usage_daily')


def test_missing_rpc_never_falls_back_to_local_reservation():
    db = store(None)
    db.rpc.side_effect = TimeoutError('unknown transaction result')
    with pytest.raises(AutonomousBudgetUnavailableError): reserve_autonomous_usage(db, 'org', 'operator', actions=1)
    assert db.rpc.call_count == 1 and not db.rows('operator_autonomous_usage_daily')
