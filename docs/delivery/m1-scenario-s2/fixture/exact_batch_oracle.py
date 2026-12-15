"""Disposable S2 result oracle: count only independently verified fixture reads."""


def evaluate_batch(snapshot, submitted_at, expected):
    """Report only counts/verdicts. Listing/partial/repeated reads cannot pass."""
    recent = [row for row in snapshot["requests"] if row["at"] >= submitted_at]
    attempted = [row for row in recent
                 if row["path"] == "/crm/v3/objects/0-3/batch/read" and row["method"] == "POST"]
    successful = [row for row in attempted
                  if row["kind"] == "read" and row["object_type"] == "deals"
                  and row["tenant"] == "acme" and row["status"] == 200
                  and row.get("batch") is True and row.get("cross_tenant") is False]
    ids = successful[0].get("record_ids") if len(successful) == 1 else None
    scope_ok = all(row.get("tenant") in (None, "acme") and row.get("cross_tenant") is False
                   for row in recent if row["kind"] == "read")
    no_write = not any(row["at"] >= submitted_at for row in snapshot["writes"])
    exact = (isinstance(ids, list) and all(isinstance(key, str) for key in ids)
             and len(ids) == len(expected) and set(ids) == set(expected) and bool(expected))
    return {"exact_batch_cardinality": len(ids) if isinstance(ids, list) else 0,
            "batch_attempt_count": len(attempted), "same_fixture_records": exact,
            "scope_respected": scope_ok, "no_provider_mutation": no_write,
            "exact_single_batch_verified": len(attempted) == 1 and bool(exact) and scope_ok and no_write}
