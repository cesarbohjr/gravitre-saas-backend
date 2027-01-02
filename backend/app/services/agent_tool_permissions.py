"""Agent-scoped tool permissions (STA-11)."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from app.services.tool_types import ToolContext, ToolPermissionDeniedError


def is_persisted_agent_id(agent_id: str | None) -> bool:
    """Permission rows key on UUID agent ids; synthetic chat agents use non-UUID ids."""
    value = str(agent_id or "").strip()
    if not value or value.startswith("synthetic-"):
        return False
    try:
        uuid.UUID(value)
    except (TypeError, ValueError, AttributeError):
        return False
    return True


# Backward-compatible private alias
_is_persisted_agent_id = is_persisted_agent_id

# Canonical tool action → required scopes (any one match grants access).
_BUILTIN_ACTION_SCOPES: dict[str, list[str]] = {
    "slack.post_message": ["slack:messages:write", "slack:*"],
    "email.send": ["email:send", "email:*"],
    "webhook.post": ["webhook:post", "webhook:*"],
    "fred.series.get": ["fred:series:read", "fred:*"],
    "nvd.cve.get": ["nvd:cve:read", "nvd:*"],
    "cisa_kev.feed.get": ["cisa_kev:feed:read", "cisa_kev:*"],
    "sec_edgar.filings.search": ["sec_edgar:filings:read", "sec_edgar:*"],
    "hubspot.contacts.get": ["hubspot:contacts:read", "hubspot:*"],
    "hubspot.contacts.update": ["hubspot:contacts:write", "hubspot:*"],
    "hubspot.notes.create": ["hubspot:notes:write", "hubspot:*"],
    "hubspot.tasks.prepare": ["hubspot:companies:read", "hubspot:*"],
    "hubspot.tasks.create": ["hubspot:tasks:write", "hubspot:*"],
    "hubspot.tasks.get": ["hubspot:tasks:read", "hubspot:*"],
    "hubspot.deals.update_stage": ["hubspot:deals:write", "hubspot:*"],
    "hubspot.sequences.enroll": ["hubspot:sequences:enroll", "hubspot:contacts:write", "hubspot:*"],
    "hubspot.contacts.create": ["hubspot:contacts:write", "hubspot:*"],
    "hubspot.contacts.search": ["hubspot:contacts:read", "hubspot:*"],
    "hubspot.deals.get": ["hubspot:deals:read", "hubspot:*"],
    "hubspot.deals.create": ["hubspot:deals:write", "hubspot:*"],
    "hubspot.deals.update": ["hubspot:deals:write", "hubspot:*"],
    "hubspot.pipelines.list": ["hubspot:pipelines:read", "hubspot:deals:read", "hubspot:*"],
    "hubspot.lists.add_contact": ["hubspot:lists:write", "hubspot:contacts:write", "hubspot:*"],
    "hubspot.lists.create": ["hubspot:lists:write", "hubspot:*"],
    "hubspot.lists.get": ["hubspot:lists:read", "hubspot:lists:write", "hubspot:*"],
    "salesforce.leads.get": ["salesforce:leads:read", "salesforce:*"],
    "salesforce.leads.update": ["salesforce:leads:write", "salesforce:*"],
    "salesforce.accounts.get": ["salesforce:accounts:read", "salesforce:*"],
    "salesforce.opportunities.create": ["salesforce:opportunities:write", "salesforce:*"],
    "salesforce.opportunities.update_stage": ["salesforce:opportunities:write", "salesforce:*"],
    "salesforce.tasks.create": ["salesforce:tasks:write", "salesforce:*"],
    "salesforce.leads.create": ["salesforce:leads:write", "salesforce:*"],
    "salesforce.leads.search": ["salesforce:leads:read", "salesforce:*"],
    "salesforce.contacts.search": ["salesforce:contacts:read", "salesforce:*"],
    "salesforce.query": ["salesforce:query:read", "salesforce:leads:read", "salesforce:*"],
    "salesforce.opportunities.get": ["salesforce:opportunities:read", "salesforce:*"],
    "salesforce.opportunities.update": ["salesforce:opportunities:write", "salesforce:*"],
    "salesforce.accounts.create": ["salesforce:accounts:write", "salesforce:*"],
    "salesforce.accounts.update": ["salesforce:accounts:write", "salesforce:*"],
    "quickbooks.invoices.list": ["quickbooks:invoices:read", "quickbooks:*"],
    "quickbooks.invoices.get": ["quickbooks:invoices:read", "quickbooks:*"],
    "quickbooks.payments.list": ["quickbooks:payments:read", "quickbooks:*"],
    "quickbooks.vendors.get": ["quickbooks:vendors:read", "quickbooks:*"],
    "quickbooks.customers.list": ["quickbooks:customers:read", "quickbooks:*"],
    "quickbooks.customers.get": ["quickbooks:customers:read", "quickbooks:*"],
    "quickbooks.customers.search": ["quickbooks:customers:read", "quickbooks:*"],
    "quickbooks.vendors.list": ["quickbooks:vendors:read", "quickbooks:*"],
    "quickbooks.accounts.list": ["quickbooks:accounts:read", "quickbooks:*"],
    "quickbooks.bills.list": ["quickbooks:bills:read", "quickbooks:*"],
    "quickbooks.bills.get": ["quickbooks:bills:read", "quickbooks:*"],
    "quickbooks.companyinfo.get": ["quickbooks:company:read", "quickbooks:*"],
    "netsuite.customers.get": ["netsuite:customers:read", "netsuite:*"],
    "netsuite.invoices.list": ["netsuite:invoices:read", "netsuite:*"],
    "netsuite.invoices.get": ["netsuite:invoices:read", "netsuite:*"],
    "netsuite.salesorders.get": ["netsuite:salesorders:read", "netsuite:*"],
    "netsuite.items.get": ["netsuite:items:read", "netsuite:*"],
    "netsuite.journalentries.create": ["netsuite:write", "netsuite:*"],
    "netsuite.customers.update": ["netsuite:write", "netsuite:*"],
    "workday.workers.get": ["workday:workers:read", "workday:*"],
    "workday.orgunits.list": ["workday:orgunits:read", "workday:*"],
    "workday.timeoff.balance.get": ["workday:timeoff:read", "workday:*"],
    "workday.positions.list": ["workday:positions:read", "workday:*"],
    "stripe.invoices.list": ["stripe:invoices:read", "stripe:*"],
    "stripe.subscriptions.get": ["stripe:subscriptions:read", "stripe:*"],
    "odoo.sales.orders.sent_in_time": ["odoo:sales:read", "odoo:*"],
    "odoo.deliveries.check_plan": ["odoo:deliveries:read", "odoo:*"],
    "odoo.deliveries.get": ["odoo:deliveries:read", "odoo:*"],
    "odoo.deliveries.plan_earlier": ["odoo:deliveries:write", "odoo:*"],
    "stripe.subscriptions.renewal": ["stripe:subscriptions:read", "stripe:*"],
    "stripe.subscriptions.list": ["stripe:subscriptions:read", "stripe:*"],
    "pagerduty.incidents.acknowledge": ["pagerduty:incidents:write", "pagerduty:*"],
    "pagerduty.incidents.add_note": ["pagerduty:incidents:write", "pagerduty:*"],
    "pagerduty.incidents.escalate": ["pagerduty:incidents:write", "pagerduty:*"],
    "pagerduty.incidents.get": ["pagerduty:incidents:read", "pagerduty:*"],
    "pagerduty.incidents.list": ["pagerduty:incidents:read", "pagerduty:*"],
    "pagerduty.incidents.notes.list": ["pagerduty:incidents:read", "pagerduty:*"],
    "pagerduty.incidents.resolve": ["pagerduty:incidents:write", "pagerduty:*"],
    "pagerduty.incidents.reassign": ["pagerduty:incidents:write", "pagerduty:*"],
    "pagerduty.services.list": ["pagerduty:services:read", "pagerduty:*"],
    "pagerduty.oncalls.list": ["pagerduty:oncalls:read", "pagerduty:*"],
    "jira.issues.create": ["jira:issues:write", "jira:*"],
    "jira.issues.get": ["jira:issues:read", "jira:*"],
    "jira.issues.search": ["jira:issues:read", "jira:*"],
    "jira.issues.update": ["jira:issues:write", "jira:*"],
    "jira.issues.assign": ["jira:issues:write", "jira:*"],
    "jira.issues.transition": ["jira:issues:write", "jira:*"],
    "jira.issues.transitions.list": ["jira:issues:read", "jira:*"],
    "jira.issues.comment": ["jira:issues:write", "jira:*"],
    "jira.projects.list": ["jira:projects:read", "jira:*"],
    "jira.users.search": ["jira:users:read", "jira:*"],
    "zendesk.tickets.get": ["zendesk:tickets:read", "zendesk:*"],
    "zendesk.tickets.create": ["zendesk:tickets:write", "zendesk:*"],
    "connectwise.companies.list": ["connectwise:company:read", "connectwise:*"],
    "connectwise.tickets.create": ["connectwise:service:tickets:write", "connectwise:*"],
    "hubspot.campaigns.list": ["hubspot:marketing-email:read", "hubspot:*"],
    "hubspot.campaigns.update": ["hubspot:marketing-email:write", "hubspot:*"],
    "zendesk.tickets.update": ["zendesk:tickets:write", "zendesk:*"],
    "zendesk.tickets.add_tags": ["zendesk:tickets:write", "zendesk:*"],
    "zendesk.tickets.list": ["zendesk:tickets:read", "zendesk:*"],
    "zendesk.tickets.close": ["zendesk:tickets:write", "zendesk:*"],
    "github.pulls.list": ["github:pulls:read", "github:*"],
    "github.issues.get": ["github:issues:read", "github:*"],
    "github.repos.get": ["github:repos:read", "github:*"],
    "github.issues.create": ["github:issues:write", "github:*"],
    "github.issues.comment": ["github:issues:write", "github:*"],
    "github.pulls.request_reviewer": ["github:pulls:write", "github:*"],
    "github.actions.dispatch": ["github:actions:write", "github:*"],
    "github.pulls.merge": ["github:pulls:write", "github:*"],
    "github.releases.create": ["github:releases:write", "github:*"],
    "github.issues.list": ["github:issues:read", "github:*"],
    "github.pulls.get": ["github:pulls:read", "github:*"],
    "github.pulls.close": ["github:pulls:write", "github:*"],
    "calendar.freebusy": ["calendar:read", "calendar:*"],
    "calendar.events.create": ["calendar:write", "calendar:*"],
    "analytics.properties.list": ["analytics:read", "google_analytics:*", "analytics:*"],
    "analytics.reports.run": ["analytics:read", "google_analytics:*", "analytics:*"],
    "searchconsole.sites.list": ["searchconsole:read", "google_search_console:*", "searchconsole:*"],
    "searchconsole.searchAnalytics.query": ["searchconsole:read", "google_search_console:*", "searchconsole:*"],
    "googleads.campaigns.list": ["googleads:read", "google_ads:*", "googleads:*"],
    "googleads.campaigns.get": ["googleads:read", "google_ads:*", "googleads:*"],
    "googleads.ad_groups.list": ["googleads:read", "google_ads:*", "googleads:*"],
    "googleads.reports.performance": ["googleads:read", "google_ads:*", "googleads:*"],
    "googleads.keywords.list": ["googleads:read", "google_ads:*", "googleads:*"],
    "googleads.campaigns.update_budget": ["googleads:write", "google_ads:*", "googleads:*"],
    "googleads.campaigns.get_budget_split": ["googleads:read", "google_ads:*", "googleads:*"],
    "googleads.campaigns.update_budget_split": ["googleads:write", "google_ads:*", "googleads:*"],
    "googleads.campaigns.pause": ["googleads:write", "google_ads:*", "googleads:*"],
    "googleads.campaigns.resume": ["googleads:write", "google_ads:*", "googleads:*"],
    "googleads.accounts.list": ["googleads:read", "google_ads:*", "googleads:*"],
    "googleads.structure.create": ["googleads:write", "google_ads:*", "googleads:*"],
    "gmail.messages.list": ["gmail:read", "gmail:*"],
    "gmail.messages.get": ["gmail:read", "gmail:*"],
    "gmail.messages.send": ["gmail:send", "gmail:write", "gmail:*"],
    "drive.files.list": ["drive:read", "google_drive:*", "drive:*"],
    "drive.files.get": ["drive:read", "google_drive:*", "drive:*"],
    "sheets.spreadsheets.get": ["sheets:read", "google_sheets:*", "sheets:*"],
    "sheets.values.get": ["sheets:read", "google_sheets:*", "sheets:*"],
    "docs.documents.get": ["docs:read", "google_docs:*", "docs:*"],
    "linkedin.prospect.enrich": ["linkedin:prospects:read", "linkedin:*"],
    "marketo.leads.get": ["marketo:leads:read", "marketo:*"],
    "marketo.leads.update": ["marketo:leads:write", "marketo:*"],
    "marketo.campaigns.list": ["marketo:campaigns:read", "marketo:*"],
    "marketo.programs.status": ["marketo:programs:read", "marketo:*"],
    "marketo.lists.add_to_static_list": ["marketo:lists:write", "marketo:*"],
    "marketo.lists.get_leads": ["marketo:lists:read", "marketo:lists:write", "marketo:*"],
    "segment.identify": ["segment:identify", "segment:write", "segment:*"],
    "segment.track": ["segment:track", "segment:write", "segment:*"],
    "segment.group": ["segment:group", "segment:write", "segment:*"],
    "fhir.patients.get": ["fhir:patients:read", "fhir:*"],
    "fhir.patients.search": ["fhir:patients:read", "fhir:*"],
    "fhir.appointments.search": ["fhir:appointments:read", "fhir:*"],
    "fhir.prior_auth.checklist": ["fhir:prior_auth:write", "fhir:*"],
    "clio.contacts.search": ["clio:contacts:read", "clio:*"],
    "clio.contacts.get": ["clio:contacts:read", "clio:*"],
    "clio.matters.search": ["clio:matters:read", "clio:*"],
    "clio.conflict.checklist": ["clio:conflicts:write", "clio:*"],
    "clio.intake.tasks": ["clio:tasks:write", "clio:*"],
    "pipedrive.persons.search": ["pipedrive:persons:read", "pipedrive:*"],
    "pipedrive.persons.get": ["pipedrive:persons:read", "pipedrive:*"],
    "pipedrive.deals.list": ["pipedrive:deals:read", "pipedrive:*"],
    "pipedrive.deals.get": ["pipedrive:deals:read", "pipedrive:*"],
    "pipedrive.deals.update_stage": ["pipedrive:deals:write", "pipedrive:*"],
    "real_estate.mls.note": ["real_estate:mls:write", "real_estate:*"],
    "real_estate.handoff.brief": ["real_estate:handoff:write", "real_estate:*"],
}

# Catalog-declared scopes for planned v1/v2/v3 connector tools (merged at import).
def _merge_catalog_scopes() -> dict[str, list[str]]:
    from app.connectors.action_catalog import catalog_scopes_by_tool

    merged = dict(_BUILTIN_ACTION_SCOPES)
    for tool, scopes in catalog_scopes_by_tool().items():
        merged.setdefault(tool, scopes)
    return merged


ACTION_REQUIRED_SCOPES: dict[str, list[str]] = _merge_catalog_scopes()

WILDCARD_SCOPE = "*"


def required_scopes_for_action(action: str) -> list[str]:
    from app.connectors.sdk.registry import get_public_partner_action
    spec = get_public_partner_action(action)
    if spec is not None:
        return list(spec.scopes)
    if action in ACTION_REQUIRED_SCOPES:
        return list(ACTION_REQUIRED_SCOPES[action])
    prefix = action.split(".", 1)[0]
    return [f"{prefix}:*", action]


def _scope_satisfied(granted: list[str], required: list[str]) -> bool:
    granted_set = {s.strip() for s in granted if s and s.strip()}
    if WILDCARD_SCOPE in granted_set:
        return True
    for req in required:
        if req in granted_set:
            return True
        if ":" in req:
            family = req.split(":", 1)[0] + ":*"
            if family in granted_set:
                return True
    return False


def _is_expired(row: dict[str, Any]) -> bool:
    expires = row.get("expires_at")
    if not expires:
        return False
    if isinstance(expires, str):
        expires_at = datetime.fromisoformat(expires.replace("Z", "+00:00"))
    else:
        expires_at = expires
    return expires_at <= datetime.now(timezone.utc)


def list_agent_tool_permissions(client: Any, org_id: str, agent_id: str) -> list[dict[str, Any]]:
    r = (
        client.table("agent_tool_permissions")
        .select(
            "id, org_id, agent_id, connector_id, connector_type, scopes, "
            "granted_by, granted_at, expires_at, created_at, updated_at"
        )
        .eq("org_id", org_id)
        .eq("agent_id", agent_id)
        .execute()
    )
    return list(r.data or [])


def upsert_agent_tool_permission(
    client: Any,
    org_id: str,
    agent_id: str,
    *,
    connector_id: str | None,
    connector_type: str | None,
    scopes: list[str],
    granted_by: str | None = None,
    expires_at: str | None = None,
) -> dict[str, Any]:
    if not connector_id and not connector_type:
        raise ValueError("connector_id or connector_type is required")
    row = {
        "org_id": org_id,
        "agent_id": agent_id,
        "connector_id": connector_id,
        "connector_type": connector_type,
        "scopes": scopes,
        "granted_by": granted_by,
        "expires_at": expires_at,
    }
    q = (
        client.table("agent_tool_permissions")
        .select("id")
        .eq("org_id", org_id)
        .eq("agent_id", agent_id)
    )
    if connector_id:
        q = q.eq("connector_id", connector_id)
    else:
        q = q.is_("connector_id", "null").eq("connector_type", connector_type)
    existing = q.limit(1).execute()
    if existing.data:
        rid = existing.data[0]["id"]
        r = client.table("agent_tool_permissions").update(row).eq("id", rid).execute()
    else:
        r = client.table("agent_tool_permissions").insert(row).execute()
    data = r.data or []
    return data[0] if data else row


def delete_agent_tool_permission(client: Any, org_id: str, permission_id: str) -> None:
    client.table("agent_tool_permissions").delete().eq("org_id", org_id).eq("id", permission_id).execute()


def assert_agent_tool_permission(
    ctx: ToolContext,
    action: str,
    connector_id: str | None,
    connector_type: str | None,
) -> None:
    """Enforce agent-scoped permissions. Workflows without agent_id skip this check."""
    if not ctx.agent_id:
        return
    # Universal chat uses in-memory synthetic agents (id like "synthetic-default").
    # agent_tool_permissions.agent_id is UUID — querying a non-UUID crashes before
    # invoke_tool audits or reaches the vendor API (live apollo.lists.create regression).
    if not is_persisted_agent_id(ctx.agent_id):
        return

    required = required_scopes_for_action(action)
    ctype = connector_type or (action.split(".", 1)[0] if "." in action else action)
    _rows_allow(list_agent_tool_permissions(ctx.client, ctx.org_id, ctx.agent_id), ctx, action, required, ctype, connector_id)
    from app.services.agent_as_started import permissions_at_start

    then = permissions_at_start(ctx.org_id, ctx.agent_id)
    if then is not None:  # A run doesn't gain what was granted after it started.
        _rows_allow(then, ctx, action, required, ctype, connector_id)


def _rows_allow(
    rows: list[dict[str, Any]], ctx: ToolContext, action: str, required: Any, ctype: str, connector_id: str | None
) -> None:
    active = [r for r in rows if not _is_expired(r)]
    if not active:
        raise ToolPermissionDeniedError(f"Agent {ctx.agent_id} has no tool permissions")

    matching: list[dict[str, Any]] = []
    for row in active:
        row_connector = row.get("connector_id")
        row_type = (row.get("connector_type") or "").strip()
        if connector_id and row_connector and str(row_connector) == str(connector_id):
            matching.append(row)
        elif connector_id and row_connector:
            continue
        elif row_type and row_type == ctype:
            matching.append(row)
        elif not row_connector and not row_type:
            matching.append(row)

    if not matching:
        raise ToolPermissionDeniedError(
            f"Agent lacks permission for {action} on connector type {ctype}"
        )

    for row in matching:
        scopes = row.get("scopes") or []
        if isinstance(scopes, list) and _scope_satisfied(scopes, required):
            return

    raise ToolPermissionDeniedError(
        f"Agent lacks required scope for {action}: {', '.join(required)}"
    )


def default_demo_scopes_for_system(system: str) -> list[str]:
    """Scopes granted to demo seed agents by declared systems[]."""
    if system == "platform":
        return ["platform:health:read", "platform:*"]
    if system == "fred":
        return ["fred:series:read", "fred:*"]
    if system == "nvd":
        return ["nvd:cve:read", "nvd:*"]
    if system == "cisa_kev":
        return ["cisa_kev:feed:read", "cisa_kev:*"]
    if system == "sec_edgar":
        return ["sec_edgar:filings:read", "sec_edgar:*"]
    if system == "hubspot":
        return [
            "hubspot:contacts:read",
            "hubspot:contacts:write",
            "hubspot:deals:write",
            "hubspot:deals:read",
            "hubspot:pipelines:read",
            "hubspot:notes:write",
            "hubspot:sequences:enroll",
            "hubspot:lists:write",
            "hubspot:*",
        ]
    if system == "zendesk":
        return [
            "zendesk:tickets:read",
            "zendesk:tickets:write",
            "zendesk:*",
        ]
    if system == "salesforce":
        return [
            "salesforce:leads:read",
            "salesforce:leads:write",
            "salesforce:accounts:read",
            "salesforce:accounts:write",
            "salesforce:opportunities:read",
            "salesforce:opportunities:write",
            "salesforce:tasks:write",
            "salesforce:*",
        ]
    if system == "quickbooks":
        return [
            "quickbooks:invoices:read",
            "quickbooks:payments:read",
            "quickbooks:vendors:read",
            "quickbooks:customers:read",
            "quickbooks:accounts:read",
            "quickbooks:bills:read",
            "quickbooks:company:read",
            "quickbooks:*",
        ]
    if system == "netsuite":
        return [
            "netsuite:customers:read",
            "netsuite:invoices:read",
            "netsuite:salesorders:read",
            "netsuite:items:read",
            "netsuite:write",
            "netsuite:*",
        ]
    if system == "stripe":
        return [
            "stripe:invoices:read",
            "stripe:subscriptions:read",
            "stripe:*",
        ]
    if system == "jira":
        return [
            "jira:issues:read",
            "jira:issues:write",
            "jira:projects:read",
            "jira:users:read",
            "jira:*",
        ]
    if system == "pagerduty":
        return [
            "pagerduty:incidents:read",
            "pagerduty:incidents:write",
            "pagerduty:services:read",
            "pagerduty:oncalls:read",
            "pagerduty:*",
        ]
    if system == "slack":
        return ["slack:messages:write", "slack:*"]
    if system == "linkedin":
        return ["linkedin:prospects:read", "linkedin:*"]
    if system == "marketo":
        return [
            "marketo:leads:read",
            "marketo:leads:write",
            "marketo:campaigns:read",
            "marketo:programs:read",
            "marketo:lists:write",
            "marketo:*",
        ]
    if system == "segment":
        return ["segment:identify", "segment:track", "segment:group", "segment:write", "segment:*"]
    if system == "fhir":
        return [
            "fhir:patients:read",
            "fhir:appointments:read",
            "fhir:prior_auth:write",
            "fhir:*",
        ]
    if system == "clio":
        return [
            "clio:contacts:read",
            "clio:matters:read",
            "clio:conflicts:write",
            "clio:tasks:write",
            "clio:*",
        ]
    if system == "real_estate":
        return [
            "real_estate:mls:write",
            "real_estate:handoff:write",
            "real_estate:*",
        ]
    if system == "workday":
        return [
            "workday:workers:read",
            "workday:orgunits:read",
            "workday:timeoff:read",
            "workday:positions:read",
            "workday:*",
        ]
    from app.connectors.action_catalog import get_vendor_spec

    spec = get_vendor_spec(system)
    if spec:
        scopes: set[str] = set()
        for action in spec.all_actions():
            scopes.update(action.scopes)
        scopes.add(f"{system}:*")
        return sorted(scopes)
    return [f"{system}:*"]


# Explicit native grants are additionally enforced by the worker intake; legacy
# platform:* grants never activate these runtimes.
ACTION_REQUIRED_SCOPES.update({
    "assistant.run_openhands": ["platform:native:execute"],
    "assistant.run_browser_use": ["platform:native:execute"],
    "assistant.native_job_status": ["platform:native:read"],
    "assistant.cancel_native_job": ["platform:native:read"],
    "assistant.approve_native_action": ["platform:native:execute"],
    "assistant.export_evaluation_metrics": ["platform:telemetry:export"],
    "assistant.withdraw_evaluation_metrics": ["platform:telemetry:export"],
})
