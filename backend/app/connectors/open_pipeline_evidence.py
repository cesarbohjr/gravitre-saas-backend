"""Known-open pipeline admission. Do not infer open from an absent closed flag."""
from __future__ import annotations
from typing import Any
from app.connectors.hubspot_evidence import stage_catalog


def filter_open_pipeline(census: dict[str, Any], pipelines: Any) -> dict[str, Any]:
    """Keep only unique records with an unambiguous provider-confirmed open stage.

    This is a scoped subset, not the whole account census. Closed, ambiguous
    and unknown stages cannot enter an open-pipeline action selection.
    """
    states: dict[tuple[str, str], list[bool | None]] = {}
    for pipeline in stage_catalog(pipelines):
        for stage in pipeline["stages"]:
            states.setdefault((pipeline["id"], stage["id"]), []).append(stage["is_closed"])
    records = census.get("results")
    if not isinstance(records, list):
        records = []
    ids: dict[str, int] = {}
    for row in records:
        if isinstance(row, dict) and row.get("id") not in (None, ""):
            key = str(row["id"])
            ids[key] = ids.get(key, 0) + 1
    selected = []
    for row in records:
        props = row.get("properties") if isinstance(row, dict) else None
        if not isinstance(props, dict) or ids.get(str(row.get("id"))) != 1:
            continue
        key = (str(props.get("pipeline") or ""), str(props.get("dealstage") or ""))
        if states.get(key) == [False]:
            selected.append(row)
    coverage = census.get("coverage") or {}
    complete = coverage.get("complete") is True and not census.get("truncated")
    return {"results": selected, "total": len(selected) if complete else None,
            "pages": census.get("pages"), "truncated": not complete,
            "coverage": {"scope": "provider_confirmed_open_stage",
                         "returned": len(selected), "source_returned": len(records),
                         "excluded": len(records)-len(selected), "complete": complete,
                         "max_records": coverage.get("max_records")}}
