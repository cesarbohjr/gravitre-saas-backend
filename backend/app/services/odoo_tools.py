"""Odoo agent tool executors (API key auth)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.connectors.odoo import (
    OdooAPIError,
    authenticate,
    batch_upsert_partners,
    confirm_sale_order,
    convert_lead,
    create_invoice,
    create_manufacturing_order,
    create_partner,
    create_sale_order,
    get_delivery,
    get_partner,
    list_products,
    list_promised_orders,
    list_sale_orders,
    plan_delivery,
    post_invoice,
    resolve_odoo_credentials,
    update_partner,
)
from app.connectors.rate_limit import enforce_rate_limit
from app.services.tool_types import (
    NormalizedResult,
    ToolAuthExpiredError,
    ToolContext,
    ToolRateLimitedError,
    ToolValidationError,
)

_RESERVED_BODY_KEYS = frozenset(
    {
        "connector_id",
        "connectorId",
        "partner_id",
        "partnerId",
        "order_id",
        "orderId",
        "move_id",
        "moveId",
        "invoice_id",
        "invoiceId",
        "lead_id",
        "leadId",
        "limit",
        "payload",
        "partners",
    }
)


def _handle_error(exc: OdooAPIError) -> Exception:
    if exc.status_code == 429:
        return ToolRateLimitedError(str(exc))
    if exc.status_code in {401, 403}:
        return ToolAuthExpiredError(str(exc))
    return ToolValidationError(str(exc))


def _payload_from_params(params: dict[str, Any]) -> dict[str, Any]:
    payload = params.get("payload")
    if isinstance(payload, dict):
        return payload
    return {k: v for k, v in params.items() if k not in _RESERVED_BODY_KEYS and v is not None}


def _odoo_session(ctx: ToolContext, params: dict[str, Any]) -> tuple[str, str, str, int, str]:
    if ctx.settings.disable_connectors:
        raise ToolValidationError("Connectors are disabled")
    connector_id = params.get("connector_id") or ctx.connector_id
    try:
        cid, base_url, database, username, api_key = resolve_odoo_credentials(
            ctx.client,
            ctx.org_id,
            str(connector_id) if connector_id else None,
            ctx.settings,
            environment_name=ctx.environment_name,
        )
    except OdooAPIError as exc:
        raise _handle_error(exc) from exc
    uid = authenticate(base_url, database, username, api_key)
    enforce_rate_limit(ctx.client, ctx.org_id, "odoo", "odoo", cid)
    return cid, base_url, database, uid, api_key


def _exec_odoo_partners_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    partner_id = params.get("partner_id") or params.get("partnerId")
    if partner_id is None:
        raise ToolValidationError("odoo.partners.get requires partner_id")
    cid, base_url, database, uid, api_key = _odoo_session(ctx, params)
    try:
        data = get_partner(base_url, database, uid, api_key, int(partner_id))
    except OdooAPIError as exc:
        raise _handle_error(exc) from exc
    return NormalizedResult(success=True, action="odoo.partners.get", connector_id=cid, data=data)


def _exec_odoo_sales_orders_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    limit = int(params.get("limit") or 50)
    cid, base_url, database, uid, api_key = _odoo_session(ctx, params)
    try:
        data = list_sale_orders(base_url, database, uid, api_key, limit=limit)
    except OdooAPIError as exc:
        raise _handle_error(exc) from exc
    return NormalizedResult(success=True, action="odoo.sales.orders.list", connector_id=cid, data={"orders": data})


def _odoo_time(params: dict[str, Any], key: str, action: str = "odoo.sales.orders.promised") -> str:
    try:
        when = datetime.fromisoformat(str(params.get(key) or "").replace("Z", "+00:00"))
    except ValueError as exc:
        raise ToolValidationError(f"{action} requires {key} as a date") from exc
    return (when.astimezone(timezone.utc) if when.tzinfo else when).strftime("%Y-%m-%d %H:%M:%S")


def _exec_odoo_sales_orders_promised(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    since, until = _odoo_time(params, "promised_from"), _odoo_time(params, "promised_to")
    limit, offset = max(1, min(int(params.get("limit") or 50), 100)), max(0, int(params.get("offset") or 0))
    cid, base_url, database, uid, api_key = _odoo_session(ctx, params)
    try:
        data = list_promised_orders(base_url, database, uid, api_key, promised_from=since, promised_to=until, limit=limit, offset=offset)
    except OdooAPIError as exc:
        raise _handle_error(exc) from exc
    return NormalizedResult(success=True, action="odoo.sales.orders.promised", connector_id=cid, data=data)


_PLAN_FIELDS = ("order_id", "delivery_id", "promised_at", "planned_at", "plan_for", "goods", "ordered")


def _odoo_ids(params: dict[str, Any], action: str, *names: str) -> list[int]:
    given = [str(params.get(name) or "").strip() for name in names]
    if missing := [name for name, value in zip(names, given, strict=True) if not (value.isascii() and value.isdecimal())]:
        raise ToolValidationError(f"{action} requires {', '.join(missing)} as a number")
    return [int(value) for value in given]


def _one_order(session: tuple[str, str, str, int, str], order_id: int) -> dict[str, Any] | None:
    from app.services.business_assessment_reads import _odoo

    _cid, *odoo = session
    rows = list_promised_orders(*odoo, order_id=order_id, limit=2)["orders"]
    return _odoo(rows[0]) if len(rows) == 1 and rows[0].get("id") == order_id else None


def _plan_as_told(session: tuple[str, str, str, int, str], params: dict[str, Any], action: str) -> tuple[dict[str, str], dict[str, Any] | None]:
    """What is asked, and the order while everything about it is still as it was when it was suggested: the promise, how much is ordered, the delivery, its date and its goods."""
    from app.services.business_assessment import moment
    from app.services.late_deliveries import to_bring_forward

    order_id, _ = _odoo_ids(params, action, "order_id", "delivery_id")
    told = {name: str(params.get(name) or "").strip() for name in _PLAN_FIELDS}
    promised, planned, wanted = (moment(told[name] or None) for name in ("promised_at", "planned_at", "plan_for"))
    now = datetime.now(timezone.utc)
    if promised is None or planned is None or wanted is None or not told["goods"] or not told["ordered"]:
        raise ToolValidationError(f"{action} requires promised_at, planned_at, plan_for, goods and ordered")
    if not now < wanted <= promised:
        raise ToolValidationError("The date to plan for must be ahead, and no later than the promised date")
    order = _one_order(session, order_id)
    found = to_bring_forward(order, now) if order and order["promised"] == promised else None
    return told, order if found == {"delivery": told["delivery_id"], "planned": planned.isoformat(), "goods": told["goods"], "ordered": told["ordered"]} else None


def _exec_odoo_deliveries_check_plan(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    """The change as it would be made, if nothing about the order has changed since. Nothing is changed."""
    session = _odoo_session(ctx, params)
    try:
        told, order = _plan_as_told(session, params, "odoo.deliveries.check_plan")
    except OdooAPIError as exc:
        raise _handle_error(exc) from exc
    return NormalizedResult(success=True, action="odoo.deliveries.check_plan", connector_id=session[0], data={
        **told, "connector_id": session[0], "order_name": str(order["name"]) if order else None,
        # Found only while it is as it was suggested: a run stops without it.
        "records": [{"id": told["delivery_id"]}] if order else [],
        "summary": f"{order['name']} has all its goods and can be planned for its promised date" if order else "This order has changed since it was suggested"})


def refuse_a_plan_that_changed(ctx: ToolContext, action: str, params: dict[str, Any]) -> None:
    """Asked just before the change is sent. Refused here, it's known that nothing was."""
    if action == "odoo.deliveries.plan_earlier" and not _exec_odoo_deliveries_check_plan(ctx, params).data["records"]:
        raise ToolValidationError("This order has changed since the change was approved. Nothing was changed.", code="changed_since_approval")


def _exec_odoo_deliveries_plan_earlier(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    session = _odoo_session(ctx, params)
    cid, *odoo = session
    try:
        told, order = _plan_as_told(session, params, "odoo.deliveries.plan_earlier")
        if order is None:
            raise ToolValidationError("This order has changed since the change was approved. Nothing was changed.")
        plan_delivery(*odoo, int(told["delivery_id"]), planned=_odoo_time(told, "plan_for", "odoo.deliveries.plan_earlier"))
    except OdooAPIError as exc:
        raise _handle_error(exc) from exc
    due = order["promised"]
    return NormalizedResult(success=True, action="odoo.deliveries.plan_earlier", connector_id=cid, data={
        "delivery": {"id": told["delivery_id"]}, "delivery_id": told["delivery_id"], "order_id": told["order_id"],
        # Each promise is one of its own: the same order promised again later isn't this one counted twice.
        "measured_by": {"order": f"{told['order_id']}:{due:%Y-%m-%d}", "order_id": told["order_id"], "due_at": due.isoformat(), "ordered": told["ordered"]}})


def _exec_odoo_deliveries_get(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    (delivery_id,) = _odoo_ids(params, "odoo.deliveries.get", "delivery_id")
    cid, *odoo = _odoo_session(ctx, params)
    try:
        data = get_delivery(*odoo, delivery_id)
    except OdooAPIError as exc:
        raise _handle_error(exc) from exc
    return NormalizedResult(success=True, action="odoo.deliveries.get", connector_id=cid, data={"delivery": data})


def _exec_odoo_sales_orders_sent_in_time(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    """Whether all of one order left by the date first promised, by the same rule as the business briefing. It doesn't say when it arrived."""
    from app.services.business_assessment import moment, number
    from app.services.late_deliveries import sent_in_time

    (order_id,), due = _odoo_ids(params, "odoo.sales.orders.sent_in_time", "order_id"), moment(params.get("due_at"))
    if due is None:
        raise ToolValidationError("odoo.sales.orders.sent_in_time requires due_at")
    ordered = number(params.get("ordered"))
    if ordered is None and str(params.get("ordered") or "").strip():
        raise ToolValidationError("odoo.sales.orders.sent_in_time requires ordered as a number")
    session = _odoo_session(ctx, params)
    try:
        state = sent_in_time(_one_order(session, order_id), due, datetime.now(timezone.utc), moment(params.get("changed_at")), ordered)
    except OdooAPIError as exc:
        raise _handle_error(exc) from exc
    told = {"in_time": "It left in time", "late": "It left late, or hasn't all left", "pending": "Its date hasn't passed yet", "part": "Only part of it was sent", "cancelled": "It was cancelled"}
    return NormalizedResult(success=True, action="odoo.sales.orders.sent_in_time", connector_id=session[0], data={
        "order": {"order_id": str(order_id), "due_at": due.isoformat(), "state": state}, "summary": told.get(state, "It can't be told whether it left in time")})


def _exec_odoo_inventory_products_list(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    limit = int(params.get("limit") or 50)
    cid, base_url, database, uid, api_key = _odoo_session(ctx, params)
    try:
        data = list_products(base_url, database, uid, api_key, limit=limit)
    except OdooAPIError as exc:
        raise _handle_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="odoo.inventory.products.list",
        connector_id=cid,
        data={"products": data},
    )


def _exec_odoo_partners_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    payload = _payload_from_params(params)
    if not payload.get("name"):
        raise ToolValidationError("odoo.partners.create requires name in payload")
    cid, base_url, database, uid, api_key = _odoo_session(ctx, params)
    try:
        data = create_partner(base_url, database, uid, api_key, payload)
    except OdooAPIError as exc:
        raise _handle_error(exc) from exc
    return NormalizedResult(success=True, action="odoo.partners.create", connector_id=cid, data=data)


def _exec_odoo_sales_orders_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    payload = _payload_from_params(params)
    if not payload.get("partner_id"):
        raise ToolValidationError("odoo.sales.orders.create requires partner_id in payload")
    cid, base_url, database, uid, api_key = _odoo_session(ctx, params)
    try:
        data = create_sale_order(base_url, database, uid, api_key, payload)
    except OdooAPIError as exc:
        raise _handle_error(exc) from exc
    return NormalizedResult(success=True, action="odoo.sales.orders.create", connector_id=cid, data=data)


def _exec_odoo_invoices_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    payload = _payload_from_params(params)
    if not payload.get("partner_id"):
        raise ToolValidationError("odoo.invoices.create requires partner_id in payload")
    cid, base_url, database, uid, api_key = _odoo_session(ctx, params)
    try:
        data = create_invoice(base_url, database, uid, api_key, payload)
    except OdooAPIError as exc:
        raise _handle_error(exc) from exc
    return NormalizedResult(success=True, action="odoo.invoices.create", connector_id=cid, data=data)


def _exec_odoo_manufacturing_orders_create(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    payload = _payload_from_params(params)
    if not payload.get("product_id"):
        raise ToolValidationError("odoo.manufacturing.orders.create requires product_id in payload")
    cid, base_url, database, uid, api_key = _odoo_session(ctx, params)
    try:
        data = create_manufacturing_order(base_url, database, uid, api_key, payload)
    except OdooAPIError as exc:
        raise _handle_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="odoo.manufacturing.orders.create",
        connector_id=cid,
        data=data,
    )


def _exec_odoo_crm_leads_convert(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    lead_id = params.get("lead_id") or params.get("leadId")
    if lead_id is None:
        raise ToolValidationError("odoo.crm.leads.convert requires lead_id")
    partner_id = params.get("partner_id") or params.get("partnerId")
    cid, base_url, database, uid, api_key = _odoo_session(ctx, params)
    try:
        data = convert_lead(
            base_url,
            database,
            uid,
            api_key,
            int(lead_id),
            partner_id=int(partner_id) if partner_id is not None else None,
        )
    except OdooAPIError as exc:
        raise _handle_error(exc) from exc
    return NormalizedResult(success=True, action="odoo.crm.leads.convert", connector_id=cid, data=data)


def _exec_odoo_batch_partners(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    partners = params.get("partners")
    if partners is None and isinstance(params.get("payload"), dict):
        partners = params["payload"].get("partners")
    if not isinstance(partners, list) or not partners:
        raise ToolValidationError("odoo.batch.partners requires partners array")
    cid, base_url, database, uid, api_key = _odoo_session(ctx, params)
    try:
        data = batch_upsert_partners(base_url, database, uid, api_key, partners)
    except OdooAPIError as exc:
        raise _handle_error(exc) from exc
    return NormalizedResult(
        success=True,
        action="odoo.batch.partners",
        connector_id=cid,
        data={"partners": data, "count": len(data)},
    )


def _exec_odoo_partners_update(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    partner_id = params.get("partner_id") or params.get("partnerId")
    payload = _payload_from_params(params)
    if partner_id is None:
        raise ToolValidationError("odoo.partners.update requires partner_id")
    if not payload:
        raise ToolValidationError("odoo.partners.update requires update payload")
    cid, base_url, database, uid, api_key = _odoo_session(ctx, params)
    try:
        data = update_partner(base_url, database, uid, api_key, int(partner_id), payload)
    except OdooAPIError as exc:
        raise _handle_error(exc) from exc
    return NormalizedResult(success=True, action="odoo.partners.update", connector_id=cid, data=data)


def _exec_odoo_sales_orders_confirm(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    order_id = params.get("order_id") or params.get("orderId")
    if order_id is None:
        raise ToolValidationError("odoo.sales.orders.confirm requires order_id")
    cid, base_url, database, uid, api_key = _odoo_session(ctx, params)
    try:
        data = confirm_sale_order(base_url, database, uid, api_key, int(order_id))
    except OdooAPIError as exc:
        raise _handle_error(exc) from exc
    return NormalizedResult(success=True, action="odoo.sales.orders.confirm", connector_id=cid, data=data)


def _exec_odoo_invoices_post(ctx: ToolContext, params: dict[str, Any]) -> NormalizedResult:
    move_id = params.get("move_id") or params.get("moveId") or params.get("invoice_id") or params.get("invoiceId")
    if move_id is None:
        raise ToolValidationError("odoo.invoices.post requires move_id or invoice_id")
    cid, base_url, database, uid, api_key = _odoo_session(ctx, params)
    try:
        data = post_invoice(base_url, database, uid, api_key, int(move_id))
    except OdooAPIError as exc:
        raise _handle_error(exc) from exc
    return NormalizedResult(success=True, action="odoo.invoices.post", connector_id=cid, data=data)


ODOO_TOOL_EXECUTORS = {
    "odoo.partners.get": _exec_odoo_partners_get,
    "odoo.sales.orders.list": _exec_odoo_sales_orders_list,
    "odoo.sales.orders.promised": _exec_odoo_sales_orders_promised,
    "odoo.sales.orders.sent_in_time": _exec_odoo_sales_orders_sent_in_time,
    "odoo.deliveries.check_plan": _exec_odoo_deliveries_check_plan,
    "odoo.deliveries.get": _exec_odoo_deliveries_get,
    "odoo.deliveries.plan_earlier": _exec_odoo_deliveries_plan_earlier,
    "odoo.inventory.products.list": _exec_odoo_inventory_products_list,
    "odoo.partners.create": _exec_odoo_partners_create,
    "odoo.sales.orders.create": _exec_odoo_sales_orders_create,
    "odoo.invoices.create": _exec_odoo_invoices_create,
    "odoo.manufacturing.orders.create": _exec_odoo_manufacturing_orders_create,
    "odoo.crm.leads.convert": _exec_odoo_crm_leads_convert,
    "odoo.batch.partners": _exec_odoo_batch_partners,
    "odoo.partners.update": _exec_odoo_partners_update,
    "odoo.sales.orders.confirm": _exec_odoo_sales_orders_confirm,
    "odoo.invoices.post": _exec_odoo_invoices_post,
}
