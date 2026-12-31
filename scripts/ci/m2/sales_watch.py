"""The product's own check for a fall in won sales, for the two-server case (servers.py).

With an owner, a Goal and two amounts, it first keeps the record approved Goal research leaves: the same comparison and the same writer,
over two synthetic deals. No CRM is asked. Prints what the check returned. Its schedule itself isn't exercised.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.auth.access_news import start_access_news
from app.config import get_settings
from app.core.db import shared_service_client
from app.services.objective_research_evidence import Observation, recovery_proposal
from app.services.sales_change_notices import run_sales_change_tick
from app.workflows.audit import write_audit_event
from supabase import create_client

client = shared_service_client(get_settings(), create_client)
if len(sys.argv) > 1:
    org, owner, goal, place, before, after = sys.argv[1:]
    today, days = datetime.now(UTC).date(), 31
    start = today + timedelta(days=5)
    contract = {"metricKey": "won_revenue", "unit": "currency", "direction": "increase", "definitionSource": "platform", "environmentId": place,
                "sourceSystem": "hubspot", "verificationRecipe": "crm-deal-progress",
                "target": {"window": {"kind": "dated", "timezone": "UTC", "start": str(start), "end": str(start + timedelta(days=days - 1))}}}
    deals = [Observation(str(n), "c", "a", "won", "success", str(today - timedelta(days=ago)), float(amount), "USD")
             for n, (ago, amount) in enumerate(((days + 1, before), (1, after)))]
    found = recovery_proposal(contract=contract, org=org, workspace=place, connector="c", account="a", recipe="crm-deal-progress",
                              source="hubspot", observations=deals, complete=True, as_of=today)
    kept = write_audit_event(client, org, owner, "objective.approved_research", "workflow_run", str(uuid4()),
                             {"objectiveId": goal, "environmentId": place, "targetResearch": found, "targetProposal": None})
    assert kept, "the record was not kept"
start_access_news(os.environ.get("REDIS_URL"))  # As the servers do, or no other process hears of what is saved here.
print("CHECKED " + json.dumps(run_sales_change_tick(client)))
