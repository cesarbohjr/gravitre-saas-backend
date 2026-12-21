"""Known-open pipeline admission. Do not infer open from an absent closed flag."""
from __future__ import annotations
from collections.abc import Callable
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
    def record_stage(row: dict[str, Any]) -> tuple[str, str] | None:
        props = row.get("properties")
        if not isinstance(props, dict):
            return None
        return (str(props.get("pipeline") or ""), str(props.get("dealstage") or ""))

    result = filter_confirmed_open_records(
        census, states, record_id=lambda row: row.get("id"), record_stage=record_stage,
    )
    # Preserve an explicit stage probability only for deals in this open read.
    # It never decides whether a stage is open. Duplicate source keys are ambiguous.
    raw = pipelines.get("results") if isinstance(pipelines, dict) else pipelines
    probabilities: dict[tuple[str, str], list[Any]] = {}
    for pipeline in (raw if isinstance(raw, list) else ()):
        if not isinstance(pipeline, dict) or not isinstance(pipeline.get("stages"), list):
            continue
        for stage in pipeline["stages"]:
            if isinstance(stage, dict):
                key = (str(pipeline.get("id", "")).strip(), str(stage.get("id", "")).strip())
                meta = stage.get("metadata")
                value = meta.get("probability") if isinstance(meta, dict) else None
                probabilities.setdefault(key, []).append(value)
    observed = {}
    for record in result["results"]:
        identity = record_stage(record)
        matches = probabilities.get(identity, []) if identity is not None else []
        if len(matches) == 1 and type(matches[0]) in (int, float, str):
            observed[str(record["id"])] = str(matches[0])
    if observed:
        result["stage_win_probability_by_deal"] = observed
    return result


def filter_confirmed_open_records(
    census: dict[str, Any],
    stages: dict[tuple[str, str], list[bool | None]],
    *,
    record_id: Callable[[dict[str, Any]], Any],
    record_stage: Callable[[dict[str, Any]], tuple[str, str] | None],
    record_open: Callable[[dict[str, Any]], bool] = lambda row: True,
    require_complete: bool = False,
) -> dict[str, Any]:
    """Apply identical membership and ambiguity rules to provider-native records."""
    records = census.get("results")
    if not isinstance(records, list):
        records = []
    ids: dict[str, int] = {}
    for row in records:
        if isinstance(row, dict) and record_id(row) not in (None, ""):
            key = str(record_id(row))
            ids[key] = ids.get(key, 0) + 1
    coverage = census.get("coverage") or {}
    complete = coverage.get("complete") is True and not census.get("truncated")
    selected = [
        row for row in records if isinstance(row, dict)
        and ids.get(str(record_id(row))) == 1
        and record_stage(row) is not None and stages.get(record_stage(row)) == [False]
        and record_open(row) and (complete or not require_complete)
    ]
    return {"results": selected, "total": len(selected) if complete else None,
            "pages": census.get("pages"), "truncated": not complete,
            "coverage": {"scope": "provider_confirmed_open_stage",
                         "returned": len(selected), "source_returned": len(records),
                         "excluded": len(records)-len(selected), "complete": complete,
                         "max_records": coverage.get("max_records")}}
