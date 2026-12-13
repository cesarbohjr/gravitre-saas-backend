"""Internal provenance for measuring a separately approved Freshservice write."""
from __future__ import annotations

import re
from typing import Any

RECEIPT_SOURCE_ARG = "_approved_measurement_source"
READ_EXPECTED_SOURCE = "_expected_measurement_source"


def measurement_source(value: Any) -> dict[str, str] | None:
    """Copy only the four typed source identifiers; missing proof never matches."""
    if not isinstance(value, dict):
        return None
    connector, environment, account, record = (value.get(k) for k in
                                               ("connector_id", "environment", "account", "record_id"))
    if (not isinstance(connector, str) or not connector or connector != connector.strip()
            or not isinstance(environment, str) or not environment or environment != environment.strip()
            or not isinstance(account, str) or re.fullmatch(r"[a-z0-9_-]+", account) is None
            or type(record) not in (int, str) or re.fullmatch(r"[1-9][0-9]{0,18}", str(record)) is None):
        return None
    return {"connector_id": connector, "environment": environment, "account": account, "record_id": str(record)}
