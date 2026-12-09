from dataclasses import replace
from datetime import timedelta

import pytest

from tests.master_qa.nexus_sales_benchmark import Usage
from tests.master_qa.nexus_sales_billing_evidence import (
    ApprovedFeed, AttemptRef, EvidenceRow, ProviderNamespace, Source, qualify_settlement,
)
from tests.master_qa.nexus_sales_reconciliation import MeterEntry
from tests.master_qa.test_nexus_sales_benchmark import CUTOFF
from tests.master_qa.test_nexus_sales_reconciliation import ENTRIES, KEYS, TRACES, _assemble

NS = ProviderNamespace("fixture-provider", "fixture-account")
KEY = ENTRIES[0].invocation
ATTEMPT = AttemptRef(KEY, ENTRIES[0].attempt_id, NS, "native-request-a", CUTOFF, "completed")
AT = CUTOFF + timedelta(hours=1)
FEED = ApprovedFeed(KEY.scope, NS, "fixture-independent-feed")
ROW = EvidenceRow(ATTEMPT, ENTRIES[0].receipt_id, Source.PROVIDER_FINAL, FEED.feed_key, 20, 2, AT)


def _qualify(rows=(ROW,), attempts=(ATTEMPT,), *, as_of=AT, feeds=frozenset({FEED})):
    return qualify_settlement(attempts, rows, approved_feeds=feeds, as_of=as_of)


@pytest.mark.parametrize("state", ["completed", "rejected", "timeout", "cancelled"])
def test_transport_state_and_internal_records_do_not_establish_cost(state):
    observed = replace(ATTEMPT, transport_state=state)
    rows = (replace(ROW, attempt=observed, source=Source.CORE_MODEL_ESTIMATE),
            replace(ROW, attempt=observed, source=Source.GUARDRAIL_EVENT, tokens=0, cost_micros=0))
    result = _qualify(rows, (observed,))
    assert result.meter_entries == () and result.unresolved_attempt_ids == (observed.attempt_id,)


@pytest.mark.parametrize(("state", "tokens", "cost", "confirmed_zero"), [
    ("completed", 20, 0, False),
    ("rejected", 0, 0, True),
    ("timeout", 10, 3, False),
    ("cancelled", 6, 2, False),
])
def test_exact_independent_evidence_can_settle_regardless_of_transport_state(state, tokens, cost, confirmed_zero):
    observed = replace(ATTEMPT, transport_state=state)
    result = _qualify((replace(ROW, attempt=observed, tokens=tokens, cost_micros=cost,
                               explicitly_no_usage_or_charge=confirmed_zero),), (observed,))
    assert result.unresolved_attempt_ids == ()
    assert result.meter_entries == (MeterEntry(observed.invocation, observed.attempt_id, ROW.evidence_id, tokens, cost),)


def test_missing_native_id_and_later_provider_bill_do_not_create_meter_rows():
    missing = replace(ATTEMPT, native_request_id=None)
    absent = _qualify((replace(ROW, attempt=missing),), (missing,))
    late = _qualify((replace(ROW, recorded_at=AT + timedelta(microseconds=1)),))
    assert absent == late and late.unresolved_attempt_ids == (ATTEMPT.attempt_id,)


@pytest.mark.parametrize("row", [
    replace(ROW, attempt=replace(ATTEMPT, invocation=replace(KEY, run_id="different-run"))),
    replace(ROW, attempt=replace(ATTEMPT, invocation=replace(KEY, arm="current-nexus"))),
    replace(ROW, attempt=replace(ATTEMPT, invocation=replace(KEY, scope=replace(KEY.scope, environment_id="other")))),
    replace(ROW, attempt=replace(ATTEMPT, native_request_id="other-request")),
    replace(ROW, feed_key="unknown-feed"),
    replace(ROW, recorded_at=CUTOFF - timedelta(seconds=1)),
    replace(ROW, tokens=0, cost_micros=0),
    replace(ROW, explicitly_no_usage_or_charge=True),
])
def test_mismatched_identity_provenance_or_confirmation_is_rejected(row):
    with pytest.raises(ValueError):
        _qualify((row,))


def test_conflicting_settlements_and_native_request_reuse_rejected():
    with pytest.raises(ValueError, match="conflicting"):
        _qualify((ROW, replace(ROW, evidence_id="another-settlement")))
    duplicate = replace(ATTEMPT, attempt_id="reuse", invocation=KEYS[-1])
    with pytest.raises(ValueError, match="replayed"):
        _qualify((ROW,), (ATTEMPT, duplicate))


def test_only_confirmed_rows_enter_whole_arm_reconciliation():
    confirmed = _qualify().meter_entries
    run, reveal = _assemble(meter_entries=(*confirmed, *ENTRIES[1:]))
    assert any(reveal[arm] == KEY.arm and rows[0].usage == Usage(2, 40, 4)
               for arm, rows in run.predictions)
    diagnostic = _qualify((replace(ROW, source=Source.CORE_MODEL_ESTIMATE),))
    with pytest.raises(ValueError, match="no meter receipt"):
        _assemble(traces=TRACES, meter_entries=(*diagnostic.meter_entries, *ENTRIES[1:]))
