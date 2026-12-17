"""Disposable verification only: read actual ranking inputs, not projected votes."""
from datetime import datetime, timedelta

SOURCE = "source_of_record_verified_play_result"

def read_exact(client, *, org, environment_id, environment, metric, play, segment, strategy, at, expected):
    if type(at) is not datetime or at.utcoffset() is None:
        raise ValueError("aware verification clock required")
    if not all(isinstance(v, str) and v for v in (org, environment_id, environment, metric, play, segment, strategy)):
        raise ValueError("exact ranking scope required")
    expected = frozenset(expected)
    rows = (client.table("strategy_performance_records").select("outcome_polarity,metadata,created_at")
            .eq("org_id", org).eq("strategy_key", strategy).eq("segment_key", segment)
            .eq("metadata->>learning_source", SOURCE).eq("metadata->>measurement_environment", environment)
            .eq("metadata->>measurement_environment_id", environment_id)
            .gte("created_at", (at-timedelta(days=30)).isoformat()).limit(6).execute().data)
    if not isinstance(rows, list) or len(rows) > 5 or len(rows) != len(expected):
        raise ValueError("unexpected ranking rows")
    found = []
    for row in rows:
        m = row.get("metadata") or {}
        if (row.get("outcome_polarity") not in ("win", "loss")
            or (m.get("learning_source"), m.get("measurement_environment"), m.get("measurement_environment_id"),
                m.get("metric_key"),m.get("play_key")) != (SOURCE,environment,environment_id,metric,play)):
            raise ValueError("ineligible ranking row")
        stamp = datetime.fromisoformat(row.get("created_at") or "")
        if not at-timedelta(days=30) <= stamp <= at:
            raise ValueError("out-of-window ranking row")
        values = tuple(m.get(k) for k in ("governed_receipt_id","verified_result_id","verified_recommendation_id"))
        if not all(type(v) is str and v for v in values):
            raise ValueError("missing verified lineage")
        found.append(values)
    if len({v[0] for v in found})!=len(found) or len({v[1] for v in found})!=len(found) or set(found)!=expected:
        raise ValueError("ranking readback does not match the verified cohort")
    return tuple(sorted(found))
