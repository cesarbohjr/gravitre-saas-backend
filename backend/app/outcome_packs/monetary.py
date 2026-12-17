"""Shared monetary evidence rules. No implied currency or exchange rate."""
from __future__ import annotations

import re
from math import isfinite
from typing import Any


def currency_code(value: Any) -> str | None:
    """Normalize a source-provided three-letter currency code, never guess it."""
    if not isinstance(value, str) or re.fullmatch(r"[A-Za-z]{3}", value.strip()) is None:
        return None
    return value.strip().upper()


def finite_number(value: Any) -> bool:
    try:
        return type(value) in (int, float) and isfinite(value)
    except OverflowError:
        return False



def governed_won_revenue_valid(*, amount: Any, baseline: Any, currency: Any,
                               business_date: Any, actioned_at: Any, measured_at: Any,
                               authority_action: Any) -> bool:
    """Conservative temporal and monetary eligibility, not proof of causal lift.

    A closed deal before the action is historical revenue, never a new result.
    A zero/negative amount is not a positive financial outcome.
    """
    return bool(currency_code(currency) and governed_won_revenue_basis_valid(
        amount=amount, baseline=baseline, business_date=business_date,
        actioned_at=actioned_at, measured_at=measured_at, authority_action=authority_action,
    ))


def governed_won_revenue_basis_valid(*, amount: Any, baseline: Any, business_date: Any,
                                     actioned_at: Any, measured_at: Any,
                                     authority_action: Any) -> bool:
    """Validate independent time and amount evidence without inferring a currency."""
    return bool(governed_won_revenue_timing_valid(
        business_date=business_date, actioned_at=actioned_at, measured_at=measured_at,
        authority_action=authority_action,
    ) and finite_number(amount) and finite_number(baseline) and amount > baseline >= 0)


def governed_won_revenue_timing_valid(*, business_date: Any, actioned_at: Any,
                                      measured_at: Any, authority_action: Any) -> bool:
    """Distinguish a non-attributable historical close from invalid in-scope money."""
    from app.services.objective_target_window import source_record_day

    acted = source_record_day(actioned_at)
    measured = source_record_day(measured_at)
    day = source_record_day(business_date)
    # Day-only close evidence cannot establish whether an already-existing deal
    # was won before or after an update on the same calendar day. A verified
    # create has independently bound record identity; updates must wait for
    # a later business day or a future governed transition-history recipe.
    new_record = authority_action in ("hubspot.deals.create", "salesforce.opportunities.create")
    return bool(acted and measured and day and acted <= day <= measured
                and (day > acted or new_record))
