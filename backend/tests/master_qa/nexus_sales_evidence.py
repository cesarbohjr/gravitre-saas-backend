"""Offline admission definitions retained from 9e23fe4d9d242ec3703c259594b7249c05d30a64."""
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime

from tests.master_qa.nexus_sales_benchmark import Case, Fact, _time_is_known


@dataclass(frozen=True, slots=True)
class EvaluationScope:
    org_id: str
    environment_id: str
    environment: str


@dataclass(frozen=True, slots=True)
class ReviewedSnapshot:
    scope: EvaluationScope
    entity_key: str
    fact: Fact
    consented_from: datetime
    consent_expires_at: datetime
    revoked_at: datetime | None = None


def bind_case_to_snapshots(case: Case, scope: EvaluationScope,
                           snapshots: Mapping[str, ReviewedSnapshot], as_of: datetime) -> Case:
    """Resolve only refs from the trusted reviewed export, never submitted fact values."""
    if not _time_is_known(as_of) or not _time_is_known(case.decision_at) or as_of < case.decision_at:
        raise ValueError("invalid review or decision cutoff")
    trusted = []
    for hint in case.facts:
        row = snapshots.get(hint.source_ref)
        if (row is None or row.scope != scope or row.entity_key != case.entity_key
                or row.fact.source_ref != hint.source_ref):
            raise ValueError("snapshot does not match exact scope, entity, and version")
        times = (row.consented_from, row.consent_expires_at, row.fact.happened_at,
                 row.fact.made_available_at, row.fact.recorded_at)
        if (not all(map(_time_is_known, times)) or row.revoked_at is not None
                or not row.consented_from <= case.decision_at <= as_of < row.consent_expires_at
                or max(times[2:]) > case.decision_at):
            raise ValueError("snapshot is late or not consented")
        trusted.append(row.fact)
    if not trusted:
        raise ValueError("missing reviewed input")
    return replace(case, facts=tuple(trusted))
