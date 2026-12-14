"""Case P overlay for the S2 fixture: one held meeting and no deal for its contact (SYNTHETIC).

SYNTHETIC FIXTURE DATA. Not customer data. Disposable-stack qualification only.

Nexus amendments (#638 7686348537): case N's dataset (``s2_crm_dataset``) and its sha are untouched; this
overlay is added only when the fixture is started with ``case="P"``. The P contact has exactly one completed
meeting and zero deals. The meeting title is unique in the tenant, so a deal named from it has a natural key
unique to the write. ``dataset_sha256`` covers the overlay only, over day offsets (identical for every as_of).
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

import s2_crm_dataset as ds

SCHEMA = "gravitre.m1.s2.crm-fixture.case-p/v1"
CONTACT_ID = "9300001"
MEETING_ID = "9400001"
MEETING_TITLE = "SYNTHETIC Northwind Logistics discovery call"
MEETING_DAYS_AGO = 2


def _rows() -> dict[str, Any]:
    return {"contact": {"id": CONTACT_ID, "createdate": 20, "lifecyclestage": "salesqualifiedlead"},
            "meeting": {"id": MEETING_ID, "title": MEETING_TITLE, "start": MEETING_DAYS_AGO,
                        "outcome": "COMPLETED", "contact": CONTACT_ID}}


def build(as_of: datetime) -> dict[str, list[dict[str, Any]]]:
    """Records to add to the tenant: {"contacts": [...], "meetings": [...]}. No deal."""
    as_of = as_of.astimezone(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
    r = _rows()
    c, m = r["contact"], r["meeting"]
    contact = ds._record(c["id"], {
        "firstname": "SYNTHETIC", "lastname": "Northwind buyer", "lifecyclestage": c["lifecyclestage"],
        "createdate": ds._iso(as_of, c["createdate"]), "hs_lastmodifieddate": ds._iso(as_of, c["createdate"])})
    meeting = ds._record(m["id"], {
        "hs_meeting_title": m["title"], "hs_meeting_outcome": m["outcome"],
        "hs_meeting_start_time": ds._iso(as_of, m["start"]), "hs_timestamp": ds._iso(as_of, m["start"]),
        "createdate": ds._iso(as_of, m["start"]), "hs_lastmodifieddate": ds._iso(as_of, m["start"])})
    meeting["association_index"] = {"contact": [m["contact"]]}
    return {"contacts": [contact], "meetings": [meeting]}


def dataset_sha256() -> str:
    canon = json.dumps({"schema": SCHEMA, "rows": _rows()}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode()).hexdigest()
