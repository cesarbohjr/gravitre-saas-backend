"""One run of the product's own result measurement for one workspace, as if some minutes had passed.

The product re-reads a changed ticket no sooner than an hour after the change. Only the time is moved:
the reader, the connection, the approved source and the rules are the product's, over the same provider
stand-in the change went to. Prints what the product returned. The hourly schedule itself isn't exercised.
"""
from __future__ import annotations

import json
import sys
from datetime import UTC, datetime, timedelta

from app.config import get_settings
from app.core.db import shared_service_client
from app.services.play_outcome_measurement import measure_pending_play_results
from supabase import create_client

org, minutes = sys.argv[1], int(sys.argv[2])
settings = get_settings()
summary = measure_pending_play_results(shared_service_client(settings, create_client), org_id=org, settings=settings,
                                       now=datetime.now(UTC) + timedelta(minutes=minutes))
print("MEASURED " + json.dumps(summary, default=str))
