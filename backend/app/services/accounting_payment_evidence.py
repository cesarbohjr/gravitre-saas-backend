"""Read-only accounting evidence adapter for the shared measurement reader."""
from dataclasses import replace
from typing import Any

from app.outcome_packs.payment_reconciliation import reconcile_invoice_payments


def reconcile_scoped_invoice_read(client: Any, org_id: str, ctx: Any, initial: Any,
                                  invoice_id: str, windows: dict, invoke_read: Any) -> dict | None:
    from app.connectors.repository import get_connector
    from app.connectors.action_catalog.registry import get_action_spec

    data = initial.data if isinstance(initial.data, dict) else None
    if data is None:
        return None
    # Never trust a provider-supplied or caller-supplied reconciliation marker.
    data = {k:v for k,v in data.items() if k != "payment_reconciliation"}
    cid = ctx.connector_id
    if not cid or initial.connector_id != cid:
        return data

    def realm():
        row = get_connector(client, org_id, cid, environment_name=ctx.environment_name)
        config = row.get("config") if isinstance(row, dict) else None
        if (not isinstance(config, dict) or row.get("id") != cid or row.get("org_id") != org_id
                or row.get("environment") != ctx.environment_name or row.get("type") != "quickbooks"
                or config.get("oauth_provider") != "quickbooks"):
            return None
        account = config.get("realm_id")
        return account if isinstance(account, str) and account.isascii() and account.isdecimal() else None

    account = realm()
    if not account:
        return data
    for key in ("quickbooks.payments.list", "quickbooks.invoices.get"):
        spec = get_action_spec(key)
        if spec is None or spec.kind != "read" or spec.requires_approval or spec.destructive:
            return data
    invoice = data.get("invoice")
    if not isinstance(invoice, dict) or invoice.get("Id") != invoice_id or invoice.get("Balance") != 0:
        return data
    bound = replace(ctx, connector_id=cid)
    payments = invoke_read(bound, "quickbooks.payments.list", {"connector_id":cid, "limit":100, "start_position":1})
    if not payments.success or payments.connector_id != cid or realm() != account:
        return data
    proof = reconcile_invoice_payments(invoice, payments.data, invoice_id=invoice_id,
        action_day=windows.get("window_start_date"), through_day=windows.get("window_end_date"))
    if not proof:
        return data
    fresh = invoke_read(bound, "quickbooks.invoices.get", {"connector_id":cid, "invoice_id":invoice_id})
    if (not fresh.success or fresh.connector_id != cid or realm() != account
            or not isinstance(fresh.data,dict) or fresh.data.get("invoice") != invoice):
        return data
    return {**data, "payment_reconciliation":proof}
