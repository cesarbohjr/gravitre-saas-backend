"""Offline shape checks only. No training, source access, or attestation authority."""
import csv
import math
import re
import sys
from datetime import datetime, timezone

FEATURES = ("open_tickets", "avg_resolution_hours", "backlog_ratio", "weekend_load", "escalation_rate")
SCOPE = ("org_id", "workspace_id", "source_system_ref", "consent_ref", "protocol_ref",
         "model_version", "cutoff_at", "preparer_ref", "analyst_ref")
FIELDS = (*SCOPE, "entity_id", "source_ref", "deadline_ref", "outcome_ref", "snapshot_ref",
          "attached_at", "deadline_available_at", "original_deadline_at", "observed_at", "resolved_at", "outcome_observed_at",
          *(field for name in FEATURES for field in (name, name + "_available_at")),
          "expected_output", "synthetic", "label_source", "reviewer_ref", "reviewed_at", "attestation_ref")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def stamp(value):
    require(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z", value), "utc_required")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("invalid_time") from None


def check(stream, now):
    reader = csv.DictReader(stream, strict=True)
    require(tuple(reader.fieldnames or ()) == FIELDS, "header")
    scope = None
    seen = {field: set() for field in ("entity_id", "source_ref", "deadline_ref", "outcome_ref")}
    history, holdout = [], []
    synthetic = False
    for row in reader:
        require(None not in row and all(v and v == v.strip() for v in row.values()), "missing_or_extra")
        for key in row:
            if key.endswith(("_id", "_ref")) or key == "model_version":
                require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", row[key]), "opaque_id")
        binding = tuple(row[key] for key in SCOPE)
        if scope is None:
            scope = binding
        require(binding == scope, "mixed_scope_or_protocol")
        for key, values in seen.items():
            require(row[key] not in values, "reused_ticket_or_evidence")
            values.add(row[key])

        require(row["synthetic"] in ("true", "false"), "origin")
        synthetic |= row["synthetic"] == "true"
        require(row["label_source"] == "human_reviewed", "label_source")
        require(row["reviewer_ref"] not in (row["preparer_ref"], row["analyst_ref"]), "self_review")
        decision, deadline, resolved, outcome, cutoff = (
            stamp(row[key]) for key in ("observed_at", "original_deadline_at", "resolved_at",
                                        "outcome_observed_at", "cutoff_at"))
        require(stamp(row["attached_at"]) <= stamp(row["deadline_available_at"]) <= decision < min(deadline, resolved), "not_pre_breach")
        require(resolved <= outcome <= stamp(row["reviewed_at"]) <= now, "outcome_or_review_time")
        require(resolved != deadline, "ambiguous_boundary")
        require(row["expected_output"] == ("1" if resolved > deadline else "0"), "label_conflict")
        for key in FEATURES:
            try:
                value = float(row[key])
            except (ValueError, OverflowError):
                raise ValueError("feature") from None
            require(math.isfinite(value), "feature")
            require(stamp(row[key + "_available_at"]) <= decision, "future_feature")
        if decision < cutoff:
            require(outcome < cutoff, "history_outcome_leaks")
            history.append(row["expected_output"])
        else:
            holdout.append(row["expected_output"])

    require(len(history) >= 60, "insufficient_history")
    require(set(history) == set(holdout) == {"0", "1"}, "class_or_holdout_coverage")
    require(not synthetic, "synthetic_excluded")
    return len(history), len(holdout)


if __name__ == "__main__":
    try:
        counts = check(sys.stdin, datetime.now(timezone.utc))
    except (csv.Error, UnicodeError):
        sys.exit("BLOCKED invalid_csv")
    except ValueError as exc:
        sys.exit("BLOCKED " + str(exc))
    print("STRUCTURE_ONLY history=%d holdout=%d independent_verification=REQUIRED" % counts)
