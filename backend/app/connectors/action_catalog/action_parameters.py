"""Per-action JSON Schema parameters for LLM tool definitions (Claude/MCP-style)."""
from __future__ import annotations

from functools import lru_cache
from typing import Any

from app.connectors.action_catalog.schema_generator import infer_action_schema, normalize_schema

_CONNECTOR_ID = {
    "type": "string",
    "description": "Optional connector instance id when multiple connections exist.",
}

_COMMON_READ = {
    "query": {"type": "string", "description": "Search keywords or natural language query."},
    "limit": {"type": "integer", "description": "Maximum number of results.", "default": 25},
    "connector_id": _CONNECTOR_ID,
}

_HUBSPOT_PROPERTIES = {
    "type": "object",
    "description": "HubSpot property map (e.g. email, firstname, dealstage, amount).",
    "additionalProperties": True,
}

# Hand-tuned overrides for high-traffic actions (take precedence over inference).
ACTION_PARAMETERS: dict[str, dict[str, Any]] = {    "hubspot.contacts.get": {
        "type": "object",
        "properties": {
            "include_evidence": {"type": "boolean", "description": "Also return normalized source-of-record evidence used for outcome verification."},
            "contact_id": {"type": "string", "description": "HubSpot contact id."},
            "email": {"type": "string", "description": "Lookup by email when id is unknown."},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "hubspot.contacts.search": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Free-text search (name, email, company)."},
            "filter_groups": {
                "type": "array",
                "description": "HubSpot filterGroups payload for advanced search.",
                "items": {"type": "object"},
            },
            "limit": {"type": "integer", "default": 25},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "hubspot.contacts.list": {
        "type": "object",
        "properties": {
            "limit": {"type": "integer", "default": 10, "description": "Max contacts to return (1–100)."},
            "properties": {
                "type": "array",
                "items": {"type": "string"},
                "description": "HubSpot contact property names to include.",
            },
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "hubspot.associations.create": {
        "type": "object",
        "properties": {
            "from_type": {
                "type": "string",
                "description": "Source object type (contacts, deals, companies, tickets, notes).",
            },
            "from_id": {"type": "string", "description": "Source HubSpot object id."},
            "to_type": {
                "type": "string",
                "description": "Target object type (contacts, deals, companies, tickets, notes).",
            },
            "to_id": {"type": "string", "description": "Target HubSpot object id."},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["from_type", "from_id", "to_type", "to_id"],
    },
    "hubspot.contacts.create": {
        "type": "object",
        "properties": {
            "properties": _HUBSPOT_PROPERTIES,
            "email": {"type": "string"},
            "firstname": {"type": "string"},
            "lastname": {"type": "string"},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["properties"],
    },
    "hubspot.contacts.update": {
        "type": "object",
        "properties": {
            "contact_id": {"type": "string"},
            "properties": _HUBSPOT_PROPERTIES,
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["contact_id", "properties"],
    },
    "hubspot.campaigns.list": {
        "type": "object",
        "properties": {
            "limit": {"type": "integer"},
            "connector_id": _CONNECTOR_ID,
        },
    },
    "hubspot.campaigns.update": {
        "type": "object",
        "properties": {
            "campaign_id": {"type": "string"},
            "properties": {"type": "object"},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["campaign_id", "properties"],
    },
    "hubspot.contacts.delete": {
        "type": "object",
        "properties": {
            "contact_id": {"type": "string"},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["contact_id"],
    },
    "hubspot.deals.get": {
        "type": "object",
        "properties": {
            "include_evidence": {"type": "boolean", "description": "Also return normalized source-of-record evidence used for outcome verification."},
            "deal_id": {"type": "string"},
            "properties": {"type": "array", "items": {"type": "string"}},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["deal_id"],
    },
    "hubspot.deals.search": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Optional keywords to build a dealname CONTAINS filter."},
            "filter_groups": {"type": "array", "items": {"type": "object"}},
            "limit": {"type": "integer", "default": 25},
            "max_records": {
                "type": "integer",
                "description": (
                    "When set, follow HubSpot paging (after cursor) and return up to this many deals "
                    "with a coverage block (complete/truncated). Use for pipeline totals."
                ),
            },
            "open_only": {"type": "boolean", "description": "Restrict a bounded census to records independently confirmed open by the same connector stage catalog."},
            "properties": {"type": "array", "items": {"type": "string"}},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "hubspot.companies.update": {
        "type": "object",
        "properties": {
            "company_id": {"type": "string", "description": "HubSpot company id."},
            "properties": _HUBSPOT_PROPERTIES,
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["company_id", "properties"],
    },
    "hubspot.meetings.search": {
        "type": "object",
        "properties": {
            "contact_id": {"type": "string", "description": "Only meetings associated with this contact."},
            "deal_id": {"type": "string", "description": "Only meetings associated with this deal."},
            "company_id": {"type": "string", "description": "Only meetings associated with this company."},
            "since_ms": {"type": "integer", "description": "Only meetings starting at/after this epoch ms."},
            "filter_groups": {"type": "array", "items": {"type": "object"}},
            "max_records": {"type": "integer", "default": 100},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "hubspot.meetings.get": {
        "type": "object",
        "properties": {
            "meeting_id": {"type": "string", "description": "HubSpot meeting engagement id."},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["meeting_id"],
    },
    "hubspot.contacts.outreach": {
        "type": "object",
        "properties": {
            "contact_id": {"type": "string", "description": "HubSpot contact id."},
            "since": {"type": "string", "description": "Only count emails at/after this ISO time."},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["contact_id"],
    },
    "hubspot.emails.search": {
        "type": "object",
        "properties": {
            "contact_id": {"type": "string", "description": "HubSpot contact id."},
            "since_ms": {"type": "integer", "description": "Only emails at/after this epoch ms."},
            "max_records": {"type": "integer", "default": 500},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["contact_id"],
    },
    "hubspot.associations.list": {
        "type": "object",
        "properties": {
            "from_type": {"type": "string", "description": "Source object type (contacts, companies, deals, meetings)."},
            "from_id": {"type": "string", "description": "Source record id."},
            "to_type": {"type": "string", "description": "Associated object type to list."},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["from_type", "from_id", "to_type"],
    },
    "hubspot.deals.list": {
        "type": "object",
        "properties": {
            "limit": {"type": "integer", "default": 25},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "hubspot.companies.get": {
        "type": "object",
        "properties": {
            "include_evidence": {"type": "boolean", "description": "Also return normalized source-of-record evidence used for outcome verification."},
            "company_id": {"type": "string"},
            "domain": {"type": "string"},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "hubspot.companies.create": {
        "type": "object",
        "properties": {
            "properties": _HUBSPOT_PROPERTIES,
            "name": {"type": "string", "description": "Company name."},
            "domain": {"type": "string", "description": "Company domain."},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "hubspot.owners.list": {
        "type": "object",
        "properties": {
            "limit": {"type": "integer", "default": 100},
            "archived": {"type": "boolean", "default": False},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "hubspot.tickets.get": {
        "type": "object",
        "properties": {
            "ticket_id": {"type": "string"},
            "properties": {
                "type": "array",
                "items": {"type": "string"},
                "description": "HubSpot ticket property names to include.",
            },
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["ticket_id"],
    },
    "hubspot.tickets.search": {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "filter_groups": {"type": "array", "items": {"type": "object"}},
            "limit": {"type": "integer", "default": 25},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "hubspot.pipelines.list": {
        "type": "object",
        "properties": {"connector_id": _CONNECTOR_ID},
        "required": [],
    },
    "hubspot.tickets.create": {
        "type": "object",
        "properties": {
            "properties": _HUBSPOT_PROPERTIES,
            "subject": {"type": "string"},
            "content": {"type": "string"},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["properties"],
    },
    "hubspot.deals.create": {
        "type": "object",
        "properties": {
            "properties": _HUBSPOT_PROPERTIES,
            "dealname": {"type": "string"},
            "amount": {"type": "number"},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["properties"],
    },
    "hubspot.deals.update": {
        "type": "object",
        "properties": {
            "deal_id": {"type": "string"},
            "properties": _HUBSPOT_PROPERTIES,
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["deal_id", "properties"],
    },
    "hubspot.deals.delete": {
        "type": "object",
        "properties": {
            "deal_id": {"type": "string"},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["deal_id"],
    },
    "hubspot.deals.update_stage": {
        "type": "object",
        "properties": {
            "deal_id": {"type": "string"},
            "stage": {"type": "string", "description": "Target pipeline stage id or label."},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["deal_id", "stage"],
    },
    "hubspot.companies.search": {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "filter_groups": {"type": "array", "items": {"type": "object"}},
            "limit": {"type": "integer", "default": 25},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "hubspot.sequences.enroll": {
        "type": "object",
        "properties": {
            "sequence_id": {"type": "string"},
            "contact_id": {"type": "string"},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["sequence_id", "contact_id"],
    },
    "hubspot.lists.add_contact": {
        "type": "object",
        "properties": {
            "list_id": {"type": "string"},
            "contact_id": {"type": "string"},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["list_id", "contact_id"],
    },
    "hubspot.lists.get": {
        "type": "object",
        "properties": {
            "list_id": {
                "type": "string",
                "description": "HubSpot ILS list id to read (membership size + sample members).",
            },
            "limit": {
                "type": "integer",
                "description": "Max membership rows to return (default 100, max 250).",
                "default": 100,
            },
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["list_id"],
    },
    "hubspot.lists.create": {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "HubSpot list name (e.g. MSPs)."},
            "object_type_id": {
                "type": "string",
                "description": (
                    "HubSpot object type id. Default 0-1 (contacts). "
                    "Do not send Salesforce field names or default-value maps."
                ),
            },
            "processing_type": {
                "type": "string",
                "description": (
                    "MANUAL (static contact list, default) or DYNAMIC. "
                    "Salesforce STATIC/standard maps to MANUAL. "
                    "DYNAMIC requires HubSpot filterBranch which this action does not send "
                    "— use MANUAL unless the user supplied HubSpot list filters."
                ),
            },
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["name"],
    },
    "fred.series.get": {
        "type": "object",
        "properties": {
            "series_id": {"type": "string", "description": "FRED series id (e.g. GDP, UNRATE)."},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["series_id"],
    },
    "platform.health.snapshot": {
        "type": "object",
        "properties": {
            "lookback_days": {
                "type": "integer",
                "description": "Optional lookback window in days (default 30).",
            },
        },
        "required": [],
    },
    "nvd.cve.get": {
        "type": "object",
        "properties": {
            "cve_id": {"type": "string", "description": "CVE id (e.g. CVE-2024-1234)."},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["cve_id"],
    },
    "cisa_kev.feed.get": {
        "type": "object",
        "properties": {
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "sec_edgar.filings.search": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Company name or ticker for SEC EDGAR search."},
            "company": {"type": "string", "description": "Alias for query."},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["query"],
    },
    "hubspot.notes.create": {
        "type": "object",
        "properties": {
            "body": {"type": "string", "description": "Note body (HTML or plain text)."},
            "contact_id": {"type": "string"},
            "deal_id": {"type": "string"},
            "company_id": {"type": "string"},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["body"],
    },
    "hubspot.tasks.prepare": {
        "type": "object",
        "properties": {
            "company_id": {"type": "string", "description": "HubSpot company the task is about."},
            "subject": {"type": "string"},
            "body": {"type": "string", "description": "What to do and why."},
            "due_at": {"type": "string", "description": "When it's due, as an ISO 8601 UTC time."},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["company_id", "subject", "body", "due_at"],
    },
    "hubspot.tasks.create": {
        "type": "object",
        "properties": {
            "company_id": {"type": "string", "description": "HubSpot company the task is about."},
            "subject": {"type": "string"},
            "body": {"type": "string", "description": "What to do and why."},
            "due_at": {"type": "string", "description": "When it's due, as an ISO 8601 UTC time."},
            "owner_id": {"type": "string", "description": "HubSpot owner who gets the task."},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["company_id", "subject", "body", "due_at", "owner_id"],
    },
    "hubspot.tasks.get": {
        "type": "object",
        "properties": {"task_id": {"type": "string"}, "connector_id": _CONNECTOR_ID},
        "required": ["task_id"],
    },
    "odoo.deliveries.check_plan": {
        "type": "object",
        "properties": {
            "order_id": {"type": "string", "description": "Odoo sales order."},
            "delivery_id": {"type": "string", "description": "The one delivery that is planned too late."},
            "promised_at": {"type": "string", "description": "The date promised for the order, as an ISO 8601 UTC time."},
            "planned_at": {"type": "string", "description": "When the delivery is planned now. The change is refused if it has moved."},
            "plan_for": {"type": "string", "description": "When to plan it for: ahead, and no later than the promised date."},
            "goods": {"type": "string", "description": "What is in it, as it was suggested. The change is refused if that has changed."},
            "ordered": {"type": "string", "description": "How much the whole order asks for, as it was suggested. The change is refused if that has changed."},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["order_id", "delivery_id", "promised_at", "planned_at", "plan_for", "goods", "ordered"],
    },
    "odoo.deliveries.plan_earlier": {
        "type": "object",
        "properties": {
            "order_id": {"type": "string", "description": "Odoo sales order."},
            "delivery_id": {"type": "string", "description": "The one delivery that is planned too late."},
            "promised_at": {"type": "string", "description": "The date promised for the order, as an ISO 8601 UTC time."},
            "planned_at": {"type": "string", "description": "When the delivery is planned now. The change is refused if it has moved."},
            "plan_for": {"type": "string", "description": "When to plan it for: ahead, and no later than the promised date."},
            "goods": {"type": "string", "description": "What is in it, as it was suggested. The change is refused if that has changed."},
            "ordered": {"type": "string", "description": "How much the whole order asks for, as it was suggested. The change is refused if that has changed."},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["order_id", "delivery_id", "promised_at", "planned_at", "plan_for", "goods", "ordered"],
    },
    "odoo.deliveries.get": {
        "type": "object",
        "properties": {"delivery_id": {"type": "string"}, "connector_id": _CONNECTOR_ID},
        "required": ["delivery_id"],
    },
    "odoo.sales.orders.sent_in_time": {
        "type": "object",
        "properties": {
            "order_id": {"type": "string"},
            "due_at": {"type": "string", "description": "The date first promised, as an ISO 8601 UTC time."},
            "ordered": {"type": "string", "description": "How much was ordered then. With less ordered now, it can't be told."},
            "changed_at": {"type": "string", "description": "When its delivery was planned earlier. After that date, the result isn't counted for that."},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["order_id", "due_at"],
    },
    "stripe.subscriptions.renewal": {
        "type": "object",
        "properties": {
            "subscription_id": {"type": "string"},
            "due_at": {"type": "string", "description": "The renewal date it was first due on, as an ISO 8601 UTC time."},
            "followed_up_at": {"type": "string", "description": "When someone followed it up. After its date, the result isn't counted for that."},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["subscription_id", "due_at"],
    },
    "hubspot.notes.delete": {
        "type": "object",
        "properties": {
            "note_id": {"type": "string"},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["note_id"],
    },
    "slack.post_message": {
        "type": "object",
        "properties": {
            "channel": {"type": "string", "description": "Channel id or #name."},
            "text": {"type": "string", "description": "Message body (mrkdwn supported)."},
            "message": {"type": "string", "description": "Alias for text."},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["channel"],
    },
    "slack.conversations.list": {
        "type": "object",
        "properties": {
            "types": {
                "type": "string",
                "description": "Comma-separated Slack conversation types.",
                "default": "public_channel,private_channel",
            },
            "limit": {"type": "integer", "default": 100},
            "cursor": {"type": "string"},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "google_calendar.events.list": {
        "type": "object",
        "properties": {
            "calendar_id": {"type": "string", "default": "primary"},
            "time_min": {"type": "string", "description": "RFC3339 window start."},
            "time_max": {"type": "string", "description": "RFC3339 window end."},
            "max_results": {"type": "integer", "default": 25},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "calendar.events.list": {
        "type": "object",
        "properties": {
            "calendar_id": {"type": "string", "default": "primary"},
            "time_min": {"type": "string"},
            "time_max": {"type": "string"},
            "max_results": {"type": "integer", "default": 25},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "slack.conversations.history": {
        "type": "object",
        "properties": {
            "channel": {"type": "string", "description": "Channel id (C…)."},
            "limit": {"type": "integer", "default": 50},
            "cursor": {"type": "string"},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["channel"],
    },
    "slack.users.list": {
        "type": "object",
        "properties": {
            "limit": {"type": "integer", "default": 100},
            "cursor": {"type": "string"},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "slack.users.info": {
        "type": "object",
        "properties": {
            "user": {"type": "string", "description": "Slack user id (U…)."},
            "user_id": {"type": "string", "description": "Alias for user."},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["user"],
    },
    "slack.conversations.join": {
        "type": "object",
        "properties": {
            "channel": {"type": "string", "description": "Public channel id to join."},
            "channel_id": {"type": "string", "description": "Alias for channel."},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["channel"],
    },
    "google_drive.files.list": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Drive query (e.g. name contains 'Q3')."},
            "folder_id": {"type": "string"},
            "limit": {"type": "integer", "default": 25},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "drive.files.list": {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "folder_id": {"type": "string"},
            "limit": {"type": "integer", "default": 25},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "gmail.messages.send": {
        "type": "object",
        "properties": {
            "to": {"type": "string"},
            "subject": {"type": "string"},
            "body": {"type": "string"},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["to", "subject", "body"],
    },
    "google_ads.campaigns.list": {
        "type": "object",
        "properties": {
            "customer_id": {"type": "string", "description": "Google Ads customer id (digits)."},
            "limit": {"type": "integer", "default": 50},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "google_ads.campaigns.get": {
        "type": "object",
        "properties": {
            "campaign_id": {"type": "string", "description": "Numeric Google Ads campaign id."},
            "customer_id": {"type": "string"},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["campaign_id"],
    },
    "google_ads.ad_groups.list": {
        "type": "object",
        "properties": {
            "campaign_id": {"type": "string"},
            "customer_id": {"type": "string"},
            "limit": {"type": "integer", "default": 50},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "google_ads.reports.performance": {
        "type": "object",
        "properties": {
            "start_date": {
                "type": "string",
                "description": "YYYY-MM-DD, yesterday, today, or NdaysAgo (e.g. 7daysAgo).",
            },
            "end_date": {
                "type": "string",
                "description": "YYYY-MM-DD, yesterday, today, or NdaysAgo.",
            },
            "campaign_id": {"type": "string"},
            "customer_id": {"type": "string"},
            "limit": {"type": "integer", "default": 50},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "google_ads.keywords.list": {
        "type": "object",
        "properties": {
            "campaign_id": {"type": "string"},
            "ad_group_id": {"type": "string"},
            "customer_id": {"type": "string"},
            "limit": {"type": "integer", "default": 50},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "google_ads.campaigns.update_budget": {
        "type": "object",
        "properties": {
            "campaign_id": {"type": "string"},
            "daily_budget": {
                "type": "number",
                "description": "Daily budget in account currency units (converted to micros).",
            },
            "amount_micros": {
                "type": "integer",
                "description": "Daily budget in micros (1 unit = 1_000_000 micros).",
            },
            "customer_id": {"type": "string"},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["campaign_id"],
    },
    "google_ads.campaigns.get_budget_split": {
        "type": "object",
        "properties": {
            "from_campaign_id": {"type": "string", "description": "Campaign whose daily budget would get smaller."},
            "to_campaign_id": {"type": "string", "description": "Campaign whose daily budget would grow by the same amount."},
            "daily_amount": {"type": "number", "description": "How much a day would move, in account currency units."},
            "customer_id": {"type": "string"},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["from_campaign_id", "to_campaign_id", "daily_amount"],
    },
    "google_ads.campaigns.update_budget_split": {
        "type": "object",
        "properties": {
            "from_campaign_id": {"type": "string", "description": "Campaign whose daily budget gets smaller."},
            "to_campaign_id": {"type": "string", "description": "Campaign whose daily budget grows by the same amount."},
            "daily_amount": {"type": "number", "description": "How much a day to move, in account currency units."},
            "from_budget_micros": {"type": "integer", "description": "The first campaign's daily budget as just read, in micros. Nothing is changed if it differs."},
            "to_budget_micros": {"type": "integer", "description": "The second campaign's daily budget as just read, in micros. Nothing is changed if it differs."},
            "customer_id": {"type": "string"},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["from_campaign_id", "to_campaign_id", "daily_amount", "from_budget_micros", "to_budget_micros"],
    },
    "google_ads.campaigns.pause": {
        "type": "object",
        "properties": {
            "campaign_id": {"type": "string"},
            "customer_id": {"type": "string"},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["campaign_id"],
    },
    "google_ads.campaigns.resume": {
        "type": "object",
        "properties": {
            "campaign_id": {"type": "string"},
            "customer_id": {"type": "string"},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["campaign_id"],
    },
    "google_ads.accounts.list": {
        "type": "object",
        "properties": {
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "google_ads.structure.create": {
        "type": "object",
        "properties": {
            "daily_budget_total": {
                "type": "number",
                "description": "Total daily budget across all campaigns (account currency).",
            },
            "campaigns": {
                "type": "array",
                "description": (
                    "Campaign objects: name, budget_weight, bidding_strategy, "
                    "ad_groups[{name, keywords[{text, match_type}]}]."
                ),
            },
            "negative_keywords": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Account-wide negatives applied to each campaign.",
            },
            "conversion_actions": {
                "type": "array",
                "description": "Optional conversion actions: name, category, default_value.",
            },
            "status": {
                "type": "string",
                "description": "PAUSED (default) or ENABLED.",
            },
            "customer_id": {"type": "string"},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["daily_budget_total", "campaigns"],
    },
    "apollo.people.search": {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "person_titles": {"type": "array", "items": {"type": "string"}},
            "organization_domains": {"type": "array", "items": {"type": "string"}},
            "limit": {"type": "integer", "default": 25},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "apollo.people.match": {
        "type": "object",
        "properties": {
            "email": {"type": "string"},
            "first_name": {"type": "string"},
            "last_name": {"type": "string"},
            "name": {"type": "string"},
            "organization_name": {"type": "string"},
            "domain": {"type": "string"},
            "linkedin_url": {"type": "string"},
            "id": {"type": "string", "description": "Apollo person id when known."},
            "payload": {"type": "object", "additionalProperties": True},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "apollo.organizations.enrich": {
        "type": "object",
        "properties": {
            "domain": {"type": "string"},
            "name": {"type": "string"},
            "organization_name": {"type": "string"},
            "linkedin_url": {"type": "string"},
            "website_url": {"type": "string"},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "apollo.lists.list": {
        "type": "object",
        "properties": {
            "list_id": {
                "type": "string",
                "description": (
                    "When set, return membership for this Apollo label id via "
                    "contacts search (contact_count + contacts). Without it, "
                    "returns the label catalog from GET /labels."
                ),
            },
            "per_page": {
                "type": "integer",
                "description": "Page size when resolving membership for list_id (default 25).",
                "default": 25,
            },
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "apollo.contacts.search": {
        "type": "object",
        "properties": {
            "contact_label_ids": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Apollo label/list IDs to filter contacts.",
            },
            "list_name": {
                "type": "string",
                "description": "Resolve label id from list name (via apollo.lists.list).",
            },
            "label_names": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Resolve label ids from list names.",
            },
            "q_keywords": {"type": "string", "description": "Keyword search across team contacts."},
            "q": {"type": "string", "description": "Alias for q_keywords."},
            "page": {"type": "integer", "default": 1},
            "per_page": {"type": "integer", "default": 25},
            "page_size": {"type": "integer", "description": "Alias for per_page."},
            "payload": {"type": "object", "additionalProperties": True},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "apollo.lists.create": {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Contact list name (Apollo label)."},
            "list_name": {"type": "string", "description": "Alias for name."},
            "modality": {
                "type": "string",
                "enum": ["contacts", "accounts"],
                "default": "contacts",
            },
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["name"],
    },
    "apollo.lists.add": {
        "type": "object",
        "properties": {
            "entity_ids": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Apollo contact (or account) IDs to add to the list(s).",
            },
            "contact_ids": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Alias for entity_ids when modality=contacts.",
            },
            "label_names": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Apollo list names (created if missing).",
            },
            "list_name": {"type": "string", "description": "Single list name alias."},
            "name": {"type": "string", "description": "Single list name alias."},
            "modality": {
                "type": "string",
                "enum": ["contacts", "accounts"],
                "default": "contacts",
            },
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "engagebay.contacts.search": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Name, email, or tag search."},
            "email": {"type": "string"},
            "limit": {"type": "integer", "default": 25},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "engagebay.contacts.get": {
        "type": "object",
        "properties": {
            "contact_id": {"type": "string"},
            "email": {"type": "string"},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "engagebay.contacts.create": {
        "type": "object",
        "properties": {
            "email": {"type": "string"},
            "firstname": {"type": "string"},
            "lastname": {"type": "string"},
            "properties": {"type": "object", "additionalProperties": True},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["email"],
    },
    "engagebay.contacts.update": {
        "type": "object",
        "properties": {
            "contact_id": {"type": "string"},
            "properties": {"type": "object", "additionalProperties": True},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["contact_id", "properties"],
    },
    "engagebay.deals.list": {
        "type": "object",
        "properties": {**_COMMON_READ},
        "required": [],
    },
    "engagebay.tasks.create": {
        "type": "object",
        "properties": {
            "subject": {"type": "string"},
            "contact_id": {"type": "string"},
            "due_date": {"type": "string", "description": "ISO date or datetime."},
            "connector_id": _CONNECTOR_ID,
        },
        "required": ["subject"],
    },
    # F8 / Phase 1 high-risk additions
    "github.issues.list": {
        "type": "object",
        "properties": {
            "repo": {"type": "string", "description": "owner/repo"},
            "state": {"type": "string", "enum": ["open", "closed", "all"], "default": "open"},
            "query": {"type": "string", "description": "Optional search keywords."},
            "limit": {"type": "integer", "default": 25},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "clickup.tasks.list": {
        "type": "object",
        "properties": {
            "list_id": {"type": "string", "description": "Optional ClickUp list id."},
            "team_id": {"type": "string", "description": "Optional ClickUp team/workspace id."},
            "include_closed": {"type": "boolean", "default": False},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "salesforce.leads.search": {
        "type": "object",
        "properties": {
            "email": {"type": "string"},
            "company": {"type": "string"},
            "status": {"type": "string"},
            "soql": {"type": "string", "description": "Optional full SOQL override."},
            "limit": {"type": "integer", "default": 25},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "salesforce.contacts.search": {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Contact name fragment."},
            "email": {"type": "string"},
            "query": {"type": "string", "description": "Alias for name."},
            "soql": {"type": "string", "description": "Optional full SOQL override."},
            "limit": {"type": "integer", "default": 25},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "google_analytics.reports.run": {
        "type": "object",
        "properties": {
            "property_id": {"type": "string", "description": "GA4 property id (derived when linked)."},
            "start_date": {"type": "string"},
            "end_date": {"type": "string"},
            "metrics": {"type": "array", "items": {"type": "string"}},
            "dimensions": {"type": "array", "items": {"type": "string"}},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "analytics.reports.run": {
        "type": "object",
        "properties": {
            "property_id": {"type": "string"},
            "start_date": {"type": "string"},
            "end_date": {"type": "string"},
            "metrics": {"type": "array", "items": {"type": "string"}},
            "dimensions": {"type": "array", "items": {"type": "string"}},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "google_search_console.searchAnalytics.query": {
        "type": "object",
        "properties": {
            "site_url": {"type": "string"},
            "start_date": {"type": "string"},
            "end_date": {"type": "string"},
            "dimensions": {"type": "array", "items": {"type": "string"}},
            "row_limit": {"type": "integer", "default": 25},
            "page_url": {"type": "string", "description": "Only rows for this exact page URL."},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
    "searchconsole.searchAnalytics.query": {
        "type": "object",
        "properties": {
            "site_url": {"type": "string"},
            "start_date": {"type": "string"},
            "end_date": {"type": "string"},
            "dimensions": {"type": "array", "items": {"type": "string"}},
            "row_limit": {"type": "integer", "default": 25},
            "page_url": {"type": "string", "description": "Only rows for this exact page URL."},
            "connector_id": _CONNECTOR_ID,
        },
        "required": [],
    },
}


@lru_cache(maxsize=1)
def _catalog_explicit_schemas() -> dict[str, dict[str, Any]]:
    from app.connectors.action_catalog.registry import all_catalog_action_specs

    explicit: dict[str, dict[str, Any]] = {}
    for spec in all_catalog_action_specs():
        if spec.input_schema:
            explicit[spec.id.lower()] = spec.input_schema
    return explicit


_inferred_cache: dict[tuple[str, str], dict[str, Any]] = {}


def clear_catalog_schema_cache() -> None:
    _catalog_explicit_schemas.cache_clear()


def clear_action_schema_cache() -> None:
    _inferred_cache.clear()


def _action_spec_input_schema(action_key: str) -> dict[str, Any] | None:
    from app.connectors.action_catalog.registry import get_action_spec

    spec = get_action_spec(action_key)
    if spec and spec.input_schema:
        return spec.input_schema
    return None


def resolve_action_schema(
    action_key: str,
    *,
    kind: str,
    suffix: str,
    description: str | None = None,
    explicit_schema: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve JSON Schema for an action: override → extension → catalog → inferred."""
    key = action_key.strip()
    spec_schema = _action_spec_input_schema(key)
    if spec_schema:
        return normalize_schema(spec_schema)

    if key in ACTION_PARAMETERS:
        return normalize_schema(ACTION_PARAMETERS[key])

    from app.connectors.action_catalog.extensions import ACTION_SCHEMA_EXTENSIONS

    if key in ACTION_SCHEMA_EXTENSIONS:
        return normalize_schema(ACTION_SCHEMA_EXTENSIONS[key])

    if explicit_schema:
        return normalize_schema(explicit_schema)

    catalog_schema = _catalog_explicit_schemas().get(key.lower())
    if catalog_schema:
        return normalize_schema(catalog_schema)

    cache_key = (key.lower(), kind)
    if cache_key in _inferred_cache:
        return _inferred_cache[cache_key]

    schema = normalize_schema(
        infer_action_schema(key, kind=kind, description=description or key)
    )
    _inferred_cache[cache_key] = schema
    return schema


def parameters_for_action(action_key: str, *, kind: str, suffix: str) -> dict[str, Any]:
    return resolve_action_schema(action_key, kind=kind, suffix=suffix)