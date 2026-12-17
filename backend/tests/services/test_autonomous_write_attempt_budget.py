"""No autonomous write retries behind a single durable claim."""
from types import SimpleNamespace
from app.services.tool_service import _invoke_attempt_budget


def test_autonomous_write_is_single_attempt_even_when_global_retries_enabled():
    ctx = SimpleNamespace(autonomous_write_guarded=True)
    assert _invoke_attempt_budget(ctx, "hubspot.contacts.update") == 1
    assert _invoke_attempt_budget(ctx, "gmail.messages.send") == 1


def test_non_autonomous_calls_retain_existing_retry_policy():
    ctx = SimpleNamespace(autonomous_write_guarded=False)
    assert _invoke_attempt_budget(ctx, "hubspot.contacts.update") > 1


def test_census_and_queue_claim_budgets_survive_shared_tool_boundary():
    """Integration: neither new guard may replace the other."""
    regular = SimpleNamespace(autonomous_write_guarded=False, write_idempotency_required=False)
    census = SimpleNamespace(**vars(regular), planning_contact_census=object())
    queue = SimpleNamespace(autonomous_write_guarded=False, write_idempotency_required=True)
    assert _invoke_attempt_budget(census, "hubspot.contacts.search") == 1
    assert _invoke_attempt_budget(queue, "gmail.messages.send") == 1
    assert _invoke_attempt_budget(regular, "hubspot.contacts.search") > 1
    assert _invoke_attempt_budget(regular, "gmail.messages.send") > 1
