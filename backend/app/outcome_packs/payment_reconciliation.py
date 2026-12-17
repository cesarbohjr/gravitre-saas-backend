"""Read-only QuickBooks invoice-to-payment allocation reconciliation.

No invoice balance, CRM booking, credit memo or unapplied payment is treated
as collected cash. This establishes accounting allocation, not bank settlement
or causal impact of a business intervention.
"""
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from app.outcome_packs.monetary import currency_code


def _money(value: Any) -> Decimal | None:
    if type(value) not in (str, int, float):
        return None
    try:
        n = Decimal(str(value))
        if not n.is_finite() or not 0 <= n <= Decimal("1000000000000000"):
            return None
        return n
    except (InvalidOperation, ValueError):
        return None


def _ref(value: Any) -> str | None:
    v = value.get("value") if isinstance(value, dict) else None
    return v if isinstance(v, str) and v and v == v.strip() else None


def _day(v: Any) -> date | None:
    if not isinstance(v, str) or len(v) != 10:
        return None
    try:
        return date.fromisoformat(v) if str(date.fromisoformat(v)) == v else None
    except ValueError:
        return None


def reconcile_invoice_payments(invoice: Any, response: Any, *, invoice_id: str,
                               action_day: str, through_day: str) -> dict | None:
    """Require exact invoice linkage, amounts, currency, customer and dates.

    Bounded to 100 listed payments and 20 explicitly linked payment ids.
    Missing linked records stay unknown; no pagination or partial totals.
    Day-only payment dates on the action day are not post-action evidence.
    Refuses credit/write-off/mixed allocations rather than estimating cash.
    """
    start, end = _day(action_day), _day(through_day)
    if not start or not end or start >= end or not isinstance(invoice, dict) or invoice.get("Id") != invoice_id:
        return None
    total, balance = _money(invoice.get("TotalAmt")), _money(invoice.get("Balance"))
    customer, currency = _ref(invoice.get("CustomerRef")), currency_code(_ref(invoice.get("CurrencyRef")))
    links = invoice.get("LinkedTxn")
    if (total is None or total <= 0 or balance != 0 or not customer or not currency
            or not isinstance(links, list) or not 1 <= len(links) <= 20):
        return None
    ids = set()
    for link in links:
        if not isinstance(link, dict) or link.get("TxnType") != "Payment":
            return None
        rid = link.get("TxnId")
        if not isinstance(rid, str) or not rid or rid in ids:
            return None
        ids.add(rid)
    query = response.get("queryResponse") if isinstance(response, dict) else None
    payments = query.get("Payment") if isinstance(query, dict) else None
    if not isinstance(payments, list) or not 1 <= len(payments) <= 100:
        return None
    observed = set()
    applied, after = Decimal(0), Decimal(0)
    for payment in payments:
        if not isinstance(payment, dict):
            return None
        rid = payment.get("Id")
        if not isinstance(rid, str) or not rid:
            return None
        if rid not in ids:
            continue
        if rid in observed:
            return None
        observed.add(rid)
        day, amount = _day(payment.get("TxnDate")), _money(payment.get("TotalAmt"))
        if (not day or day > end or amount is None or amount <= 0
                or _ref(payment.get("CustomerRef")) != customer
                or currency_code(_ref(payment.get("CurrencyRef"))) != currency
                or payment.get("Active") is False or payment.get("Void") is True):
            return None
        lines = payment.get("Line")
        if not isinstance(lines, list) or not lines:
            return None
        matched, all_lines = Decimal(0), Decimal(0)
        for line in lines:
            if not isinstance(line, dict):
                return None
            line_amount = _money(line.get("Amount"))
            refs = line.get("LinkedTxn")
            if line_amount is None or not isinstance(refs, list) or len(refs) != 1:
                return None
            ref = refs[0]
            if not isinstance(ref, dict) or ref.get("TxnType") != "Invoice" or not isinstance(ref.get("TxnId"), str):
                return None
            all_lines += line_amount
            if ref["TxnId"] == invoice_id:
                matched += line_amount
        if all_lines > amount or matched <= 0:
            return None
        applied += matched
        if start < day <= end:
            after += matched
    if observed != ids or applied != total or after <= 0:
        return None
    return {"basis": "accounting_payment_allocation", "fully_paid": True,
            "applied_amount": float(applied), "post_action_amount": float(after),
            "currency": currency, "verified_payment_count": len(observed),
            "bank_settlement_verified": False, "causal_lift_verified": False}
