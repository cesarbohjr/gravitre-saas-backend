"""Evidence-grounded recommendations generated only from persisted tenant observations.

No monetary impact, causality, provider writes, or Play execution is inferred.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

_SOURCE_FIELDS = ("connector_id", "object_type", "external_id")
_IDENTITY_DIGEST = re.compile(r"[0-9a-f]{64}")


def _record_key(row: Any) -> tuple[str, str, str] | None:
    if not isinstance(row, dict):
        return None
    connector, object_type, external_id = (row.get(field) for field in _SOURCE_FIELDS)
    if not all(isinstance(value, str) and value.strip() for value in (connector, object_type, external_id)):
        return None
    # Persisted record identity must join exactly; never coerce or trim it.
    return (connector, object_type, external_id)


def build_evidence_recommendations(
    records: list[dict[str, Any]], matches: list[dict[str, Any]], *, org_id: str,
) -> list[dict[str, Any]]:
    if not isinstance(org_id, str) or not org_id.strip():
        return []
    owned = {
        key for row in records
        if isinstance(row, dict) and row.get("org_id") == org_id and (key := _record_key(row))
    }

    # Retain existing IDs, which are keyed by digest rather than identity kind.
    # Repeated copies of the same observation are harmless; disagreeing records
    # for one digest must not be fused into a stronger recommendation.
    evidence_by_digest: dict[str, set[tuple[str, str, tuple[tuple[str, str, str], ...]] | None]] = {}
    exact_keys_by_record: dict[tuple[str, str, str], set[str]] = {}
    for match in matches:
        if not isinstance(match, dict) or match.get("org_id") != org_id:
            continue
        digest = match.get("identity_hash")
        if not isinstance(digest, str) or not _IDENTITY_DIGEST.fullmatch(digest):
            continue
        observations = evidence_by_digest.setdefault(digest, set())
        kind, status = match.get("identity_kind"), match.get("match_status")
        refs = match.get("record_references")
        if (kind not in ("email", "domain") or status not in ("verified_key", "candidate")
                or (kind == "domain" and status == "verified_key") or not isinstance(refs, list)):
            observations.add(None)
            continue
        keys = {_record_key(ref) for ref in refs}
        if None in keys or not keys.issubset(owned):
            observations.add(None)
            continue
        sources = tuple(sorted(key for key in keys if key is not None))
        if len({source[0] for source in sources}) < 2:
            observations.add(None)
            continue
        observations.add((kind, status, sources))
        if kind == "email" and status == "verified_key":
            for source in sources:
                exact_keys_by_record.setdefault(source, set()).add(digest)

    # The history adapter emits one normalized email per current record.
    # A record in two exact groups has contradictory evidence. Withhold every
    # recommendation that depends on that record, including weaker candidates;
    # a weaker key cannot resolve a conflict in a stronger identity.
    ambiguous_records = {source for source, keys in exact_keys_by_record.items() if len(keys) > 1}
    ranked = []
    for digest, observations in evidence_by_digest.items():
        if len(observations) != 1 or None in observations:
            continue
        observation = next(iter(observations))
        if observation is None:
            continue
        kind, status, sources = observation
        if not ambiguous_records.isdisjoint(sources):
            continue
        verified = status == "verified_key"
        recommendation_id = "identity-review:" + hashlib.sha256((org_id + ":" + digest).encode()).hexdigest()[:24]
        row = {
            "id": recommendation_id,
            "kind": "cross_provider_identity_review",
            "title": "Review cross-system customer records" if verified else "Check a possible cross-system match",
            "description": (
                "Records from multiple connected systems share an exact identity key; review before taking action."
                if verified else
                "Records from multiple connected systems suggest a possible match. Confirm they refer to the same customer before taking action."
            ),
            "finding": {"shared_identity_kind": kind, "record_count": len(sources),
                        "evidence_strength": "exact_key" if verified else "candidate"},
            "sources": [{"connector_id": a, "object_type": b, "external_id": c} for a, b, c in sources],
            "recommended_play_key": "customer-rescue",
            "business_impact": None,
            "causal_claim": False,
            "advisory_only": True,
            "approval_required": True,
            "outcome_verified": False,
        }
        ranked.append((not verified, -len({source[0] for source in sources}), recommendation_id, row))

    # Supporting connector breadth breaks ties within an evidence tier, not
    # across tiers. The stable identity only breaks equally evidenced ties.
    ranked.sort(key=lambda item: item[:3])
    return [row for _, _, _, row in ranked[:100]]
